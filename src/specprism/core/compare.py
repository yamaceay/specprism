"""
compare.py  -  Configurable notion of "the same" for the structural diff.

Two questions decide what the diff reports, and both are configured here:

1. **Value equality** -- are two attr values the same?  (``comparator``)
2. **Identity** -- is a removed child + an added child really one renamed
   thing?  (``renames``)

Configuration
-------------
A :class:`DiffConfig` is a base *profile* plus an ordered list of *rules*.
Rules are applied in order on top of the profile; for any question the
**last** matching rule that sets the relevant field wins (CSS/gitignore style).

.. code-block:: yaml

    diff:
      profile: standard          # strict | standard | lenient
      prose: [doc, title]        # see the ``target`` comparator
      rules:
        - match: "api:**"        # selector pattern (see selector.py)
          attrs: [doc]           # optional; omitted = every attr
          compare: ignore
        - match: "**"
          attrs: [required, enum]
          compare: set
        - match: "code:**"       # renames apply to the *children* of matching nodes
          renames: {enabled: true, threshold: 0.7}
        - match: "api:**"        # child groups that merge into / choose among
          merge: [allOf]         #   their members (see "Groups")
          unions: [oneOf, anyOf]

Comparators
-----------
``exact``     type-strict: ``1`` != ``1.0`` != ``True``; lists element-wise.
``numeric``   like exact, but ints and floats compare by value (``1 == 1.0``);
              bools stay distinct from numbers.
``set``       lists compare as sets (order and duplicates ignored), elements
              compared ``numeric``; non-lists fall back to ``numeric``.
``casefold``  strings compare case-insensitively; otherwise ``numeric``.
``target``    for an attr holding a selector (``ref``): the same if equal, or
              if the nodes they point to (in A and in B) differ only in
              *prose* attrs (``doc``, ``title`` by default).  Re-pointing a
              ref to an identical copy of its target is not a change, and
              neither is replacing an inline node by a ref to an identical
              one (or the reverse).  Needs both documents; without them it
              falls back to ``numeric``.
``ignore``    never reported.

The pseudo-attrs ``@kind`` and ``@ordered`` go through the same lookup, so a
rule can e.g. ignore kind changes under some subtree.  Derived attrs
(``@name``, computed by an extractor; see :mod:`.ir`) start as ``ignore`` in
every profile; a rule naming them in ``attrs`` reports them again.

Groups
------
Two rule fields name child groups of a node by what they mean (both are
set in ``standard`` and ``lenient`` for OpenAPI):

``merge``     groups whose members all apply (``allOf``).  When such a group
              changes shape (members added, removed, re-pointed, or turned
              into the node's own children), the node is compared as if its
              members (through refs) were merged into it; a property that only
              moved between members is not a change.  A property defined by
              two members that differ keeps both (they all apply), and a name
              one member requires and another defines is required.  Members
              whose own attrs clash keep the plain comparison.
``unions``    groups whose members are alternatives (``oneOf``, ``anyOf``).
              A node that becomes such a union, with one member equivalent to
              the node it was, is reported as the other members ``added``
              (and the reverse as ``removed``).  One such group replaced by
              another (``oneOf`` by ``anyOf``) is ``renamed``, with its
              members compared below it.

Profiles
--------
``strict``    exact everywhere, no rename detection.
``standard``  numeric everywhere, ``ref`` by ``target``; rename detection only
              among the members of ``oneOf`` / ``anyOf`` / ``allOf`` (threshold
              0.8, ``ignore_identical``); ``merge: [allOf]``, ``unions: [oneOf,
              anyOf]``.  (default)
``lenient``   ``set`` everywhere (so scalars are numeric, lists unordered);
              ``ref`` by ``target``; ``doc`` ignored; rename detection on
              (threshold 0.8; union members and groups as in ``standard``).

Rename settings: ``enabled``, ``threshold`` (minimum similarity, see
:meth:`~.diff._Differ.similarity`; refs that differ are read through) and
``ignore_identical``: a pair that
differs at most in prose attrs is not reported at all, for children whose
names carry no meaning of their own (the extractor made them up).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .ir import AttrValue, is_derived, same_value
from .selector import Pattern, Selector, match, parse_pattern

# ---------------------------------------------------------------------------
# Comparators
# ---------------------------------------------------------------------------

class Compare(StrEnum):
    EXACT = "exact"
    NUMERIC = "numeric"
    SET = "set"
    CASEFOLD = "casefold"
    TARGET = "target"
    IGNORE = "ignore"


def _is_num(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _numeric(a: AttrValue, b: AttrValue) -> bool:
    if isinstance(a, list) or isinstance(b, list):
        return (isinstance(a, list) and isinstance(b, list) and len(a) == len(b)
                and all(_numeric(x, y) for x, y in zip(a, b, strict=True)))
    if _is_num(a) and _is_num(b):
        return a == b
    return same_value(a, b)


def _set(a: AttrValue, b: AttrValue) -> bool:
    if isinstance(a, list) and isinstance(b, list):
        return (all(any(_numeric(x, y) for y in b) for x in a)
                and all(any(_numeric(x, y) for x in a) for y in b))
    return _numeric(a, b)


def _casefold(a: AttrValue, b: AttrValue) -> bool:
    if isinstance(a, str) and isinstance(b, str):
        return a.casefold() == b.casefold()
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_casefold(x, y) for x, y in zip(a, b, strict=True))
    return _numeric(a, b)


COMPARATORS: dict[Compare, Callable[[AttrValue, AttrValue], bool]] = {
    Compare.EXACT: same_value,
    Compare.NUMERIC: _numeric,
    Compare.SET: _set,
    Compare.CASEFOLD: _casefold,
    Compare.TARGET: _numeric,             # the diff resolves targets when it has both documents
    Compare.IGNORE: lambda a, b: True,
}


# ---------------------------------------------------------------------------
# Config models
# ---------------------------------------------------------------------------

class RenameSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    enabled: bool = True
    threshold: float = Field(0.8, ge=0.0, le=1.0)
    ignore_identical: bool = False     # a pair that differs at most in prose is not reported


class DiffRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    match: str
    attrs: list[str] | None = None        # None = all attrs
    compare: Compare | None = None
    renames: RenameSettings | None = None
    merge: list[str] | None = None        # child groups whose members all apply
    unions: list[str] | None = None       # child groups whose members are alternatives

    @model_validator(mode="after")
    def _check(self) -> DiffRule:
        parse_pattern(self.match)          # raises SelectorError on bad patterns
        if self.compare is None and self.renames is None and self.merge is None and self.unions is None:
            raise ValueError(f"rule {self.match!r}: set 'compare', 'renames', 'merge' or 'unions'")
        if self.attrs is not None and self.compare is None:
            raise ValueError(f"rule {self.match!r}: 'attrs' needs 'compare'")
        return self


ProfileName = Literal["strict", "standard", "lenient"]

_OFF = RenameSettings(enabled=False)
_TARGETS = DiffRule(match="**", attrs=["ref"], compare=Compare.TARGET)
# Union members are keyed by a name the extractor makes up (ref target, title): pair a removed and
# an added look-alike, and say nothing when only that name changed.
_MEMBERS = [DiffRule(match=f"*:**/{k}", renames=RenameSettings(threshold=0.8, ignore_identical=True))
            for k in ("oneOf", "anyOf", "allOf")]
_GROUPS = DiffRule(match="**", merge=["allOf"], unions=["oneOf", "anyOf"])

PROFILES: dict[str, tuple[Compare, RenameSettings, list[DiffRule]]] = {
    "strict": (Compare.EXACT, _OFF, []),
    "standard": (Compare.NUMERIC, _OFF, [_TARGETS, *_MEMBERS, _GROUPS]),
    "lenient": (
        Compare.SET,           # lists as sets; scalars fall back to numeric
        RenameSettings(enabled=True, threshold=0.8),
        [_TARGETS, *_MEMBERS, _GROUPS, DiffRule(match="**", attrs=["doc"], compare=Compare.IGNORE)],
    ),
}


class DiffConfig(BaseModel):
    """User-facing diff configuration (the ``diff:`` section of specprism.yaml)."""

    model_config = ConfigDict(extra="forbid")

    profile: ProfileName = "standard"
    rules: list[DiffRule] = []
    prose: list[str] = ["doc", "title"]     # attrs that describe, not define (see ``target``)

    # -- convenience constructors ------------------------------------------

    @classmethod
    def strict(cls) -> DiffConfig:
        return cls(profile="strict")

    def with_rules(self, *rules: DiffRule) -> DiffConfig:
        return self.model_copy(update={"rules": [*self.rules, *rules]})

    def ignoring(self, *attrs: str) -> DiffConfig:
        """Equivalent of ``--ignore-attr``: ignore *attrs* everywhere."""
        if not attrs:
            return self
        return self.with_rules(DiffRule(match="**", attrs=list(attrs), compare=Compare.IGNORE))

    def resolve(self) -> DiffOptions:
        default_compare, default_renames, profile_rules = PROFILES[self.profile]
        return DiffOptions(default_compare, default_renames, [*profile_rules, *self.rules], self.prose)


class DiffOptions:
    """Resolved, query-able form of a :class:`DiffConfig`."""

    def __init__(self, default_compare: Compare, default_renames: RenameSettings,
                 rules: list[DiffRule], prose: Iterable[str] = ("doc", "title")) -> None:
        self.default_compare = default_compare
        self.default_renames = default_renames
        self.prose = frozenset(prose)
        self._rules: list[tuple[Pattern, DiffRule]] = [(parse_pattern(r.match), r) for r in rules]
        self._compare_rules = [(p, r) for p, r in self._rules if r.compare is not None]
        self._rename_rules = [(p, r) for p, r in self._rules if r.renames is not None]
        self.any_renames = default_renames.enabled or any(
            r.renames.enabled for _, r in self._rename_rules)
        self._group_rules = [(p, r) for p, r in self._rules if r.merge is not None or r.unions is not None]

    def compare_mode(self, sel: Selector, attr: str) -> Compare:
        derived = is_derived(attr)
        mode = Compare.IGNORE if derived else self.default_compare
        for pat, rule in self._compare_rules:
            named = attr in rule.attrs if rule.attrs is not None else not derived   # "all attrs" skips derived
            if named and match(pat, sel):
                mode = rule.compare  # type: ignore[assignment]
        return mode

    def same(self, sel: Selector, attr: str, a: AttrValue, b: AttrValue) -> bool:
        return COMPARATORS[self.compare_mode(sel, attr)](a, b)

    def renames(self, parent: Selector | None) -> RenameSettings:
        """Rename settings for the children of *parent* (None = the root)."""
        settings = self.default_renames
        if parent is None:
            return settings
        for pat, rule in self._rename_rules:
            if match(pat, parent):
                settings = rule.renames  # type: ignore[assignment]
        return settings


    def groups(self, sel: Selector) -> tuple[frozenset[str], frozenset[str]]:
        """``(merge, unions)``: the child group names of the node at *sel* (see "Groups")."""
        merge: list[str] = []
        unions: list[str] = []
        for pat, rule in self._group_rules:
            if match(pat, sel):
                merge = rule.merge if rule.merge is not None else merge
                unions = rule.unions if rule.unions is not None else unions
        return frozenset(merge), frozenset(unions)


DEFAULT = DiffConfig().resolve()
STRICT = DiffConfig.strict().resolve()
