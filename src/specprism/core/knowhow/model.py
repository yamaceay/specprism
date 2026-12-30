"""
model.py  -  The know-how file format: entries, their validation, loading and scope.

See the package docstring for the format.  Every model forbids unknown keys,
so a typo in a know-how file is an error, not a silently ignored setting.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, ValidationInfo, model_validator

from ..diff import Op
from ..selector import parse, parse_pattern
from ..typemap import TypeMap
from .link import link, relative


def _pattern(text: str) -> str:
    parse_pattern(text)
    return text


def _selector(text: str) -> str:
    parse(text)
    return text


def _type_map(value: object, info: ValidationInfo) -> object:
    """A type map given as a path is read relative to the know-how file."""
    if not isinstance(value, str):
        return value
    path = Path((info.context or {}).get("base", ".")) / value
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


PatternText = Annotated[str, AfterValidator(_pattern)]
SelectorText = Annotated[str, AfterValidator(_selector)]


class Provenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["human", "ai-draft"] = "human"
    author: str | None = None
    reviewed_by: str | None = None
    model: str | None = None
    quote: str | None = None              # the sentence an AI draft is based on


class _Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    id: str = Field(min_length=1)
    refs: list[str] = []
    provenance: Provenance = Provenance()
    scope: Literal["always", "new"] = "always"


class Note(_Entry):
    kind: Literal["note"]
    match: PatternText
    text: str


class Versions(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    from_: str | None = Field(None, alias="from")
    to: str | None = None


class KnownChange(_Entry):
    kind: Literal["known_change"]
    match: PatternText
    ops: list[Op] | None = None
    versions: Versions | None = None
    reason: str


class Suppress(_Entry):
    kind: Literal["suppress"]
    match: PatternText
    reason: str


class Equivalence(_Entry):
    kind: Literal["equivalence"]
    a: PatternText
    b: PatternText
    map: dict[str, str] = {}                # child path under b: child path under a
    pair_by: list[str] = []
    compare: list[str] = []
    type_map: Annotated[TypeMap, BeforeValidator(_type_map, json_schema_input_type=str | TypeMap)] = TypeMap()
    require: list[Literal["a", "b"]] | None = None
    mirrors: Literal["a"] | None = None     # b's changes that exactly repeat a linked change in a
    reason: str = ""

    @property
    def checked(self) -> bool:
        """True if the entry is a drift check (it has ``map`` or ``compare``)."""
        return bool(self.map or self.compare)

    @property
    def required(self) -> list[str]:
        """Sides whose nodes need a counterpart: as given, else both without captures, neither with."""
        if self.require is not None:
            return list(self.require)
        has_captures = bool(link(self.a).captures)
        return [] if has_captures else ["a", "b"]

    @model_validator(mode="after")
    def _check(self) -> Equivalence:
        if not self.checked:
            if self.pair_by or self.require is not None or self.mirrors:
                raise ValueError(f"{self.id}: pair_by, require and mirrors need map or compare")
            return self
        if "*" in self.a + self.b:
            raise ValueError(f"{self.id}: map and compare take no '*' in a and b (use {{name}})")
        captures_a, captures_b = link(self.a).captures, link(self.b).captures
        if captures_a != captures_b:
            raise ValueError(f"{self.id}: a captures {sorted(captures_a)}, b captures {sorted(captures_b)}"
                             " (write {{ and }} for literal braces)")
        for path in (*self.map, *self.map.values()):
            relative(path)                         # validates each child path
        return self


class Expect(_Entry):
    kind: Literal["expect"]
    selector: SelectorText
    exists: bool = True
    reason: str = ""


Entry = Annotated[Note | KnownChange | Suppress | Equivalence | Expect, Field(discriminator="kind")]


class Knowhow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[3] = 3
    entries: list[Entry] = []

    @classmethod
    def load(cls, *paths: str | Path) -> Knowhow:
        """Merge know-how files; a directory contributes its ``*.knowhow.yaml`` (recursively)."""
        entries: list[Any] = []
        for f in _files(paths):
            data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
            try:
                entries += cls.model_validate(data, context={"base": f.parent}).entries
            except ValueError as e:
                raise ValueError(f"{f}: {e}") from e
        return cls(entries=entries)

    def active(self, old: Iterable[str]) -> Knowhow:
        """Without the ``scope: new`` entries whose id is in *old* (the base revision's ids)."""
        old = set(old)
        return Knowhow(entries=[e for e in self.entries if e.scope == "always" or e.id not in old])


def _files(paths: Iterable[str | Path]) -> list[Path]:
    out: list[Path] = []
    for p in map(Path, paths):
        out += sorted(p.rglob("*.knowhow.yaml")) if p.is_dir() else [p]
    return out


def entry_ids(text: str) -> set[str]:
    """The entry ids of a know-how file, read leniently (it may be old or invalid)."""
    data = yaml.safe_load(text)
    entries = data.get("entries") if isinstance(data, dict) else None
    return {str(e["id"]) for e in entries or () if isinstance(e, dict) and "id" in e}
