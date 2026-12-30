"""
test_policy.py  -  The CI gate: built-in OpenAPI policy, rule mechanics, drift rules, verdict,
policy files, exit codes and reports.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from specprism.core.diff import Change, diff
from specprism.core.ir import Document, Node
from specprism.core.knowhow import Knowhow
from specprism.core.policy import Policy, Verdict, judge
from specprism.core.report import render
from specprism.core.serialize import dump
from specprism.extractors.openapi import extract

ROOT = Path(__file__).parent.parent
GOLDEN = Path(__file__).parent / "golden" / "report"


def _op(body: dict[str, Any] | None, response: dict[str, Any] | None, params: list[Any] | None,
        body_required: bool) -> dict[str, Any]:
    op: dict[str, Any] = {"responses": {"200": {"description": "ok", "content": {
        "application/json": {"schema": response or {"type": "object"}}}}}}
    if body:
        op["requestBody"] = {"content": {"application/json": {"schema": body}},
                             **({"required": True} if body_required else {})}
    if params:
        op["parameters"] = params
    return op


def _spec(**extra: Any) -> Document:
    return Document.new(extract({"openapi": "3.1.0", "info": {"title": "t", "version": "1"}, **extra}))


def _api(schemas: dict[str, Any] | None = None, body: dict[str, Any] | None = None,
         response: dict[str, Any] | None = None, params: list[Any] | None = None,
         body_required: bool = False) -> Document:
    return _spec(paths={"/x": {"post": _op(body, response, params, body_required)}},
                 components={"schemas": schemas or {}})


def _hook(request: dict[str, Any] | None = None, response: dict[str, Any] | None = None,
          schemas: dict[str, Any] | None = None) -> Document:
    return _spec(webhooks={"paid": {"post": _op(request or OBJ, response, None, False)}},
                 components={"schemas": schemas or {}})


def _s(**kw: Any) -> dict[str, Any]:
    return {"type": "string", **kw}


def _param(required: bool) -> list[Any]:
    return [{"name": "q", "in": "query", "required": required, "schema": {"type": "string"}}]


def _severities(a: Document, b: Document, policy: Policy | None = None) -> dict[str, str]:
    return {f"{f.change.op} {f.change.selector} {f.change.attr or ''}".strip(): f.severity
            for f in judge(diff(a, b), a, b, policy=policy).findings}


OBJ = {"type": "object", "properties": {"a": {"type": "string"}}}
OBJ_REQ = {"type": "object", "required": ["a"], "properties": {"a": {"type": "string"}}}
OBJ2 = {"type": "object", "properties": {"a": {"type": "string"}, "b": {"type": "string"}}}
OBJ2_REQ = {**OBJ2, "required": ["b"]}
ALLOF = {"allOf": [{"$ref": "#/components/schemas/Base"}, OBJ]}
ALLOF_REQ = {**ALLOF, "required": ["a"]}                   # required next to allOf: kept as requires
BASE = {"Base": {"type": "object", "properties": {"n": {"type": "string"}}}}
ALLOF_REQ_N = {**ALLOF, "required": ["m"]}
REF = {"$ref": "#/components/schemas/S"}
REF_T = {"$ref": "#/components/schemas/T"}
REF_BASE = {"$ref": "#/components/schemas/Base"}
REQ = "api:endpoints/POST ~1x/request/content/application~1json/schema"
RESP = "api:endpoints/POST ~1x/responses/200/content/application~1json/schema"
HOOK_REQ = "api:webhooks/POST paid/request/content/application~1json/schema"
HOOK_RESP = "api:webhooks/POST paid/responses/200/content/application~1json/schema"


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
    # names required next to allOf are judged like required
    (_api(BASE, body=ALLOF), _api(BASE, body=ALLOF_REQ), {f"modified {REQ} requires": "breaking"}),
    (_api(BASE, response=ALLOF_REQ), _api(BASE, response=ALLOF), {f"modified {RESP} requires": "breaking"}),
    (_api(BASE, response=ALLOF), _api(BASE, response=ALLOF_REQ), {f"modified {RESP} requires": "info"}),
    (_api(BASE, body=ALLOF_REQ), _api(BASE, body=ALLOF), {f"modified {REQ} requires": "info"}),
    # a swapped name both adds and drops one: the unsafe side wins
    (_api(BASE, body=ALLOF_REQ_N), _api(BASE, body=ALLOF_REQ), {f"modified {REQ} requires": "breaking"}),
    (_api(BASE, response=ALLOF_REQ_N), _api(BASE, response=ALLOF_REQ), {f"modified {RESP} requires": "breaking"}),
    # request side: loosening never breaks callers
    (_api(body=OBJ_REQ), _api(body=OBJ), {f"modified {REQ}/properties/a required": "info"}),
    (_api(params=_param(True)), _api(params=_param(False)),
     {"modified api:endpoints/POST ~1x/parameters/query/q required": "info"}),
    (_api(params=_param(False)), _api(params=_param(True)),
     {"modified api:endpoints/POST ~1x/parameters/query/q required": "breaking"}),
    (_api(body=OBJ, body_required=True), _api(body=OBJ),
     {"modified api:endpoints/POST ~1x/request required": "info"}),
    (_api(body=OBJ), _api(body=OBJ, body_required=True),
     {"modified api:endpoints/POST ~1x/request required": "breaking"}),
    (_api(body=OBJ2), _api(body=OBJ), {f"removed {REQ}/properties/b": "breaking"}),
    # shared components: either side may use them, so both directions break
    (_api(schemas={"S": OBJ_REQ}), _api(schemas={"S": OBJ}),
     {"modified api:schemas/S/properties/a required": "breaking"}),
    (_api(schemas={"S": OBJ}), _api(schemas={"S": OBJ_REQ}),
     {"modified api:schemas/S/properties/a required": "breaking"}),
    # constraints by direction: tightening breaks writers, loosening may surprise readers
    (_api(body=_s(enum=["a"])), _api(body=_s(enum=["a", "b"])), {f"modified {REQ} enum": "info"}),
    (_api(body=_s(enum=["a", "b"])), _api(body=_s(enum=["a"])), {f"modified {REQ} enum": "breaking"}),
    (_api(body=_s(enum=["a", "b"])), _api(body=_s(enum=["a", "c"])), {f"modified {REQ} enum": "breaking"}),
    (_api(response=_s(enum=["a"])), _api(response=_s(enum=["a", "b"])), {f"modified {RESP} enum": "warning"}),
    (_api(response=_s(enum=["a", "b"])), _api(response=_s(enum=["a"])), {f"modified {RESP} enum": "info"}),
    (_api(response=_s(enum=["a", "b"])), _api(response=_s(enum=["a", "c"])),
     {f"modified {RESP} enum": "warning"}),
    (_api(body=_s(maxLength=9)), _api(body=_s(maxLength=5)), {f"modified {REQ} maxLength": "breaking"}),
    (_api(body=_s()), _api(body=_s(maxLength=5)), {f"modified {REQ} maxLength": "warning"}),  # newly stated
    (_api(body=_s(maxLength=5)), _api(body=_s(maxLength=9)), {f"modified {REQ} maxLength": "info"}),
    (_api(response=_s(maxLength=9)), _api(response=_s(maxLength=5)), {f"modified {RESP} maxLength": "info"}),
    (_api(response=_s(maxLength=5)), _api(response=_s()), {f"modified {RESP} maxLength": "warning"}),
    (_api(body=_s(minLength=1)), _api(body=_s(minLength=2)), {f"modified {REQ} minLength": "breaking"}),
    (_api(body=_s()), _api(body=_s(minLength=2)), {f"modified {REQ} minLength": "warning"}),
    (_api(response=_s()), _api(response=_s(minLength=2)), {f"modified {RESP} minLength": "info"}),
    (_api(body=_s(minLength=2)), _api(body=_s()), {f"modified {REQ} minLength": "info"}),
    (_api(response=_s(minLength=1)), _api(response=_s(minLength=2)), {f"modified {RESP} minLength": "info"}),
    (_api(body=_s(pattern="a")), _api(body=_s(pattern="b")), {f"modified {REQ} pattern": "warning"}),
    (_api(body=OBJ), _api(body={**OBJ, "additionalProperties": False}),
     {f"modified {REQ} additionalProperties": "warning"}),
    (_api(response=OBJ), _api(response={**OBJ, "additionalProperties": False}),
     {f"modified {RESP} additionalProperties": "info"}),
    (_api(response=_s()), _api(response=_s(nullable=True)), {f"modified {RESP} nullable": "warning"}),
    (_api(body=_s()), _api(body=_s(nullable=True)), {f"modified {REQ} nullable": "info"}),
    (_api(params=[{**_param(False)[0], "schema": _s(enum=["a", "b"])}]),
     _api(params=[{**_param(False)[0], "schema": _s(enum=["a"])}]),
     {"modified api:endpoints/POST ~1x/parameters/query/q/schema enum": "breaking"}),
    (_api(schemas={"S": _s(maxLength=5)}, response=REF), _api(schemas={"S": _s(maxLength=3)}, response=REF),
     {"modified api:schemas/S maxLength": "info"}),                        # output only
    (_api(schemas={"S": _s(maxLength=5)}, body=REF, response=REF),
     _api(schemas={"S": _s(maxLength=3)}, body=REF, response=REF),
     {"modified api:schemas/S maxLength": "breaking"}),                    # both
    (_hook(request=_s(enum=["a", "b"])), _hook(request=_s(enum=["a"])), {f"modified {HOOK_REQ} enum": "info"}),
    (_hook(response=_s(enum=["a", "b"])), _hook(response=_s(enum=["a"])),
     {f"modified {HOOK_RESP} enum": "breaking"}),
    # webhooks: the API writes the request and reads the subscriber's response
    (_hook(request=OBJ), _hook(request=OBJ2_REQ), {f"added {HOOK_REQ}/properties/b": "info"}),
    (_hook(request=OBJ_REQ), _hook(request=OBJ), {f"modified {HOOK_REQ}/properties/a required": "breaking"}),
    (_hook(response=OBJ), _hook(response=OBJ2_REQ), {f"added {HOOK_RESP}/properties/b": "breaking"}),
    (_hook(response=OBJ), _hook(response=OBJ2), {f"added {HOOK_RESP}/properties/b": "info"}),
    (_hook(response=OBJ_REQ), _hook(response=OBJ), {f"modified {HOOK_RESP}/properties/a required": "info"}),
    # components, judged by the data that refers to them (used_in)
    (_api(schemas={"S": OBJ}, response=REF), _api(schemas={"S": OBJ2_REQ}, response=REF),
     {"added api:schemas/S/properties/b": "info"}),                        # output only
    (_api(schemas={"S": OBJ}, response=REF), _api(schemas={"S": OBJ_REQ}, response=REF),
     {"modified api:schemas/S/properties/a required": "info"}),
    (_api(schemas={"S": OBJ_REQ}, response=REF), _api(schemas={"S": OBJ}, response=REF),
     {"modified api:schemas/S/properties/a required": "breaking"}),
    (_api(schemas={"S": OBJ_REQ}, body=REF), _api(schemas={"S": OBJ}, body=REF),
     {"modified api:schemas/S/properties/a required": "info"}),            # input only
    (_api(schemas={"S": OBJ}, body=REF), _api(schemas={"S": OBJ2_REQ}, body=REF),
     {"added api:schemas/S/properties/b": "breaking"}),
    (_api(schemas={"S": OBJ_REQ}, body=REF, response=REF), _api(schemas={"S": OBJ}, body=REF, response=REF),
     {"modified api:schemas/S/properties/a required": "breaking"}),        # both
    (_api(schemas={"S": OBJ_REQ}, response=REF), _api(schemas={"S": OBJ}, body=REF, response=REF),
     {"modified api:schemas/S/properties/a required": "breaking",          # input in B: both count
      "added api:endpoints/POST ~1x/request": "info"}),                   # (@used_in is derived: not diffed)
    (_hook(response=REF, schemas={"S": OBJ}), _hook(response=REF, schemas={"S": OBJ2_REQ}),
     {"added api:schemas/S/properties/b": "breaking"}),                    # webhook response: input
    (_hook(response=REF, schemas={"S": OBJ_REQ}), _hook(response=REF, schemas={"S": OBJ}),
     {"modified api:schemas/S/properties/a required": "info"}),
    # a component is on the wire where it is used: re-pointing a ref to an identical copy (prose
    # aside) and dropping the original changes nothing; a ref to a different schema breaks there
    (_api(schemas={"S": OBJ}, response=REF), _api(schemas={"T": {**OBJ, "title": "T"}}, response=REF_T),
     {"added api:schemas/T": "info", "removed api:schemas/S": "info"}),
    (_api(schemas={"S": OBJ}, response=REF), _api(schemas={"T": OBJ2}, response=REF_T),
     {f"added {RESP}/properties/b": "info", "added api:schemas/T": "info", "removed api:schemas/S": "info"}),
    (_api(schemas={"S": OBJ}, body=REF), _api(schemas={"T": OBJ2_REQ}, body=REF_T),
     {f"added {REQ}/properties/b": "breaking", "added api:schemas/T": "info",
      "removed api:schemas/S": "info"}),                                 # read through the ref: required
    # Stripe 2026-10-28: a response field re-pointed from an empty object to one with two optional fields
    (_api(schemas={"none": {"type": "object"}}, response={"type": "object", "properties": {"k": {
        "$ref": "#/components/schemas/none"}}}),
     _api(schemas={"none": {"type": "object"}, "k": OBJ2}, response={"type": "object", "properties": {"k": {
         "$ref": "#/components/schemas/k"}}}),
     {f"added {RESP}/properties/k/properties": "info", "added api:schemas/k": "info"}),
    # ... and so is replacing a ref by an identical inline schema, or the reverse
    (_api(schemas={"S": OBJ}, response=REF), _api(schemas={"S": OBJ}, response=OBJ), {}),
    (_api(schemas={"S": OBJ2_REQ}, body=OBJ), _api(schemas={"S": OBJ2_REQ}, body=REF),
     {f"added {REQ}/properties/b": "breaking"}),
    (_api(), _spec(), {"removed api:endpoints": "breaking"}),
    # a schema that becomes a union holding what it was: the new members are what changed, judged
    # like enum values (a warning in a response, safe in a request)
    (_api(schemas={"S": OBJ, "T": OBJ2}, response=REF),
     _api(schemas={"S": OBJ, "T": OBJ2}, response={"oneOf": [REF, REF_T]}),
     {f"added {RESP}/oneOf/T": "warning"}),
    (_api(schemas={"S": OBJ, "T": OBJ2}, response=REF),               # ... while S itself changes
     _api(schemas={"S": OBJ_REQ, "T": OBJ2}, response={"anyOf": [REF, REF_T]}),
     {f"added {RESP}/anyOf/T": "warning", "modified api:schemas/S/properties/a required": "info"}),
    (_api(schemas={"S": OBJ2}, body=OBJ2),                            # a discriminator comes along
     _api(schemas={"S": OBJ2}, body={"oneOf": [REF, _s()], "discriminator": {"propertyName": "a"}}),
     {f"added {REQ}/oneOf/string": "info", f"modified {REQ} discriminator.propertyName": "warning"}),
    (_api(schemas={"S": OBJ, "T": OBJ2}, body=REF),
     _api(schemas={"S": OBJ, "T": OBJ2}, body={"oneOf": [REF, REF_T]}),
     {f"added {REQ}/oneOf/T": "info"}),
    (_api(schemas={"U": {"oneOf": [OBJ2, _s()]}}, response=OBJ2),
     _api(schemas={"U": {"oneOf": [OBJ2, _s()]}}, response={"$ref": "#/components/schemas/U"}),
     {f"added {RESP}/oneOf/string": "warning"}),                   # now a ref to a union
    (_api(schemas={"S": OBJ}, body=OBJ), _api(schemas={"S": OBJ}, body={"anyOf": [_s(), REF]}),
     {f"added {REQ}/anyOf/string": "info"}),                       # inline object, now a ref member
    (_api(body={"anyOf": [_s(), OBJ]}), _api(body=OBJ), {f"removed {REQ}/anyOf/string": "breaking"}),
    (_api(response={"anyOf": [_s(), OBJ]}), _api(response=OBJ), {f"removed {RESP}/anyOf/string": "info"}),
    (_api(response={"anyOf": [_s(), OBJ]}), _api(response={"anyOf": [_s(), OBJ, {"type": "integer"}]}),
     {f"added {RESP}/anyOf/integer": "warning"}),
    (_api(schemas={"S": {"oneOf": [_s(), OBJ]}}), _api(schemas={"S": {"oneOf": [_s()]}}),
     {"removed api:schemas/S/oneOf/object": "breaking"}),           # used nowhere: either way
    # an inline enum replaced by a ref to an enum with one more value: judged as the value added
    (_api(body={"type": "object", "properties": {"f": _s(enum=["a", "b"])}}),
     _api(schemas={"F": _s(enum=["a", "b", "c"])},
          body={"type": "object", "properties": {"f": {"$ref": "#/components/schemas/F"}}}),
     {f"modified {REQ}/properties/f enum": "info", "added api:schemas": "info"}),
    # allOf compared by what it merges to: properties moved into a shared base are no change
    (_api(body={"allOf": [{"type": "object", "properties": {"a": _s(), "b": _s()}, "required": ["a"]},
                          {"properties": {"c": _s()}}]}),
     _api(schemas={"Base": OBJ_REQ},
          body={"allOf": [REF_BASE, {"type": "object", "properties": {"b": _s(), "c": _s()}}]}),
     {"added api:schemas": "info"}),
    (_api(schemas={"Base": OBJ}, body={"allOf": [REF_BASE, {"properties": {"c": _s()}}]}),
     _api(schemas={"Base": OBJ}, body={"allOf": [REF_BASE, {"properties": {"c": _s(), "d": _s()}},
                                                 {"required": ["d"]}]}),
     {f"added {REQ}/properties/d": "breaking"}),                 # required by another member
    # oneOf <-> anyOf: the group is renamed and its members compared
    (_api(body={"oneOf": [_s(), OBJ]}), _api(body={"anyOf": [_s(), OBJ, {"type": "integer"}]}),
     {f"renamed {REQ}/anyOf": "info", f"added {REQ}/anyOf/integer": "info"}),
    (_api(body={"anyOf": [_s(), OBJ]}), _api(body={"oneOf": [_s(), OBJ]}), {f"renamed {REQ}/oneOf": "breaking"}),
    (_api(response={"anyOf": [_s(), OBJ]}), _api(response={"oneOf": [_s(), OBJ]}),
     {f"renamed {RESP}/oneOf": "info"}),
    # a union member swapped for a look-alike with more members: renamed, the new members inside
    (_api(schemas={"In": {"oneOf": [_s(), OBJ]}}, body={"oneOf": [{"$ref": "#/components/schemas/In"}, OBJ2]}),
     _api(schemas={"In": {"oneOf": [_s(), OBJ]}, "In2": {"oneOf": [_s(), OBJ, {"type": "integer"}]}},
          body={"oneOf": [{"$ref": "#/components/schemas/In2"}, OBJ2]}),
     {f"renamed {REQ}/oneOf/In2": "info", f"added {REQ}/oneOf/In2/oneOf/integer": "info",
      "added api:schemas/In2": "info"}),
    # number and integer: integer is the narrower
    (_api(response={"type": "number"}), _api(response={"type": "integer"}), {f"modified {RESP} type": "info"}),
    (_api(body={"type": "number"}), _api(body={"type": "integer"}), {f"modified {REQ} type": "breaking"}),
    (_api(body={"type": "integer"}), _api(body={"type": "number"}), {f"modified {REQ} type": "info"}),
    (_api(response={"type": "integer"}), _api(response={"type": "number"}),
     {f"modified {RESP} type": "breaking"}),
    # a union member whose made-up name (title) changed is judged by what changed inside it
    (_api(body={"anyOf": [_s(), {**OBJ, "title": "p"}]}), _api(body={"anyOf": [_s(), {**OBJ2, "title": "q"}]}),
     {f"renamed {REQ}/anyOf/q": "info", f"modified {REQ}/anyOf/q title": "info",
      f"added {REQ}/anyOf/q/properties/b": "info"}),
    # anywhere
    (_api(response=OBJ), _api(response={"type": "object"}), {f"removed {RESP}/properties": "breaking"}),
    (_api(schemas={"S": {"type": "string"}}), _api(schemas={"S": {"type": "integer"}}),
     {"modified api:schemas/S type": "breaking"}),
    (_api(schemas={"S": {"type": "string"}}), _api(schemas={"S": {"type": "string", "maxLength": 3}}),
     {"modified api:schemas/S maxLength": "warning"}),
    (_api(schemas={"S": {"type": "string", "maxLength": 3}}), _api(schemas={"S": {"type": "string"}}),
     {"modified api:schemas/S maxLength": "warning"}),
    (_api(schemas={"S": {"type": "string"}}), _api(schemas={"S": {"type": "string", "description": "d"}}),
     {"modified api:schemas/S doc": "info"}),
])
def test_builtin_openapi_policy(a: Document, b: Document, expected: dict[str, str]) -> None:
    assert _severities(a, b) == expected


PARAM_REF, BODY_REF = {"$ref": "#/components/parameters/Q"}, {"$ref": "#/components/requestBodies/B"}
PARAMS = "api:endpoints/POST ~1x/parameters"


def _uses(params: list[Any] | None = None, body: dict[str, Any] | None = None, required: bool = True,
          names: tuple[str, ...] = ("Q",)) -> Document:
    """An endpoint that may use parameter components (*names*, ``Q`` by default) and a request body B."""
    op = _op(None, None, params, False) | ({"requestBody": body} if body else {})
    comps = {"parameters": {n: {"name": n.lower(), "in": "query", "required": required, "schema": _s()}
                            for n in names},
             "requestBodies": {"B": {"required": required, "content": {"application/json": {"schema": OBJ}}}}}
    return _spec(paths={"/x": {"post": op}}, components=comps if names else {})


@pytest.mark.parametrize("a, b, expected", [
    # a use site is judged by what its ref points to, as if it were inline
    (_uses(), _uses([PARAM_REF]), {f"added {PARAMS}": "breaking"}),
    (_uses(required=False), _uses([PARAM_REF], required=False), {f"added {PARAMS}": "info"}),
    (_uses(), _uses(body=BODY_REF), {"added api:endpoints/POST ~1x/request": "breaking"}),
    (_uses([PARAM_REF], required=False), _uses(required=False), {f"removed {PARAMS}": "breaking"}),  # as inline
    (_uses([PARAM_REF], required=False), _uses([PARAM_REF]),
     {"modified api:parameters/Q required": "breaking", "modified api:requestBodies/B required": "breaking"}),
    # a new component breaks nobody; the endpoint that starts using it does
    (_uses(names=()), _uses([PARAM_REF]),
     {f"added {PARAMS}": "breaking", "added api:parameters": "info", "added api:requestBodies": "info"}),
    (_uses(), _uses(names=("Q", "R")), {"added api:parameters/R": "info"}),
])
def test_refs_and_new_components(a: Document, b: Document, expected: dict[str, str]) -> None:
    assert _severities(a, b) == expected


def test_callbacks_are_judged_by_direction() -> None:
    def api(body: dict[str, Any]) -> Document:
        hook = {"{$request.body#/cb}": {"post": _op(body, None, None, False)}}
        return _spec(paths={"/x": {"post": {**_op(None, None, None, False), "callbacks": {"cb": hook}}}})

    cb = "api:endpoints/POST ~1x/callbacks/cb/POST {$request.body#~1cb}/request/content/application~1json/schema"
    assert _severities(api(OBJ), api(OBJ2_REQ)) == {f"added {cb}/properties/b": "info"}    # the API writes it
    assert _severities(api(OBJ_REQ), api(OBJ)) == {f"modified {cb}/properties/a required": "breaking"}


def test_failing_on_new_enum_values_in_responses_takes_one_rule() -> None:
    a, b = _api(response=_s(enum=["a"])), _api(response=_s(enum=["a", "b"]))
    strict_readers = Policy.model_validate({"rules": [
        {"when": {"attr": "enum", "delta": "added", "context": {"@used_in": ["output"]}}, "severity": "breaking"}]})
    assert _severities(a, b, strict_readers) == {f"modified {RESP} enum": "breaking"}


@pytest.mark.parametrize("old, new, deltas", [
    (["a"], ["a", "b"], {"added"}), (["a", "b"], ["a"], {"removed"}), (["a"], ["b"], {"added", "removed"}),
    (["a", 1], ["a", 1.0], set()), (None, 3, {"added"}), (3, None, {"removed"}), (3, 5, {"increased"}),
    (5, 3, {"decreased"}), (1, 1.0, set()), ("a", "b", set()), (None, True, {"added"}),
    ("string", ["string", "null"], {"added"}),
])
def test_delta_says_which_way_a_value_moved(old: Any, new: Any, deltas: set[str]) -> None:
    change = Change(op="modified", selector="api:x", kind="openapi.schema", attr="v", old=old, new=new)
    doc = Document.new(Node(kind="ns", name="api", children={"x": Node(kind="openapi.schema", name="x")}))
    for d in ("added", "removed", "increased", "decreased"):
        policy = Policy.model_validate({"defaults": False, "rules": [{"when": {"delta": d}, "severity": "breaking"}]})
        assert (policy.severity(change, doc, doc) == "breaking") is (d in deltas), d
    added = Change(op="added", selector="api:x", kind="openapi.schema")
    assert Policy.model_validate({"rules": [{"when": {"delta": "added"}, "severity": "breaking"}]}).severity(
        added, doc, doc) == "info"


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


@pytest.mark.parametrize("fmt", ["md", "plain", "changes", "json", "text", "sarif"])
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


# ---------------------------------------------------------------------------
# Rule mechanics, on a bare tree with the built-in rules off
# ---------------------------------------------------------------------------

def _tree(**items: dict[str, Any]) -> Document:
    ns = Node(kind="t.ns", name="t")
    for name, attrs in items.items():
        ns.add(Node(kind="t.item", name=name, attrs=attrs))
    return Document.new(ns)


def _rules(*rules: dict[str, Any], **settings: Any) -> Policy:
    return Policy.model_validate({"defaults": False, "rules": list(rules), **settings})


def _severity(policy: Policy, change: Change, a: Document, b: Document) -> str:
    return policy.severity(change, a, b)


MOD = Change(op="modified", selector="t:x", kind="t.item", attr="n", old=1, new=2)
A, B = _tree(x={"n": 1, "tag": "old"}), _tree(x={"n": 2, "tag": "new"})


def test_no_matching_rule_is_info() -> None:
    assert _severity(_rules(), MOD, A, B) == "info"
    assert _severity(_rules({"when": {"op": "added"}, "severity": "breaking"}), MOD, A, B) == "info"


def test_last_matching_rule_wins_in_file_order() -> None:
    warn, info = {"severity": "warning"}, {"match": "t:x", "severity": "info"}
    assert _severity(_rules(warn, info), MOD, A, B) == "info"
    assert _severity(_rules(info, warn), MOD, A, B) == "warning"
    # a later rule that does not match leaves the earlier result alone
    assert _severity(_rules(warn, {"match": "t:y", "severity": "info"}), MOD, A, B) == "warning"


def test_every_condition_must_hold() -> None:
    rule = {"when": {"op": ["added", "modified"], "kind": "t.*", "attr": ["n", "m"]}, "severity": "breaking"}
    assert _severity(_rules(rule), MOD, A, B) == "breaking"
    for miss in ({"op": "removed"}, {"kind": "u.*"}, {"attr": "m"}):
        assert _severity(_rules({**rule, "when": {**rule["when"], **miss}}), MOD, A, B) == "info", miss


def test_attr_old_reads_a_and_attr_new_reads_b() -> None:
    old = {"when": {"attr_old": {"tag": "old"}}, "severity": "breaking"}
    new = {"when": {"attr_new": {"tag": "new"}}, "severity": "breaking"}
    assert _severity(_rules(old), MOD, A, B) == _severity(_rules(new), MOD, A, B) == "breaking"
    # swapped sides: neither matches
    assert _severity(_rules(old), MOD, B, A) == _severity(_rules(new), MOD, B, A) == "info"


def test_attr_values_compare_numerically_not_by_type() -> None:
    rule = {"when": {"attr_new": {"n": 2.0}}, "severity": "warning"}
    assert _severity(_rules(rule), MOD, A, B) == "warning"
    assert _severity(_rules({"when": {"attr_new": {"n": True}}, "severity": "warning"}), MOD, A,
                     _tree(x={"n": 1})) == "info"


def test_attr_old_follows_a_rename_and_attr_new_never_matches_a_removal() -> None:
    a, b = _tree(x={"tag": "old"}), _tree(y={"tag": "new"})
    renamed = Change(op="renamed", selector="t:y", kind="t.item", old="t:x", new="t:y")
    assert _severity(_rules({"when": {"attr_old": {"tag": "old"}}, "severity": "breaking"}),
                     renamed, a, b) == "breaking"
    removed = Change(op="removed", selector="t:x", kind="t.item")
    assert _severity(_rules({"when": {"attr_new": {"tag": "old"}}, "severity": "breaking"}),
                     removed, a, a) == "info"


def test_attrs_of_a_group_are_read_from_its_members() -> None:
    group = Node(kind="t.group", name="g")
    group.add(Node(kind="t.item", name="m1", attrs={"required": False}))
    group.add(Node(kind="t.item", name="m2", attrs={"required": True}))
    ns = Node(kind="t.ns", name="t")
    ns.add(group)
    b = Document.new(ns)
    added = Change(op="added", selector="t:g", kind="t.group")
    assert _severity(_rules({"when": {"attr_new": {"required": True}}, "severity": "breaking"}),
                     added, _tree(), b) == "breaking"
    assert _severity(_rules({"when": {"attr_new": {"required": "yes"}}, "severity": "breaking"}),
                     added, _tree(), b) == "info"


def test_attrs_are_read_through_refs_without_looping() -> None:
    ns = Node(kind="t.ns", name="t")
    for name, attrs in (("use", {"ref": "t:mid"}), ("mid", {"ref": "t:end", "required": "mid"}),
                        ("end", {"required": True, "x": 1}), ("loop", {"ref": "t:loop"}),
                        ("dangling", {"ref": "t:nowhere"}), ("bad", {"ref": "not a selector:"})):
        ns.add(Node(kind="t.item", name=name, attrs=attrs))
    b = Document.new(ns)
    rules = _rules({"when": {"attr_new": {"required": "mid", "x": 1}}, "severity": "breaking"})
    assert _severity(rules, Change(op="added", selector="t:use", kind="t.item"), _tree(), b) == "breaking"
    for name in ("loop", "dangling", "bad"):
        assert _severity(rules, Change(op="added", selector=f"t:{name}", kind="t.item"), _tree(), b) == "info"


def test_built_in_rules_come_first_unless_switched_off() -> None:
    a, b = _api(schemas={"S": {"type": "string"}}), _api(schemas={"S": {"type": "integer"}})
    assert _severities(a, b) == {"modified api:schemas/S type": "breaking"}
    assert _severities(a, b, Policy(defaults=False)) == {"modified api:schemas/S type": "info"}
    later = Policy.model_validate({"rules": [{"when": {"attr": "type"}, "severity": "warning"}]})
    assert _severities(a, b, later) == {"modified api:schemas/S type": "warning"}


def test_context_reads_the_nearest_node_that_has_the_key_in_a_and_b() -> None:
    def doc(used_in: Any) -> Document:
        ns = Node(kind="t.ns", name="t")
        comp = Node(kind="t.item", name="c", attrs={} if used_in is None else {"used_in": used_in})
        comp.add(Node(kind="t.item", name="leaf", attrs={"used_in": "ignored-below"}))
        ns.add(comp)
        return Document.new(ns)

    change = Change(op="modified", selector="t:c/leaf", kind="t.item", attr="n")
    out_only = _rules({"when": {"context": {"used_in": ["output"]}}, "severity": "warning"})
    assert _severity(out_only, change, doc(["output"]), doc(["output"])) == "info"   # leaf's own value wins
    up = Change(op="modified", selector="t:c", kind="t.item", attr="n")
    assert _severity(out_only, up, doc(["output"]), doc(["output"])) == "warning"
    assert _severity(out_only, up, doc(["output"]), doc(["input"])) == "info"       # merged: both
    assert _severity(out_only, up, doc(None), doc(["output"])) == "warning"          # one side only
    assert _severity(out_only, up, doc(None), doc(None)) == "info"                   # key nowhere
    scalar = _rules({"when": {"context": {"used_in": "output"}}, "severity": "warning"})
    assert _severity(scalar, up, doc("output"), doc(["output"])) == "warning"         # scalar = list of one


# ---------------------------------------------------------------------------
# Drift findings
# ---------------------------------------------------------------------------

DRIFT = Change(op="modified", selector="t:x", kind="t.item", attr="n", old=1, new=2, drift="link")


def test_drift_starts_at_drift_severity_and_ignores_ordinary_rules() -> None:
    every = {"severity": "info"}
    assert _severity(_rules(every), DRIFT, B, B) == "breaking"
    assert _severity(_rules(every, drift_severity="warning"), DRIFT, B, B) == "warning"
    assert _severity(Policy(), DRIFT, B, B) == "breaking"          # built-in rules never touch drift


def test_drift_rules_apply_only_to_drift() -> None:
    rule = {"match": "t:x", "when": {"drift": True}, "severity": "warning"}
    assert _severity(_rules(rule), DRIFT, B, B) == "warning"
    assert _severity(_rules(rule), MOD, A, B) == "info"


def test_drift_rules_read_both_attr_sides_from_b() -> None:
    # A is ignored for drift: both linked nodes live in the one revision checked
    rule = {"when": {"drift": True, "attr_old": {"tag": "new"}}, "severity": "info"}
    assert _severity(_rules(rule), DRIFT, A, B) == "info"
    assert _severity(_rules(rule), DRIFT, B, A) == "breaking"


# ---------------------------------------------------------------------------
# Verdict
# ---------------------------------------------------------------------------

def _verdict(knowhow: list[dict[str, Any]] | None = None, **policy: Any) -> Verdict:
    a, b = _api(schemas={"S": {"type": "string"}, "T": {"type": "string", "pattern": "a"}}), \
        _api(schemas={"S": {"type": "integer"}, "T": {"type": "string", "pattern": "b"}})
    kh = Knowhow.model_validate({"entries": knowhow or []})
    return judge(diff(a, b), a, b, kh, Policy.model_validate(policy))


def test_verdict_fails_on_unexplained_breaking_only_by_default() -> None:
    v = _verdict()
    assert {f.severity for f in v.findings} == {"breaking", "warning"}
    assert [f.change.selector for f in v.failing] == ["api:schemas/S"] and not v.ok


@pytest.mark.parametrize("kind", ["known_change", "suppress"])
def test_explained_or_suppressed_changes_never_fail(kind: str) -> None:
    v = _verdict([{"id": "k", "kind": kind, "match": "api:schemas/S", "reason": "r"}])
    assert v.ok and v.findings[0].knowhow == ["k"] and v.findings[0].reasons == ["r"]


def test_fail_on_chooses_the_severities_that_fail() -> None:
    assert len(_verdict(fail_on=["breaking", "warning"]).failing) == 2
    assert _verdict(fail_on=[]).ok
    assert not _verdict([{"id": "e", "kind": "expect", "selector": "api:schemas/Gone"}], fail_on=[]).ok


# ---------------------------------------------------------------------------
# Policy files and exit codes
# ---------------------------------------------------------------------------

def test_policy_file_is_validated(tmp_path: Path) -> None:
    good = tmp_path / "ok.yaml"
    good.write_text("rules:\n  - when: {op: removed}\n    severity: warning\n", encoding="utf-8")
    assert Policy.load(good).rules[0].when.op == ["removed"]          # one op is a list of one
    assert Policy.load(None) == Policy()
    for bad in ("rules: [{severity: fatal}]", "rules: [{when: {opp: added}, severity: info}]",
                "fail_on: [breaking]\nunknown: 1", "rules: [{match: 'a:x//y', severity: info}]"):
        (path := tmp_path / "bad.yaml").write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError):
            Policy.load(path)


@pytest.mark.parametrize("policy, code", [
    ("", 1),                                                    # built-ins: breaking changes fail
    ("fail_on: []", 0),                                         # nothing fails
    ("rules: [{severity: info}]", 0),                           # everything downgraded
    ("defaults: false\nrules: [{when: {op: added}, severity: breaking}]", 1),
    ("rules: [{severity: fatal}]", 2),                          # invalid policy: usage error
])
def test_check_exit_code(policy: str, code: int, tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from specprism.cli import app

    (path := tmp_path / "policy.yaml").write_text(policy, encoding="utf-8")
    examples = ROOT / "examples"
    result = CliRunner().invoke(app, ["check", str(examples / "payments_v1.yaml"),
                                      str(examples / "payments_v2.yaml"), "--policy", str(path)])
    assert result.exit_code == code, result.output


def test_text_report_leaves_derived_attrs_out_of_the_yaml_diff() -> None:
    a = _api(schemas={"S": OBJ}, response=REF)
    b = _api(schemas={"S": OBJ}, body=REF, response=REF)          # S gains a use: @used_in changes
    text = render("text", judge(diff(a, b), a, b), a, b)
    assert "@used_in" not in text and "request:" in text
    assert "@used_in" in dump(b)                                   # extract output still shows it


def test_markdown_groups_repeated_findings() -> None:
    def api(n: int, limit: bool) -> Document:
        schema = {"type": "integer", **({"maximum": 100} if limit else {})}
        params = [{"name": "limit", "in": "query", "schema": schema}]
        props = {"igic": {"type": "string"}} if not limit else {}
        return _spec(paths={f"/p{i}": {"get": _op(None, None, params, False)} for i in range(n)},
                     components={"schemas": {f"C{i}": {"type": "object", "properties": {"x": {}, **props}}
                                             for i in range(n)}})

    a, b = api(5, False), api(5, True)
    md = render("md", judge(diff(a, b), a, b), a, b)
    assert "- ⚠️ **modified** ×5 `…/parameters/query/limit/schema` · maximum: `null` → `100`" in md
    assert "- ❌ **removed** ×5 `…/properties/igic`" in md
    assert md.count("  - `api:") == 6 and md.count("… and 2 more") == 2         # 3 examples each
    a, b = api(3, False), api(3, True)                                             # no more than the examples
    md = render("md", judge(diff(a, b), a, b), a, b)
    assert "×" not in md and md.count("· maximum: `null` → `100`") == 3


def test_reports_spell_the_type_when_a_field_becomes_a_union() -> None:
    a = _api(schemas={"T": OBJ}, response={"type": "string"})
    b = _api(schemas={"T": OBJ}, response={"anyOf": [{"type": "string"}, REF_T]})
    md = render("md", judge(diff(a, b), a, b), a, b)
    assert "anyOf/T` · (type: string → T | string)" in md
    assert "(type: string → T | string)" in render("sarif", judge(diff(a, b), a, b), a, b)
    many = {f"Variant{i}": OBJ for i in range(12)}                            # too long to spell
    refs = [{"$ref": f"#/components/schemas/Variant{i}"} for i in range(12)]
    wide, wider = _api(schemas=many, response={"anyOf": refs[:11]}), _api(schemas=many, response={"anyOf": refs})
    assert "(type:" not in render("md", judge(diff(wide, wider), wide, wider), wide, wider)
    c = _api(response={"type": "integer"})
    assert "(type:" not in render("md", judge(diff(a, c), a, c), a, c)        # plain type change


def _patch(a: list[str], diff_lines: list[str]) -> list[str]:
    """*a* with a unified diff applied."""
    import re

    out, i = [], 0
    for line in diff_lines[2:]:
        if m := re.match(r"@@ -(\d+)(?:,(\d+))? ", line):
            start = int(m[1]) - (m[2] != "0")
            out += a[i:start]
            i = start
        elif line[0] in " -":
            assert a[i] == line[1:]
            i += 1
            out += [line[1:]] if line[0] == " " else []
        else:
            out.append(line[1:])
    return out + a[i:]


@pytest.mark.parametrize("seed", range(20))
def test_large_text_diffs_are_anchored_and_exact(seed: int, monkeypatch: pytest.MonkeyPatch) -> None:
    import difflib
    import random

    from specprism.core import report

    rng = random.Random(seed)
    a = [line for n in range(300) for line in (f"  S{n}:\n", "    kind: openapi.schema\n",
                                              "    attrs:\n", f"      type: {rng.choice('ab')}\n")]
    b = a[:]
    for _ in range(rng.randint(0, 12)):
        k = rng.randrange(len(b))
        edit = rng.randrange(3)
        if edit == 0:
            b[k] = "      type: c\n"
        elif edit == 1:
            del b[k]
        else:
            b.insert(k, rng.choice(["    attrs:\n", f"  T{k}:\n"]))
    monkeypatch.setattr(report, "LARGE", 0)
    anchored = report.unified(a, b, ("a", "b"))
    assert _patch(a, anchored) == b
    assert (anchored == []) == (a == b)
    monkeypatch.undo()
    assert report.unified(a, b, ("a", "b")) == list(difflib.unified_diff(a, b, "a", "b"))


def test_usage_rules_judge_event_schemas_by_their_direction() -> None:
    # OpenAI's Live-session events: schemas no operation refers to, sent to clients.
    from specprism.extractors.openapi import OpenAPIConfig, UsageRule

    def spec(seconds: str, required: list[str], config: OpenAPIConfig | None) -> Document:
        event = {"type": "object", "required": required,
                 "properties": {"seconds": {"type": seconds}, "eagerness": {"type": "string"}}}
        return Document.new(extract({"openapi": "3.1.0", "info": {"title": "t", "version": "1"},
                                     "components": {"schemas": {"LiveSessionUsage": event}}}, config))

    def severities(config: OpenAPIConfig | None) -> dict[str, str]:
        a, b = spec("number", [], config), spec("integer", ["eagerness"], config)
        return {f"{f.change.selector.rsplit('/', 1)[-1]} {f.change.attr}": f.severity
                for f in judge(diff(a, b), a, b, Knowhow(), Policy()).findings}

    assert severities(None) == {"seconds type": "breaking", "eagerness required": "breaking"}
    sent = OpenAPIConfig(usage=[UsageRule(match="api:schemas/LiveSession*", used_in=["output"])])
    assert set(severities(sent).values()) - {"info"} == set()


def test_a_ref_into_a_schema_does_not_take_its_required() -> None:
    x = {"type": "object", "required": ["a"], "properties": {"a": _s()}}
    a = _api({"X": x, "Body": {"type": "object", "properties": {"c": _s()}}},
             body={"$ref": "#/components/schemas/Body"})
    b = _api({"X": x, "Body": {"type": "object", "properties": {
        "c": _s(), "b": {"$ref": "#/components/schemas/X/properties/a"}}}}, body={"$ref": "#/components/schemas/Body"})
    assert judge(diff(a, b), a, b).ok                    # an optional request property is added


def test_a_ref_into_a_schema_carries_its_use() -> None:
    def api(values: list[str]) -> Document:
        x = {"type": "object", "properties": {"a": _s(enum=values)}}
        inner = {"$ref": "#/components/schemas/X/properties/a"}
        return _api({"X": x}, body={"type": "object", "properties": {"a": inner}},
                    response={"$ref": "#/components/schemas/X"})

    a, b = api(["p", "q"]), api(["p"])
    assert a.get("api:schemas/X").attrs["@used_in"] == ["input", "output"]
    assert not judge(diff(a, b), a, b).ok                # the request no longer accepts q


def test_a_whole_component_group_goes_like_its_components() -> None:
    body = {"content": {"application/json": {"schema": OBJ}}}
    a = _spec(paths={"/x": {"post": _op(None, None, None, False)}, "/y": {"get": _op(None, None, None, False)}},
              components={"requestBodies": {"Pet": body}, "schemas": {"Old": OBJ, "Keep": OBJ}})
    b = _spec(paths={"/x": {"post": _op(None, None, None, False)}}, components={"schemas": {"Keep": OBJ}})
    assert _severities(a, b) == {"removed api:requestBodies": "info", "removed api:schemas/Old": "info",
                                 "removed api:endpoints/GET ~1y": "breaking"}
    c = _spec(components={"schemas": {"Keep": OBJ}})                   # every endpoint gone
    assert _severities(a, c)["removed api:endpoints"] == "breaking"
