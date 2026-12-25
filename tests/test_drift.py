"""
test_drift.py  -  Cross-source equivalence: type map, drift findings, policy, report, CLI.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from specprism.cli import app
from specprism.core.compare import DiffConfig
from specprism.core.config import Project
from specprism.core.diff import Change
from specprism.core.gitio import files_at
from specprism.core.ir import Document, Node
from specprism.core.knowhow import Knowhow, drift, explain, lint
from specprism.core.policy import Policy, judge
from specprism.core.report import render
from specprism.core.typemap import TypeMap
from specprism.extractors import build

PROJECT = Path(__file__).parent.parent / "examples" / "spec-and-code"
runner = CliRunner()


def _kh(*entries: dict[str, Any]) -> Knowhow:
    return Knowhow.model_validate({"version": 3, "entries": list(entries)})


def _node(kind: str = "k", name: str = "n", **attrs: Any) -> Node:
    return Node(kind=kind, name=name, attrs=attrs)


# ---------------------------------------------------------------------------
# Type map
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("a, b, strict, standard, lenient", [
    ({"type": "integer"}, {"type": "integer"}, True, True, True),
    ({"type": "integer", "format": "int64"}, {"type": "int"}, False, True, True),
    ({"type": "string", "format": "decimal"}, {"type": "Decimal"}, False, True, True),
    ({"type": "string", "format": "decimal"}, {"type": "str"}, False, False, True),
    ({"type": "string", "format": "uuid"}, {"type": "str"}, False, False, True),
    ({"type": "integer"}, {"type": "Decimal"}, False, False, False),
    ({"type": "string", "nullable": True}, {"type": "Optional[str]"}, False, True, True),
    ({"type": "string", "nullable": True}, {"type": "Union[str, None]"}, False, True, True),
    ({"type": "string"}, {"type": "str | None"}, False, False, True),
    ({"type": "array"}, {"type": "list[str]"}, False, True, True),
    ({"type": "string", "format": "date-time"}, {"type": "datetime.datetime"}, False, True, True),
    ({"type": ["integer", "string"]}, {"type": "int | str"}, False, True, True),
    ({"type": ["integer", "string"]}, {"type": "int"}, False, False, False),
    ({"ref": "api:schemas/Money"}, {"type": 'Annotated["Money", Field(gt=0)]'}, False, True, True),
    ({"ref": "api:schemas/Money"}, {"type": "Money"}, True, True, True),
    ({}, {}, True, True, True),
    ({}, {"type": "Any"}, False, False, False),
])
def test_type_map_profiles(a: dict[str, Any], b: dict[str, Any],
                           strict: bool, standard: bool, lenient: bool) -> None:
    na, nb = _node(**a), _node(**b)
    for profile, expected in (("strict", strict), ("standard", standard), ("lenient", lenient)):
        assert TypeMap(profile=profile).same(na, nb) is expected, profile
        assert TypeMap(profile=profile).same(nb, na) is expected, profile   # symmetric


def test_type_map_pairs() -> None:
    a, b = _node(type="string", format="uuid"), _node(type="UUID4")
    assert not TypeMap().same(a, b)
    assert TypeMap(pairs={"string/uuid": "UUID4"}).same(a, b)
    assert TypeMap(profile="strict", pairs={"integer": ["int", "PositiveInt"]}).same(
        _node(type="integer"), _node(type="PositiveInt"))
    assert str(TypeMap().spelling(_node(type="Optional[int]"))) == "int | null"


# ---------------------------------------------------------------------------
# drift()
# ---------------------------------------------------------------------------

def _doc() -> Document:
    def group(kind: str, name: str, *members: Node) -> Node:
        return Node(kind=kind, name=name, children={m.name: m for m in members})

    api = Node(kind="openapi.api", name="api", children={"schemas": group("openapi.group", "schemas", Node(
        kind="openapi.schema", name="Payment", attrs={"type": "object"}, children={"properties": group(
            "openapi.group", "properties",
            _node("openapi.property", "amount", type="integer", required=True),
            _node("openapi.property", "currency", type="string"),
            _node("openapi.property", "legacy", type="string"),
        )}))})
    code = Node(kind="py.namespace", name="code", children={"models": group("py.group", "models", Node(
        kind="py.class", name="Payment", children={"fields": group(
            "py.group", "fields",
            _node("py.field", "amount", type="int", required=True),
            _node("py.field", "currency", type="str", required=True),
            _node("py.field", "extra", type="str"),
        )}))})
    return Document.new(api, code)


LINK = {"id": "link", "kind": "equivalence", "a": "api:schemas/Payment", "b": "code:models/Payment",
        "map": {"fields": "properties"}, "compare": ["type", "required"]}


def _brief(changes: list[Change]) -> list[tuple[str, str, str | None]]:
    assert all(c.drift == "link" for c in changes)
    return [(c.op, c.selector, c.attr) for c in changes]


def test_drift_pairs_members_and_reports_one_sided_ones() -> None:
    assert _brief(drift(_kh(LINK), _doc())) == [
        ("modified", "code:models/Payment/fields/currency", "required"),
        ("added", "code:models/Payment/fields/extra", None),
        ("removed", "api:schemas/Payment/properties/legacy", None),
    ]


def test_drift_absent_attr_reads_as_false_and_follows_diff_comparators() -> None:
    doc = _doc()
    doc.get("api:schemas/Payment/properties/currency").attrs["required"] = False
    options = DiffConfig().ignoring("required").resolve()
    assert ("modified", "code:models/Payment/fields/currency", "required") in _brief(drift(_kh(LINK), doc))
    assert _brief(drift(_kh(LINK), doc, options))[0][0] == "added"
    doc.get("code:models/Payment/fields/currency").attrs.pop("required")
    assert all(c.attr != "required" for c in drift(_kh(LINK), doc))


def test_drift_without_map_compares_the_two_nodes() -> None:
    entry = {**LINK, "a": "api:schemas/Payment/properties/amount",
             "b": "code:models/Payment/fields/currency", "map": {}}
    change = drift(_kh(entry), _doc())[0]
    assert (change.attr, change.old, change.new) == ("type", "integer", "str")


def test_drift_missing_side_and_unchecked_entries() -> None:
    gone = {**LINK, "b": "code:models/Gone"}
    assert _brief(drift(_kh(gone), _doc())) == [("removed", "api:schemas/Payment", None)]
    assert drift(_kh({**gone, "a": "api:schemas/Gone"}), _doc()) == []
    assert drift(_kh({k: v for k, v in LINK.items() if k not in ("map", "compare")}), _doc()) == []


def test_drift_entries_need_literal_selectors_and_valid_paths() -> None:
    with pytest.raises(ValueError, match=r"take no '\*'"):
        _kh({**LINK, "a": "api:schemas/*"})
    with pytest.raises(ValueError, match="a captures"):
        _kh({**LINK, "a": "api:schemas/{name}"})
    with pytest.raises(ValueError, match="need map or compare"):
        _kh({**LINK, "map": {}, "compare": [], "pair_by": ["alias"]})
    with pytest.raises(ValueError, match="invalid escape"):
        _kh({**LINK, "map": {"fields": "prop~3"}})
    _kh({**LINK, "a": "api:schemas/*", "map": {}, "compare": []})        # a plain rename link


def test_lint_reports_mapped_groups_that_resolve_nowhere() -> None:
    issues = lint(_kh({**LINK, "map": {"fields": "props"}}), [_doc()])
    assert [i.message for i in issues] == ["api:schemas/Payment/props matches no node"]


# ---------------------------------------------------------------------------
# Know-how, policy and report on drift findings
# ---------------------------------------------------------------------------

def test_equivalence_never_explains_drift_and_drift_checks_explain_nothing() -> None:
    doc = _doc()
    added = next(c for c in drift(_kh(LINK), doc) if c.op == "added")
    rename = {"id": "r", "kind": "equivalence", "a": "api:**", "b": "code:**"}
    assert explain(added, _kh(LINK, rename), doc, doc).status == "unexplained"
    diff_added = added.model_copy(update={"drift": None})
    assert explain(diff_added, _kh(LINK), doc, doc).status == "unexplained"
    assert explain(diff_added, _kh(rename), doc, doc).status == "explained"
    hush = {"id": "x", "kind": "suppress", "match": "code:models/*/fields/extra", "reason": "internal"}
    assert explain(added, _kh(LINK, hush), doc, doc).status == "suppressed"


def test_policy_drift_severity_and_drift_rules() -> None:
    doc = _doc()
    changes = drift(_kh(LINK), doc)
    severities = lambda policy: [policy.severity(c, doc, doc) for c in changes]  # noqa: E731
    assert severities(Policy()) == ["breaking"] * 3
    # built-in pyrules rules (removed -> breaking, ...) do not apply to drift findings
    assert severities(Policy(drift_severity="warning")) == ["warning"] * 3
    policy = Policy.model_validate({"drift_severity": "warning", "rules": [
        {"match": "code:**", "when": {"drift": True, "op": "added"}, "severity": "info"},
        {"match": "**", "when": {"op": "added"}, "severity": "breaking"},     # diff changes only
    ]})
    assert severities(policy) == ["warning", "info", "warning"]


def test_report_labels_drift() -> None:
    doc = _doc()
    verdict = judge(drift(_kh(LINK), doc), doc, doc, _kh(LINK))
    md = render("md", verdict, doc, doc)
    assert "**drift** `code:models/Payment/fields/extra` · no counterpart" in md
    assert "<sub>drift check: link</sub>" in md
    assert '"ruleId": "drift"' in render("sarif", verdict, doc, doc)


# ---------------------------------------------------------------------------
# The fixture: OpenAPI + Pydantic, one deliberate mismatch -> one finding
# ---------------------------------------------------------------------------

def test_fixture_has_exactly_one_drift_finding() -> None:
    project = Project.load(PROJECT / "specprism.yaml")
    doc = build(project, files_at(project.root, None))
    knowhow = Knowhow.load(PROJECT / "links.knowhow.yaml")      # type_map.yaml read next to it
    [change] = drift(knowhow, doc)
    assert change.model_dump(exclude_none=True, exclude={"source_a", "source_b"}) == {
        "op": "modified", "selector": "code:models/app.models.Payment/fields/amount", "kind": "py.field",
        "attr": "type", "old": "integer", "new": "Decimal", "drift": "payment-model"}
    assert change.source_b is not None and change.source_b.file == "src/app/models.py"
    assert not lint(knowhow, [doc])


def test_fixture_exported_route_has_the_same_one_drift(tmp_path: Path) -> None:
    project = Project.load(PROJECT / "specprism.exported.yaml")
    doc = build(project, files_at(project.root, None))
    [change] = drift(Knowhow.load(PROJECT / "exported.knowhow.yaml"), doc)
    assert (change.selector, change.attr, change.old, change.new) == (
        "impl:schemas/Payment/properties/amount", "type", "integer", "number | string")
    script = (PROJECT / "export_models.py").read_text().replace('"build/models.schema.json"', repr(str(tmp_path / "x")))
    subprocess.run([sys.executable, "-c", script], cwd=PROJECT, check=True)     # the committed export is current
    assert (tmp_path / "x").read_text() == (PROJECT / "build/models.schema.json").read_text()


def test_check_cli_single_revision(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(PROJECT)
    result = runner.invoke(app, ["check"])
    assert result.exit_code == 1, result.output
    assert "**drift** `code:models/app.models.Payment/fields/amount` · type: `integer` → `Decimal`" in result.stdout
    policy = tmp_path / "policy.yaml"
    policy.write_text("drift_severity: warning\n", encoding="utf-8")
    assert runner.invoke(app, ["check", "--policy", str(policy)]).exit_code == 0
    assert runner.invoke(app, ["check", "--base", ".", "-f", "changes"]).exit_code == 1
    assert runner.invoke(app, ["diff", "--base", ".", "--exit-code"]).exit_code == 0   # diff: no drift
    text = runner.invoke(app, ["check", "-f", "text"]).stdout
    assert text == ("drift payment-model: code:models/app.models.Payment/fields/amount "
                    "type: integer -> Decimal (unexplained breaking)\n")


# ---------------------------------------------------------------------------
# Element types, alias pairing, links with captures
# ---------------------------------------------------------------------------

def _schema(children: dict[str, Node] | None = None, name: str = "s", **attrs: Any) -> Node:
    return Node(kind="openapi.schema", name=name, attrs=attrs, children=children or {})


def _variants(*refs: str) -> dict[str, Node]:
    return {"oneOf": Node(kind="openapi.group", name="oneOf", children={
        r: Node(kind="openapi.schema", name=r, attrs={"ref": f"api:schemas/{r}"}) for r in refs})}


STRINGS = {"items": _schema(name="items", type="string")}
NULLABLE_STRINGS = {"items": _schema(name="items", type="string", nullable=True)}
INTEGER_VALUES = {"additionalProperties": _schema(name="additionalProperties", type="integer")}


@pytest.mark.parametrize("a, b, strict, standard, lenient", [
    (_schema(STRINGS, type="array"), "list[str]", False, True, True),
    (_schema(STRINGS, type="array"), "List[str]", False, True, True),
    (_schema(STRINGS, type="array"), "list[int]", False, False, True),
    (_schema(STRINGS, type="array"), "list", False, True, True),
    (_schema(NULLABLE_STRINGS, type="array"), "list[Optional[str]]", False, True, True),
    (_schema(NULLABLE_STRINGS, type="array"), "list[str]", False, False, True),
    (_schema({"items": _schema(name="items", type="integer")}, type="array"), "tuple[int, ...]", False, True, True),
    (_schema({"items": _schema(name="items", type=["integer", "string"])}, type="array"), "tuple[int, str]",
     False, True, True),
    (_schema(INTEGER_VALUES, type="object"), "dict[str, int]", False, True, True),
    (_schema(INTEGER_VALUES, type="object"), "Mapping[str, str]", False, False, True),
    (_schema({"items": _schema(_variants("Card", "Iban"), name="items")}, type="array"), "list[Card | Iban]",
     False, True, True),
    (_schema(_variants("Card", "Iban")), "Union[Card, Iban]", False, True, True),
    (_schema(_variants("Card", "Iban")), "Card", False, False, False),
    (_schema(type="string", enum=["a"]), 'Literal["a"]', False, False, False),
])
def test_type_map_element_types(a: Node, b: str, strict: bool, standard: bool, lenient: bool) -> None:
    nb = _node(type=b)
    for profile, expected in (("strict", strict), ("standard", standard), ("lenient", lenient)):
        assert TypeMap(profile=profile).same(a, nb) is expected, profile
        assert TypeMap(profile=profile).same(nb, a) is expected, profile


def test_type_map_element_types_print_and_strict_needs_them_on_both_sides() -> None:
    tm = TypeMap(profile="strict", pairs={"array": "list", "string": "str"})
    assert tm.same(_schema(STRINGS, type="array"), _node(type="list[str]")) is False   # strict: as written
    assert str(TypeMap().spelling(_schema(INTEGER_VALUES, type="object"))) == "object[string, integer]"
    assert str(TypeMap().spelling(_node(type="Optional[dict[str, list[int]]]"))) == "dict[str, list[int]] | null"


def test_drift_pairs_members_by_alias() -> None:
    doc = _doc()
    fields = doc.get("code:models/Payment/fields")
    fields.children["legacy_text"] = _node("py.field", "legacy_text", type="str", alias="legacy")
    by_alias = {**LINK, "pair_by": ["alias"]}
    assert ("removed", "api:schemas/Payment/properties/legacy", None) in _brief(drift(_kh(LINK), doc))
    assert _brief(drift(_kh(by_alias), doc)) == [
        ("modified", "code:models/Payment/fields/currency", "required"),
        ("added", "code:models/Payment/fields/extra", None),
    ]
    fields.children["legacy_too"] = _node("py.field", "legacy_too", type="str", alias="legacy")
    with pytest.raises(ValueError, match="both pair as 'legacy'"):
        drift(_kh(by_alias), doc)


def _models_doc() -> Document:
    doc = _doc()
    doc.get("api:schemas").children["Refund"] = Node(kind="openapi.schema", name="Refund")
    models = doc.get("code:models")
    payment = models.children.pop("Payment")
    models.children["app.Payment"] = payment.model_copy(update={"name": "app.Payment"})
    models.children["app.Orphan"] = Node(kind="py.class", name="app.Orphan")
    return doc


PATTERN = {**LINK, "a": "api:schemas/{m}", "b": "code:models/app.{m}"}


def test_drift_links_by_captures() -> None:
    doc = _models_doc()
    assert [c.selector for c in drift(_kh(PATTERN), doc)] == [
        "code:models/app.Payment/fields/currency", "code:models/app.Payment/fields/extra",
        "api:schemas/Payment/properties/legacy"]
    required = drift(_kh({**PATTERN, "require": ["a", "b"]}), doc)
    assert [(c.op, c.selector) for c in required if "/fields/" not in c.selector
            and "/properties/" not in c.selector] == [
        ("added", "code:models/app.Orphan"), ("removed", "api:schemas/Refund")]     # by capture
    assert drift(_kh({**LINK, "require": []}), Document.new()) == []


def test_drift_links_with_literal_braces_and_repeated_captures() -> None:
    op = Node(kind="openapi.operation", name="GET /p/{id}", attrs={"summary": "x"})
    fn = Node(kind="py.function", name="get_p", attrs={"summary": "y"})
    doc = Document.new(Node(kind="openapi.api", name="api", children={"endpoints": Node(
        kind="openapi.group", name="endpoints", children={op.name: op})}),
        Node(kind="py.namespace", name="code", children={"handlers": Node(
            kind="py.group", name="handlers", children={"get_p": fn})}))
    entry = {"id": "ep", "kind": "equivalence", "a": "api:endpoints/GET ~1p~1{{id}}",
             "b": "code:handlers/get_p", "compare": ["summary"]}
    [change] = drift(_kh(entry), doc)
    assert (change.old, change.new) == ("x", "y")
    with pytest.raises(ValueError, match="a captures"):
        _kh({**entry, "a": "api:endpoints/GET ~1p~1{id}"})
    same = {**PATTERN, "a": "api:{g}/{m}", "b": "code:{g}/{m}"}           # both levels must agree
    assert drift(_kh(same), _models_doc()) == []


def test_lint_on_links() -> None:
    doc = _models_doc()
    assert not lint(_kh(PATTERN), [doc])
    issues = lint(_kh({**PATTERN, "b": "code:models/nope.{m}"}), [doc])
    assert [i.message for i in issues] == ["code:models/nope.{m} matches no node"]


# ---------------------------------------------------------------------------
# scope: new
# ---------------------------------------------------------------------------

def test_scope_new_entries_retire_once_in_the_base() -> None:
    kh = _kh({"id": "old", "kind": "suppress", "match": "**", "reason": "r", "scope": "new"},
             {"id": "kept", "kind": "suppress", "match": "**", "reason": "r"})
    assert [e.id for e in kh.active({"old", "kept"}).entries] == ["kept"]
    assert [e.id for e in kh.active({"other"}).entries] == ["old", "kept"]


# ---------------------------------------------------------------------------
# What attrs mean: defaults and refs
# ---------------------------------------------------------------------------

def _spec_and_export(status: dict[str, Any], **order: Any) -> Document:
    """``api:schemas/Order`` written by hand, ``impl:schemas/Order`` exported from code with a ``Status`` schema."""
    def ns(name: str, *schemas: Node) -> Node:
        return Node(kind="openapi.api", name=name, children={"schemas": Node(
            kind="openapi.group", name="schemas", children={s.name: s for s in schemas})})

    def order_(attrs: dict[str, Any], prop: dict[str, Any]) -> Node:
        return Node(kind="openapi.schema", name="Order", attrs={"type": "object", **attrs}, children={
            "properties": Node(kind="openapi.group", name="properties",
                               children={"status": _node("openapi.property", "status", **prop)})})

    return Document.new(ns("api", order_({}, {"type": "string", "enum": ["new", "paid", "void"]})),
                        ns("impl", order_(order, {"ref": "impl:schemas/Status"}),
                           _node("openapi.schema", "Status", **status)))


ORDER = {"id": "order", "kind": "equivalence", "a": "api:schemas/Order", "b": "impl:schemas/Order",
         "map": {"properties": "properties"}, "compare": ["type", "enum", "required"]}


def test_drift_reads_a_one_sided_ref_through_its_target() -> None:
    doc = _spec_and_export({"type": "string", "enum": ["new", "paid"]})
    [change] = drift(_kh(ORDER), doc)
    assert (change.selector, change.attr, change.old, change.new) == (
        "impl:schemas/Order/properties/status", "enum", ["new", "paid", "void"], ["new", "paid"])
    assert drift(_kh(ORDER), _spec_and_export({"type": "string", "enum": ["new", "paid", "void"]})) == []


def test_drift_type_of_a_ref_agrees_by_name_or_through_the_ref() -> None:
    doc = _spec_and_export({"type": "integer", "enum": ["new", "paid", "void"]})
    assert [(c.attr, c.old, c.new) for c in drift(_kh(ORDER), doc)] == [("type", "string", "Status")]
    doc.get("api:schemas/Order/properties/status").attrs = {"type": "Status"}       # names the type
    assert [c.attr for c in drift(_kh(ORDER), doc)] == ["enum"]                      # values still compared


def test_drift_ref_cycles_end() -> None:
    doc = _spec_and_export({"ref": "impl:schemas/Status"})
    assert {c.attr for c in drift(_kh(ORDER), doc)} == {"type", "enum"}


def test_drift_absent_attrs_mean_their_defaults() -> None:
    shape = {**ORDER, "id": "shape", "map": {}, "compare": ["additionalProperties", "minLength"]}
    status = {"type": "string", "enum": ["new", "paid", "void"]}
    [change] = drift(_kh(shape), _spec_and_export(status, additionalProperties=False))
    assert (change.attr, change.old, change.new) == ("additionalProperties", True, False)
    assert drift(_kh(shape), _spec_and_export(status, additionalProperties=True, minLength=0)) == []
