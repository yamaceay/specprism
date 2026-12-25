"""
jsonschema.py  -  A JSON Schema file (one schema, or a bundle with ``$defs``) -> IR namespace node.

Most frameworks export JSON Schema for their models, so a project can compare
its code with its spec without specprism reading the code: the build writes
the export, and this source reads it.

.. code-block:: yaml

    - namespace: impl
      extractor: jsonschema
      path: build/models.schema.json      # JSON or YAML

Layout: like the OpenAPI extractor's components (same kinds, attrs and
canonicalization, so the attrs follow the shared vocabulary, see
vocabulary.py)::

    impl                          jsonschema.document
      schemas/<Name>              openapi.schema      one per $defs / definitions entry,
                                                      and the root schema under its title
        properties/<name>         openapi.property

The root schema counts when it has keywords besides ``title`` and
``description``; it is named by its ``title``, else the file's name.  Refs
to ``#/$defs/X``, ``#/definitions/X`` and ``#`` become ``ref`` attrs to
``impl:schemas/X``.  Other source keys are those of an OpenAPI source
(``profile``, ``canon``, ``rules``, ``usage``); refs into other files work
the same way.

Exporting from Pydantic v2 (aliases are applied; use ``"serialization"`` for
models the API returns)::

    from pydantic.json_schema import models_json_schema
    _, schema = models_json_schema([(m, "validation") for m in MODELS])
    Path("build/models.schema.json").write_text(json.dumps(schema, indent=1))
"""

from __future__ import annotations

import posixpath
from pathlib import Path
from typing import Any

from ..core.config import Source
from ..core.gitio import Files
from ..core.ir import Node
from . import openapi

PRODUCER = "jsonschema"
_LOCAL = ("#/$defs/", "#/definitions/")


class JSONSchema:
    """Plugin entry point: ``path`` is the schema; other source keys are :class:`~.openapi.OpenAPIConfig`."""

    id = "jsonschema"

    def extract(self, source: Source, files: Files, root: Path) -> Node:
        if not source.path:
            raise ValueError(f"source {source.namespace!r}: the jsonschema extractor needs 'path'")
        config = openapi.OpenAPIConfig(namespace=source.namespace, **source.options)
        schema = openapi._parse(files.read(source.path), source.path)
        doc = as_openapi(schema, source.path)
        api = openapi.extract(doc, config, source.path, files.read)
        return api.model_copy(update={"kind": "jsonschema.document", "attrs": {}})


def as_openapi(schema: Any, name: str) -> dict[str, Any]:
    """An OpenAPI 3.1 document with *schema*'s definitions (and the root schema) as components.

    Works in place, so the parsed mappings keep their line numbers.
    """
    if not isinstance(schema, dict):
        raise ValueError(f"{name}: not a JSON Schema (expected a mapping)")
    schemas: dict[str, Any] = {}
    for key in ("definitions", "$defs"):
        if isinstance(defs := schema.pop(key, None), dict):
            schemas.update({str(k): v for k, v in defs.items()})
    for key in ("$schema", "$id"):
        schema.pop(key, None)
    title = str(schema.get("title") or posixpath.splitext(posixpath.basename(name))[0])
    if schema.keys() - {"title", "description"}:
        if title in schemas:
            raise ValueError(f"{name}: the root schema and a definition are both named {title!r}")
        schemas[title] = schema
    _rewrite(schemas, "#/components/schemas/" + title.replace("~", "~0").replace("/", "~1"))
    return {"openapi": "3.1.0", "info": {"title": title, "version": ""}, "paths": {},
            "components": {"schemas": schemas}}


def _rewrite(value: Any, root: str) -> None:
    """Point local refs at ``#/components/schemas/``, in place."""
    if isinstance(value, dict):
        if isinstance(ref := value.get("$ref"), str):
            if ref == "#":
                value["$ref"] = root
            elif ref.startswith(_LOCAL):
                value["$ref"] = "#/components/schemas/" + ref.split("/", 2)[2]
        for v in value.values():
            _rewrite(v, root)
    elif isinstance(value, list):
        for v in value:
            _rewrite(v, root)
