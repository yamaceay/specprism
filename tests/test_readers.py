"""
test_readers.py  -  Sources that read what a project exports: jsonschema and ir.
"""

from __future__ import annotations

import json
from enum import StrEnum
from pathlib import Path
from typing import Literal

import pytest
import yaml
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel
from pydantic.json_schema import models_json_schema
from typer.testing import CliRunner

from specprism.cli import app
from specprism.core.config import Source
from specprism.core.gitio import DirFiles
from specprism.core.ir import Document, Node
from specprism.core.serialize import IR_SCHEMA, dump
from specprism.extractors.ir import IR
from specprism.extractors.jsonschema import JSONSchema

runner = CliRunner()


# -- the code: Pydantic models as teams write them ------------------------------

class Status(StrEnum):
    NEW = "new"
    PAID = "paid"                                        # the spec also has "void"


class Base(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
    created_at: str


class Payment(Base):
    model_config = ConfigDict(extra="forbid")            # the spec allows more properties
    amount_cents: int = Field(ge=0, le=100_000)          # the spec says at most 500
    status: Status
    method: Literal["card", "bank"]                      # the spec also has "wallet"
    note: str | None = None


SPEC = """openapi: 3.1.0
info: {title: payments, version: "1"}
paths: {}
components:
  schemas:
    Payment:
      type: object
      additionalProperties: true
      required: [createdAt, amountCents, status, method]
      properties:
        createdAt: {type: string}
        amountCents: {type: integer, minimum: 0, maximum: 500}
        status: {type: string, enum: [new, paid, void]}
        method: {type: string, enum: [card, bank, wallet]}
        note: {type: [string, "null"]}
"""

KNOWHOW = """version: 3
entries:
  - id: models
    kind: equivalence
    a: "api:schemas/{model}"
    b: "impl:schemas/{model}"
    require: [a]
    map: {properties: properties}
    compare: [type, required, nullable, enum, minimum, maximum, minLength, maxLength, pattern]
  - id: model-shape
    kind: equivalence
    a: "api:schemas/{model}"
    b: "impl:schemas/{model}"
    compare: [additionalProperties]
"""

PROJECT = """version: 1
sources:
  - {namespace: api, extractor: openapi, path: openapi.yaml}
  - {namespace: impl, extractor: jsonschema, path: build/models.schema.json}
knowhow: knowhow/
"""


def _export(*models: type[BaseModel]) -> str:
    """What a project's build writes: Pydantic's own JSON Schema export."""
    return json.dumps(models_json_schema([(m, "validation") for m in models])[1], indent=1)


def _write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


def _extract(extractor: JSONSchema | IR, root: Path, path: str, **options: object) -> Node:
    source = Source(namespace="impl", extractor=extractor.id, path=path, **options)
    return extractor.extract(source, DirFiles(root), root)


# -- jsonschema -----------------------------------------------------------------

def test_a_pydantic_export_reads_as_components(tmp_path: Path) -> None:
    root = _write(tmp_path, {"models.json": _export(Payment)})
    doc = Document.new(_extract(JSONSchema(), root, "models.json"))
    props = doc.get("impl:schemas/Payment/properties")
    assert sorted(props.children) == ["amountCents", "createdAt", "method", "note", "status"]  # inherited, aliased
    amount = props.children["amountCents"].attrs
    assert (amount["type"], amount["minimum"], amount["maximum"], amount["required"]) == ("integer", 0, 100_000, True)
    assert props.children["status"].attrs["ref"] == "impl:schemas/Status"
    assert sorted(props.children["method"].attrs["enum"]) == ["bank", "card"]
    assert doc.get("impl:schemas/Payment").attrs["additionalProperties"] is False
    assert doc.get("impl:schemas/Status").attrs["enum"] == ["new", "paid"]
    assert doc.get("impl").kind == "jsonschema.document" and not doc.get("impl").attrs


def test_a_single_schema_is_named_by_its_title_or_its_file(tmp_path: Path) -> None:
    root = _write(tmp_path, {
        "payment.json": json.dumps(Payment.model_json_schema()),
        "untitled.yaml": "type: object\nproperties:\n  next: {$ref: '#'}\n",
    })
    titled = Document.new(_extract(JSONSchema(), root, "payment.json"))
    assert titled.get("impl:schemas/Payment/properties/status").attrs["ref"] == "impl:schemas/Status"
    untitled = Document.new(_extract(JSONSchema(), root, "untitled.yaml"))
    assert untitled.get("impl:schemas/untitled/properties/next").attrs == {"ref": "impl:schemas/untitled"}


def test_spec_and_exported_code_drift_exactly_where_they_disagree(tmp_path: Path,
                                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    _write(tmp_path, {"specprism.yaml": PROJECT, "openapi.yaml": SPEC, "knowhow/models.knowhow.yaml": KNOWHOW,
                      "build/models.schema.json": _export(Payment)})
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["check", "-f", "text"])
    assert result.exit_code == 1, result.output
    assert sorted(result.stdout.splitlines()) == [
        "drift model-shape: impl:schemas/Payment additionalProperties: True -> False (unexplained breaking)",
        "drift models: impl:schemas/Payment/properties/amountCents maximum: 500 -> 100000 (unexplained breaking)",
        "drift models: impl:schemas/Payment/properties/method enum: ['bank', 'card', 'wallet'] -> ['bank', 'card']"
        " (unexplained breaking)",
        "drift models: impl:schemas/Payment/properties/status enum: ['new', 'paid', 'void'] -> ['new', 'paid']"
        " (unexplained breaking)",
    ]


# -- ir -------------------------------------------------------------------------

def test_extract_output_is_an_ir_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write(tmp_path, {"openapi.yaml": SPEC})
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["extract", "openapi.yaml", "-o", "tree.yaml"]).exit_code == 0
    node = _extract(IR(), tmp_path, "tree.yaml")
    assert node.name == "impl" and node.children["schemas"].children["Payment"].attrs["type"] == "object"


TREE = """$specprism: {ir: 1}
code:
  kind: my.namespace
  children:
    Payment:
      kind: my.class
      attrs: {additionalProperties: false}
      source: app/models.py:12
"""


def test_a_hand_written_tree_is_read_and_renamed(tmp_path: Path) -> None:
    node = _extract(IR(), _write(tmp_path, {"t.yaml": TREE}), "t.yaml")
    payment = node.children["Payment"]
    assert (node.name, payment.attrs, payment.source.file, payment.source.line) == (
        "impl", {"additionalProperties": False}, "app/models.py", 12)


@pytest.mark.parametrize(("text", "error"), [
    (TREE.replace("$specprism: {ir: 1}\n", ""), r"t\.yaml has no format version; .*ir: N.* 1"),
    (TREE.replace("ir: 1", "ir: 2"), r"t\.yaml is format version 2"),
    (TREE + "other:\n  kind: x\n", r"t\.yaml: expected one namespace, found 2"),
    (TREE.replace("attrs: {additionalProperties: false}", "attrs: {a: {b: 1}}"), r"t\.yaml: "),
    (TREE.replace("kind: my.class", "kinds: my.class"), r"t\.yaml: node 'Payment'"),
])
def test_bad_tree_files_name_the_file(tmp_path: Path, text: str, error: str) -> None:
    with pytest.raises(ValueError, match=error):
        _extract(IR(), _write(tmp_path, {"t.yaml": text}), "t.yaml")


def test_the_ir_schema_accepts_what_extract_writes(tmp_path: Path) -> None:
    jsonschema = pytest.importorskip("jsonschema")
    doc = Document.new(_extract(IR(), _write(tmp_path, {"t.yaml": TREE}), "t.yaml"))
    jsonschema.validate(yaml.safe_load(dump(doc, with_source=True, header={"ir": 1})), IR_SCHEMA)
