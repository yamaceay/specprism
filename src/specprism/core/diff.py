"""
diff.py  -  Structural diff of two IR documents.

Walks the union of child names recursively and emits :class:`Change` records:

* child only in B           -> ``added``    (one record for the whole subtree)
* child only in A           -> ``removed``  (one record for the whole subtree)
* in both                   -> one ``modified`` per differing attr, then recurse
* node kind differs         -> ``modified`` with ``attr="@kind"``
* ``ordered`` flag differs  -> ``modified`` with ``attr="@ordered"``
* ordered parent, a common child changed position -> ``moved`` with
  ``old``/``new`` = index in A / index in B.
* rename detection enabled, a removed + added sibling pair look alike ->
  ``renamed`` with ``old``/``new`` = old/new selector, then the pair is
  diffed like any matched pair (changes reported at the new selector,
  except ``removed`` ones, which are reported where they were in A).

What counts as "different" (attr comparators, ignored attrs) and whether /
where rename detection runs is configured by :mod:`.compare`
(:class:`~.compare.DiffConfig`).  The default profile is ``standard``.

``moved`` requires both a change of position relative to the other shared
children and a change of absolute index, so inserting one positional item
does not flag every later item as moved (the insertion is ``added``), and an
item that keeps its absolute position is not reported.

Drift findings (:func:`.knowhow.drift`) reuse :class:`Change` with ``drift``
set; the diff itself never sets it.

For ``modified``, an attr missing on one side is reported as ``None`` on that
side.

An attr compared by ``target`` (``ref`` in the default profile) holds the
selector of another node.  When its value changes, the node it pointed to in
A is diffed against the one it points to in B.  If they differ only in prose
attrs, nothing is reported; otherwise their differences (prose aside) are
reported below the node holding the ref, instead of the ref change: a field
added to the new target is ``added`` at ``<use site>/properties/<field>``.
Such selectors pass through a ref; :meth:`.ir.Document.resolve` finds their
nodes.  Refs inside the targets are compared the same way; a pair already
being compared counts as the same, and one already being expanded is
reported as a plain ref change (so recursive schemas terminate).

Output order is deterministic: pre-order traversal, namespaces and unordered
children sorted by name, ordered children in B's order then A-only names.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel

from .compare import DEFAULT, Compare, DiffConfig, DiffOptions
from .ir import Document, Node, SourceRef, child_order
from .selector import Selector, SelectorError, parse

Op = Literal["added", "removed", "modified", "moved", "renamed"]

KIND_ATTR = "@kind"
ORDERED_ATTR = "@ordered"


class Change(BaseModel):
    op: Op
    selector: str                   # B-side selector, except for "removed"
    kind: str                       # node kind (B's kind when both exist)
    attr: str | None = None         # for "modified": which attr
    old: Any = None
    new: Any = None
    source_a: SourceRef | None = None
    source_b: SourceRef | None = None
    drift: str | None = None        # id of the equivalence entry, for a drift finding


def _resolve(options: DiffOptions | DiffConfig | None) -> DiffOptions:
    if options is None:
        return DEFAULT
    if isinstance(options, DiffConfig):
        return options.resolve()
    return options


def diff(a: Document, b: Document, options: DiffOptions | DiffConfig | None = None) -> list[Change]:
    """Return the structural changes needed to go from *a* to *b*."""
    out: list[Change] = []
    _Differ(_resolve(options), out, (a, b)).children(None, a.root, b.root)
    return out


def diff_nodes(sel: Selector, a: Node, b: Node,
               options: DiffOptions | DiffConfig | None = None) -> list[Change]:
    """Diff two nodes that live at the same selector."""
    out: list[Change] = []
    _Differ(_resolve(options), out).node(sel, a, b)
    return out


# ---------------------------------------------------------------------------

def _sel(parent: Selector | None, name: str) -> Selector:
    return Selector(name) if parent is None else parent.child(name)


class _Differ:
    def __init__(self, opts: DiffOptions, out: list[Change],
                 docs: tuple[Document, Document] | None = None,
                 targets: dict[tuple[str, str], bool] | None = None) -> None:
        self.opts = opts
        self.out = out
        self.docs = docs
        self.targets = {} if targets is None else targets   # (ref in A, ref in B) -> same?
        self.expanding: set[tuple[str, str]] = set()          # pairs whose differences are being reported

    def same(self, sel: Selector, attr: str, x: Any, y: Any) -> bool:
        if (self.docs and isinstance(x, str) and isinstance(y, str) and x != y
                and self.opts.compare_mode(sel, attr) is Compare.TARGET):
            return self.same_target(x, y)
        return self.opts.same(sel, attr, x, y)

    def expand_target(self, sel: Selector, attr: str, x: Any, y: Any, sel_a: Selector) -> bool:
        """For a ref whose targets differ, report their differences below *sel*; False if it
        cannot (not a ``target`` attr, a missing target, or a pair already being expanded)."""
        if not (self.docs and isinstance(x, str) and isinstance(y, str)
                and self.opts.compare_mode(sel, attr) is Compare.TARGET and (x, y) not in self.expanding):
            return False
        a, b = self.docs
        try:
            na, nb = a.get(x), b.get(y)
        except SelectorError:
            return False
        if na is None or nb is None:
            return False
        out: list[Change] = []
        inner = _Differ(self.opts, out, self.docs, self.targets)
        inner.expanding = self.expanding | {(x, y)}
        inner.node(sel, na.model_copy(update={"name": nb.name}), nb, sel_a)
        self.out.extend(c for c in out if not (c.op == "modified" and c.attr in self.opts.prose))
        return True

    def _prose_only(self, changes: list[Change]) -> bool:
        return all(c.op == "modified" and c.attr in self.opts.prose for c in changes)

    def same_target(self, x: str, y: str) -> bool:
        """True if node *x* in A and node *y* in B differ at most in prose attrs."""
        if (x, y) in self.targets:
            return self.targets[(x, y)]
        a, b = self.docs  # type: ignore[misc]
        try:
            na, nb, sel = a.get(x), b.get(y), parse(y)
        except SelectorError:
            return False
        if na is None or nb is None:
            return False
        self.targets[(x, y)] = True                          # assumed while comparing (cycles)
        out: list[Change] = []
        _Differ(self.opts, out, self.docs, self.targets).node(sel, na, nb)
        same = self._prose_only(out)
        self.targets[(x, y)] = same
        return same

    def node(self, sel: Selector, a: Node, b: Node, sel_a: Selector | None = None) -> None:
        """Diff *a* and *b*; *sel_a* is *a*'s selector when it differs (below a rename)."""
        s = str(sel)

        def modified(attr: str, old: Any, new: Any) -> None:
            self.out.append(Change(op="modified", selector=s, kind=b.kind, attr=attr,
                                   old=old, new=new, source_a=a.source, source_b=b.source))

        if not self.same(sel, KIND_ATTR, a.kind, b.kind):
            modified(KIND_ATTR, a.kind, b.kind)
        if not self.same(sel, ORDERED_ATTR, a.ordered, b.ordered):
            modified(ORDERED_ATTR, a.ordered, b.ordered)

        for key in sorted(a.attrs.keys() | b.attrs.keys()):
            in_a, in_b = key in a.attrs, key in b.attrs
            if in_a and in_b:
                if self.same(sel, key, a.attrs[key], b.attrs[key]):
                    continue
                if self.expand_target(sel, key, a.attrs[key], b.attrs[key], sel_a or sel):
                    continue
            elif self.opts.compare_mode(sel, key) is Compare.IGNORE:
                continue
            modified(key, a.attrs.get(key), b.attrs.get(key))

        self.children(sel, a, b, sel_a or sel)

    def children(self, sel: Selector | None, a: Node, b: Node, sel_a: Selector | None = None) -> None:
        # Visit in B's canonical order, then names that exist only in A.
        names = child_order(b) + [n for n in child_order(a) if n not in b.children]
        if not (a.ordered or b.ordered):
            names.sort()

        settings = self.opts.renames(sel) if self.opts.any_renames else None
        renamed = self._renames(sel, a, b)              # new name -> old name
        renamed_old = set(renamed.values())
        moved = _moved(a, b) if (a.ordered and b.ordered) else {}

        for name in names:
            ca, cb = a.children.get(name), b.children.get(name)
            csel = _sel(sel, name)
            if ca is None:
                if name in renamed:
                    old = renamed[name]
                    ca = a.children[old]
                    old_sel = _sel(sel_a, old)
                    inner: list[Change] = []
                    _Differ(self.opts, inner, self.docs, self.targets).node(csel, ca, cb, old_sel)
                    if settings and settings.ignore_identical and self._prose_only(inner):
                        continue
                    self.out.append(Change(op="renamed", selector=str(csel), kind=cb.kind,
                                           old=str(old_sel), new=str(csel),
                                           source_a=ca.source, source_b=cb.source))
                    self.out.extend(inner)
                else:
                    self.out.append(Change(op="added", selector=str(csel), kind=cb.kind,
                                           source_b=cb.source))
            elif cb is None:
                if name not in renamed_old:
                    self.out.append(Change(op="removed", selector=str(_sel(sel_a, name)), kind=ca.kind,
                                           source_a=ca.source))
            else:
                if name in moved:
                    old_i, new_i = moved[name]
                    self.out.append(Change(op="moved", selector=str(csel), kind=cb.kind,
                                           old=old_i, new=new_i,
                                           source_a=ca.source, source_b=cb.source))
                self.node(csel, ca, cb, None if sel_a == sel else _sel(sel_a, name))

    # -- rename detection ---------------------------------------------------

    def _renames(self, sel: Selector | None, a: Node, b: Node) -> dict[str, str]:
        """Pair removed and added children that look alike: new name -> old name.

        Only children of the same kind are paired.  Pairs are taken greedily by
        descending similarity (ties broken by names), each child used once.
        """
        if not self.opts.any_renames:
            return {}
        settings = self.opts.renames(sel)
        if not settings.enabled:
            return {}
        removed = sorted(n for n in a.children if n not in b.children)
        added = sorted(n for n in b.children if n not in a.children)
        if not removed or not added:
            return {}

        candidates: list[tuple[float, str, str]] = []
        for old in removed:
            for new in added:
                ca, cb = a.children[old], b.children[new]
                if ca.kind != cb.kind:
                    continue
                score = self.similarity(_sel(sel, new), ca, cb)
                if score >= settings.threshold:
                    candidates.append((score, old, new))
        candidates.sort(key=lambda t: (-t[0], t[1], t[2]))

        pairs: dict[str, str] = {}
        used_old: set[str] = set()
        for _, old, new in candidates:
            if old in used_old or new in pairs:
                continue
            pairs[new] = old
            used_old.add(old)
        return pairs

    def similarity(self, sel: Selector, a: Node, b: Node) -> float:
        """Share of attrs (equal under the configured comparators) and child
        names (with equal kinds) that two nodes have in common, in [0, 1].

        Ignored and prose attrs do not count.  Two nodes with nothing to compare
        score 0: without evidence we do not claim a rename.
        """
        keys = [k for k in a.attrs.keys() | b.attrs.keys()
                if k not in self.opts.prose and self.opts.compare_mode(sel, k) is not Compare.IGNORE]
        same_attrs = sum(
            1 for k in keys
            if k in a.attrs and k in b.attrs and self.same(sel, k, a.attrs[k], b.attrs[k])
        )
        child_names = a.children.keys() | b.children.keys()
        same_children = sum(
            1 for n in child_names
            if n in a.children and n in b.children and a.children[n].kind == b.children[n].kind
        )
        total = len(keys) + len(child_names)
        return (same_attrs + same_children) / total if total else 0.0


def _moved(a: Node, b: Node) -> dict[str, tuple[int, int]]:
    """Common children of two ordered parents that changed position.

    A child is *moved* when both hold:
      * its index among the children present on both sides changed
        (so pure insertions/removals elsewhere never count), and
      * its absolute index changed (so a child that still sits at the same
        position, e.g. positional arg #1, is not reported).
    Returns name -> (index in A, index in B).
    """
    order_a, order_b = list(a.children), list(b.children)
    common_a = [n for n in order_a if n in b.children]
    common_b = [n for n in order_b if n in a.children]
    rel_a = {n: i for i, n in enumerate(common_a)}
    abs_a = {n: i for i, n in enumerate(order_a)}
    abs_b = {n: i for i, n in enumerate(order_b)}
    return {
        n: (abs_a[n], abs_b[n])
        for i, n in enumerate(common_b)
        if rel_a[n] != i and abs_a[n] != abs_b[n]
    }
