"""
serialize.py  -  Stable YAML view of an IR Document (human-facing).

Format::

    api:                          # namespace name -> node
      kind: openapi.namespace
      children:
        schemas:
          kind: group
          children:
            Payment:
              kind: openapi.schema
              attrs: {required: [amount, currency], type: object}
              children: ...

Per node, keys appear as ``kind``, ``ordered`` (only when true), ``attrs``
(sorted, omitted when empty), ``children`` (sorted unless ``ordered``,
omitted when empty).  ``source`` is omitted unless ``with_source=True``, in
which case it is written as a ``source: "file:line[-end]"`` key.  With
``derived=False``, derived attrs (``@name``) are left out.

Diff, know-how and policy never read this text; they work on the tree.
An optional header (``$specprism:`` first, not a valid namespace name) holds
facts about the extraction, such as the settings fingerprint of a stored
baseline; :func:`read` returns it, :func:`load` drops it.

The format round-trips: ``load(dump(doc)) == doc``, except for strings that
contain YAML line-break characters PyYAML cannot preserve (U+0085, U+2028,
U+2029); names and attrs from real sources do not contain these.
"""

from __future__ import annotations

from typing import Any

import yaml

from .ir import ROOT_KIND, Document, Node, SourceRef, child_order, is_derived


def node_to_dict(node: Node, *, with_source: bool = False, derived: bool = True) -> dict[str, Any]:
    d: dict[str, Any] = {"kind": node.kind}
    if node.ordered:
        d["ordered"] = True
    if attrs := {k: node.attrs[k] for k in sorted(node.attrs) if derived or not is_derived(k)}:
        d["attrs"] = attrs
    if node.children:
        d["children"] = {
            n: node_to_dict(node.children[n], with_source=with_source, derived=derived)
            for n in child_order(node)
        }
    if with_source and node.source is not None:
        s = node.source
        d["source"] = f"{s.file}:{s.line}" + (f"-{s.end_line}" if s.end_line else "")
    return d


def node_from_dict(name: str, d: dict[str, Any]) -> Node:
    if not isinstance(d, dict) or "kind" not in d:
        raise ValueError(f"node {name!r}: expected a mapping with 'kind'")
    unknown = d.keys() - {"kind", "ordered", "attrs", "children", "source"}
    if unknown:
        raise ValueError(f"node {name!r}: unknown keys {sorted(unknown)}")
    source = None
    if "source" in d:
        file, _, lines = str(d["source"]).rpartition(":")
        start, _, end = lines.partition("-")
        source = SourceRef(file=file, line=int(start), end_line=int(end) if end else None)
    return Node(
        kind=d["kind"],
        name=name,
        ordered=bool(d.get("ordered", False)),
        attrs=d.get("attrs") or {},
        children={str(k): node_from_dict(str(k), v) for k, v in (d.get("children") or {}).items()},
        source=source,
    )


def to_dict(doc: Document, *, with_source: bool = False, derived: bool = True) -> dict[str, Any]:
    return {
        ns: node_to_dict(doc.root.children[ns], with_source=with_source, derived=derived)
        for ns in sorted(doc.root.children)
    }


def from_dict(data: dict[str, Any], *, producer: str = "", inputs: list[str] | None = None) -> Document:
    root = Node(kind=ROOT_KIND, name="")
    for ns, d in (data or {}).items():
        root.add(node_from_dict(str(ns), d))
    return Document(root=root, producer=producer, inputs=inputs or [])


class _Dumper(yaml.SafeDumper):
    """Safe dumper that keeps dict insertion order (ours is already canonical)."""


_Dumper.add_representer(
    dict, lambda dumper, data: dumper.represent_mapping("tag:yaml.org,2002:map", data.items())
)


def dump_obj(data: Any) -> str:
    return yaml.dump(data, Dumper=_Dumper, default_flow_style=False,
                     allow_unicode=True, sort_keys=False, width=100)


HEADER = "$specprism"
IR_VERSION = 1                     # the format version this specprism writes (header key ``ir``)
IR_VERSIONS = (1,)                 # the versions it reads

_SCALAR = {"type": ["string", "number", "integer", "boolean", "null"]}
IR_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "specprism tree file (ir format 1)",
    "type": "object",
    "required": [HEADER],
    "properties": {HEADER: {"type": "object", "required": ["ir"],
                            "properties": {"ir": {"enum": list(IR_VERSIONS)}}}},
    "additionalProperties": {"$ref": "#/$defs/node"},
    "$defs": {"node": {
        "type": "object",
        "required": ["kind"],
        "additionalProperties": False,
        "properties": {
            "kind": {"type": "string", "minLength": 1},
            "ordered": {"type": "boolean"},
            "attrs": {"type": "object",
                      "additionalProperties": {"anyOf": [_SCALAR, {"type": "array", "items": _SCALAR}]}},
            "children": {"type": "object", "additionalProperties": {"$ref": "#/$defs/node"}},
            "source": {"type": "string", "pattern": ":[0-9]+(-[0-9]+)?$", "description": "file:line[-end]"},
        },
    }},
}


def dump(doc: Document, *, with_source: bool = False, derived: bool = True,
         header: dict[str, Any] | None = None) -> str:
    return dump_obj({**({HEADER: header} if header else {}),
                     **to_dict(doc, with_source=with_source, derived=derived)})


def read(text: str) -> tuple[Document, dict[str, Any]]:
    """The document and its header (``{}`` when there is none)."""
    data = yaml.safe_load(text) or {}
    if not isinstance(data, dict):
        raise ValueError("expected a mapping of namespaces")
    header = data.pop(HEADER, None) or {}
    return from_dict(data), header


def load(text: str) -> Document:
    return read(text)[0]
