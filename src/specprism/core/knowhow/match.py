"""
match.py  -  Which entries explain, suppress or annotate a change; expectations; stale entries.

A pattern matches a change when it matches the change's selector or one of
its ancestors (for ``renamed``, the old selector too).  For each change: any
``suppress`` -> *suppressed*; else any passing ``known_change`` or
``equivalence`` -> *explained*; else *unexplained*.  Matching entries are
listed most specific first.  Drift checks and drift findings take no part in
``equivalence`` matching: a link within one revision explains no change
between two.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from ..diff import Change
from ..ir import Document
from ..selector import Selector, parse, parse_pattern, specificity
from .model import Equivalence, Expect, Knowhow, KnownChange, Note, Suppress

Status = Literal["explained", "suppressed", "unexplained"]


@dataclass(frozen=True)
class Explanation:
    status: Status
    by: tuple[KnownChange | Suppress | Equivalence, ...] = ()     # explaining or suppressing entries
    notes: tuple[Note, ...] = ()


def version(doc: Document, namespace: str) -> str | None:
    """The namespace's ``info.version`` (OpenAPI), for ``known_change.versions``."""
    ns = doc.root.children.get(namespace)
    v = ns.attrs.get("info.version") if ns else None
    return None if v is None else str(v)


def explain(change: Change, knowhow: Knowhow, a: Document, b: Document) -> Explanation:
    sels = _selectors(change)
    by: list[KnownChange | Suppress | Equivalence] = []
    notes: list[Note] = []
    for e in knowhow.entries:
        match e:
            case Suppress() | KnownChange() | Note() if not _hits(e.match, sels):
                pass
            case Suppress():
                by.append(e)
            case KnownChange() if _passes(e, change, a, b):
                by.append(e)
            case Equivalence() if _equivalent(e, change, sels):
                by.append(e)
            case Note():
                notes.append(e)
    suppressing = [e for e in by if isinstance(e, Suppress)]
    if suppressing:
        by = suppressing                         # a suppressed change is listed by its suppressors only
    by.sort(key=lambda e: specificity(e.a if isinstance(e, Equivalence) else e.match), reverse=True)
    notes.sort(key=lambda e: specificity(e.match), reverse=True)
    status: Status = "suppressed" if suppressing else "explained" if by else "unexplained"
    return Explanation(status, tuple(by), tuple(notes))


def _selectors(change: Change) -> list[Selector]:
    """The change's selector, and for a rename also the old one."""
    texts = [change.selector, change.old] if change.op == "renamed" else [change.selector]
    return [parse(t) for t in texts]


def _hits(pattern: str, sels: Iterable[Selector]) -> bool:
    pat = parse_pattern(pattern)
    return any(pat.matches(anc) for s in sels for anc in s.ancestors())


def _passes(e: KnownChange, change: Change, a: Document, b: Document) -> bool:
    """The entry's ``ops`` and ``versions`` filters allow *change*."""
    if e.ops is not None and change.op not in e.ops:
        return False
    if e.versions is None:
        return True
    ns = parse(change.selector).namespace
    from_ok = e.versions.from_ in (None, version(a, ns))
    to_ok = e.versions.to in (None, version(b, ns))
    return from_ok and to_ok


def _equivalent(e: Equivalence, change: Change, sels: list[Selector]) -> bool:
    """*change* is ``a`` going away, ``b`` appearing, or ``a`` renamed to ``b``."""
    if e.checked or change.drift:
        return False
    match change.op:
        case "removed":
            return _hits(e.a, sels)
        case "added":
            return _hits(e.b, sels)
        case "renamed":
            new, old = sels
            return _hits(e.a, [old]) and _hits(e.b, [new])
    return False


def violations(knowhow: Knowhow, b: Document) -> list[str]:
    """Messages for ``expect`` entries that do not hold in *b*."""
    out = []
    for e in knowhow.entries:
        if not isinstance(e, Expect) or (b.resolve(e.selector) is not None) == e.exists:
            continue
        reason = f" ({e.reason.strip()})" if e.reason else ""
        out.append(f"{e.id}: expected {e.selector} {'to exist' if e.exists else 'not to exist'}{reason}")
    return out


def stale(knowhow: Knowhow, changes: list[Change], a: Document, b: Document) -> list[KnownChange]:
    """``known_change`` entries that explain none of *changes*."""
    used = {id(e) for c in changes for e in explain(c, knowhow, a, b).by}
    return [e for e in knowhow.entries if isinstance(e, KnownChange) and id(e) not in used]
