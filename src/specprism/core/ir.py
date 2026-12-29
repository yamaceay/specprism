"""
ir.py  -  The canonical, source-agnostic IR tree.

Every extractor (OpenAPI, Python rules, SQL, ...) produces a tree of
:class:`Node`.  Diff, know-how and policy code only ever see this tree.

Invariants
----------
* ``children`` is keyed by ``child.name``; names are non-empty and unique
  among siblings (enforced at validation time).
* ``attrs`` hold only comparable scalar values or flat lists of scalars.
* ``source`` is for reporting only and is never compared.
* An attr whose name starts with ``@`` is **derived**: computed by the
  extractor (e.g. ``@used_in``), not written in the source.  The diff ignores
  derived attrs unless a diff rule compares them; policies can still read
  them.  ``@kind`` and ``@ordered`` are reserved: they are the diff's names
  for ``kind`` and ``ordered`` and are never stored.
* The root node has ``kind="root"``; its children are namespaces
  (``api``, ``code``, ``db``, ...), one per extractor instance.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

from pydantic import BaseModel, model_validator

if TYPE_CHECKING:
    from .selector import Selector

Scalar = str | int | float | bool | None
AttrValue = Scalar | list[Scalar]

ROOT_KIND = "root"
PSEUDO_ATTRS = frozenset({"@kind", "@ordered"})


def is_derived(attr: str) -> bool:
    """True for a derived attr (``@name``), which the extractor computed rather than read."""
    return attr.startswith("@") and attr not in PSEUDO_ATTRS


class SourceRef(BaseModel):
    file: str
    line: int
    end_line: int | None = None


class Node(BaseModel):
    kind: str
    name: str
    attrs: dict[str, AttrValue] = {}
    children: dict[str, Node] = {}
    ordered: bool = False
    source: SourceRef | None = None

    @model_validator(mode="after")
    def _check_children(self) -> Node:
        for key, child in self.children.items():
            if key != child.name:
                raise ValueError(
                    f"child key {key!r} does not match child name {child.name!r} "
                    f"under {self.name!r}"
                )
        if reserved := self.attrs.keys() & PSEUDO_ATTRS:
            raise ValueError(f"node {self.name!r}: attrs {sorted(reserved)} are reserved")
        return self

    def __eq__(self, other: object) -> bool:
        # `source` is reporting-only: two nodes that differ only in where they
        # came from are equal.  Child order matters only for ordered parents.
        if not isinstance(other, Node):
            return NotImplemented
        if (
            self.kind != other.kind
            or self.name != other.name
            or self.ordered != other.ordered
            or not attrs_equal(self.attrs, other.attrs)
            or self.children != other.children
        ):
            return False
        if self.ordered:
            return list(self.children) == list(other.children)
        return True

    __hash__ = None  # type: ignore[assignment]

    def lent(self) -> dict[str, AttrValue]:
        """The attrs a node that ``ref``s this one takes from it: all but a property's
        ``required``, which belongs to the property's place in its parent."""
        return {k: v for k, v in self.attrs.items() if k != "required" or not self.kind.endswith(".property")}

    def add(self, child: Node) -> Node:
        """Attach *child*; raise if a sibling with the same name exists."""
        if child.name in self.children:
            raise ValueError(f"duplicate child {child.name!r} under {self.name!r}")
        self.children[child.name] = child
        return child


class Document(BaseModel):
    root: Node
    producer: str = ""
    inputs: list[str] = []

    @model_validator(mode="after")
    def _check_root(self) -> Document:
        if self.root.kind != ROOT_KIND:
            raise ValueError(f"document root must have kind {ROOT_KIND!r}")
        return self

    @classmethod
    def new(cls, *namespaces: Node, producer: str = "", inputs: list[str] | None = None) -> Document:
        root = Node(kind=ROOT_KIND, name="")
        for ns in namespaces:
            root.add(ns)
        return cls(root=root, producer=producer, inputs=inputs or [])

    def get(self, selector: str | Selector) -> Node | None:
        """Return the node at *selector*, or None if it does not exist."""
        from .selector import Selector, parse

        sel = selector if isinstance(selector, Selector) else parse(selector)
        node = self.root.children.get(sel.namespace)
        for seg in sel.segments:
            if node is None:
                return None
            node = node.children.get(seg)
        return node

    def resolve(self, selector: str | Selector, merged: tuple[str, ...] = ("allOf",)) -> Node | None:
        """Like :meth:`get`, but where a segment is missing, look in the node a ``ref`` attr points
        to and in the members of the *merged* child groups.  The diff reports changes below a
        re-pointed ref or a merged ``allOf`` at such selectors (see :mod:`.diff`)."""
        from .selector import Selector, SelectorError, parse

        def find(node: Node, seg: str, seen: set[str]) -> Iterator[Node]:
            if seg in node.children:
                yield node.children[seg]
                return
            if isinstance(ref := node.attrs.get("ref"), str) and ref not in seen:
                seen.add(ref)
                try:
                    target = self.get(ref)
                except SelectorError:
                    target = None
                if target is not None:
                    yield from find(target, seg, seen)
            for key in merged:
                for member in (g.children.values() if (g := node.children.get(key)) else ()):
                    yield from find(member, seg, seen)

        sel = selector if isinstance(selector, Selector) else parse(selector)
        nodes = [n] if (n := self.root.children.get(sel.namespace)) is not None else []
        for seg in sel.segments:            # every match: properties may be spread over members
            nodes = [m for n in nodes for m in find(n, seg, set())]
        return nodes[0] if nodes else None

    def walk(self) -> Iterator[tuple[Selector, Node]]:
        """Yield ``(selector, node)`` for every node below the root, pre-order,
        children in sorted order for unordered parents."""
        from .selector import Selector

        def _walk(sel: Selector, node: Node) -> Iterator[tuple[Selector, Node]]:
            yield sel, node
            for name in child_order(node):
                yield from _walk(sel.child(name), node.children[name])

        for ns in sorted(self.root.children):
            yield from _walk(Selector(ns), self.root.children[ns])


def same_value(a: AttrValue, b: AttrValue) -> bool:
    """Type-strict equality for attr values.

    Plain ``==`` treats ``True == 1`` and ``1 == 1.0`` as equal; in a contract
    those are different (``required: true`` vs ``1``, integer vs number).
    """
    if isinstance(a, list) or isinstance(b, list):
        return (
            isinstance(a, list)
            and isinstance(b, list)
            and len(a) == len(b)
            and all(same_value(x, y) for x, y in zip(a, b, strict=True))
        )
    return type(a) is type(b) and a == b


def attrs_equal(a: dict[str, AttrValue], b: dict[str, AttrValue]) -> bool:
    return a.keys() == b.keys() and all(same_value(a[k], b[k]) for k in a)


def child_order(node: Node) -> list[str]:
    """Canonical iteration order of *node*'s children."""
    return list(node.children) if node.ordered else sorted(node.children)
