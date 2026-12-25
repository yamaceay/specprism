"""
test_service.py  -  The typed API the CLI and the MCP server share.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from specprism import service
from specprism.cli import app
from specprism.core.report import summary

ROOT = Path(__file__).parent.parent
EX = ROOT / "examples"
V1, V2, KH = EX / "payments_v1.yaml", EX / "payments_v2.yaml", EX / "payments.knowhow.yaml"

ORDER_V1, ORDER_V2 = ROOT / "tests/golden/mcp/order_v1.yaml", ROOT / "tests/golden/mcp/order_v2.yaml"


def test_evaluate_matches_the_cli_json() -> None:
    j = service.evaluate([V1, V2], knowhow=[KH], check=True)
    cli = json.loads(CliRunner().invoke(app, ["check", str(V1), str(V2), "--knowhow", str(KH), "-f", "json"]).stdout)
    assert summary(j.verdict) == cli["summary"] and j.verdict.ok is cli["ok"] is True
    assert j.labels == (str(V1), str(V2)) and {e.id for e in j.knowhow.entries} >= {"status-renamed"}


def test_diff_is_the_structural_diff_only() -> None:
    changes = service.diff([V1, V2])
    assert len(changes) == len(service.evaluate([V1, V2]).verdict.findings)
    assert ("removed", "api:schemas/Payment/properties/status") in {(c.op, c.selector) for c in changes}
    with pytest.raises(ValueError, match="two spec files"):
        service.diff([V1])


def test_extract_and_show() -> None:
    doc, header = service.extract(V2)
    assert doc.get("api:schemas/Payment") is not None and set(header) == {"ir", "fingerprint"}
    assert service.show("api:schemas/Payment", V2).kind == "openapi.schema"
    with pytest.raises(ValueError, match="no such node"):
        service.show("api:schemas/Nope", V2)


def test_knowhow_lint_and_stale() -> None:
    assert service.lint_knowhow([KH], [V1, V2]) == []
    assert service.stale_knowhow([V1, V2], paths=[KH]) == []
    assert [e.id for e in service.stale_knowhow([V1, V1], paths=[KH])] == [
        "payment-method-oneof", "payment-status-values", "amount-minimum", "failure-reason"]


def test_rules_lint_and_hits() -> None:
    code = EX / "spec-and-code"
    assert service.lint_rules(["preset:pydantic"], code) == []
    [issue] = service.lint_rules(["missing.yaml"], code)
    assert (issue.level, issue.message) == ("error", "rule file 'missing.yaml' not found")
    inline = "rules:\n  - {id: models, group: models, match: {node: class, bases_any: [pydantic.BaseModel]}}\n"
    assert {h.node.name for h in service.rule_hits([inline], code)} >= {"app.models.Payment"}
    [issue] = service.lint_rules(["rules: [{id: x}]\n"], code)
    assert issue.message.startswith("rules: ") and "group" in issue.message


def test_a_selector_through_a_ref_round_trips(tmp_path: Path) -> None:
    """A selector from check output can be shown, and a known_change on it lints clean."""
    a, b = ORDER_V1, ORDER_V2
    sel = "api:schemas/Order/properties/payment/properties/cvc"
    assert sel in {f.change.selector for f in service.evaluate([a, b], check=True).verdict.findings}
    assert service.show(sel, b).attrs["type"] == "string"
    kh = tmp_path / "x.knowhow.yaml"
    kh.write_text(f"version: 3\nentries:\n  - {{id: cvc, kind: known_change, match: '{sel}', reason: r}}\n")
    assert service.lint_knowhow([kh], [a, b]) == []
    assert service.evaluate([a, b], knowhow=[kh], check=True).verdict.findings[-1].status == "explained"
