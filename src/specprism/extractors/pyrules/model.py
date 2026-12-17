"""
model.py  -  The ``pyrules`` rule file: what to match and what to emit.

.. code-block:: yaml

    version: 1
    rules:
      - id: pydantic-models
        group: models                         # child of the namespace: code:models/...
        match:
          node: class                         # class | function | call | assign
          bases_any: [pydantic.BaseModel]     # globs on the written or import-resolved name
        name: "{qualname}"                    # default
        attrs: {bases: "{bases}"}
        collect:
          fields: annotated_assignments
          validators: {decorated_methods: [validator, field_validator]}

Predicates (all given ones must hold)
-------------------------------------
``name_regex``          full match on the name (callee text for calls)   any node
``in_module_glob``      glob on the dotted module name                  any node
``bases_any``           a base, or a base of a project class it extends  class
``has_class_attr``      the class body assigns this name                class
``decorated_with_any``  a decorator (the callee, for ``@d(...)``)       class, function
``callee_any``          the called name                                 call

Name globs (``bases_any``, ``decorated_with_any``, ``callee_any``) are tried
on the text as written (``pd.BaseModel``) and as resolved through the file's
imports (``pydantic.BaseModel``).

Placeholders
------------
``{name}`` ``{qualname}`` (module-qualified) ``{module}``  any node
``{bases}`` (resolved names) ``{class_attr:X}``           class
``{decorator_arg:D:i}`` (``D`` a name glob)               class, function
``{arg:i}`` ``{kwarg:k}``                                 call
``{value}``                                               assign

A template that is exactly one placeholder keeps the value's type (lists,
numbers); otherwise values are formatted into the text.  Only literals are
resolved: anything else is recorded as its source text, with
``dynamic: true`` on the node.  A missing value leaves the attr out.

Collectors
----------
``annotated_assignments``  class       ``x: T = v`` -> ``type``, ``default``, ``required``, ``doc``
``public_methods``         class       methods not starting with ``_`` -> ``signature``, ``async``,
                                       ``decorators``
``decorated_methods: [..]`` class      methods with one of these decorators -> ``decorators``, ``args``
``class_constants``        class       ``UPPER = literal`` -> ``value``
``enum_members``           class       members of an ``Enum`` subclass -> ``value``
``function_signature``     function / class (``__init__``)   parameters, ordered -> ``kind``,
                                       ``annotation``, ``default``, ``required``
"""

from __future__ import annotations

import re
from importlib.resources import files
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

NodeType = Literal["class", "function", "call", "assign"]

PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
PLACEHOLDERS: dict[str, tuple[int, set[str]]] = {     # name -> (argument count, node types)
    "name": (0, {"class", "function", "call", "assign"}),
    "qualname": (0, {"class", "function", "call", "assign"}),
    "module": (0, {"class", "function", "call", "assign"}),
    "bases": (0, {"class"}),
    "class_attr": (1, {"class"}),
    "decorator_arg": (2, {"class", "function"}),
    "arg": (1, {"call"}),
    "kwarg": (1, {"call"}),
    "value": (0, {"assign"}),
}
PREDICATES: dict[str, set[str]] = {
    "bases_any": {"class"},
    "has_class_attr": {"class"},
    "decorated_with_any": {"class", "function"},
    "callee_any": {"call"},
}
COLLECTORS: dict[str, tuple[bool, set[str]]] = {      # name -> (takes names, node types)
    "annotated_assignments": (False, {"class"}),
    "public_methods": (False, {"class"}),
    "decorated_methods": (True, {"class"}),
    "class_constants": (False, {"class"}),
    "enum_members": (False, {"class"}),
    "function_signature": (False, {"function", "class"}),
}


def _listify(v: object) -> object:
    return [v] if isinstance(v, str) else v


Names = Annotated[list[str], BeforeValidator(_listify, json_schema_input_type=str | list[str])]


class Match(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node: NodeType
    name_regex: str | None = None
    in_module_glob: str | None = None
    bases_any: Names | None = None
    has_class_attr: str | None = None
    decorated_with_any: Names | None = None
    callee_any: Names | None = None

    @model_validator(mode="after")
    def _check(self) -> Match:
        if self.name_regex is not None:
            try:
                re.compile(self.name_regex)
            except re.error as e:
                raise ValueError(f"name_regex {self.name_regex!r}: {e}") from None
        for key, types in PREDICATES.items():
            if getattr(self, key) is not None and self.node not in types:
                raise ValueError(f"predicate {key!r} does not apply to {self.node} nodes")
        return self


class Collect(BaseModel):
    """One collector: ``public_methods`` or ``{decorated_methods: [names]}``."""

    model_config = ConfigDict(extra="forbid")

    collector: str
    names: list[str] = []

    @model_validator(mode="after")
    def _check(self) -> Collect:
        if self.collector not in COLLECTORS:
            raise ValueError(f"unknown collector {self.collector!r} (known: {', '.join(COLLECTORS)})")
        if COLLECTORS[self.collector][0] != bool(self.names):
            needs = "needs a list of names" if COLLECTORS[self.collector][0] else "takes no names"
            raise ValueError(f"collector {self.collector!r} {needs}")
        return self


def _collect(v: Any) -> Any:
    """``public_methods`` or ``{decorated_methods: [names]}`` as a :class:`Collect`."""
    if isinstance(v, str):
        return {"collector": v}
    if isinstance(v, dict) and len(v) == 1 and "collector" not in v:
        (name, args), = v.items()
        return {"collector": name, "names": _listify(args)}
    return v


CollectSpec = Annotated[Collect, BeforeValidator(
    _collect, json_schema_input_type=str | dict[str, str | list[str]] | Collect)]


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    group: str = Field(min_length=1)
    match: Match
    name: str = "{qualname}"
    attrs: dict[str, str] = {}
    collect: dict[str, CollectSpec] = {}

    @model_validator(mode="after")
    def _check(self) -> Rule:
        node = self.match.node
        for where, template in [("name", self.name), *((f"attrs.{k}", v) for k, v in self.attrs.items())]:
            for ph in PLACEHOLDER.findall(template):
                key, *args = ph.split(":")
                if key not in PLACEHOLDERS:
                    raise ValueError(f"{where}: unknown placeholder {{{ph}}}")
                count, types = PLACEHOLDERS[key]
                if len(args) != count or (key in ("arg", "decorator_arg") and not args[-1].isdigit()):
                    raise ValueError(f"{where}: malformed placeholder {{{ph}}}")
                if node not in types:
                    raise ValueError(f"{where}: {{{key}}} does not apply to {node} nodes")
        for group, c in self.collect.items():
            if node not in COLLECTORS[c.collector][1]:
                raise ValueError(f"collect.{group}: {c.collector} does not apply to {node} nodes")
        return self


class RuleFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = 1
    rules: list[Rule] = []

    @model_validator(mode="after")
    def _check(self) -> RuleFile:
        ids = [r.id for r in self.rules]
        if dupes := sorted({i for i in ids if ids.count(i) > 1}):
            raise ValueError(f"duplicate rule ids: {dupes}")
        return self

    @classmethod
    def load(cls, refs: list[str], root: Path) -> RuleFile:
        """Merge rule files: ``preset:<name>`` is a packaged preset, a text with a line break is the
        YAML of a rule file itself, anything else a path under *root*."""
        rules: list[Rule] = []
        for ref in refs:
            label = "rules" if "\n" in ref else ref
            try:
                text = ref if "\n" in ref else (
                    files("specprism.presets") / f"{ref[7:]}.rules.yaml" if ref.startswith("preset:")
                    else root / ref).read_text(encoding="utf-8")
                rules += cls.model_validate(yaml.safe_load(text) or {}).rules
            except FileNotFoundError:
                raise ValueError(f"rule file {ref!r} not found") from None
            except ValueError as e:
                raise ValueError(f"{label}: {e}") from e
        return cls(rules=rules)


def lint(rules: RuleFile) -> list[str]:
    """Warnings a valid rule file may still deserve: groups shared by several rules."""
    owners: dict[str, list[str]] = {}
    for r in rules.rules:
        owners.setdefault(r.group, []).append(r.id)
    return [f"group {g!r} is filled by several rules ({', '.join(ids)}); their names must not collide"
            for g, ids in owners.items() if len(ids) > 1]
