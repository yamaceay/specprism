"""
typemap.py  -  When do two type spellings from different sources name the same type?

Know-how ``equivalence`` entries use it to compare the ``type`` attr across
sources, e.g. an OpenAPI property against a Pydantic field (drift).

.. code-block:: yaml

    type_map:                      # inline, or the path of a file with these keys
      profile: standard            # strict | standard | lenient
      pairs:                       # spelling: same-type spelling(s); symmetric
        string/decimal: Decimal
        integer: [PositiveInt, conint]

Spelling of a node
------------------
Its ``type`` attr (a list is a union), else the name its ``ref`` attr points
to, else the union of its ``oneOf`` / ``anyOf`` members; with a ``format``
attr, a single type is spelled ``type/format``.  ``nullable: true`` makes it
nullable.  Element types come from the ``items`` child (``array[string]``)
and the ``additionalProperties`` child (``object[string, integer]``: JSON
keys are strings).  Two spellings are the same when they are nullable alike
and every union member of one equals or is paired with a member of the
other, element types included.

Profiles
--------
``strict``    spellings as written; only the listed pairs; element types
              must be given on both sides or neither.
``standard``  (default) type text is read as a Python annotation:
              ``Optional[X]``, ``Union[X, None]`` and ``X | None`` are a
              nullable ``X``; ``Annotated[X, ...]`` and ``"X"`` are ``X``;
              dotted names keep their last part (``datetime.datetime`` ->
              ``datetime``); generics keep their arguments as element types
              (``list[str]``, ``dict[str, int]``; ``tuple[X, ...]`` and
              ``tuple[X, Y]`` have the one element type ``X`` / ``X | Y``;
              ``Literal`` has none).  Element types are compared when both
              sides give them.  Built-in pairs (:data:`BUILTIN`) link JSON
              Schema / OpenAPI types to Python types.  A ``type/format``
              spelling that no pair names is compared without its format
              (``integer/int64`` ~ ``int``).
``lenient``   standard, but nullability and element types are not compared
              and formats may always be dropped (``string/uuid`` ~ ``str``).
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from dataclasses import dataclass, replace
from functools import cached_property, reduce
from operator import or_
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .ir import Node

BUILTIN: dict[str, list[str]] = {
    "integer": ["int"],
    "number": ["float", "Decimal"],
    "string": ["str"],
    "boolean": ["bool"],
    "null": ["None"],
    "array": ["list", "List", "tuple", "Tuple", "set", "Set", "frozenset", "FrozenSet", "Sequence"],
    "object": ["dict", "Dict", "Mapping"],
    "string/date-time": ["datetime"],
    "string/date": ["date"],
    "string/time": ["time"],
    "string/duration": ["timedelta"],
    "string/uuid": ["UUID"],
    "string/decimal": ["Decimal"],
    "string/binary": ["bytes"],
    "string/byte": ["bytes"],
    "string/email": ["EmailStr"],
    "string/uri": ["AnyUrl", "HttpUrl", "AnyHttpUrl"],
    "string/ipv4": ["IPv4Address"],
    "string/ipv6": ["IPv6Address"],
}


@dataclass(frozen=True)
class Type:
    name: str
    args: tuple[Spelling, ...] = ()           # element types

    def __str__(self) -> str:
        return self.name + (f"[{', '.join(map(str, self.args))}]" if self.args else "")


@dataclass(frozen=True)
class Spelling:
    members: frozenset[Type] = frozenset()
    nullable: bool = False

    def __or__(self, other: Spelling) -> Spelling:
        return Spelling(self.members | other.members, self.nullable or other.nullable)

    def __str__(self) -> str:
        return " | ".join([*sorted(map(str, self.members)), *(["null"] if self.nullable else [])])


ELEMENTS = {"items": 1, "additionalProperties": 2}      # child -> position in the args
VARIANTS = ("oneOf", "anyOf")


class TypeMap(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal[1] = 1
    profile: Literal["strict", "standard", "lenient"] = "standard"
    pairs: dict[str, str | list[str]] = {}

    @cached_property
    def _pairs(self) -> frozenset[frozenset[str]]:
        tables = [self.pairs] if self.profile == "strict" else [BUILTIN, self.pairs]
        return frozenset(frozenset((k, v)) for t in tables for k, vs in t.items()
                         for v in ([vs] if isinstance(vs, str) else vs))

    @cached_property
    def _named(self) -> frozenset[str]:
        return frozenset(s for p in self._pairs for s in p)

    def spelling(self, node: Node) -> Spelling:
        t, ref = node.attrs.get("type"), node.attrs.get("ref")
        texts = t if isinstance(t, list) else [t] if t is not None else (
            [ref.rsplit("/", 1)[-1]] if isinstance(ref, str) else [])
        out = Spelling(nullable=node.attrs.get("nullable") is True)
        for text in map(str, texts):
            out |= Spelling(frozenset({Type(text)})) if self.profile == "strict" else _annotation(text)
        if not texts:
            for v in (g for k in VARIANTS if (g := node.children.get(k))):
                for member in v.children.values():
                    out |= self.spelling(member)
        if len(out.members) == 1:
            (only,) = out.members
            fmt = node.attrs.get("format")
            name = f"{only.name}/{fmt}" if isinstance(fmt, str) else only.name
            args = tuple(self.spelling(c) for k in ELEMENTS if (c := node.children.get(k)))
            if "additionalProperties" in node.children:
                args = (Spelling(frozenset({Type("string")})), *args)
            out = replace(out, members=frozenset({Type(name, args or only.args)}))
        return out

    def same(self, a: Node, b: Node) -> bool:
        return self._same(self.spelling(a), self.spelling(b))

    def _same(self, sa: Spelling, sb: Spelling) -> bool:
        if sa.nullable != sb.nullable and self.profile != "lenient":
            return False
        return (all(any(self._equal(x, y) for y in sb.members) for x in sa.members)
                and all(any(self._equal(x, y) for x in sa.members) for y in sb.members))

    def _forms(self, s: str) -> Iterator[str]:
        yield s
        if "/" in s and (self.profile == "lenient" or (self.profile == "standard" and s not in self._named)):
            yield s.split("/", 1)[0]

    def _equal(self, x: Type, y: Type) -> bool:
        if not any(p == q or frozenset((p, q)) in self._pairs
                   for p in self._forms(x.name) for q in self._forms(y.name)):
            return False
        if self.profile == "lenient" or (self.profile == "standard" and not (x.args and y.args)):
            return True
        return len(x.args) == len(y.args) and all(map(self._same, x.args, y.args))


def _annotation(text: str) -> Spelling:
    """The spelling of a type written as a Python annotation."""
    return _spell(_parse(text) or ast.Name(text))


def _name(e: ast.expr) -> str:
    return e.id if isinstance(e, ast.Name) else e.attr if isinstance(e, ast.Attribute) else ast.unparse(e)


def _spell(e: ast.expr) -> Spelling:
    match e:
        case ast.Constant(value=None):
            return Spelling(nullable=True)
        case ast.Constant(value=str(s)):
            return _spell(_parse(s) or ast.Name(s))
        case ast.BinOp(op=ast.BitOr()):
            return _spell(e.left) | _spell(e.right)
        case ast.Subscript(value=origin, slice=args):
            items = args.elts if isinstance(args, ast.Tuple) else [args]
            match name := _name(origin):
                case "Optional":
                    return _spell(items[0]) | Spelling(nullable=True)
                case "Union":
                    return reduce(or_, map(_spell, items))
                case "Annotated":
                    return _spell(items[0])
                case "Literal":
                    elements: tuple[Spelling, ...] = ()
                case "tuple" | "Tuple":
                    kept = [i for i in items if not (isinstance(i, ast.Constant) and i.value is Ellipsis)]
                    elements = (reduce(or_, map(_spell, kept)),) if kept else ()
                case _:
                    elements = tuple(map(_spell, items))
            return Spelling(frozenset({Type(name, elements)}))
    return Spelling(frozenset({Type(_name(e))}))


def _parse(text: str) -> ast.expr | None:
    try:
        return ast.parse(text, mode="eval").body
    except SyntaxError:
        return None
