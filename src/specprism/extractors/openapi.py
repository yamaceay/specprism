"""
openapi.py  -  OpenAPI 3.0 / 3.1 (or Swagger 2.0) document -> canonical IR namespace node.

Layout (namespace ``api`` by default; ``kind`` on the right)::

    api                                     openapi.api        info.*, openapi, servers, security, x-*
      schemas/<Name>                        openapi.schema
        properties/<name>                   openapi.property   required: true if listed in `required`
        items, not, if, additionalProperties, ...   openapi.schema   one child per sub-schema keyword
        $defs|patternProperties|.../<key>   openapi.schema
        oneOf|anyOf|allOf/<variant>         openapi.schema     see "Variants"
        prefixItems/[i]                     openapi.schema     (ordered)
      parameters|requestBodies|responses|headers|securitySchemes|examples|links/<Name>
                                                               @used_in: see "Usage"
      endpoints/<METHOD> <path>             openapi.operation
        parameters/<in>/<name>              openapi.parameter  in, name; path-level parameters merged in
          schema | content/<media type>
        request                             openapi.request
          content/<media type>              openapi.media
            schema                          openapi.schema
        responses/<status>                  openapi.response
          headers/<name>                    openapi.header     names lower-cased (HTTP)
          content/<media type>
        callbacks/<name>/<METHOD> <expr>    openapi.callback / openapi.operation
      webhooks/<METHOD> <name>              openapi.operation
      tags/<name>                           openapi.tag

Grouping nodes have kind ``openapi.group``; empty groups are omitted.

YAML is read with the YAML 1.2 core schema, as OpenAPI 3 asks: only ``true``
and ``false`` are booleans (``Y``, ``no``, ``off`` stay strings), and
date-like values stay strings.  libyaml is used when PyYAML has it.

References
----------
A ``$ref`` to ``#/components/<type>/<name>`` (types above) becomes
``attrs.ref = "api:<type>/<name>"`` and the component is emitted once, so a
change to a shared schema is reported once.  A ``$ref`` into a schema of the
spec (``#/components/schemas/X/properties/a/items``) becomes a ``ref`` to the
node it names (``api:schemas/X/properties/a/items``) the same way, as that
node is emitted already; copying it instead lets refs nested in it multiply
the tree.  ``$ref`` siblings are kept.  Other refs (path items, callbacks,
pointers into anything else) are inlined.  A ref that
cannot be resolved, or that would recurse, is kept as ``attrs["$ref"]``.

Refs into other files (``./schemas.yaml#/Pet``, ``../common/Error.yaml``) are
read relative to the file they appear in, through the same reader as the spec,
so a git revision reads them at that revision.  Their content is inlined where
the ref is written: in the usual layout, ``components: {schemas: {Pet: {$ref:
./Pet.yaml}}}`` with operations referring to ``#/components/schemas/Pet``, Pet
is emitted once and a change to ``Pet.yaml`` is reported once; an operation
that refers to another file directly gets the content at each use.  URLs are
never fetched; a URL, a path outside the project or a missing file is kept as
``attrs["$ref"]``, with a warning.

Usage
-----
The derived attr ``@used_in`` says which way data flows: ``input`` for data
the API *reads*, ``output`` for data it *writes*.  The API reads endpoint
requests and parameters and the responses to its webhooks and callbacks; it
writes endpoint responses and webhook and callback requests and parameters.
Each operation's ``request``, ``parameters`` and ``responses`` carry their
direction, and each component reachable from them gets the directions of the
data that refers to it (one or both).  References (``ref`` attrs and
``discriminator.mapping`` values, as pointers or bare schema names) are
followed through other components.  Policies use it (``when.context``) to
judge a change by the direction its data flows; an unused component has
none, and is judged conservatively.  Data the operations don't show, such
as event payloads sent over a WebSocket, can be declared with ``usage``
rules: components matching ``match`` get ``used_in`` (and pass it on through
their references), as if an operation referred to them::

    usage:
      - match: "api:schemas/LiveSession*"
        used_in: [output]

Being derived, it is not diffed.

Attrs
-----
Every keyword without a structural role becomes an attr: ``description`` is
renamed ``doc``; a keyword starting with ``@`` (JSON-LD's ``@id``) is renamed
``x-@...``, since ``@`` names are derived attrs; mappings are flattened to dotted keys (``discriminator.propertyName``);
lists of scalars stay lists; other values become canonical JSON text.  Always
applied: ``false`` values of keywords whose default is ``false`` are dropped,
and so are schema keywords that state their default (``additionalProperties``,
``items`` and the like set to ``true`` or ``{}``; ``minLength``, ``minItems``,
``minProperties`` set to ``0``);
``type``, ``tags`` and ``requires`` are sorted; ``security`` requirements are
rendered as sorted strings (``"apiKey & oauth2[read, write]"``; ``{}`` is
``"anonymous"``).  ``required`` names without a matching property are kept
as ``requires``, except that a name one ``allOf`` member requires and an
inline sibling defines marks that property ``required``.

Variants
--------
Members of ``oneOf`` / ``anyOf`` / ``allOf`` are keyed by ref target name,
else ``title``, else ``type``, else ``[i]`` (``[i]`` appended on clashes), so
reordering them is not a change.

A parameter's or header's ``style`` and ``explode`` at the values OpenAPI
gives them when absent (``form`` in a query or cookie, ``simple`` elsewhere;
``explode`` true exactly for ``form``) are left out, like any attr at its
default, so writing them out is not a change.

Canonicalization (configurable)
-------------------------------
``fold_nulls``     3.0 ``nullable``, 3.1 ``type: [X, "null"]`` and a
                   ``{type: "null"}`` member of ``anyOf`` / ``oneOf`` all become
                   ``nullable: true``; a single remaining member is merged into
                   its parent when their keywords do not clash.
``sort_enums``     enums of strings are sorted.
``const_as_enum``  ``const: x`` becomes ``enum: [x]`` (they allow the same value).
``unwrap_unions``  a ``oneOf`` / ``anyOf`` / ``allOf`` with one member is that
                   member, merged into its parent when their keywords do not
                   clash (a ``discriminator`` beside it is dropped).
``invert_not``     ``not: {type: [...]}`` becomes the ``type`` list it leaves
                   (``not: {type: [array, string]}`` is ``type: [boolean,
                   null, number, object]``), when the schema has no ``type``.
``flatten_allof``  ``allOf`` of plain objects is merged into its parent when no
                   keyword clashes (differing prose is not a clash; the outer or
                   first wins).
``expand_refs``    components, and refs into a schema, are inlined where used
                   (they are still emitted); recursion stops at a ``ref`` attr.
``drop_ref_siblings``  in a Swagger 2.0 or OpenAPI 3.0 spec, keys next to a
                   ``$ref`` are dropped, as those versions say they are ignored
                   (3.1 allows them, so it keeps them).  Off in every profile:
                   tools such as code generators read them, and converters
                   such as swagger2openapi drop them, so by default a
                   migration shows what was lost.

Profiles: ``strict`` (none), ``standard`` (all but flatten_allof and
expand_refs; default), ``lenient`` (standard + flatten_allof).  Rules scope switches to selector
patterns; the last matching rule wins per switch, as in :mod:`..core.compare`::

    profile: standard
    rules:
      - match: "api:endpoints/**"
        expand_refs: true

Not recorded: path-item ``summary`` / ``description`` / ``servers`` and
``x-`` keys directly under ``paths``, ``webhooks``, ``callbacks`` and
``components``.
"""

from __future__ import annotations

import json
import posixpath
import re
import warnings
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any, Literal
from urllib.parse import unquote

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..core.config import Source
from ..core.gitio import Files
from ..core.ir import AttrValue, Document, Node, SourceRef
from ..core.selector import Selector, match, parse, parse_pattern
from ..core.vocabulary import FALSE_BY_DEFAULT, is_default
from . import swagger2

PRODUCER = "openapi@1"
GROUP = "openapi.group"

METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
# the style a parameter has without one, by where it is; a header's is simple
STYLES = {"query": "form", "cookie": "form", "path": "simple", "header": "simple"}
COMPONENTS = ("schemas", "parameters", "requestBodies", "responses", "headers",
              "securitySchemes", "examples", "links")
TOP_LEVEL = frozenset({"paths", "webhooks", "components", "tags"})

SUBSCHEMA = frozenset({"items", "additionalItems", "additionalProperties", "not", "if", "then",
                       "else", "contains", "propertyNames", "unevaluatedItems",
                       "unevaluatedProperties"})
SUBSCHEMA_MAPS = frozenset({"properties", "patternProperties", "dependentSchemas", "$defs",
                            "definitions"})
VARIANTS = ("oneOf", "anyOf", "allOf")
STRUCTURAL = SUBSCHEMA | SUBSCHEMA_MAPS | {*VARIANTS, "prefixItems"}

SORTED = frozenset({"type", "tags", "requires"})
PROSE = frozenset({"title", "description"})
TYPES = frozenset({"array", "boolean", "integer", "null", "number", "object", "string"})
RENAMED = {"requestBody": "request"}

Attrs = dict[str, AttrValue]
Build = Callable[[str, Any, Selector], Node]

_MISSING: Any = object()


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

class Canon(BaseModel):
    """Canonicalization switches (``None`` = inherit from the profile)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    fold_nulls: bool | None = None
    sort_enums: bool | None = None
    const_as_enum: bool | None = None
    unwrap_unions: bool | None = None
    invert_not: bool | None = None
    flatten_allof: bool | None = None
    expand_refs: bool | None = None
    drop_ref_siblings: bool | None = None


class CanonRule(Canon):
    match: str

    @model_validator(mode="after")
    def _check(self) -> CanonRule:
        parse_pattern(self.match)
        return self


_STANDARD = Canon(fold_nulls=True, sort_enums=True, const_as_enum=True, unwrap_unions=True,
                  invert_not=True, flatten_allof=False, expand_refs=False, drop_ref_siblings=False)

PROFILES: dict[str, Canon] = {
    "strict": Canon(**dict.fromkeys(Canon.model_fields, False)),
    "standard": _STANDARD,
    "lenient": _STANDARD.model_copy(update={"flatten_allof": True}),
}


class UsageRule(BaseModel):
    """Components matching *match* are used as *used_in* says, as if an operation referred to them."""

    model_config = ConfigDict(extra="forbid")

    match: str
    used_in: list[Literal["input", "output"]] = Field(min_length=1)

    @model_validator(mode="after")
    def _check(self) -> UsageRule:
        parse_pattern(self.match)
        return self


class OpenAPIConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    namespace: str = "api"
    profile: Literal["strict", "standard", "lenient"] = "standard"
    rules: list[CanonRule] = []
    usage: list[UsageRule] = []

    def at(self, sel: Selector) -> Canon:
        """Switches in effect for the node at *sel*."""
        canon = PROFILES[self.profile]
        for rule in self.rules:
            if match(rule.match, sel):
                canon = canon.model_copy(update=rule.model_dump(exclude_none=True, exclude={"match"}))
        return canon


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------

class _Located(dict[str, Any]):
    """A YAML mapping that remembers the line it starts on."""

    line = 0


_CORE = [  # tag, pattern, first characters (YAML 1.2 core schema)
    ("bool", r"true|True|TRUE|false|False|FALSE", "tTfF"),
    ("int", r"[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+", "-+0123456789"),
    ("float", r"[-+]?(\.[0-9]+|[0-9]+(\.[0-9]*)?)([eE][-+]?[0-9]+)?|[-+]?\.(inf|Inf|INF)|\.(nan|NaN|NAN)",
     "-+0123456789."),
    ("null", r"~|null|Null|NULL|", ["~", "n", "N", ""]),
]


def _construct_int(loader: yaml.SafeLoader, node: yaml.ScalarNode) -> int:
    text = loader.construct_scalar(node)
    return int(text, 0) if text[:2] in ("0o", "0x") else int(text)


def _construct_located(loader: yaml.SafeLoader, node: yaml.MappingNode) -> Iterator[_Located]:
    data = _Located()
    data.line = node.start_mark.line + 1
    yield data
    data.update(loader.construct_mapping(node))


def _loader(base: type) -> type:
    """*base* (a safe loader) with the YAML 1.2 core schema, which OpenAPI 3 asks for.

    Only ``true`` / ``false`` (any case style) are booleans, so ``Y``, ``no`` or
    ``off`` stay strings; ``017`` is seventeen and ``0o17`` octal; date-like
    values, ``1:20`` and ``=`` are strings.  Mappings remember their line."""
    loader = type(f"Core{base.__name__}", (base,), {"yaml_implicit_resolvers": {}})
    for tag, rx, first in _CORE:
        loader.add_implicit_resolver(f"tag:yaml.org,2002:{tag}", re.compile(f"^(?:{rx})$"), list(first))
    loader.add_implicit_resolver("tag:yaml.org,2002:merge", re.compile("^(?:<<)$"), ["<"])
    loader.add_constructor("tag:yaml.org,2002:int", _construct_int)
    loader.add_constructor("tag:yaml.org,2002:map", _construct_located)
    for tag in ("timestamp", "value"):                     # explicitly tagged: keep the text
        loader.add_constructor(f"tag:yaml.org,2002:{tag}", yaml.SafeLoader.construct_scalar)
    return loader


# libyaml when installed, several times faster; it rejects a few things PyYAML reads (a tab
# on a blank line of a block scalar), so those specs are read again by PyYAML.
_LOADERS = [_loader(base) for base in dict.fromkeys((getattr(yaml, "CSafeLoader", yaml.SafeLoader), yaml.SafeLoader))]

_C1 = re.compile("[\x80-\x84\x86-\x9f]")                  # not printable in YAML (NEL is)


def parse_spec(text: str, name: str = "<spec>") -> dict[str, Any]:
    """Parse JSON or YAML text; reject anything that is not OpenAPI 3.x or Swagger 2.0.

    Swagger 2.0 comes back in the OpenAPI 3.0 shape (see ``swagger2``).

    YAML mappings remember their line, which becomes each node's ``source``.
    C1 control characters, usually an encoding slip inside a description, are
    replaced with U+FFFD (with a warning).  Syntax errors name ``file:line:column``.
    """
    data = _parse(text, name)
    if isinstance(data, dict) and str(data.get("swagger", "")).startswith("2."):
        return swagger2.convert(data, name)
    if not isinstance(data, dict) or not str(data.get("openapi", "")).startswith("3."):
        raise ValueError(f"{name}: not an OpenAPI 3.x or Swagger 2.0 document")
    return data


def _parse(text: str, name: str) -> Any:
    try:
        if name.lower().endswith(".json"):
            data = json.loads(text)
        else:
            if found := _C1.search(text):
                line = text.count("\n", 0, found.start()) + 1
                warnings.warn(f"{name}:{line}: control characters replaced with U+FFFD "
                              f"({len(_C1.findall(text))} in all)", stacklevel=2)
                text = _C1.sub("\ufffd", text)
            data = _load_yaml(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"{name}:{e.lineno}:{e.colno}: {e.msg}") from None
    except yaml.MarkedYAMLError as e:
        mark = e.problem_mark or e.context_mark
        where = f":{mark.line + 1}:{mark.column + 1}" if mark else ""
        raise ValueError(f"{name}{where}: {e.problem or e.context}") from None
    return data


def _load_yaml(text: str) -> Any:
    for loader in _LOADERS[:-1]:
        try:
            return yaml.load(text, loader)
        except yaml.MarkedYAMLError:
            pass
    return yaml.load(text, _LOADERS[-1])


def load_spec(path: str | Path) -> dict[str, Any]:
    return parse_spec(Path(path).read_text(encoding="utf-8"), str(path))


def extract(spec: Mapping[str, Any], config: OpenAPIConfig | None = None, file: str = "",
            read: Callable[[str], str] | None = None) -> Node:
    """Return the namespace node for an already-loaded OpenAPI document read from *file*.

    *read* reads the files its refs name, by paths joined to *file*'s directory.  They
    stay inside the reader's root, or inside *file*'s directory if *file* is outside it.
    """
    config = config or OpenAPIConfig()
    api = _Extractor(spec, config, file, read).api()
    _mark_usage(api, config.usage)
    return api


def extract_file(path: str | Path, config: OpenAPIConfig | None = None) -> Document:
    api = extract(load_spec(path), config, Path(path).as_posix(), lambda p: Path(p).read_text(encoding="utf-8"))
    return Document.new(api, producer=PRODUCER, inputs=[str(path)])


class OpenAPI:
    """Plugin entry point: ``path`` is the spec; other source keys are :class:`OpenAPIConfig`."""

    id = "openapi"

    def extract(self, source: Source, files: Files, root: Path) -> Node:
        if not source.path:
            raise ValueError(f"source {source.namespace!r}: the openapi extractor needs 'path'")
        config = OpenAPIConfig(namespace=source.namespace, **source.options)
        return extract(parse_spec(files.read(source.path), source.path), config, source.path, files.read)


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------

class _Extractor:
    def __init__(self, spec: Mapping[str, Any], cfg: OpenAPIConfig, file: str,
                 read: Callable[[str], str] | None = None) -> None:
        self.spec, self.cfg, self.ns, self.file, self.read = spec, cfg, cfg.namespace, file, read
        self.path = posixpath.normpath(file) if file else ""                  # the spec, as refs name it
        self.top = posixpath.dirname(self.path) if _outside(self.path) else ""  # refs stay in here
        self._docs: dict[str, Any] = {self.path: spec}                         # parsed files, by path
        self._stack: list[str] = []          # refs being inlined, as file#pointer (cycle guard)
        self._warned: set[str] = set()
        self._inners: dict[str, str] = {}    # ref attrs made by _inner -> the $ref they come from
        version = str(self.spec.get("openapi", ""))
        self._siblings_ignored = "swagger" in self.spec or version.startswith("3.0")

        schema: Build = partial(self._schema, "openapi.schema")
        content = self._group(self._obj("openapi.media", {"schema": schema}))
        holder = {"schema": schema, "content": content}
        header = self._obj("openapi.header", holder, fold=_wire_defaults)
        request = self._obj("openapi.request", {"content": content})
        response = self._obj("openapi.response",
                             {"headers": self._group(header, key=str.lower), "content": content})
        self._param = self._obj("openapi.parameter", holder, fold=_wire_defaults)
        self._operation = self._obj("openapi.operation", {
            "parameters": self._parameters,
            "requestBody": request,
            "responses": self._group(response),
            "callbacks": self._group(self._callback),
        })
        self._components: dict[str, Build] = {
            "schemas": schema,
            "parameters": self._param,
            "requestBodies": request,
            "responses": response,
            "headers": header,
            "securitySchemes": self._obj("openapi.securityScheme"),
            "examples": self._obj("openapi.example"),
            "links": self._obj("openapi.link"),
        }
        self._tag = self._obj("openapi.tag", skip={"name"})

    def api(self) -> Node:
        spec, sel = self.spec, Selector(self.ns)
        attrs = self._attrs(spec, sel, TOP_LEVEL)          # info.* apart from top-level keys
        if "info.description" in attrs:
            attrs["doc"] = attrs.pop("info.description")
        node = Node(kind="openapi.api", name=self.ns, source=self._source(spec), attrs=attrs)
        components = spec.get("components") or {}
        for key, build in self._components.items():
            _add(node, self._group(build)(key, components.get(key), sel.child(key)))
        for key, label in (("endpoints", "paths"), ("webhooks", "webhooks")):
            _add(node, self._operations(Node(kind=GROUP, name=key), spec.get(label), sel.child(key)))
        tags = {t["name"]: t for t in spec.get("tags") or () if isinstance(t, dict) and "name" in t}
        _add(node, self._group(self._tag)("tags", tags, sel.child("tags")))
        _unpoint(node, self._inners)
        return node

    # -- generic builders ---------------------------------------------------

    def _obj(self, kind: str, struct: Mapping[str, Build] | None = None,
             skip: Collection[str] = frozenset(), fold: Callable[[dict[str, Any]], dict[str, Any]] | None = None
             ) -> Build:
        """Builder for an object whose *struct* keys become children, the rest attrs (*fold*ed first)."""
        struct = struct or {}

        def build(name: str, raw: Any, sel: Selector) -> Node:
            with self._resolved(raw, sel) as (body, ref):
                body = body if isinstance(body, dict) else {}
                body = fold(body) if fold else body
                node = Node(kind=kind, name=name, source=self._source(raw),
                            attrs=self._attrs(body, sel, struct.keys() | skip) | ref)
                for key, child in struct.items():
                    if key in body:
                        cname = RENAMED.get(key, key)
                        _add(node, child(cname, body[key], sel.child(cname)))
                return node

        return build

    def _group(self, item: Build, key: Callable[[str], str] = str) -> Build:
        """Builder for a group node with one *item* per mapping entry."""

        def build(name: str, raw: Any, sel: Selector) -> Node:
            node = Node(kind=GROUP, name=name, source=self._source(raw))
            for k, v in (raw.items() if isinstance(raw, dict) else ()):
                k = key(str(k))
                node.add(item(k, v, sel.child(k)))
            return node

        return build

    # -- operations ---------------------------------------------------------

    def _operations(self, group: Node, items: Any, sel: Selector) -> Node:
        """Add one operation per method of each path item in *items* to *group*."""
        for path, raw in (items.items() if isinstance(items, dict) else ()):
            if str(path).startswith("x-"):
                continue
            with self._resolved(raw, sel) as (item, _):
                if not isinstance(item, dict):
                    continue
                shared = item.get("parameters") or []
                for method in METHODS:
                    if isinstance(op := item.get(method), dict):
                        name = f"{method.upper()} {path}"
                        drop = self._drops(sel.child(name).child("parameters"))
                        params = {self._param_key(p, drop) or i: p            # unnamed: kept apart, to warn
                                  for i, p in enumerate([*shared, *(op.get("parameters") or [])])}
                        node = self._operation(name, {**op, "parameters": [*params.values()]},
                                               sel.child(name))
                        node.source = self._source(op)
                        group.add(node)
        return group

    def _callback(self, name: str, raw: Any, sel: Selector) -> Node:
        with self._resolved(raw, sel) as (body, ref):
            node = Node(kind="openapi.callback", name=name, attrs=ref, source=self._source(raw))
            return self._operations(node, body, sel)

    def _parameters(self, name: str, raw: Any, sel: Selector) -> Node:
        node = Node(kind=GROUP, name=name)
        for p in raw if isinstance(raw, list) else ():
            if (key := self._param_key(p, self._drops(sel))) is None:
                src = self._source(p)
                where = f"{src.file}:{src.line}" if src else str(sel)
                warnings.warn(f"{where}: parameter without 'in' or 'name': skipped", stacklevel=2)
                continue
            where, pname = key
            loc = node.children.get(where) or node.add(Node(kind=GROUP, name=where))
            loc.add(self._param(pname, p, sel.child(where).child(pname)))
        return node

    def _param_key(self, raw: Any, drop: bool) -> tuple[str, str] | None:
        """``(in, name)`` of a parameter (header names lower-cased), or None if either is missing."""
        p = self._peek(raw, drop)
        where, name = str(p.get("in", "")), str(p.get("name", ""))
        if not where or not name:
            return None
        return where, name.lower() if where == "header" else name

    # -- schemas ------------------------------------------------------------

    def _schema(self, kind: str, name: str, raw: Any, sel: Selector) -> Node:
        with self._resolved(raw, sel) as (body, ref):
            if not isinstance(body, dict):                       # 3.1 boolean schema
                return Node(kind=kind, name=name, attrs={"schema": _scalar(body)} | ref,
                            source=self._source(raw))
            canon = self.cfg.at(sel)
            if canon.invert_not:
                body = _invert_not(body)
            if canon.fold_nulls:
                body = _fold_nulls(body)
            if canon.unwrap_unions:
                body = _unwrap_unions(body, keep_ref=bool(ref))
            if canon.const_as_enum and "const" in body and "enum" not in body:
                body = {("enum" if k == "const" else k): ([v] if k == "const" else v) for k, v in body.items()}
            if canon.flatten_allof:
                body = self._flatten_allof(body, expand=bool(canon.expand_refs), drop=self._drops(sel))
            if "$ref" in body and not ref:                       # folded onto a $ref member
                return self._schema(kind, name, body, sel)
            body = {k: v for k, v in body.items() if not is_default(k, v)}

            props = body.get("properties") if isinstance(body.get("properties"), dict) else {}
            required = set(body.get("required") or ()) if isinstance(body.get("required"), list) else set()
            body = {k: v for k, v in body.items() if k != "required"}
            if extra := required - props.keys():
                body["requires"] = sorted(extra)

            skip = {k for k, v in body.items() if k in STRUCTURAL and not isinstance(v, bool)}
            node = Node(kind=kind, name=name, attrs=self._attrs(body, sel, skip) | ref,
                        source=self._source(raw))
            for key in sorted(skip):
                value, csel = body[key], sel.child(key)
                if key in SUBSCHEMA:
                    node.add(self._schema("openapi.schema", key, value, csel))
                    continue
                group = Node(kind=GROUP, name=key, ordered=key == "prefixItems",
                             source=self._source(value))
                if key in SUBSCHEMA_MAPS and isinstance(value, dict):
                    child_kind = "openapi.property" if key == "properties" else "openapi.schema"
                    for k, v in value.items():
                        child = group.add(self._schema(child_kind, str(k), v, csel.child(str(k))))
                        if key == "properties" and k in required:
                            child.attrs["required"] = True
                elif isinstance(value, list):
                    names = (_variant_names(value) if key in VARIANTS
                             else [f"[{i}]" for i in range(len(value))])
                    for n, v in zip(names, value, strict=True):
                        group.add(self._schema("openapi.schema", n, v, csel.child(n)))
                    if key == "allOf":
                        _share_required(group)
                _add(node, group)
            return node

    def _flatten_allof(self, s: dict[str, Any], *, expand: bool, drop: bool) -> dict[str, Any]:
        parts = s.get("allOf")
        if not isinstance(parts, list):
            return s
        members = [self._peek(p, drop) if expand else p for p in parts]
        if not all(isinstance(m, dict) and not m.keys() & {"$ref", "not", *VARIANTS} for m in members):
            return s
        merged = {k: v for k, v in s.items() if k != "allOf"}
        for m in members:
            for k, v in m.items():
                if k == "properties" and isinstance(v, dict):
                    props = merged.setdefault("properties", {})
                    if any(p in props and props[p] != x for p, x in v.items()):
                        return s
                    merged["properties"] = {**props, **v}
                elif k == "required" and isinstance(v, list):
                    merged["required"] = sorted({*merged.get("required", ()), *v})
                elif k not in merged:
                    merged[k] = v
                elif merged[k] != v and k not in PROSE:
                    return s
        return merged

    # -- attrs --------------------------------------------------------------

    def _attrs(self, body: Mapping[str, Any], sel: Selector, skip: Collection[str]) -> Attrs:
        out: Attrs = {}
        sort_enums = self.cfg.at(sel).sort_enums

        def put(key: str, v: Any) -> None:
            match v:
                case False if key in FALSE_BY_DEFAULT:
                    pass
                case list() if key == "security":
                    out[key] = _security(v)
                case dict() if v:
                    for k, x in v.items():
                        put(f"{key}.{k}", x)
                case list() if all(_is_scalar(x) for x in v):
                    if key in SORTED or (key == "enum" and sort_enums and all(isinstance(x, str) for x in v)):
                        v = sorted(v, key=str)
                    out[key] = list(v)
                case dict() | list():
                    out[key] = json.dumps(_str_keys(v), sort_keys=True, ensure_ascii=False, default=str)
                case _:
                    out[key] = _scalar(v)

        for k, v in body.items():
            if k not in skip:
                put(_attr_name(str(k), body, sel), v)
        return out

    # -- references ---------------------------------------------------------

    def _here(self) -> str:
        """The file being read: the innermost inlined ref's, else the spec's."""
        return self._stack[-1].partition("#")[0] if self._stack else self.path

    def _source(self, raw: Any) -> SourceRef | None:
        line, file = getattr(raw, "line", 0), self._here() if self._stack else self.file
        return SourceRef(file=file, line=line) if line and file else None

    @contextmanager
    def _resolved(self, raw: Any, sel: Selector) -> Iterator[tuple[Any, Attrs]]:
        """Yield ``(body, ref_attrs)`` for *raw* with its ``$ref`` chain handled.

        Component refs become ``{"ref": selector}`` (unless expanded); other
        refs are inlined, with ``$ref`` siblings overriding the target.  Refs
        stay on the cycle stack until the caller has built the subtree.
        """
        pushed, ref = 0, {}
        try:
            while isinstance(raw, dict) and isinstance(target := raw.get("$ref"), str):
                rest = {} if self._drops(sel) else {k: v for k, v in raw.items() if k != "$ref"}
                key = self._key(target, self._here(), raw)
                expand = self.cfg.at(sel).expand_refs
                component = self._component(key)
                if not component and not expand and (component := self._inner(key)):
                    self._inners[component] = target
                keep = (component and not expand) or key in self._stack
                value = _MISSING if keep else self._pointer(key, target, raw)
                if value is _MISSING:
                    ref = {"ref": component} if component else {"$ref": target}
                    raw = rest
                    break
                self._stack.append(key)  # type: ignore[arg-type]  # resolved, so not None
                pushed += 1
                raw = {**value, **rest} if isinstance(value, dict) else value
            yield raw, ref
        finally:
            del self._stack[len(self._stack) - pushed:]

    def _drops(self, sel: Selector) -> bool:
        """True if keys next to a ``$ref`` are dropped at *sel* (``drop_ref_siblings``)."""
        return bool(self.cfg.at(sel).drop_ref_siblings and self._siblings_ignored)

    def _peek(self, raw: Any, drop: bool = False) -> dict[str, Any]:
        """Follow *raw*'s ``$ref`` chain without emitting anything (*drop*: without its siblings)."""
        seen: set[str] = set()
        here = self._here()
        while isinstance(raw, dict) and isinstance(target := raw.get("$ref"), str):
            key = self._key(target, here, raw)
            if key is None or key in seen or not isinstance(value := self._pointer(key, target, raw), dict):
                break
            seen.add(key)
            here = key.partition("#")[0]
            raw = {**value, **({} if drop else {k: v for k, v in raw.items() if k != "$ref"})}
        return raw if isinstance(raw, dict) else {}

    def _key(self, ref: str, here: str, at: Any) -> str | None:
        """*ref*, written in file *here*, as ``file#pointer``; None (with a warning) if it is not followed."""
        path, _, frag = ref.partition("#")
        if not path:
            return f"{here}#{frag}"
        file = posixpath.normpath(posixpath.join(posixpath.dirname(here), unquote(path)))
        if re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", path):
            return self._skip(ref, at, "URLs are not fetched")
        inside = file.startswith(self.top.rstrip("/") + "/") if self.top else not _outside(file)
        return f"{file}#{frag}" if inside else self._skip(ref, at, "outside the project")

    def _pointer(self, key: str | None, ref: str, at: Any) -> Any:
        """Target of the ref *key* (``file#/a/b``), or ``_MISSING``."""
        if key is None:
            return _MISSING
        file, _, frag = key.partition("#")
        if file not in self._docs:
            try:
                if self.read is None:
                    raise FileNotFoundError("no files to read")
                self._docs[file] = _parse(self.read(file), file)
            except OSError as e:
                self._docs[file] = _MISSING
                self._skip(ref, at, f"{file} not read ({e.strerror or e})")
        node = self._docs[file]
        segs = [] if not frag else _segments(f"#{frag}")
        if node is _MISSING or segs is None:
            return _MISSING
        for seg in segs:
            if isinstance(node, dict):
                node = next((v for k, v in node.items() if str(k) == seg), _MISSING)
            elif isinstance(node, list) and seg.isdigit() and int(seg) < len(node):
                node = node[int(seg)]
            else:
                node = _MISSING
                break
        if node is _MISSING and file != self.path:
            self._skip(ref, at, f"#{frag} not found in {file}")
        return node

    def _skip(self, ref: str, at: Any, why: str) -> None:
        """Warn once that *ref* is not followed."""
        src = self._source(at)
        message = f"{f'{src.file}:{src.line}' if src else self._here()}: $ref {ref} not followed: {why}"
        if message not in self._warned:
            self._warned.add(message)
            warnings.warn(message, stacklevel=2)
        return None

    def _component(self, key: str | None) -> str | None:
        """``api:<type>/<name>`` if *key* names an existing component of the spec itself."""
        file, _, frag = (key or "").partition("#")
        segs = _segments(f"#{frag}") if key and file == self.path else None
        if (segs and len(segs) == 3 and segs[0] == "components" and segs[1] in COMPONENTS
                and self._pointer(key, "", None) is not _MISSING):
            return str(Selector(self.ns, (segs[1], segs[2])))
        return None

    def _inner(self, key: str | None) -> str | None:
        """The selector of the node *key* names inside a schema of the spec itself
        (``#/components/schemas/X/properties/a/items``), or None if it does not name one."""
        file, _, frag = (key or "").partition("#")
        segs = _segments(f"#{frag}") if key and file == self.path else None
        if not segs or len(segs) < 4 or segs[:2] != ["components", "schemas"]:
            return None
        cur, names, i = (self.spec.get("components") or {}).get("schemas", {}).get(segs[2]), segs[1:3], 3
        while i < len(segs):
            if not isinstance(cur, dict) or "$ref" in cur:      # through a ref or a non-schema
                return None
            k, value, nxt = segs[i], cur.get(segs[i]), segs[i + 1] if i + 1 < len(segs) else None
            if k in SUBSCHEMA:
                names, cur, i = [*names, k], value, i + 1
            elif k in SUBSCHEMA_MAPS and isinstance(value, dict) and nxt in value:
                names, cur, i = [*names, k, nxt], value[nxt], i + 2
            elif k in STRUCTURAL and isinstance(value, list) and nxt and nxt.isdigit() and int(nxt) < len(value):
                label = (_variant_names(value) if k in VARIANTS else [f"[{j}]" for j in range(len(value))])[int(nxt)]
                if k in VARIANTS and "[" in label:   # named by position, which fold_nulls can shift
                    return None
                names, cur, i = [*names, k, label], value[int(nxt)], i + 2
            else:
                return None
        return str(Selector(self.ns, tuple(names))) if isinstance(cur, dict) else None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _attr_name(key: str, body: Mapping[str, Any], sel: Selector) -> str:
    """The attr name for source keyword *key*: ``description`` is ``doc``; a key starting with ``@``
    (JSON-LD's ``@id``, ``@context``) becomes ``x-@...``, as ``@`` names are derived attrs."""
    if key == "description":
        return "doc"
    if not key.startswith("@"):
        return key
    if (escaped := f"x-{key}") in body:
        raise ValueError(f"{sel}: keys {key!r} and {escaped!r} would both be attr {escaped!r}")
    return escaped


def _mark_usage(api: Node, rules: list[UsageRule]) -> None:
    """Set ``@used_in`` on every component reachable from an operation or a usage rule (see "Usage")."""
    components = {str(Selector(api.name, (group, name))): node
                  for group in COMPONENTS if (g := api.children.get(group))
                  for name, node in g.children.items()}
    used: dict[str, set[str]] = {}

    def targets(node: Node) -> Iterator[str]:
        """Components *node* refers to: its ``ref`` (one into a schema counts for the whole
        component it starts in, so the use is never missed) and its discriminator mapping."""
        if isinstance(ref := node.attrs.get("ref"), str):
            yield str(Selector(api.name, parse(ref).segments[:2]))
        for key, value in node.attrs.items():
            if key.startswith("discriminator.mapping.") and isinstance(value, str):
                segs = _segments(value) if value.startswith("#") else ["components", "schemas", value]
                if segs and len(segs) == 3 and segs[:2] == ["components", "schemas"]:
                    yield str(Selector(api.name, ("schemas", segs[2])))

    def follow(node: Node, direction: str) -> None:
        for target in targets(node):
            if target in components and direction not in used.setdefault(target, set()):
                used[target].add(direction)
                follow(components[target], direction)
        for child in node.children.values():
            follow(child, direction)

    def operation(op: Node, outgoing: bool) -> None:
        """*outgoing*: a webhook or callback, where the API sends the request."""
        sent, received = ("output", "input") if outgoing else ("input", "output")
        for name, child in op.children.items():
            if name in ("request", "parameters", "responses"):
                direction = received if name == "responses" else sent
                child.attrs["@used_in"] = [direction]
                follow(child, direction)
            elif name == "callbacks":
                for callback in child.children.values():
                    for inner in callback.children.values():
                        operation(inner, not outgoing)

    for group, outgoing in (("endpoints", False), ("webhooks", True)):
        for op in api.children[group].children.values() if group in api.children else ():
            operation(op, outgoing)
    for rule in rules:
        for sel, node in components.items():
            if match(rule.match, sel):
                for direction in rule.used_in:
                    if direction not in used.setdefault(sel, set()):
                        used[sel].add(direction)
                        follow(node, direction)
    for target, directions in used.items():
        components[target].attrs["@used_in"] = sorted(directions)


def _add(parent: Node, child: Node) -> None:
    """Attach *child* unless it is an empty group."""
    if child.kind != GROUP or child.children:
        parent.add(child)


def _outside(path: str) -> bool:
    """True if normalized *path* leaves the directory it is relative to."""
    return path == ".." or path.startswith(("../", "/"))


def _segments(ref: str) -> list[str] | None:
    """JSON-Pointer segments of a local ref (``#/a/b~1c`` -> ``[a, b/c]``), else None."""
    if not ref.startswith("#/"):
        return None
    return [unquote(s).replace("~1", "/").replace("~0", "~") for s in ref[2:].split("/")]


def _str_keys(v: Any) -> Any:
    """*v* with every mapping key a string, so JSON can sort it (YAML allows any scalar key)."""
    if isinstance(v, dict):
        return {str(k): _str_keys(x) for k, x in v.items()}
    return [_str_keys(x) for x in v] if isinstance(v, list) else v


def _is_scalar(v: Any) -> bool:
    return v is None or isinstance(v, (str, int, float, bool))


def _scalar(v: Any) -> AttrValue:
    return v if _is_scalar(v) else str(v)           # e.g. YAML dates


def _is_null(v: Any) -> bool:
    return isinstance(v, dict) and v.get("type") == "null" and v.keys() <= {"type", *PROSE}


def _unpoint(api: Node, inners: dict[str, str]) -> None:
    """Turn a ``ref`` made by ``_inner`` whose node canonicalization folded away (a one-member
    ``allOf``, say) back into the ``$ref`` it came from, as a pointer the tree cannot resolve."""
    def find(sel: str) -> Node | None:
        node: Node | None = api
        for seg in parse(sel).segments:
            node = node.children.get(seg) if node else None
        return node

    missing = {sel for sel in inners if find(sel) is None}
    stack = [api]
    while missing and stack:
        node = stack.pop()
        if (ref := node.attrs.get("ref")) in missing:
            node.attrs = {k: v for k, v in node.attrs.items() if k != "ref"} | {"$ref": inners[ref]}
        stack.extend(node.children.values())


def _wire_defaults(body: dict[str, Any]) -> dict[str, Any]:
    """A parameter or header without ``style`` and ``explode`` set to the values they have when absent:
    ``form`` in a query or cookie, ``simple`` elsewhere; ``explode`` true exactly for ``form``."""
    default = STYLES.get(body.get("in", "header"))
    style = body.get("style", default)
    return {k: v for k, v in body.items()
            if not (k == "style" and v == default or k == "explode" and v is (style == "form"))}


def _fold_nulls(s: dict[str, Any]) -> dict[str, Any]:
    s = dict(s)
    nullable = s.pop("nullable", False) is True
    types = s.get("type")
    if isinstance(types, list) and "null" in types and len(types) > 1:
        rest = [t for t in types if t != "null"]
        s["type"] = rest[0] if len(rest) == 1 else rest
        nullable = True
    for key in ("anyOf", "oneOf"):
        members = s.get(key)
        if not isinstance(members, list) or not any(map(_is_null, members)):
            continue
        kept = [m for m in members if not _is_null(m)]
        if not kept:
            continue
        nullable = True
        del s[key]
        only = kept[0] if len(kept) == 1 else None
        if isinstance(only, dict) and not (only.keys() & s.keys()) - PROSE:
            s = {**only, **s}
        else:
            s[key] = kept
    return s | {"nullable": True} if nullable else s


def _share_required(group: Node) -> None:
    """In ``allOf`` members (which all apply), a name one member requires and an inline sibling
    defines is marked ``required`` on the sibling's property instead."""
    members = list(group.children.values())
    for m in members:
        kept = []
        for name in m.attrs.get("requires") or ():
            props = [p.children[name] for o in members
                     if (p := o.children.get("properties")) and name in p.children]
            for prop in props:
                prop.attrs["required"] = True
            if not props:
                kept.append(name)
        if kept:
            m.attrs["requires"] = kept
        else:
            m.attrs.pop("requires", None)


def _invert_not(s: dict[str, Any]) -> dict[str, Any]:
    """``not: {type: [...]}`` -> the ``type`` list it leaves, when *s* has no ``type``."""
    neg = s.get("not")
    if "type" in s or not isinstance(neg, dict) or not neg.keys() <= {"type", *PROSE}:
        return s
    types = neg.get("type")
    types = {types} if isinstance(types, str) else set(types) if isinstance(types, list) else None
    if not types or not types <= TYPES or ("integer" in types and "number" not in types):
        return s                                   # "not integer" leaves non-integer numbers
    left = sorted(TYPES - types - ({"integer"} if "number" in types else set()))
    if "number" in left:
        left.remove("integer")                     # integer is a number
    if not left:
        return s
    return {k: v for k, v in s.items() if k != "not"} | {"type": left[0] if len(left) == 1 else left}


def _unwrap_unions(s: dict[str, Any], *, keep_ref: bool) -> dict[str, Any]:
    """Merge the only member of a ``oneOf`` / ``anyOf`` / ``allOf`` into *s* when no keyword
    clashes (prose aside); *keep_ref*: *s* came through a ref, so a ``$ref`` member stays."""
    while True:
        key = next((k for k in VARIANTS if isinstance(m := s.get(k), list) and len(m) == 1
                    and isinstance(m[0], dict)), None)
        if key is None:
            return s
        only, rest = s[key][0], {k: v for k, v in s.items() if k not in (key, "discriminator")}
        if (only.keys() & rest.keys()) - PROSE or (keep_ref and "$ref" in only):
            return s
        s = {**only, **rest}


def _variant_names(members: list[Any]) -> list[str]:
    names: list[str] = []
    for i, m in enumerate(members):
        label = None
        if isinstance(m, dict):
            ref = m.get("$ref")
            label = ((_segments(ref) or [ref.rpartition("/")[2]])[-1] if isinstance(ref, str)
                     else m.get("title") or m.get("type"))
        name = label if isinstance(label, str) and label else f"[{i}]"
        while name in names:
            name += f"[{i}]"
        names.append(name)
    return names


def _security(reqs: list[Any]) -> list[str]:
    return sorted(
        " & ".join(f"{n}[{', '.join(sorted(map(str, s)))}]" if s else n
                   for n, s in sorted(r.items())) or "anonymous"
        for r in reqs if isinstance(r, dict)
    )
