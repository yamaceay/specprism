"""
test_policy.py  -  Built-in OpenAPI policy, user rules, verdict and reports.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from specprism.core.diff import diff
from specprism.core.ir import Document
from specprism.core.knowhow import Knowhow
from specprism.core.policy import Policy, judge
from specprism.core.report import render
from specprism.extractors.openapi import extract

ROOT = Path(__file__).parent.parent
GOLDEN = Path(__file__).parent / "golden" / "report"


def _api(schemas: dict[str, Any] | None = None, body: dict[str, Any] | None = None,
         response: dict[str, Any] | None = None, params: list[Any] | None = None) -> Document:
    op: dict[str, Any] = {"responses": {"200": {"description": "ok", "content": {
        "application/json": {"schema": response or {"type": "object"}}}}}}
    if body:
        op["requestBody"] = {"content": {"application/json": {"schema": body}}}
    if params:
        op["parameters"] = params
    return Document.new(extract({"openapi": "3.1.0", "info": {"title": "t", "version": "1"},
                                 "paths": {"/x": {"post": op}},
                                 "components": {"schemas": schemas or {}}}))


def _severities(a: Document, b: Document, policy: Policy | None = None) -> dict[str, str]:
    return {f"{f.change.op} {f.change.selector} {f.change.attr or ''}".strip(): f.severity
            for f in judge(diff(a, b), a, b, policy=policy).findings}


OBJ = {"type": "object", "properties": {"a": {"type": "string"}}}
OBJ_REQ = {"type": "object", "required": ["a"], "properties": {"a": {"type": "string"}}}
REQ = "api:endpoints/POST ~1x/request/content/application~1json/schema"
RESP = "api:endpoints/POST ~1x/responses/200/content/application~1json/schema"


@pytest.mark.parametrize("a, b, expected", [
    # request side: new obligations break callers
    (_api(body=OBJ), _api(body={**OBJ, "properties": {**OBJ["properties"], "b": {"type": "string"}},
                                "required": ["b"]}),
     {f"added {REQ}/properties/b": "breaking"}),
    (_api(body=OBJ), _api(body={**OBJ, "properties": {**OBJ["properties"], "b": {"type": "string"}}}),
     {f"added {REQ}/properties/b": "info"}),
    (_api(body=OBJ), _api(body=OBJ_REQ), {f"modified {REQ}/properties/a required": "breaking"}),
    (_api(), _api(params=[{"name": "q", "in": "query", "required": True}]),
     {"added api:endpoints/POST ~1x/parameters": "breaking"}),
    (_api(), _api(params=[{"name": "q", "in": "query"}]),
     {"added api:endpoints/POST ~1x/parameters": "info"}),
    # response side: additions are safe, lost guarantees are not
    (_api(response=OBJ), _api(response=OBJ_REQ), {f"modified {RESP}/properties/a required": "info"}),
    (_api(response=OBJ_REQ), _api(response=OBJ), {f"modified {RESP}/properties/a required": "breaking"}),
    (_api(response={"type": "object"}), _api(response=OBJ_REQ),
     {f"added {RESP}/properties": "info"}),
    # anywhere
    (_api(response=OBJ), _api(response={"type": "object"}), {f"removed {RESP}/properties": "breaking"}),
    (_api(schemas={"S": {"type": "string"}}), _api(schemas={"S": {"type": "integer"}}),
     {"modified api:schemas/S type": "breaking"}),
    (_api(schemas={"S": {"type": "string"}}), _api(schemas={"S": {"type": "string", "maxLength": 3}}),
     {"modified api:schemas/S maxLength": "warning"}),
    (_api(schemas={"S": {"type": "string"}}), _api(schemas={"S": {"type": "string", "description": "d"}}),
     {"modified api:schemas/S doc": "info"}),
])
def test_builtin_openapi_policy(a: Document, b: Document, expected: dict[str, str]) -> None:
    assert _severities(a, b) == expected


def test_user_rules_override_builtins_last_wins() -> None:
    a, b = _api(schemas={"S": {"type": "string"}}), _api(schemas={"S": {"type": "integer"}})
    policy = Policy.model_validate({"rules": [
        {"match": "api:schemas/**", "when": {"attr": "type"}, "severity": "info"},
    ]})
    assert _severities(a, b, policy) == {"modified api:schemas/S type": "info"}
    assert _severities(a, b, Policy(defaults=False)) == {"modified api:schemas/S type": "info"}


def test_verdict_fails_only_on_unexplained_fail_on_severities() -> None:
    a, b = _api(schemas={"S": {"type": "string"}}), _api(schemas={"S": {"type": "integer"}})
    changes = diff(a, b)
    assert not judge(changes, a, b).ok
    assert judge(changes, a, b, policy=Policy(fail_on=["warning"])).ok
    explained = Knowhow.model_validate({"entries": [
        {"id": "k", "kind": "known_change", "match": "api:schemas/S", "reason": "r"}]})
    assert judge(changes, a, b, explained).ok
    expect = Knowhow.model_validate({"entries": [
        {"id": "e", "kind": "expect", "selector": "api:schemas/T"}]})
    assert not judge([], a, b, expect).ok


@pytest.mark.parametrize("fmt", ["md", "changes", "json", "text", "sarif"])
def test_payments_report(fmt: str, update_golden: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    from specprism.extractors.openapi import extract_file

    monkeypatch.chdir(ROOT)   # the report holds paths relative to the working directory, as in CI
    a, b = (extract_file(ROOT / f"examples/payments_v{i}.yaml") for i in (1, 2))
    verdict = judge(diff(a, b), a, b, Knowhow.load(ROOT / "examples/payments.knowhow.yaml"))
    actual = render(fmt, verdict, a, b, labels=("v1", "v2"))
    path = GOLDEN / f"payments.{fmt}"
    if update_golden or not path.exists():
        GOLDEN.mkdir(parents=True, exist_ok=True)
        path.write_text(actual, encoding="utf-8")
    assert actual == path.read_text(encoding="utf-8")
