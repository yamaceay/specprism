"""
drift.py  -  Spec <-> code drift: where linked nodes disagree within one revision.

An ``equivalence`` with ``map`` or ``compare`` links nodes that must agree
*within one revision*, typically across sources:

.. code-block:: yaml

    - id: payment-model
      kind: equivalence
      a: "api:schemas/{model}"                  # links with {name} captures: see link.py
      b: "code:models/app.models.{model}"
      map: {fields: properties}     # child path under b: child path under a
      pair_by: [alias]              # optional; member attrs tried before the name
      compare: [type, required]
      type_map: type_map.yaml       # or inline; see typemap.py
      require: [a, b]               # optional; which sides need a counterpart

Steps, for each entry:

1. **Link.**  Nodes named by ``a`` and by ``b`` are paired by their captures.
   A node without a counterpart is a drift ``removed`` (only under ``a``) or
   ``added`` (only under ``b``) if its side is in ``require`` (default: both
   sides without captures, neither with them).
2. **Pair members.**  Without ``map``, each linked pair is compared itself.
   With it, the members of each mapped pair of groups are paired by the first
   ``pair_by`` attr they have (a string), else by name; a member on one side
   only is a drift ``removed`` or ``added``.
3. **Compare.**  ``type`` goes through the type map, other attrs through the
   project's diff comparators.  An absent attr means its default (see
   vocabulary.py): ``false`` for flags, so ``required: false`` and nothing
   agree, but ``true`` for ``additionalProperties``, so ``false`` and nothing
   differ.  When only one side is a ``ref``, that side's attrs are read
   through what it points to, so an inline ``enum`` meets the referenced
   schema's ``enum``; its ``type`` agrees if it matches by name (``Money``)
   or through the ref (``string``).

Findings are :class:`~..diff.Change` records with ``drift`` set to the entry
id, located at the ``b`` side (``modified``: ``old`` is the value under ``a``,
``new`` the value under ``b``).

:func:`links` gives the pairs of steps 1 and 2 (linked nodes, mapped groups
and paired members), ``b`` side to ``a`` side, for entries with
``mirrors: a``: the policy uses them to find changes under ``b`` that
exactly repeat a change under ``a`` (see policy.py).
"""

from __future__ import annotations

from collections.abc import Iterator

from ..compare import DEFAULT, DiffOptions
from ..diff import Change, Op
from ..ir import AttrValue, Document, Node
from ..selector import Selector
from ..vocabulary import absent
from .link import below, effective, link
from .model import Equivalence, Knowhow


def drift(knowhow: Knowhow, doc: Document, options: DiffOptions = DEFAULT) -> list[Change]:
    """Where the two sides of checked ``equivalence`` entries disagree within *doc*."""
    return [c for e in knowhow.entries if isinstance(e, Equivalence) and e.checked
            for c in _Check(e, doc, options).run()]


def links(knowhow: Knowhow, doc: Document) -> dict[Selector, Selector]:
    """``b`` side -> ``a`` side, for the linked nodes, mapped groups and paired members of every
    ``mirrors: a`` entry in *doc* (an earlier entry wins)."""
    out: dict[Selector, Selector] = {}
    for e in knowhow.entries:
        if isinstance(e, Equivalence) and e.mirrors == "a":
            for sel_b, sel_a in _Check(e, doc, DEFAULT).links():
                out.setdefault(sel_b, sel_a)
    return out


class _Check:
    """One drift-checking entry applied to one document."""

    def __init__(self, entry: Equivalence, doc: Document, options: DiffOptions) -> None:
        self.e, self.doc, self.options = entry, doc, options

    def run(self) -> Iterator[Change]:
        """Step 1: link the nodes named by ``a`` and ``b``."""
        found_a, found_b = link(self.e.a).find(self.doc), link(self.e.b).find(self.doc)
        for key in sorted(found_a.keys() | found_b.keys()):
            if key in found_a and key in found_b:
                yield from self._pair(*found_a[key], *found_b[key])
            elif key in found_a and "a" in self.e.required:
                yield self._one_sided("removed", *found_a[key])
            elif key in found_b and "b" in self.e.required:
                yield self._one_sided("added", *found_b[key])

    def links(self) -> Iterator[tuple[Selector, Selector]]:
        """(``b`` side, ``a`` side) for each linked pair, and each mapped group and paired member."""
        found_a, found_b = link(self.e.a).find(self.doc), link(self.e.b).find(self.doc)
        for key in sorted(found_a.keys() & found_b.keys()):
            sel_a, sel_b = found_a[key][0], found_b[key][0]
            yield sel_b, sel_a
            for path_b, path_a in self.e.map.items():
                group_a, group_b = below(sel_a, path_a), below(sel_b, path_b)
                yield group_b, group_a
                members_a, members_b = self._members(group_a), self._members(group_b)
                for name in sorted(members_a.keys() & members_b.keys()):
                    yield group_b.child(members_b[name]), group_a.child(members_a[name])

    def _pair(self, sel_a: Selector, node_a: Node, sel_b: Selector, node_b: Node) -> Iterator[Change]:
        """Step 2: compare a linked pair, or pair the members of its mapped groups."""
        if not self.e.map:
            yield from self._compare(node_a, sel_b, node_b)
        for path_b, path_a in self.e.map.items():
            group_a, group_b = below(sel_a, path_a), below(sel_b, path_b)
            members_a, members_b = self._members(group_a), self._members(group_b)
            for key in sorted(members_a.keys() | members_b.keys()):
                if key not in members_b:
                    sel = group_a.child(members_a[key])
                    yield self._one_sided("removed", sel, self._node(sel))
                elif key not in members_a:
                    sel = group_b.child(members_b[key])
                    yield self._one_sided("added", sel, self._node(sel))
                else:
                    member_a, member_b = group_a.child(members_a[key]), group_b.child(members_b[key])
                    yield from self._compare(self._node(member_a), member_b, self._node(member_b))

    def _members(self, group: Selector) -> dict[str, str]:
        """Pairing key -> member name: the first ``pair_by`` attr that is a string, else the name."""
        node = self.doc.get(group)
        out: dict[str, str] = {}
        for name, member in node.children.items() if node else ():
            key = next((v for k in self.e.pair_by if isinstance(v := member.attrs.get(k), str)), name)
            if key in out:
                raise ValueError(f"{self.e.id}: {out[key]!r} and {name!r} under {group} both pair as {key!r}")
            out[key] = name
        return out

    def _compare(self, node_a: Node, sel_b: Selector, node_b: Node) -> Iterator[Change]:
        """Step 3: one ``modified`` finding per compared attr that differs."""
        through = (node_a, node_b)
        if ("ref" in node_a.attrs) != ("ref" in node_b.attrs):
            through = effective(self.doc, node_a), effective(self.doc, node_b)
        for attr in self.e.compare:
            if attr == "type":
                type_map = self.e.type_map
                same = type_map.same(node_a, node_b) or type_map.same(*through)    # by name, or by what it is
                old, new = str(type_map.spelling(node_a)) or None, str(type_map.spelling(node_b)) or None
            else:
                old, new = _value(through[0], attr), _value(through[1], attr)
                same = self.options.same(sel_b, attr, old, new)
            if not same:
                yield Change(op="modified", selector=str(sel_b), kind=node_b.kind, attr=attr, old=old, new=new,
                             source_a=node_a.source, source_b=node_b.source, drift=self.e.id)

    def _one_sided(self, op: Op, sel: Selector, node: Node) -> Change:
        source = {"source_a" if op == "removed" else "source_b": node.source}
        return Change(op=op, selector=str(sel), kind=node.kind, drift=self.e.id, **source)

    def _node(self, sel: Selector) -> Node:
        node = self.doc.get(sel)
        assert node is not None, sel                # members come from the document itself
        return node


def _value(node: Node, attr: str) -> AttrValue:
    """*attr* of *node*, an absent one read as its default; a false flag reads as absent."""
    if attr not in node.attrs:
        return None if attr in node.children else absent(attr)    # a sub-schema, not a value
    v = node.attrs[attr]
    return None if v is False and absent(attr) is None else v
