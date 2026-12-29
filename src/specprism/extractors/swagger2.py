"""
swagger2.py  -  Swagger 2.0 document -> the OpenAPI 3.0 shape, in memory.

The OpenAPI extractor reads the result like any 3.0 document, so a 2.0 spec
gets the same kinds, selectors, policy and canonicalization, and a spec
migrated from 2.0 to 3.0 diffs as only what the migration changed.  The
``swagger: "2.0"`` key stays, as an attr of the ``api`` node.

Conversion
----------
- ``definitions``, ``parameters``, ``responses`` and ``securityDefinitions``
  become ``components`` ``schemas``, ``parameters`` (or ``requestBodies``
  for body parameters), ``responses`` and ``securitySchemes``; ``$ref``s
  to them follow.
- A body parameter becomes the ``requestBody``, one content entry per
  ``consumes`` media type (default ``application/json``).  A shared body
  parameter is a shared request body, inlined where an operation's own
  ``consumes`` differs from the document's.  ``formData``
  parameters become a form ``requestBody``: an object schema with one
  property per parameter, as ``multipart/form-data`` if a ``consumes``
  type is (or a parameter is a file), else
  ``application/x-www-form-urlencoded``.
- Other parameters take their ``type``, ``format``, ``items``, ``enum``,
  ``default`` and bounds into a ``schema``; ``collectionFormat`` becomes
  ``style`` and ``explode`` (for a form field, in its media type's
  ``encoding``).  2.0's default is ``csv``, so an array query parameter or
  form field without one is ``style: form, explode: false``.  Formats with
  no equivalent (``tsv``, ``ssv`` outside a query) are warned and dropped.
  ``x-example``, the usual 2.0 extension for a parameter's example, becomes
  its ``example`` (a form field's goes into its property schema).
- ``consumes`` and ``produces`` default to ``application/json`` where neither
  the operation nor the document gives them; 2.0 itself names no default
  (swagger2openapi uses ``*/*``, so a migration made with it shows that
  media type change).
- A response's ``schema`` and ``examples`` go into one content entry per
  ``produces`` media type (an example of a type it lacks is warned about);
  ``examples`` without a ``schema`` keep their own media types.  Headers get
  a ``schema`` like parameters.
- ``host``, ``basePath`` and ``schemes`` become ``servers`` (``https`` when
  ``schemes`` is not given); an operation's own ``schemes`` become its
  ``servers``.  Without a ``host`` a URL cannot carry a scheme: an
  operation's ``schemes`` are then warned about and dropped.
- In schemas: ``type: file`` is ``string`` / ``binary``, ``x-nullable`` is
  ``nullable``, and a ``discriminator`` name is ``propertyName``.

Not carried over, as OpenAPI 3 has no place for it: a body parameter's
``name`` and a form field's ``allowEmptyValue``.

Mappings built here carry the source line of the 2.0 mapping they come
from, so findings still point into the original file.  ``$ref``s into other
files are kept as written, and their content is read as it is.  A ``$ref``
deep into a 2.0 path or parameter has no 3.0 target: kept, with a warning.
"""

from __future__ import annotations

import warnings
from typing import Any

MEDIA = "application/json"
FORM, MULTIPART = "application/x-www-form-urlencoded", "multipart/form-data"
METHODS = ("get", "put", "post", "delete", "options", "head", "patch")
REFS = {"#/definitions/": "#/components/schemas/", "#/responses/": "#/components/responses/"}
# keywords a 2.0 parameter or header shares with a schema
SCHEMA_KEYS = ("type", "format", "items", "default", "enum", "maximum", "exclusiveMaximum",
               "minimum", "exclusiveMinimum", "maxLength", "minLength", "pattern", "maxItems",
               "minItems", "uniqueItems", "multipleOf")
# collectionFormat (csv when absent) -> style, explode; None: OpenAPI 3's default already
# (a form field's goes into its media type's ``encoding``)
STYLES: dict[str, dict[str, tuple[str, bool] | None]] = {
    "csv": {"query": ("form", False), "path": None, "header": None, "formData": ("form", False)},
    "ssv": {"query": ("spaceDelimited", False), "formData": ("spaceDelimited", False)},
    "pipes": {"query": ("pipeDelimited", False), "formData": ("pipeDelimited", False)},
    "multi": {"query": ("form", True), "formData": None}}
# schema keywords whose value is a schema (or a list of them), and those mapping names to schemas
SUBSCHEMA = frozenset({"items", "allOf", "anyOf", "oneOf", "not", "additionalProperties"})
SUBSCHEMAS = frozenset({"properties", "patternProperties"})
FLOWS = {"implicit": "implicit", "password": "password", "application": "clientCredentials",
         "accessCode": "authorizationCode"}


class _Located(dict[str, Any]):
    line = 0


def _at(src: Any, data: dict[str, Any]) -> _Located:
    """*data* as a mapping on the line of *src*, the 2.0 mapping it comes from."""
    out = _Located(data)
    out.line = getattr(src, "line", 0)
    return out


def _ext(raw: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in raw.items() if str(k).startswith("x-")}


def _doc(p: dict[str, Any]) -> dict[str, Any]:
    """A form field's description and example, for its property schema."""
    out = {"description": p["description"]} if "description" in p else {}
    return out | ({"example": p["x-example"]} if "x-example" in p else {})


def convert(doc: dict[str, Any], name: str = "<spec>") -> dict[str, Any]:
    """The OpenAPI 3.0 shape of the Swagger 2.0 document *doc* read from *name*."""
    return _Converter(doc, name).document()


class _Converter:
    def __init__(self, doc: dict[str, Any], name: str) -> None:
        self.doc, self.name = doc, name
        self.params: dict[str, Any] = doc.get("parameters") or {}
        self.consumes: list[str] = doc.get("consumes") or [MEDIA]
        self.produces: list[str] = doc.get("produces") or [MEDIA]

    def warn(self, raw: Any, what: str) -> None:
        line = getattr(raw, "line", 0)
        warnings.warn(f"{self.name}{f':{line}' if line else ''}: Swagger 2.0 {what}", stacklevel=4)

    # -- document ------------------------------------------------------------

    def document(self) -> dict[str, Any]:
        d = self.doc
        out = {k: v for k, v in d.items() if k in ("swagger", "info", "tags", "externalDocs", "security")
               or str(k).startswith("x-")}
        if servers := self.servers():
            out["servers"] = servers
        components: dict[str, Any] = {}
        if schemas := d.get("definitions"):
            components["schemas"] = {k: self.schema(v) for k, v in schemas.items()}
        params = {k: self.parameter(v) for k, v in self.params.items() if self._in(v) not in ("body", "formData")}
        bodies = {k: self.body(v, self.consumes) for k, v in self.params.items() if self._in(v) == "body"}
        if params:
            components["parameters"] = params
        if bodies:
            components["requestBodies"] = bodies
        if responses := d.get("responses"):
            components["responses"] = {k: self.response(v, self.produces) for k, v in responses.items()}
        if schemes := d.get("securityDefinitions"):
            components["securitySchemes"] = {k: self.security(v) for k, v in schemes.items()}
        if components:
            out["components"] = components
        if (paths := d.get("paths")) is not None:
            out["paths"] = _at(paths, {p: self.path(v) if not str(p).startswith("x-") else v
                                      for p, v in paths.items()})
        return _at(d, out)

    def servers(self, schemes: list[str] | None = None) -> list[dict[str, Any]]:
        host, base = self.doc.get("host"), self.doc.get("basePath") or ""
        if not host:
            return [{"url": base}] if base else []
        return [{"url": f"{scheme}://{host}{base}"} for scheme in schemes or self.doc.get("schemes") or ["https"]]

    def security(self, raw: dict[str, Any]) -> dict[str, Any]:
        kind = raw.get("type")
        rest = {k: v for k, v in raw.items() if k in ("description", "name", "in") or str(k).startswith("x-")}
        if kind == "basic":
            return _at(raw, {"type": "http", "scheme": "basic", **rest})
        if kind == "oauth2":
            flow = {k: raw[k] for k in ("authorizationUrl", "tokenUrl") if k in raw}
            flow["scopes"] = raw.get("scopes") or {}
            if (name := FLOWS.get(raw.get("flow", ""))) is None:
                self.warn(raw, f"oauth2 flow {raw.get('flow')!r} is unknown: read as implicit")
            return _at(raw, {"type": "oauth2", **rest, "flows": {name or "implicit": flow}})
        return _at(raw, {**raw})

    # -- paths ---------------------------------------------------------------

    def path(self, item: Any) -> Any:
        if not isinstance(item, dict) or "$ref" in item:
            return item
        shared = item.get("parameters") or []
        out = {k: v for k, v in item.items() if k not in (*METHODS, "parameters")}
        if kept := [self.parameter(p) for p in shared if self._in(p) not in ("body", "formData")]:
            out["parameters"] = kept
        for method in METHODS:
            if isinstance(op := item.get(method), dict):
                out[method] = self.operation(op, [p for p in shared if self._in(p) in ("body", "formData")])
        return _at(item, out)

    def operation(self, op: dict[str, Any], inherited: list[Any]) -> dict[str, Any]:
        consumes, produces = op.get("consumes") or self.consumes, op.get("produces") or self.produces
        out = {k: v for k, v in op.items() if k not in ("parameters", "responses", "consumes", "produces", "schemes")}
        if schemes := op.get("schemes"):
            if self.doc.get("host"):
                out["servers"] = self.servers(schemes)
            else:
                self.warn(op, f"schemes {schemes} without a host has no OpenAPI 3 equivalent: dropped")
        params = [*inherited, *(op.get("parameters") or [])]
        if plain := [self.parameter(p) for p in params if self._in(p) not in ("body", "formData")]:
            out["parameters"] = plain
        if body := next((p for p in reversed(params) if self._in(p) == "body"), None):   # the operation's wins
            # the shared request body has the document's media types; other ones need their own
            shared = consumes == self.consumes and self._ref(body)
            out["requestBody"] = shared or self.body(self._target(body), consumes)
        elif form := [p for p in params if self._in(p) == "formData"]:
            out["requestBody"] = self.form(form, consumes, op)
        if (responses := op.get("responses")) is not None:
            out["responses"] = _at(responses, {code: self.response(r, produces) for code, r in responses.items()})
        return _at(op, out)

    # -- parameters and bodies ----------------------------------------------

    def _target(self, p: Any) -> Any:
        """The parameter *p* names, through a ``#/parameters/`` ref."""
        ref = p.get("$ref", "") if isinstance(p, dict) else ""
        return self.params.get(ref.removeprefix("#/parameters/"), p) if ref.startswith("#/parameters/") else p

    def _in(self, p: Any) -> str:
        t = self._target(p)
        return t.get("in", "") if isinstance(t, dict) else ""

    def _ref(self, p: Any) -> dict[str, Any] | None:
        """A ref to a body parameter, as a ref to its request body."""
        ref = p.get("$ref", "") if isinstance(p, dict) else ""
        return {"$ref": ref.replace("#/parameters/", "#/components/requestBodies/")} if ref else None

    def parameter(self, p: Any) -> Any:
        if not isinstance(p, dict) or "$ref" in p:
            return {"$ref": p["$ref"].replace("#/parameters/", "#/components/parameters/")} \
                if isinstance(p, dict) else p
        out = {k: v for k, v in p.items() if k in ("name", "in", "description", "required", "allowEmptyValue")
               or str(k).startswith("x-") and k != "x-example"}
        if "x-example" in p:
            out["example"] = p["x-example"]
        if style := self.style(p):
            out.update(style)
        out["schema"] = self.simple(p)
        return _at(p, out)

    def style(self, p: dict[str, Any]) -> dict[str, Any]:
        if p.get("type") != "array":
            return {}
        fmt, where = p.get("collectionFormat", "csv"), p.get("in", "")
        if where not in STYLES.get(fmt, {}):
            self.warn(p, f"collectionFormat {fmt} in {where} has no OpenAPI 3 equivalent: dropped")
            return {}
        if (style := STYLES[fmt][where]) is None:
            return {}
        return {"style": style[0], "explode": style[1]}

    def simple(self, p: dict[str, Any]) -> dict[str, Any]:
        """The schema of a non-body parameter, header or ``items``."""
        out = {k: p[k] for k in SCHEMA_KEYS if k in p}
        if isinstance(items := out.get("items"), dict):
            out["items"] = self.simple(items) if "$ref" not in items else self.schema(items)
        return self.schema(_at(p, out))

    def body(self, p: dict[str, Any], consumes: list[str]) -> dict[str, Any]:
        schema = self.schema(p.get("schema") or {})
        out = {k: v for k, v in p.items() if k in ("description", "required") or str(k).startswith("x-")}
        return _at(p, {**out, "content": {m: {"schema": schema} for m in consumes}})

    def form(self, params: list[Any], consumes: list[str], op: dict[str, Any]) -> dict[str, Any]:
        params = [self._target(p) for p in params]
        props = {p["name"]: _at(p, {**self.simple(p), **_doc(p)}) for p in params}
        schema: dict[str, Any] = {"type": "object", "properties": props}
        if required := [p["name"] for p in params if p.get("required")]:
            schema["required"] = required
        files = any(p.get("type") == "file" for p in params)
        media = [m for m in consumes if m in (FORM, MULTIPART)] or [MULTIPART if files else FORM]
        if not set(consumes) & {FORM, MULTIPART} and "consumes" in op:
            self.warn(op, f"formData parameters with consumes {consumes}: read as {media[0]}")
        entry: dict[str, Any] = {"schema": schema}
        if encoding := {p["name"]: style for p in params if (style := self.style(p))}:
            entry["encoding"] = encoding
        return _at(op, {"content": {m: entry for m in media}, **({"required": True} if required else {})})

    def response(self, r: Any, produces: list[str]) -> Any:
        if not isinstance(r, dict) or "$ref" in r:
            return self.schema(r) if isinstance(r, dict) else r
        out = {k: v for k, v in r.items() if k not in ("schema", "headers", "examples")}
        if headers := r.get("headers"):
            for h in headers.values():
                if h.get("type") == "array" and h.get("collectionFormat", "csv") != "csv":
                    self.warn(h, f"collectionFormat {h['collectionFormat']} in a header has no OpenAPI 3 "
                                 "equivalent: dropped")
            out["headers"] = {k: _at(h, {**({"description": h["description"]} if "description" in h else {}),
                                         **_ext(h), "schema": self.simple(h)})
                              for k, h in headers.items()}
        examples = r.get("examples") or {}
        if "schema" not in r:                               # an example of a body with no schema
            if examples:
                out["content"] = {m: {"example": v} for m, v in examples.items()}
            return _at(r, out)
        if unused := sorted(set(examples) - set(produces)):
            self.warn(examples, f"examples for {', '.join(unused)}, not a media type the response has: dropped")
        schema = self.schema(r["schema"])
        out["content"] = {m: {"schema": schema, **({"example": examples[m]} if m in examples else {})}
                          for m in produces}
        return _at(r, out)

    # -- schemas -------------------------------------------------------------

    def schema(self, s: Any) -> Any:
        """*s* with refs rewritten and the 2.0-only keywords translated, in it and its
        sub-schemas only: literal data (``example``, ``default``, ``enum``, ``x-*``) stays as written."""
        if not isinstance(s, dict):
            return s
        out = {k: v for k, v in s.items() if k != "x-nullable"}
        for key in SUBSCHEMA & s.keys():
            v = s[key]
            out[key] = [self.schema(x) for x in v] if isinstance(v, list) else self.schema(v)
        for key in SUBSCHEMAS & s.keys():
            if isinstance(v := s[key], dict):
                out[key] = {name: self.schema(x) for name, x in v.items()}
        if isinstance(ref := s.get("$ref"), str):
            for old, new in REFS.items():
                if ref.startswith(old):
                    out["$ref"] = new + ref.removeprefix(old)
            if ref.startswith(("#/paths/", "#/parameters/")) and ref.count("/") > 2:
                self.warn(s, f"$ref {ref} points into a 2.0 structure that has no OpenAPI 3 equivalent: "
                             "kept as written")
        if s.get("x-nullable") is True:
            out["nullable"] = True
        if s.get("type") == "file":
            out.update(type="string", format="binary")
        if isinstance(d := s.get("discriminator"), str):
            out["discriminator"] = {"propertyName": d}
        return _at(s, out)
