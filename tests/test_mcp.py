"""
test_mcp.py  -  The MCP server, through the SDK's in-process client (needs the ``mcp`` extra).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

pytest.importorskip("mcp", reason="the 'mcp' extra is not installed")

import anyio
import jsonschema
import yaml
from mcp import Client, StdioServerParameters

from specprism.cli import app
from specprism.mcp.server import create
from specprism.mcp.tools import TOOLS

ROOT = Path(__file__).parent.parent
V1, V2, KH = "examples/payments_v1.yaml", "examples/payments_v2.yaml", "examples/payments.knowhow.yaml"
PR = "tests/golden/mcp/pr_body.md"
ORDER_V1, ORDER_V2 = "tests/golden/mcp/order_v1.yaml", "tests/golden/mcp/order_v2.yaml"
PAIR = {"specs": [V1, V2]}
QUOTE = ("We replace the merged PaymentMethod object with a oneOf of CardPayment, BankTransfer and "
         "DigitalWallet, so that card and bank fields can no longer be sent together.")


@pytest.fixture(autouse=True)
def _in_repo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)


async def _session(server: Path | StdioServerParameters, run: Any) -> Any:
    async with Client(server if isinstance(server, StdioServerParameters) else create(server)) as client:
        return await run(client)


def session(run: Any, server: Path | StdioServerParameters = ROOT) -> Any:
    """Run *run(client)* against the server for a root, or a server command."""
    return anyio.run(_session, server, run)


def call(name: str, args: dict[str, Any], root: Path = ROOT) -> dict[str, Any]:
    """The tool's structured result; a tool error fails the test."""
    result = session(lambda c: c.call_tool(name, args), root)
    assert not result.is_error, result.content
    return result.structured_content


def error(name: str, args: dict[str, Any], root: Path = ROOT) -> str:
    result = session(lambda c: c.call_tool(name, args), root)
    assert result.is_error
    return result.content[0].text


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

def test_the_tools_are_listed_and_read_only() -> None:
    tools = session(lambda c: c.list_tools()).tools
    assert [t.name for t in tools] == list(TOOLS)
    for t in tools:
        a = t.annotations
        assert (a.read_only_hint, a.idempotent_hint, a.destructive_hint, a.open_world_hint) == (
            True, True, False, False), t.name
        assert t.description and t.output_schema
        assert "export" not in t.input_schema.get("properties", {}), t.name   # never runs commands


def test_check_counts_match_the_cli_and_pages_cover_every_finding() -> None:
    cli = json.loads(CliRunner().invoke(app, ["check", V1, V2, "-f", "json"]).stdout)
    out = call("check", PAIR)
    assert (out["verdict"], out["exit_code"], out["counts"]) == ("fail", 1, cli["summary"])
    everything = [f for f in cli["findings"] if f["status"] == "unexplained"]
    assert out["total"] == len(everything) and out["findings"] == everything and out["next_offset"] is None

    seen, offset = [], 0
    while offset is not None:
        page = call("check", {**PAIR, "limit": 5, "offset": offset})
        seen += page["findings"]
        offset = page["next_offset"]
    assert seen == everything

    explained = call("check", {**PAIR, "knowhow": [KH], "status": ["explained"], "severity": ["breaking"]})
    assert explained["verdict"] == "pass" and explained["total"] == cli["summary"]["breaking"]["unexplained"]
    assert all(f["severity"] == "breaking" and f["knowhow"] for f in explained["findings"])
    prefixed = call("check", {**PAIR, "selector_prefix": "api:schemas/Payment/"})
    assert prefixed["total"] and all(f["selector"].startswith("api:schemas/Payment/") for f in prefixed["findings"])


def test_diff_pages_changes() -> None:
    out = call("diff", {**PAIR, "limit": 4})
    assert out["total"] == len(call("check", {**PAIR, "status": ["unexplained", "explained", "suppressed"]})
                               ["findings"]) and len(out["changes"]) == 4 and out["next_offset"] == 4
    assert "status" not in out["changes"][0] and "source_a" not in out["changes"][0]


def test_show_a_selector_from_check_also_through_a_ref() -> None:
    sel = call("check", PAIR)["findings"][1]["selector"]
    node = call("show", {"selector": sel, "spec": V2})
    assert node["selector"] == sel and node["kind"] and yaml.safe_load(node["yaml"])

    through = call("check", {"specs": [ORDER_V1, ORDER_V2]})["findings"]
    sel = next(f["selector"] for f in through if f["selector"].endswith("/cvc"))
    assert sel == "api:schemas/Order/properties/payment/properties/cvc"
    assert call("show", {"selector": sel, "spec": ORDER_V2})["attrs"] == {"type": "string"}


def test_show_cuts_at_depth_and_list_nodes_pages() -> None:
    shallow = yaml.safe_load(call("show", {"selector": "api:schemas/Payment", "spec": V2, "depth": 0})["yaml"])
    assert shallow["Payment"]["children"] == ["properties"]
    found = call("list_nodes", {"pattern": "api:schemas/*", "spec": V2, "limit": 2})
    assert found["total"] > 2 and found["nodes"][0] == {"selector": "api:schemas/BankTransfer",
                                                        "kind": "openapi.schema"}


def test_errors_are_the_cli_messages() -> None:
    assert error("show", {"selector": "api:schemas/Nope", "spec": V2}).endswith("api:schemas/Nope: no such node")
    assert "two spec files" in error("diff", {"specs": [V1]})


# ---------------------------------------------------------------------------
# validate_knowhow
# ---------------------------------------------------------------------------

def _entry(**kw: Any) -> dict[str, Any]:
    return {"id": "pm-oneof", "kind": "known_change", "match": "api:schemas/PaymentMethod",
            "reason": "Merged object replaced by oneOf.", "scope": "new", "refs": ["pr"],
            "provenance": {"source": "ai-draft", "model": "m", "quote": QUOTE}} | kw


def validate(*entries: dict[str, Any], **args: Any) -> list[dict[str, Any]]:
    return call("validate_knowhow", {**PAIR, "entries": yaml.safe_dump(list(entries)),
                                     "texts": {"pr": PR}, **args})["entries"]


def test_a_good_entry_is_valid_and_says_what_it_explains() -> None:
    [ok] = validate(_entry())
    assert ok["valid"] and ok["errors"] == [] and ok["quote_found_in"] == ["pr"]
    assert ok["explains"][0] == "api:schemas/PaymentMethod" and ok["explains_total"] == len(ok["explains"]) == 3
    assert ok["lint"] == ["warning: AI draft without reviewed_by"]
    [note] = validate({"id": "n", "kind": "note", "match": "api:schemas/Payment/**", "text": "t"})
    assert note["valid"] and note["explains_total"] > 1
    out = call("validate_knowhow", {**PAIR, "entries": f"version: 3\nentries: [{json.dumps(_entry())}]"})
    assert not out["valid"] and "pass the texts" in out["entries"][0]["errors"][0]


def test_bad_entries_are_flagged() -> None:
    nothing, quote, taken, broken, twice = validate(
        _entry(id="nothing", match="api:schemas/Refund"),
        _entry(id="quote", provenance={"source": "ai-draft", "quote": "We also fixed the money type."}),
        _entry(id="payment-method-oneof"),
        _entry(id="broken", match="api:"),
        _entry(id="nothing"),
    )
    assert "explains or annotates none of the changes between A and B" in nothing["errors"]
    assert "warning: api:schemas/Refund matches no node" in nothing["lint"]
    assert quote["errors"] == ["provenance.quote is in none of the given texts"]
    assert taken["errors"] == []                                    # no know-how given
    [taken] = validate(_entry(id="payment-method-oneof"), knowhow=[KH])
    assert taken["errors"] == ["id taken by an existing entry"]
    assert not broken["valid"] and broken["errors"][0].startswith("known_change.match")
    assert twice["errors"][-1] == "duplicate id among the proposed entries"


def test_expect_entries_are_checked_against_head() -> None:
    holds, fails = validate({"id": "e1", "kind": "expect", "selector": "api:schemas/Payment"},
                            {"id": "e2", "kind": "expect", "selector": "api:schemas/Nope"})
    assert holds["valid"] and fails["errors"] == ["e2: expected api:schemas/Nope to exist"]


# ---------------------------------------------------------------------------
# Know-how and rule files
# ---------------------------------------------------------------------------

def test_lint_and_stale_knowhow() -> None:
    assert call("lint_knowhow", {"paths": [KH], **PAIR}) == {"warnings": [], "ok": True, "issues": []}
    stale = call("stale_knowhow", {"specs": [V1, V1], "paths": [KH]})["entries"]
    assert {"id": "amount-minimum", "match": "api:schemas/Money/properties/amount"} in stale


RULE = """\
version: 1
rules:
  - id: models
    group: models
    match: {node: class, bases_any: [pydantic.BaseModel]}
"""


def test_rules_inline_or_by_path() -> None:
    code = ROOT / "examples/spec-and-code"
    out = call("test_rules", {"rules": RULE}, code)
    assert out["matches"] == {"models": out["total"]} and out["total"] > 1
    payment = next(h for h in out["hits"] if h["name"] == "app.models.Payment")
    assert payment["group"] == "models" and payment["where"].startswith("src/app/models.py:")
    assert call("test_rules", {"rules": "{rules: [{id: m, group: g, match: {node: class}}]}"}, code)["total"]
    assert call("test_rules", {"rules": "preset:pydantic"}, code)["total"] == out["total"]
    assert call("lint_rules", {"rules": RULE}, code)["ok"]
    bad = call("lint_rules", {"rules": RULE.replace("class", "klass")}, code)
    assert not bad["ok"] and bad["issues"][0]["message"].startswith("rules: ")
    assert error("lint_rules", {"rules": "nope.yaml"}, code).endswith("rule file 'nope.yaml' not found")


# ---------------------------------------------------------------------------
# Safety
# ---------------------------------------------------------------------------

def test_paths_must_stay_inside_the_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (tmp_path / "secret.yaml").write_text((ROOT / V1).read_text())
    (root / "link.yaml").symlink_to(tmp_path / "secret.yaml")
    monkeypatch.chdir(root)
    for args in ({"specs": ["../secret.yaml", "../secret.yaml"]}, {"specs": ["/etc/passwd", "/etc/passwd"]},
                 {"specs": ["link.yaml", "link.yaml"]}, {"base": "..", "config": "specprism.yaml"}):
        assert "outside the project root" in error("diff", args, root), args
    assert "outside the project root" in error("validate_knowhow", {
        "specs": [str(ROOT / V1)], "entries": "[]"}, root)
    assert "outside the project root" in error("lint_rules", {"rules": "../secret.yaml"}, root)


def test_the_cli_runs_the_server_over_stdio() -> None:
    params = StdioServerParameters(command=sys.executable, args=[
        "-c", "from specprism.cli import main; main()", "mcp", "--root", "examples"])
    out = session(lambda c: c.call_tool("check", {"specs": ["payments_v1.yaml", "payments_v2.yaml"],
                                                  "knowhow": ["payments.knowhow.yaml"]}), params)
    assert out.structured_content["verdict"] == "pass"


# ---------------------------------------------------------------------------
# Resources, prompts, docs
# ---------------------------------------------------------------------------

def _resource(uri: str, root: Path = ROOT) -> str:
    return session(lambda c: c.read_resource(uri), root).contents[0].text


def test_schemas_validate_real_files() -> None:
    for name, path in (("knowhow", KH), ("rules", "src/specprism/presets/pydantic.rules.yaml"),
                       ("policy", "src/specprism/policies/openapi.yaml")):
        schema = json.loads(_resource(f"specprism://schema/{name}"))
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.validate(yaml.safe_load((ROOT / path).read_text()), schema)
    assert "~1" in _resource("specprism://docs/selectors")
    assert "additionalProperties" in _resource("specprism://docs/vocabulary")
    assert json.loads(_resource("specprism://schema/ir"))["required"] == ["$specprism"]
    project = yaml.safe_load(_resource("specprism://project", ROOT / "examples/spec-and-code"))
    assert project["knowhow"] == "links.knowhow.yaml" and project["sources"][1]["rules"] == ["preset:pydantic"]


def test_prompts_render_their_arguments() -> None:
    prompts = {p.name: p for p in session(lambda c: c.list_prompts()).prompts}
    assert set(prompts) == {"explain_changes", "write_rule", "review_pr"}
    text = session(lambda c: c.get_prompt("explain_changes", {"base": "origin/main", "texts": PR}))
    body = text.messages[0].content.text
    assert "base `origin/main`" in body and PR in body and "validate_knowhow" in body and "ai-draft" in body
    rule = session(lambda c: c.get_prompt("write_rule", {"example": "src/a.py:A", "description": "commands"}))
    assert "src/a.py:A" in rule.messages[0].content.text


def test_the_docs_list_the_tools_as_the_server_describes_them() -> None:
    tools = session(lambda c: c.list_tools()).tools
    page = (ROOT / "docs/mcp.md").read_text()
    section = page[page.index("## Tools"):page.index("## Resources")]
    rows = re.findall(r"^\| `(\w+)` \| (.+) \|$", section, re.M)
    assert rows == [(t.name, " ".join(t.description.split())) for t in tools]
