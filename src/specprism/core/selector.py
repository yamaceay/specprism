"""
selector.py  -  Stable node addresses and match patterns.

Selector syntax
---------------
::

    <namespace>                      the namespace node itself
    <namespace>:<seg>/<seg>/...      a node below it

Segments are child ``name``\\ s.  Inside a segment, ``~`` is written ``~0`` and
``/`` is written ``~1`` (JSON-Pointer style), and an empty name is the segment
``~e``, so any name round-trips::

    api:endpoints/POST ~1payments/request
    api:schemas/Form/properties/~e          # a property named ""

Namespaces are identifiers: ``[A-Za-z_][A-Za-z0-9_.-]*``.

Patterns
--------
Used only by know-how and policy, never stored in the IR.

* ``*`` inside a segment matches any run of characters within that segment
  (``fields/internal_*``); a segment that is exactly ``*`` matches one segment.
* A segment that is exactly ``**`` matches zero or more segments, so
  ``api:schemas/Payment/**`` matches ``Payment`` itself and everything below.
* The namespace may be ``*`` (any namespace).
* The bare pattern ``**`` matches every node in every namespace.
* ``~2`` is a literal ``*`` (patterns only), in addition to ``~0`` / ``~1``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

_NAMESPACE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-]*$")


class SelectorError(ValueError):
    pass


# ---------------------------------------------------------------------------
# Selectors
# ---------------------------------------------------------------------------

@dataclass(frozen=True, order=True)
class Selector:
    namespace: str
    segments: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not _NAMESPACE_RE.match(self.namespace):
            raise SelectorError(f"invalid namespace {self.namespace!r}")

    def child(self, name: str) -> Selector:
        return Selector(self.namespace, (*self.segments, name))

    @property
    def parent(self) -> Selector | None:
        if not self.segments:
            return None
        return Selector(self.namespace, self.segments[:-1])

    def ancestors(self) -> list[Selector]:
        """This selector and all its ancestors, nearest first (namespace last)."""
        return [Selector(self.namespace, self.segments[:i])
                for i in range(len(self.segments), -1, -1)]

    def __str__(self) -> str:
        return format(self)


EMPTY = "~e"                                    # the segment of an empty name


def escape(name: str) -> str:
    return name.replace("~", "~0").replace("/", "~1") if name else EMPTY


def unescape(seg: str, *, allow_star: bool = False) -> str:
    out: list[str] = []
    i = 0
    while i < len(seg):
        c = seg[i]
        if c == "~":
            nxt = seg[i + 1] if i + 1 < len(seg) else ""
            if nxt == "0":
                out.append("~")
            elif nxt == "1":
                out.append("/")
            elif nxt == "2" and allow_star:
                out.append("*")
            else:
                raise SelectorError(f"invalid escape '~{nxt}' in segment {seg!r}")
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def format(sel: Selector) -> str:
    if not sel.segments:
        return sel.namespace
    return sel.namespace + ":" + "/".join(escape(s) for s in sel.segments)


def parse(text: str) -> Selector:
    ns, sep, rest = text.partition(":")
    if not sep:
        return Selector(ns)
    if rest == "":
        raise SelectorError(f"selector {text!r} has ':' but no segments")
    if "" in (raw := rest.split("/")):
        raise SelectorError(f"empty segment in selector {text!r} (an empty name is written {EMPTY})")
    return Selector(ns, tuple("" if s == EMPTY else unescape(s) for s in raw))


# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------

_ANY_DEPTH = object()  # marker for a `**` segment


@dataclass(frozen=True)
class Pattern:
    text: str
    namespace: str | None                     # None = any namespace
    # Each segment is either _ANY_DEPTH or a compiled regex for one segment.
    segments: tuple[object, ...]
    literal_prefix: int                       # count of leading literal segments

    def matches(self, sel: Selector | str) -> bool:
        return match(self, sel)


def _compile_segment(raw: str) -> tuple[object, bool]:
    """Return (matcher, is_literal) for one pattern segment."""
    if raw == "**":
        return _ANY_DEPTH, False
    if raw == EMPTY:
        return re.compile(""), True
    # Split on unescaped '*' before unescaping so '~2' stays literal.
    parts = raw.split("*")
    literal = len(parts) == 1
    regex = ".*".join(re.escape(unescape(p, allow_star=True)) for p in parts)
    return re.compile(regex, re.DOTALL), literal


@lru_cache(maxsize=1024)
def parse_pattern(text: str) -> Pattern:
    if text == "**":
        return Pattern(text, None, (_ANY_DEPTH,), 0)
    ns, sep, rest = text.partition(":")
    if ns != "*" and not _NAMESPACE_RE.match(ns):
        raise SelectorError(f"invalid namespace {ns!r} in pattern {text!r}")
    if sep and rest == "":
        raise SelectorError(f"pattern {text!r} has ':' but no segments")
    segs: list[object] = []
    prefix = 0
    counting = ns != "*"
    for raw in rest.split("/") if sep else []:
        if raw == "":
            raise SelectorError(f"empty segment in pattern {text!r}")
        m, literal = _compile_segment(raw)
        segs.append(m)
        if counting and literal:
            prefix += 1
        else:
            counting = False
    return Pattern(text, None if ns == "*" else ns, tuple(segs), prefix)


def match(pattern: Pattern | str, sel: Selector | str) -> bool:
    """True if *pattern* matches *sel* exactly (not an ancestor of it)."""
    pat = pattern if isinstance(pattern, Pattern) else parse_pattern(pattern)
    s = sel if isinstance(sel, Selector) else parse(sel)
    if pat.namespace is not None and pat.namespace != s.namespace:
        return False
    return _match_segments(pat.segments, s.segments)


def _match_segments(pats: tuple[object, ...], segs: tuple[str, ...]) -> bool:
    # Iterative glob with backtracking to the last `**` (linear-ish, no recursion).
    pi = si = 0
    star_pi, star_si = -1, 0
    while si < len(segs):
        if pi < len(pats) and pats[pi] is _ANY_DEPTH:
            star_pi, star_si = pi, si
            pi += 1
        elif pi < len(pats) and pats[pi].fullmatch(segs[si]):  # type: ignore[attr-defined]
            pi += 1
            si += 1
        elif star_pi >= 0:
            pi = star_pi + 1
            star_si += 1
            si = star_si
        else:
            return False
    while pi < len(pats) and pats[pi] is _ANY_DEPTH:
        pi += 1
    return pi == len(pats)


def specificity(pattern: Pattern | str) -> tuple[int, int]:
    """Sort key: higher = more specific (literal namespace, longer literal prefix)."""
    pat = pattern if isinstance(pattern, Pattern) else parse_pattern(pattern)
    return (1 if pat.namespace is not None else 0, pat.literal_prefix)
