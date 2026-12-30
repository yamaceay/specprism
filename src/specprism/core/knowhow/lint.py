"""
lint.py  -  Static checks of know-how: unique ids, selectors that resolve, reviewed AI drafts.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from ..ir import Document
from .link import below, link
from .model import Equivalence, Expect, Knowhow, KnownChange, Note, Suppress


@dataclass(frozen=True)
class Issue:
    level: Literal["error", "warning"]
    entry: str
    message: str

    def __str__(self) -> str:
        return f"{self.level}: {self.entry}: {self.message}"


def lint(knowhow: Knowhow, docs: Iterable[Document] = (), *, ci: bool = False) -> list[Issue]:
    """Check *knowhow*; with *docs*, also that its literal selectors name a node in one of them.

    An unreviewed AI draft is a warning, or an error with *ci*."""
    docs = list(docs)
    issues: list[Issue] = []
    seen: set[str] = set()
    for e in knowhow.entries:
        if e.id in seen:
            issues.append(Issue("error", e.id, "duplicate id"))
        seen.add(e.id)
        if e.provenance.source == "ai-draft" and not e.provenance.reviewed_by:
            issues.append(Issue("error" if ci else "warning", e.id, "AI draft without reviewed_by"))
        if isinstance(e, Equivalence) and e.checked and not e.mirrors and _same_reader(e, docs):
            issues.append(Issue("warning", e.id, f"this equivalence links {_ns(e.a)} and {_ns(e.b)}, read the "
                                "same way; add mirrors: a to report repeated changes once"))
        if docs and not isinstance(e, Expect):
            issues += [Issue("warning", e.id, f"{text} matches no node") for text in _unresolved(e, docs)]
    return issues


def _ns(text: str) -> str:
    return text.partition(":")[0]


def _same_reader(e: Equivalence, docs: list[Document]) -> bool:
    """Whether both sides of *e* are read by the same extractor in one of *docs* (their sources'
    kinds share a prefix), so a change on one side can repeat on the other exactly."""
    def prefix(doc: Document, ns: str) -> str | None:
        node = doc.root.children.get(ns)
        return node.kind.partition(".")[0] if node else None
    return any((p := prefix(d, _ns(e.a))) is not None and p == prefix(d, _ns(e.b)) for d in docs)


def _unresolved(e: Note | KnownChange | Suppress | Equivalence, docs: list[Document]) -> list[str]:
    """Selectors of *e* that name no node in any of *docs*.  Patterns with ``*`` are not checked."""
    if isinstance(e, Equivalence) and e.checked:
        return _unresolved_links(e, docs)
    texts = [e.a, e.b] if isinstance(e, Equivalence) else [e.match]
    return [t for t in texts if "*" not in t and all(d.resolve(t) is None for d in docs)]


def _unresolved_links(e: Equivalence, docs: list[Document]) -> list[str]:
    """For a drift check: links that find nothing, and (without captures) mapped groups that are missing."""
    out: list[str] = []
    for text, paths in ((e.a, e.map.values()), (e.b, e.map.keys())):
        lnk = link(text)
        found = {sel for d in docs for sel, _ in lnk.find(d).values()}
        if not found:
            out.append(text)
        elif not lnk.captures:
            for sel in found:
                for path in paths:
                    group = below(sel, path)
                    if all(d.resolve(group) is None for d in docs):
                        out.append(str(group))
    return out
