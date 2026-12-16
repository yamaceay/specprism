"""
test_knowhow.py  -  Know-how v3: matching per kind, lint, stale, v2 migration.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from specprism.core.diff import Change
from specprism.core.ir import Document, Node
from specprism.core.knowhow import Knowhow, explain, lint, migrate, stale, violations
from specprism.core.serialize import dump_obj
from specprism.extractors.openapi import extract_file

ROOT = Path(__file__).parent.parent
MIGRATE = Path(__file__).parent / "golden" / "knowhow_migrate"


def _kh(*entries: dict[str, Any]) -> Knowhow:
    return Knowhow.model_validate({"version": 3, "entries": list(entries)})


def _doc(version: str = "1", **children: Node) -> Document:
    return Document.new(Node(kind="openapi.api", name="api", attrs={"info.version": version},
                             children=children))


A, B = _doc("1.0.0"), _doc("2.0.0")


def _status(change: Change, kh: Knowhow) -> str:
    return explain(change, kh, A, B).status


ADDED = Change(op="added", selector="api:schemas/X/properties/new", kind="openapi.property")
REMOVED = Change(op="removed", selector="api:schemas/X/properties/old", kind="openapi.property")
MODIFIED = Change(op="modified", selector="api:schemas/X", kind="openapi.schema", attr="type",
                  old="object", new="string")
RENAMED = Change(op="renamed", selector="api:schemas/X/properties/new", kind="openapi.property",
                 old="api:schemas/X/properties/old", new="api:schemas/X/properties/new")


# ---------------------------------------------------------------------------
# Matching: one explained, suppressed and unexplained case per kind (§12)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("entry, change, expected", [
    # known_change: own selector, ancestor, ops filter, versions filter
    ({"kind": "known_change", "match": "api:schemas/X", "reason": "r"}, MODIFIED, "explained"),
    ({"kind": "known_change", "match": "api:schemas/X", "reason": "r"}, ADDED, "explained"),
    ({"kind": "known_change", "match": "api:schemas/Y", "reason": "r"}, ADDED, "unexplained"),
    ({"kind": "known_change", "match": "api:schemas/X", "ops": ["removed"], "reason": "r"},
     ADDED, "unexplained"),
    ({"kind": "known_change", "match": "api:**", "versions": {"from": "1.0.0", "to": "2.0.0"},
      "reason": "r"}, ADDED, "explained"),
    ({"kind": "known_change", "match": "api:**", "versions": {"to": "3.0.0"}, "reason": "r"},
     ADDED, "unexplained"),
    ({"kind": "known_change", "match": "api:schemas/X/properties/old", "reason": "r"},
     RENAMED, "explained"),
    # suppress
    ({"kind": "suppress", "match": "api:schemas/*", "reason": "r"}, MODIFIED, "suppressed"),
    ({"kind": "suppress", "match": "api:endpoints/**", "reason": "r"}, MODIFIED, "unexplained"),
    # equivalence: removed under a, added under b, renamed a -> b
    ({"kind": "equivalence", "a": "api:schemas/X/properties/old",
      "b": "api:schemas/X/properties/new"}, REMOVED, "explained"),
    ({"kind": "equivalence", "a": "api:schemas/X/properties/old",
      "b": "api:schemas/X/properties/new"}, ADDED, "explained"),
    ({"kind": "equivalence", "a": "api:schemas/X/properties/old",
      "b": "api:schemas/X/properties/new"}, RENAMED, "explained"),
    ({"kind": "equivalence", "a": "api:schemas/X/properties/new",
      "b": "api:schemas/X/properties/old"}, ADDED, "unexplained"),
    ({"kind": "equivalence", "a": "api:schemas/X", "b": "api:schemas/X"}, MODIFIED, "unexplained"),
    # note never explains
    ({"kind": "note", "match": "api:**", "text": "t"}, MODIFIED, "unexplained"),
])
def test_status(entry: dict[str, Any], change: Change, expected: str) -> None:
    assert _status(change, _kh({"id": "e", **entry})) == expected


def test_suppress_wins_and_entries_are_ordered_by_specificity() -> None:
    kh = _kh({"id": "broad", "kind": "known_change", "match": "api:**", "reason": "b"},
             {"id": "narrow", "kind": "known_change", "match": "api:schemas/X", "reason": "n"},
             {"id": "note", "kind": "note", "match": "api:schemas/X", "text": "t"})
    ex = explain(MODIFIED, kh, A, B)
    assert [e.id for e in ex.by] == ["narrow", "broad"] and [n.id for n in ex.notes] == ["note"]

    kh.entries += _kh({"id": "s", "kind": "suppress", "match": "api:schemas/X", "reason": "s"}).entries
    ex = explain(MODIFIED, kh, A, B)
    assert ex.status == "suppressed" and [e.id for e in ex.by] == ["s"]


def test_expect() -> None:
    b = _doc(health=Node(kind="openapi.group", name="health"))
    kh = _kh({"id": "has", "kind": "expect", "selector": "api:health"},
             {"id": "gone", "kind": "expect", "selector": "api:legacy", "exists": False},
             {"id": "missing", "kind": "expect", "selector": "api:nope", "reason": "needed"})
    assert violations(kh, b) == ["missing: expected api:nope to exist (needed)"]
    via = _doc(T=Node(kind="s", name="T", children={"x": Node(kind="s", name="x")}),
               use=Node(kind="s", name="use", attrs={"ref": "api:T"}))
    assert violations(_kh({"id": "ref", "kind": "expect", "selector": "api:use/x"}), via) == []


@pytest.mark.parametrize("bad", [
    {"id": "x", "kind": "known_change", "match": "api:a//b", "reason": "r"},
    {"id": "x", "kind": "known_change", "match": "api:a", "reason": "r", "typo": 1},
    {"id": "x", "kind": "known_change", "match": "api:a"},
    {"id": "x", "kind": "expect", "selector": "api:"},
    {"id": "", "kind": "note", "match": "**", "text": "t"},
    {"id": "x", "kind": "mystery"},
])
def test_invalid_entries_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        _kh(bad)


def test_load_merges_a_directory(tmp_path: Path) -> None:
    for i in (1, 2):
        (tmp_path / f"{i}.knowhow.yaml").write_text(yaml.safe_dump(
            {"version": 3, "entries": [{"id": f"e{i}", "kind": "note", "match": "**", "text": "t"}]}))
    (tmp_path / "ignored.yaml").write_text("not: know-how")
    assert [e.id for e in Knowhow.load(tmp_path).entries] == ["e1", "e2"]
    (tmp_path / "3.knowhow.yaml").write_text("version: 2\n")
    with pytest.raises(ValueError, match="3.knowhow.yaml"):
        Knowhow.load(tmp_path)


# ---------------------------------------------------------------------------
# Hygiene
# ---------------------------------------------------------------------------

def test_lint() -> None:
    kh = _kh({"id": "a", "kind": "note", "match": "api:missing", "text": "t"},
             {"id": "a", "kind": "note", "match": "api:*", "text": "t"},
             {"id": "ai", "kind": "note", "match": "api", "text": "t",
              "provenance": {"source": "ai-draft", "model": "m"}})
    assert [str(i) for i in lint(kh, [A])] == [
        "warning: a: api:missing matches no node",
        "error: a: duplicate id",
        "warning: ai: AI draft without reviewed_by",
    ]
    assert [i.level for i in lint(kh, [A], ci=True)][-1] == "error"


def test_stale() -> None:
    kh = _kh({"id": "used", "kind": "known_change", "match": "api:schemas/X", "reason": "r"},
             {"id": "unused", "kind": "known_change", "match": "api:schemas/Y", "reason": "r"})
    assert [e.id for e in stale(kh, [MODIFIED], A, B)] == ["unused"]


# ---------------------------------------------------------------------------
# Migration v2 -> v3
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["payments", "catalog"])
def test_migrate_examples(name: str, update_golden: bool) -> None:
    a, b = (extract_file(ROOT / f"examples/{name}_v{i}.yaml") for i in (1, 2))
    old = yaml.safe_load((MIGRATE / f"{name}.v2.yaml").read_text(encoding="utf-8"))
    result = migrate(old, a, b)
    assert result.warnings == []
    path = MIGRATE / f"{name}.v3.yaml"
    if update_golden:
        path.write_text(dump_obj(result.data), encoding="utf-8")
    assert dump_obj(result.data) == path.read_text(encoding="utf-8")
    assert not [i for i in lint(Knowhow.model_validate(result.data), [a, b]) if i.level == "error"]


def test_migrate_without_specs_uses_patterns_for_variants() -> None:
    result = migrate({"version": 2, "annotations": [
        {"kind": "suppress", "path": "schemas.U.variants[1].properties.x", "reason": "r"},
        {"kind": "known_change", "path": "endpoints./v1.0/pay.post.responses.201", "reason": "r"},
    ]})
    assert [e["match"] for e in result.data["entries"]] == [
        "api:schemas/U/*/*/properties/x",
        "api:endpoints/POST ~1v1.0~1pay/responses/201/content/application~1json/schema",
    ]
    assert len(result.warnings) == 2
