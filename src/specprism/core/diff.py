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
reported as a plain ref change (so recursive schemas terminate).  A ref on
one side only (an inline node replaced by a ref, or the reverse) is compared
by content too: the ref side is read as its target, with its own attrs and
children on top.

Groups (see :mod:`.compare`): a node that becomes a ``unions`` group with
one member equivalent to what it was is reported as the other members
``added`` (``removed`` for the reverse); one ``unions`` group replaced by
another is ``renamed``.  A ``merge`` group that changed
shape is compared as the merged node (members through refs; properties
moved between members are not changes); its changes are reported at the
node (``<node>/properties/<name>``), which ``resolve`` also finds through
``allOf`` members.

Output order is deterministic: pre-order traversal, namespaces and unordered
children sorted by name, ordered children in B's order then A-only names.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel

from .compare import DEFAULT, Compare, DiffConfig, DiffOptions
from .ir import Document, Node, SourceRef, child_order, is_derived
from .selector import Selector, SelectorError, parse

Op = Literal["added", "removed", "modified", "moved", "renamed"]

KIND_ATTR = "@kind"
ORDERED_ATTR = "@ordered"
# Extractors record a node's required children as ``required: true`` on the child, and names it
# requires without defining them as a ``requires`` list (OpenAPI's ``required`` keyword), so a
# merge moves the names it can place onto the children.
REQUIRED, REQUIRES = "required", "requires"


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

    def sub(self, out: list[Change]) -> _Differ:
        """A differ that shares this one's documents and caches but writes to *out*."""
        d = _Differ(self.opts, out, self.docs, self.targets)
        d.expanding = self.expanding
        return d

    def equivalent(self, sel: Selector, a: Node, b: Node, sel_a: Selector | None = None,
                   new_attrs: bool = False) -> list[Change] | None:
        """The changes from *a* to *b* if they are only prose (or, with *new_attrs*, attrs that
        only *b* has, on *b* itself), else None."""
        out: list[Change] = []
        self.sub(out).node(sel, a, b, sel_a)
        s = str(sel)
        ok = all(c.op == "modified" and (c.attr in self.opts.prose or new_attrs and c.selector == s
                                         and c.old is None and c.attr not in (KIND_ATTR, ORDERED_ATTR))
                 for c in out)
        return out if ok else None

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
        merge, unions = self.opts.groups(sel)
        if unions and self.paired(sel, a, b, sel_a, unions):    # as written: a ref matches itself
            return
        if self.docs:
            ia, ib = self.inline(sel, a, b, 0), self.inline(sel, b, a, 1)
            if (ia is not a or ib is not b) and unions and self.paired(sel, ia, ib, sel_a, unions):
                return                                          # a ref to a union
            a, b = ia, ib
        if merge and self.docs and self.merged_diff(sel, a, b, sel_a, merge):
            return
        self.plain(sel, a, b, sel_a)

    def plain(self, sel: Selector, a: Node, b: Node, sel_a: Selector | None = None) -> None:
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
        if sel is not None and (unions := self.opts.groups(sel)[1]):
            gone = [n for n in a.children if n in unions and n not in b.children]
            new = [n for n in b.children if n in unions and n not in a.children]
            if len(gone) == len(new) == 1:              # oneOf <-> anyOf: the same members
                renamed[new[0]] = gone[0]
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

    # -- refs on one side, unions, merged groups ------------------------------

    def inline(self, sel: Selector, node: Node, other: Node, side: int) -> Node:
        """*node* read through a ``target`` attr that *other* lacks: its target, with *node*'s own
        attrs and children on top.  Unchanged if there is none (or it cannot be followed)."""
        seen: set[str] = set()
        while (key := next((k for k, v in node.attrs.items() if isinstance(v, str) and k not in other.attrs
                            and v not in seen and self.opts.compare_mode(sel, k) is Compare.TARGET), None)):
            seen.add(node.attrs[key])  # type: ignore[arg-type]
            if (target := self.follow(node, key, side)) is None:
                break
            node = target
        return node

    def follow(self, node: Node, key: str, side: int) -> Node | None:
        """*node* read through its ``target`` attr *key*, or None if the target is missing."""
        try:
            target = self.docs[side].get(node.attrs[key])  # type: ignore[index, arg-type]
        except SelectorError:
            return None
        if target is None:
            return None
        return node.model_copy(update={
            "attrs": {**target.attrs, **{k: v for k, v in node.attrs.items() if k != key}},
            "children": {**target.children, **node.children}, "ordered": target.ordered})

    def paired(self, sel: Selector, a: Node, b: Node, sel_a: Selector | None,
               unions: frozenset[str]) -> bool:
        """A node that became a union holding an equivalent member (or the reverse): report the
        other members as added (removed).  False if that is not the case."""
        for key in sorted(unions):
            for grown, (x, y) in ((True, (a, b)), (False, (b, a))):
                if key not in y.children or unions & x.children.keys():
                    continue
                group = y.children[key]
                for name in child_order(group):
                    if (alone := _unwrap(y, key, name)) is None:
                        continue
                    found = (self.equivalent(sel, a, alone, sel_a, new_attrs=True) if grown
                             else self.equivalent(sel, alone, b, sel_a))
                    if found is None:
                        continue
                    self.out.extend(found)
                    for other in child_order(group):
                        if other == name:
                            continue
                        m = group.children[other]
                        self.out.append(
                            Change(op="added", selector=str(sel.child(key).child(other)), kind=m.kind,
                                   source_b=m.source) if grown else
                            Change(op="removed", selector=str((sel_a or sel).child(key).child(other)),
                                   kind=m.kind, source_a=m.source))
                    return True
        return False

    def merged_diff(self, sel: Selector, a: Node, b: Node, sel_a: Selector | None,
                    merge: frozenset[str]) -> bool:
        """If a merge group changed shape, diff the merged nodes; False if it did not (or the
        members clash)."""
        def changed(key: str) -> bool:
            ga, gb = a.children.get(key), b.children.get(key)
            if ga is None or gb is None:
                return ga is not gb
            out: list[Change] = []
            self.sub(out).plain(sel.child(key), ga, gb, (sel_a or sel).child(key))
            return bool(out)

        if not any(map(changed, sorted(merge))):
            return False
        ma, mb = self.merged(sel, a, merge, 0, set()), self.merged(sel, b, merge, 1, set())
        if ma is None or mb is None:
            return False
        self.node(sel, ma, mb, sel_a)
        return True

    def merged(self, sel: Selector, node: Node, merge: frozenset[str], side: int,
               seen: set[str]) -> Node | None:
        """*node* with the members of its merge groups merged in; None if they clash."""
        keys = [k for k in sorted(merge) if k in node.children]
        if not keys:
            return node
        attrs = dict(node.attrs)
        children = {k: v for k, v in node.children.items() if k not in merge}
        for key in keys:
            group = node.children[key]
            for name in child_order(group):
                member = self.inline(sel, group.children[name], Node(kind="", name="_"), side)
                if (ref := group.children[name].attrs.get("ref")) in seen:
                    return None                                  # a cycle through members
                member = self.merged(sel, member, merge, side, seen | {ref} if isinstance(ref, str) else seen)
                if member is None:
                    return None
                for k, v in member.attrs.items():
                    if k in self.opts.prose or is_derived(k) or self.opts.compare_mode(sel, k) is Compare.TARGET:
                        continue
                    if k == REQUIRES and isinstance(v, list):
                        attrs[k] = sorted({*_strings(attrs.get(k)), *_strings(v)})
                    elif k not in attrs:
                        attrs[k] = v
                    elif not self.opts.same(sel, k, attrs[k], v):
                        return None
                for cname, child in member.children.items():
                    if cname not in children:
                        children[cname] = child
                    elif (both := self.combine(sel.child(cname), children[cname], child, group)) is None:
                        return None
                    else:
                        children[cname] = both
        for name in _strings(attrs.pop(REQUIRES, None)):        # required here, defined in a member
            group = next((g for g in children.values() if not g.attrs and name in g.children), None)
            if group is None:
                attrs[REQUIRES] = [*_strings(attrs.get(REQUIRES)), name]
                continue
            child = group.children[name]
            children[group.name] = group.model_copy(update={"children": {
                **group.children, name: child.model_copy(update={"attrs": {**child.attrs, REQUIRED: True}})}})
        return node.model_copy(update={"attrs": attrs, "children": children})

    def combine(self, sel: Selector, x: Node, y: Node, group: Node) -> Node | None:
        """Two children of the same name from merged members: groups (no attrs) are merged by
        name; other nodes that are not equivalent both apply, so they are kept side by side in a
        *group* of the same name (ordered by content, so the same pair compares equal on both
        sides).  None if two groups clash."""
        if not (x.attrs or y.attrs) and x.kind == y.kind and x.children and y.children:
            children = dict(x.children)
            for name, child in y.children.items():
                if name not in children:
                    children[name] = child
                elif (both := self.combine(sel.child(name), children[name], child, group)) is None:
                    return None
                else:
                    children[name] = both
            return x.model_copy(update={"children": children})
        if self.equivalent(sel, x, y) is not None:
            return x
        nested = x.children[group.name].children.values() if _is_nest(x, group) else [x]
        parts = sorted([*nested, y], key=lambda n: n.model_dump_json(exclude={"source"}))
        return Node(kind=x.kind, name=x.name, children={group.name: group.model_copy(update={
            "attrs": {}, "ordered": False,
            "children": {f"[{i}]": n.model_copy(update={"name": f"[{i}]"}) for i, n in enumerate(parts)}})})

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
        score 0: without evidence we do not claim a rename.  Refs that differ are
        read through, so two refs to look-alike targets look alike.
        """
        if self.docs:
            for k in sorted(a.attrs.keys() & b.attrs.keys()):
                if (a.attrs[k] != b.attrs[k] and isinstance(a.attrs[k], str) and isinstance(b.attrs[k], str)
                        and self.opts.compare_mode(sel, k) is Compare.TARGET):
                    ta, tb = self.follow(a, k, 0), self.follow(b, k, 1)
                    if ta is not None and tb is not None:
                        a, b = ta, tb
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


def _is_nest(node: Node, group: Node) -> bool:
    return not node.attrs and node.children.keys() == {group.name}


def _strings(v: Any) -> list[str]:
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def _unwrap(node: Node, key: str, name: str) -> Node | None:
    """*node* with group *key* replaced by its member *name* merged in; None if they clash."""
    member = node.children[key].children[name]
    rest = {k: v for k, v in node.children.items() if k != key}
    if rest.keys() & member.children.keys():
        return None
    return node.model_copy(update={"attrs": {**member.attrs, **node.attrs},
                                   "children": {**rest, **member.children}})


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
