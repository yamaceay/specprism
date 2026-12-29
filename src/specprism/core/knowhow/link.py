"""
link.py  -  Selectors with ``{name}`` captures, as used by drift checks.

A link is a selector without ``*`` in which ``{name}`` captures part of a
segment (``{{`` / ``}}`` are literal braces)::

    api:schemas/{model}
    code:models/app.models.{model}

:meth:`Link.find` returns every node the link names, keyed by what the
captures matched, so two links with the same capture names pair up nodes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from ..ir import Document, Node
from ..selector import Selector, parse, unescape

_CAPTURE = re.compile(r"\{\{|\}\}|\{([A-Za-z_]\w*)\}")

Captures = tuple[tuple[str, str], ...]          # (name, value) pairs, sorted by name


@dataclass(frozen=True)
class Link:
    namespace: str
    segments: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...]    # regex, its capture names

    @property
    def captures(self) -> frozenset[str]:
        return frozenset(n for _, names in self.segments for n in names)

    def find(self, doc: Document) -> dict[Captures, tuple[Selector, Node]]:
        """Every node the link names in *doc*, keyed by its captures."""
        out: dict[Captures, tuple[Selector, Node]] = {}

        def walk(sel: Selector, node: Node, depth: int, got: dict[str, str]) -> None:
            if depth == len(self.segments):
                out[tuple(sorted(got.items()))] = sel, node
                return
            regex, names = self.segments[depth]
            for name, child in node.children.items():
                m = regex.fullmatch(name)
                if m is None:
                    continue
                new = dict(zip(names, m.groups(), strict=True))
                consistent = all(got.get(k, v) == v for k, v in new.items())   # a name repeated agrees
                if consistent:
                    walk(sel.child(name), child, depth + 1, got | new)

        ns = doc.root.children.get(self.namespace)
        if ns is not None:
            walk(Selector(self.namespace), ns, 0, {})
        return out


@lru_cache(maxsize=256)
def link(text: str) -> Link:
    """Parse *text* (``ns:seg/seg{name}``) into a :class:`Link`."""
    ns, _, rest = text.partition(":")
    Selector(ns)                                 # validates the namespace
    segments = [_segment(raw) for raw in rest.split("/")] if rest else []
    return Link(ns, tuple(segments))


def _segment(raw: str) -> tuple[re.Pattern[str], tuple[str, ...]]:
    regex: list[str] = []
    names: list[str] = []
    at = 0
    for m in _CAPTURE.finditer(raw):
        regex.append(re.escape(unescape(raw[at:m.start()])))
        if m.group(1):                           # {name}
            regex.append("(.+?)")
            names.append(m.group(1))
        else:                                    # {{ or }}
            regex.append(re.escape(m.group()[0]))
        at = m.end()
    regex.append(re.escape(unescape(raw[at:])))
    return re.compile("".join(regex), re.DOTALL), tuple(names)


def relative(path: str) -> tuple[str, ...]:
    """Segments of a child path such as ``fields`` or ``allOf/object/properties``."""
    return parse(f"_:{path}").segments


def below(sel: Selector, path: str) -> Selector:
    """*sel* extended by the child path *path*."""
    return Selector(sel.namespace, (*sel.segments, *relative(path)))


def effective(doc: Document, node: Node) -> Node:
    """*node* as its ``ref`` chain makes it: the targets' attrs and children, its own winning."""
    attrs, children, seen = dict(node.attrs), dict(node.children), set()
    while isinstance(ref := attrs.get("ref"), str) and ref not in seen and (target := doc.get(ref)):
        seen.add(ref)
        del attrs["ref"]
        attrs, children = {**target.lent(), **attrs}, {**target.children, **children}
    return node.model_copy(update={"attrs": attrs, "children": children})
