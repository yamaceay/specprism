"""
test_ai.py  -  AI drafting with a fake provider: what is sent, what is kept, the CLI.
"""

from __future__ import annotations

import json
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

pytest.importorskip("anthropic", reason="the 'ai' extra is not installed")

from specprism import ai
from specprism.ai import cli
from specprism.ai import knowhow as ai_knowhow
from specprism.ai import rules as ai_rules
from specprism.ai.anthropic import Anthropic
from specprism.ai.cli import app
from specprism.cli import app as core_app
from specprism.core.diff import diff
from specprism.core.gitio import files_at
from specprism.core.knowhow import Knowhow, explain, lint
from specprism.extractors.openapi import extract_file
from specprism.extractors.pyrules import corpus
from specprism.extractors.pyrules.model import RuleFile

ROOT = Path(__file__).parent.parent
V1, V2 = ROOT / "examples/payments_v1.yaml", ROOT / "examples/payments_v2.yaml"
PR = Path(__file__).parent / "golden/ai/pr_body.md"
DRIFT = Path(__file__).parent.parent / "examples/spec-and-code"
runner = CliRunner()


class Fake:
    """Answers with canned JSON and records what it was sent."""

    model = "fake-1"

    def __init__(self, *answers: dict[str, Any]) -> None:
        self.answers, self.calls = list(answers), []

    def complete(self, system: str, user: str, json_schema: dict[str, Any]) -> str:
        self.calls.append((system, user, json_schema))
        return json.dumps(self.answers.pop(0))


def _strict(schema: Any) -> bool:
    """Every object is closed and requires all its keys, as structured outputs need."""
    if isinstance(schema, dict):
        if schema.get("type") == "object" and (schema.get("additionalProperties") is not False
                                               or set(schema["required"]) != set(schema["properties"])):
            return False
        return all(_strict(v) for v in schema.values())
    return all(_strict(v) for v in schema) if isinstance(schema, list) else True


def test_schemas_suit_structured_outputs() -> None:
    assert _strict(ai_knowhow.SCHEMA) and _strict(ai_rules.SCHEMA)


def test_providers_and_the_command_group_are_entry_points() -> None:
    assert "anthropic" in {ep.name for ep in entry_points(group=ai.GROUP)}
    assert "ai" in {ep.name for ep in entry_points(group="specprism.cli")}
    with pytest.raises(ValueError, match="unknown provider"):
        ai.get("nope")


# ---------------------------------------------------------------------------
# knowhow draft
# ---------------------------------------------------------------------------

QUOTE = ("We replace the merged PaymentMethod object with a oneOf of CardPayment, BankTransfer and "
         "DigitalWallet, so that card and bank fields can no longer be sent together.")


def _raw(**kw: Any) -> dict[str, Any]:
    return {"kind": "known_change", "id": "x", "selector": "api:schemas/PaymentMethod", "other": None,
            "ops": [], "text": "Merged object replaced by oneOf.", "quote": QUOTE, "source": str(PR)} | kw


ANSWER = {"entries": [
    _raw(id="Payment Method oneOf"),
    _raw(id="rename", kind="equivalence", selector="api:schemas/Payment/properties/status",
         other="api:schemas/Payment/properties/state", text="Renamed.",
         quote="Payment.status is renamed to Payment.state to match the event stream."),
    _raw(id="taken"),                                                   # id clash -> taken-2
    _raw(id="made-up", quote="We also fixed the money type."),          # quote not in the texts
    _raw(id="elsewhere", selector="api:schemas/Refund"),                # explains none of the changes
    _raw(id="hush", kind="suppress"),                                   # kind not asked for
    _raw(id="broken", selector="api:"),                                 # not a selector
]}


def _setup() -> tuple[Any, Any, list[Any], Knowhow]:
    a, b = extract_file(str(V1)), extract_file(str(V2))
    existing = Knowhow.model_validate({"version": 3, "entries": [
        {"id": "taken", "kind": "note", "match": "api:info", "text": "t"}]})
    return a, b, diff(a, b), existing


def test_knowhow_draft_keeps_only_checked_entries() -> None:
    a, b, changes, existing = _setup()
    fake = Fake(ANSWER)
    found = ai_knowhow.draft(fake, changes, {str(PR): PR.read_text()}, existing, a, b)
    assert [e["id"] for e in found.entries] == ["payment-method-oneof", "rename", "taken-2"]
    assert [d.split(":")[0] for d in found.dropped] == ["made-up", "elsewhere", "hush", "broken"]
    assert "quote is not in the given texts" in found.dropped[0]
    assert "matches none of the given changes" in found.dropped[1]
    first = found.entries[0]
    assert first["scope"] == "new" and first["refs"] == [str(PR)]
    assert first["provenance"] == {"source": "ai-draft", "model": "fake-1", "quote": QUOTE}
    kept = Knowhow.model_validate({"version": 3, "entries": found.entries})
    assert explain(next(c for c in changes if c.selector == "api:schemas/PaymentMethod"),
                   kept, a, b).status == "explained"
    assert {i.message for i in lint(kept, [a, b], ci=True)} == {"AI draft without reviewed_by"}


def test_knowhow_draft_sends_change_records_and_texts_only() -> None:
    a, b, changes, existing = _setup()
    fake = Fake({"entries": []})
    changes[0] = changes[0].model_copy(update={"source_b": {"file": "secret/path.yaml", "line": 3}})
    ai_knowhow.draft(fake, changes, {"pr.md": "Why: because."}, existing, a, b)
    system, user, schema = fake.calls[0]
    assert schema is ai_knowhow.SCHEMA and "quote" in system
    assert '"selector": "api:schemas/PaymentMethod"' in user and "Why: because." in user
    assert '"id": "taken"' in user and "secret/path.yaml" not in user
    assert "Merged-fields" not in user                                    # no know-how texts, no specs
    assert ai_knowhow.draft(Fake(), [], {"pr.md": "x"}, existing, a, b).entries == []   # no call


def test_explain_only_drafts_notes_as_markdown() -> None:
    a, b, changes, existing = _setup()
    note = _raw(kind="note", id="n", text="Card and bank fields are now separate.")
    found = ai_knowhow.draft(Fake({"entries": [note, _raw()]}), changes, {str(PR): PR.read_text()},
                             existing, a, b, kinds=["note"])
    assert [e["kind"] for e in found.entries] == ["note"]
    md = ai_knowhow.markdown(found, "fake-1")
    assert md.startswith("🤖 **Draft explanations** (written by fake-1, not reviewed")
    assert "`api:schemas/PaymentMethod`: Card and bank fields are now separate." in md


def test_cli_knowhow_draft(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = Fake(ANSWER)
    monkeypatch.setattr(cli, "provider", lambda name, model: fake)
    out = tmp_path / "draft.knowhow.yaml"
    result = runner.invoke(app, ["draft-knowhow", str(V1), str(V2), "--from", str(PR), "-o", str(out)])
    assert result.exit_code == 0, result.output
    assert "3 drafted, 4 dropped" in result.output and "dropped made-up" in result.output
    text = out.read_text()
    assert text.startswith("# AI draft (fake-1): review each entry")
    assert len(Knowhow.load(out).entries) == 3
    result = runner.invoke(core_app, ["knowhow", "lint", str(out), "--ci"])
    assert result.exit_code == 1 and "AI draft without reviewed_by" in result.output
    assert runner.invoke(app, ["draft-knowhow", str(V1), str(V1), "--from", str(PR)]).exit_code == 0
    assert len(fake.calls) == 1                                           # nothing to explain: no call


# ---------------------------------------------------------------------------
# rules draft
# ---------------------------------------------------------------------------

RULE = {"id": "models", "group": "models", "node": "class", "name_regex": None, "in_module_glob": None,
        "has_class_attr": None, "bases_any": ["pydantic.BaseModel"], "decorated_with_any": [], "callee_any": [],
        "name": None, "attrs": [{"key": "bases", "template": "{bases}"}],
        "collect": [{"group": "fields", "collector": "annotated_assignments", "names": []}]}


def _corpus() -> Any:
    return corpus(files_at(DRIFT, None), ["src/**/*.py"], [], ["src"])


def test_rules_draft_runs_the_rule_and_sends_structure_only() -> None:
    fake = Fake({"rule": RULE, "explanation": "Pydantic models."})
    d = ai_rules.draft(fake, _corpus(), "src/app/models.py:Payment", "all API models")
    assert d.rule == {"id": "models", "group": "models",
                      "match": {"node": "class", "bases_any": ["pydantic.BaseModel"]},
                      "attrs": {"bases": "{bases}"}, "collect": {"fields": "annotated_assignments"}}
    assert [h.node.name for h in d.matches] == ["app.models.Method", "app.models.Payment"]
    assert d.example_matched
    _, user, _ = fake.calls[0]
    example = json.loads(user.split("<example>")[1].split("</example>")[0])
    assert example["bases"] == [{"written": "BaseModel", "resolved": "pydantic.BaseModel"}]
    assert "amount" in example["class_attributes"] and "Minor units" not in user   # names, no values
    with pytest.raises(ValueError, match="no class or function"):
        ai_rules.draft(fake, _corpus(), "src/app/models.py:Nope", "x")


def test_rules_draft_sends_an_invalid_rule_back_once() -> None:
    bad = {"rule": {**RULE, "callee_any": ["x"]}, "explanation": ""}       # callee_any is for calls
    fake = Fake(bad, {"rule": {**RULE, "bases_any": ["Nothing"]}, "explanation": ""})
    d = ai_rules.draft(fake, _corpus(), "src/app/models.py:Payment", "models")
    assert "previous rule was invalid" in fake.calls[1][1] and not d.example_matched and not d.matches
    with pytest.raises(ValueError, match="still invalid"):
        ai_rules.draft(Fake(bad, bad), _corpus(), "src/app/models.py:Payment", "models")


def test_cli_rules_draft(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(cli, "provider", lambda name, model: Fake({"rule": RULE, "explanation": "Models."}))
    monkeypatch.chdir(DRIFT)
    out = tmp_path / "rules.yaml"
    result = runner.invoke(app, ["draft-rules", "--example", "src/app/models.py:Payment",
                                 "--describe", "API models", "-o", str(out)])
    assert result.exit_code == 0, result.output
    assert "models -> models: 2 matches" in result.output
    assert RuleFile.load([str(out)], tmp_path).rules[0].id == "models"


# ---------------------------------------------------------------------------
# The Anthropic adapter, without the network
# ---------------------------------------------------------------------------

class _Stream:
    def __init__(self, message: Any, seen: dict[str, Any], **kw: Any) -> None:
        self.message = message
        seen.update(kw)

    def __enter__(self) -> _Stream:
        return self

    def __exit__(self, *_: Any) -> None:
        return None

    def get_final_message(self) -> Any:
        return self.message


def _adapter(stop: str, seen: dict[str, Any]) -> Anthropic:
    block = type("B", (), {"type": "text", "text": '{"entries": []}'})()
    message = type("M", (), {"stop_reason": stop, "content": [block]})()
    client = type("C", (), {})()
    client.beta = type("Beta", (), {})()
    client.beta.messages = type("Msgs", (), {"stream": lambda self, **kw: _Stream(message, seen, **kw)})()
    llm = Anthropic.__new__(Anthropic)
    llm.model, llm.effort, llm._client = "claude-opus-5-5", "high", client
    return llm


def test_anthropic_adapter_request_and_stop_reasons() -> None:
    seen: dict[str, Any] = {}
    assert _adapter("end_turn", seen).complete("sys", "user", {"type": "object"}) == '{"entries": []}'
    assert seen["output_config"] == {"effort": "high", "format": {"type": "json_schema",
                                                                  "schema": {"type": "object"}}}
    assert seen["model"] == "claude-opus-5-5" and seen["fallbacks"] == "default"
    assert seen["messages"] == [{"role": "user", "content": "user"}] and seen["system"] == "sys"
    for stop, why in (("refusal", "declined"), ("max_tokens", "cut off")):
        with pytest.raises(ValueError, match=why):
            _adapter(stop, {}).complete("s", "u", {})
