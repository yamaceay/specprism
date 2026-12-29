"""
test_openapi.py  -  OpenAPI extractor: golden extractions + targeted behaviour.

Golden cases live in tests/golden/openapi/<case>/{input.yaml, expected.yaml}
plus an optional config.yaml (an OpenAPIConfig).
Regenerate with ``pytest --update-golden`` and review the git diff.
"""

from __future__ import annotations

import contextlib
import json
import random
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from specprism.core.compare import DiffConfig
from specprism.core.config import Source
from specprism.core.diff import diff
from specprism.core.gitio import DirFiles, Files, GitFiles
from specprism.core.ir import Document
from specprism.core.serialize import dump, dump_obj
from specprism.extractors import swagger2
from specprism.extractors.openapi import OpenAPI, OpenAPIConfig, UsageRule, extract, extract_file, load_spec

ROOT = Path(__file__).parent.parent
GOLDEN = Path(__file__).parent / "golden" / "openapi"
CASES = sorted(p.name for p in GOLDEN.iterdir() if p.is_dir() and (p / "input.yaml").exists())


# Golden cases that refer to a file on purpose that is not there: they must say so.
WARNS = {"schemas": r"\$ref other\.yaml#/components/schemas/Foo not followed"}


def _warns(case: str) -> contextlib.AbstractContextManager[object]:
    return pytest.warns(UserWarning, match=WARNS[case]) if case in WARNS else contextlib.nullcontext()


def _check_golden(path: Path, actual: str, update: bool) -> None:
    if update or not path.exists():
        path.write_text(actual, encoding="utf-8")
        if not update:
            pytest.fail(f"wrote missing golden file {path}; review and re-run")
    assert actual == path.read_text(encoding="utf-8")


def _config(case: Path) -> OpenAPIConfig:
    path = case / "config.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    return OpenAPIConfig.model_validate(raw)


def _doc(spec: dict[str, Any], config: OpenAPIConfig | None = None) -> Document:
    return Document.new(extract(spec, config))


def _spec(schemas: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"openapi": "3.1.0", "info": {"title": "t", "version": "1"},
            "components": {"schemas": schemas}, **extra}


@pytest.mark.parametrize("case", CASES)
def test_golden_extract(case: str, update_golden: bool) -> None:
    d = GOLDEN / case
    with _warns(case):
        doc = extract_file(d / "input.yaml", _config(d))
    _check_golden(d / "expected.yaml", dump(doc), update_golden)


@pytest.mark.parametrize("case", CASES)
def test_diff_with_itself_is_empty(case: str) -> None:
    d = GOLDEN / case
    with _warns(case):
        a, b = extract_file(d / "input.yaml", _config(d)), extract_file(d / "input.yaml", _config(d))
    assert diff(a, b) == []


@pytest.mark.parametrize("case", CASES)
def test_extraction_ignores_mapping_order(case: str) -> None:
    def shuffle(x: Any, rng: random.Random) -> Any:
        if isinstance(x, dict):
            items = list(x.items())
            rng.shuffle(items)
            return {k: shuffle(v, rng) for k, v in items}
        return [shuffle(v, rng) for v in x] if isinstance(x, list) else x

    d = GOLDEN / case
    spec = load_spec(d / "input.yaml")
    with _warns(case):
        expected = dump(_doc(spec, _config(d)))
        for seed in range(3):
            assert dump(_doc(shuffle(spec, random.Random(seed)), _config(d))) == expected


# ---------------------------------------------------------------------------
# Acceptance criteria (handoff §11, phase 2)
# ---------------------------------------------------------------------------

def test_reordering_oneof_variants_is_not_a_change() -> None:
    variants = [{"$ref": "#/components/schemas/A"}, {"title": "B", "type": "object"},
                {"type": "string"}, {"type": "null"}]
    schemas = {"A": {"type": "object"}}
    a = _doc(_spec({**schemas, "U": {"oneOf": variants}}))
    b = _doc(_spec({**schemas, "U": {"oneOf": variants[::-1]}}))
    assert diff(a, b) == []


def test_components_are_emitted_once_and_referenced() -> None:
    doc = extract_file(ROOT / "examples/payments_v2.yaml")
    assert doc.get("api:schemas/Payment/properties/amount").attrs["ref"] == "api:schemas/Money"
    assert not doc.get("api:schemas/Payment/properties/amount").children


def test_expand_refs_inlines_components_and_stops_at_cycles() -> None:
    spec = _spec({"Tree": {"type": "object", "properties": {"kids": {
        "type": "array", "items": {"$ref": "#/components/schemas/Tree"}}}}})
    doc = _doc(spec, OpenAPIConfig(rules=[{"match": "**", "expand_refs": True}]))
    assert doc.get("api:schemas/Tree/properties/kids/items/properties/kids/items").attrs == {
        "ref": "api:schemas/Tree"}


V1_CHANGED_LINES = 500   # `specprism diff examples/payments_v{1,2}.yaml` in 0.1.1


def test_payments_diff_is_smaller_than_v1(update_golden: bool) -> None:
    a, b = (extract_file(ROOT / f"examples/payments_v{i}.yaml") for i in (1, 2))
    changes = diff(a, b)
    assert 0 < len(changes) < V1_CHANGED_LINES

    obj = [c.model_dump(exclude_none=True, exclude={"source_a", "source_b"}) for c in changes]
    _check_golden(GOLDEN / "payments.changes.yaml", dump_obj(obj), update_golden)


# ---------------------------------------------------------------------------
# Canonicalization
# ---------------------------------------------------------------------------

def test_null_forms_are_equivalent() -> None:
    forms = [
        {"type": "string", "nullable": True},
        {"type": ["string", "null"]},
        {"type": ["null", "string"]},
        {"anyOf": [{"type": "string"}, {"type": "null"}]},
        {"oneOf": [{"type": "null"}, {"type": "string"}]},
    ]
    nodes = [_doc(_spec({"S": f})).get("api:schemas/S") for f in forms]
    assert all(n == nodes[0] for n in nodes)
    assert nodes[0].attrs == {"type": "string", "nullable": True}


def test_strict_profile_keeps_null_forms_apart() -> None:
    strict = OpenAPIConfig(profile="strict")
    a = _doc(_spec({"S": {"type": "string", "nullable": True}}), strict)
    b = _doc(_spec({"S": {"type": ["string", "null"]}}), strict)
    assert diff(a, b)


def test_const_is_a_one_value_enum() -> None:
    a = _doc(_spec({"S": {"type": "string", "enum": ["auto"]}}))
    b = _doc(_spec({"S": {"type": "string", "const": "auto"}}))
    assert diff(a, b) == []
    assert b.get("api:schemas/S").attrs == {"type": "string", "enum": ["auto"]}
    both = _doc(_spec({"S": {"const": "a", "enum": ["a", "b"]}})).get("api:schemas/S").attrs
    assert both == {"const": "a", "enum": ["a", "b"]}                    # left as written
    strict = OpenAPIConfig(profile="strict")
    assert diff(_doc(_spec({"S": {"enum": ["auto"]}}), strict), _doc(_spec({"S": {"const": "auto"}}), strict))


def test_a_one_member_union_is_its_member() -> None:
    plain = _doc(_spec({"S": {"$ref": "#/components/schemas/T", "description": "d"},
                        "T": {"type": "object"}}))
    for key in ("oneOf", "anyOf", "allOf"):
        wrapped = _doc(_spec({"S": {key: [{"$ref": "#/components/schemas/T"}], "description": "d",
                                    "discriminator": {"propertyName": "kind"}},
                              "T": {"type": "object"}}))
        assert diff(plain, wrapped) == [], key
    nested = _doc(_spec({"S": {"anyOf": [{"oneOf": [{"type": "string"}]}]}}))
    assert nested.get("api:schemas/S").attrs == {"type": "string"}
    clash = _doc(_spec({"S": {"type": "object", "allOf": [{"type": "string"}]}}))
    assert "allOf" in clash.get("api:schemas/S").children


def test_a_negated_type_list_is_the_types_it_leaves() -> None:
    a = _doc(_spec({"S": {"not": {"type": ["array", "string", "number", "boolean"]}}}))
    b = _doc(_spec({"S": {"type": ["object", "null"]}}))
    assert diff(a, b) == []
    assert a.get("api:schemas/S").attrs == {"type": "object", "nullable": True}
    kept = [{"not": {"type": "integer"}}, {"type": "object", "not": {"type": "string"}},
            {"not": {"type": "string", "pattern": "x"}}]
    for raw in kept:
        assert "not" in _doc(_spec({"S": raw})).get("api:schemas/S").children, raw
    assert _doc(_spec({"S": {"not": {"type": "string"}}})).get("api:schemas/S").attrs == {
        "type": ["array", "boolean", "number", "object"], "nullable": True}


def test_allof_is_compared_by_what_it_merges_to() -> None:
    base = {"type": "object", "properties": {"a": {"type": "integer", "nullable": True}, "b": {"type": "string"}}}
    a = _doc(_spec({"Base": base, "S": {"allOf": [
        {"$ref": "#/components/schemas/Base"},
        {"type": "object", "properties": {"a": {"type": "integer"}, "c": {"type": "string"}}}]}}))
    moved = _doc(_spec({"Base": base, "Mid": {"allOf": [
        {"$ref": "#/components/schemas/Base"},
        {"type": "object", "properties": {"a": {"type": "integer"}}}]}, "S": {"allOf": [
        {"$ref": "#/components/schemas/Mid"}, {"properties": {"c": {"type": "string"}}}]}}))
    assert [(c.op, c.selector) for c in diff(a, moved)] == [("added", "api:schemas/Mid")]
    assert moved.resolve("api:schemas/S/properties/b") is moved.get("api:schemas/Base/properties/b")
    assert moved.resolve("api:schemas/S/properties/c") is not None
    strict = OpenAPIConfig(profile="strict")                    # strict: allOf compared as written
    wrapped = _doc(_spec({"Base": base, "S": {"allOf": [{"$ref": "#/components/schemas/Base"}]}}), strict)
    assert diff(wrapped, _doc(_spec({"Base": base, "S": base}), strict), DiffConfig.strict())


def test_property_named_description_is_kept() -> None:
    doc = _doc(_spec({"S": {"type": "object", "description": "prose",
                            "properties": {"description": {"type": "string"}}}}))
    assert doc.get("api:schemas/S").attrs["doc"] == "prose"
    assert doc.get("api:schemas/S/properties/description").attrs == {"type": "string"}


def test_numbers_keep_their_type() -> None:
    attrs = _doc(_spec({"S": {"type": "integer", "minimum": 0, "maximum": 2.5}})).get("api:schemas/S").attrs
    assert type(attrs["minimum"]) is int and type(attrs["maximum"]) is float


def test_false_defaults_equal_absence() -> None:
    a = _doc(_spec({"S": {"type": "string", "deprecated": False, "readOnly": False}}))
    b = _doc(_spec({"S": {"type": "string"}}))
    assert diff(a, b) == []


def test_schema_keywords_stating_their_default_equal_absence() -> None:
    plain = _doc(_spec({"S": {"type": "object"}, "L": {"type": "array"}}))
    stated = _doc(_spec({"S": {"type": "object", "additionalProperties": True, "minProperties": 0,
                               "propertyNames": {}},
                         "L": {"type": "array", "items": {}, "minItems": 0}}))
    assert diff(plain, stated) == []
    closed = _doc(_spec({"S": {"type": "object", "additionalProperties": False, "minProperties": 1},
                         "L": {"type": "array", "items": {"type": "string"}}}))
    assert {(c.selector, c.attr) for c in diff(plain, closed)} == {
        ("api:schemas/S", "additionalProperties"), ("api:schemas/S", "minProperties"),
        ("api:schemas/L/items", None)}


def test_union_members_whose_made_up_name_changed() -> None:
    obj = {"type": "object", "properties": {"a": {"type": "string"}, "b": {"type": "integer"}}}

    def doc(member: dict, **schemas: dict) -> Document:
        return _doc(_spec({"U": {"anyOf": [{"type": "string"}, member]}, **schemas}))

    a = doc({**obj, "title": "old_param"})
    assert diff(a, doc({**obj, "title": "new_param"})) == []                    # same member, new title
    changes = diff(doc({"$ref": "#/components/schemas/X"}, X=obj),
                   doc({"$ref": "#/components/schemas/Y"}, X=obj, Y=obj))      # same target, new name
    assert [(c.op, c.selector) for c in changes] == [("added", "api:schemas/Y")]
    grown = {**obj, "title": "new_param", "properties": {**obj["properties"], "c": {"type": "string"}}}
    assert [(c.op, c.selector) for c in diff(a, doc(grown)) if c.attr != "title"] == [
        ("renamed", "api:schemas/U/anyOf/new_param"), ("added", "api:schemas/U/anyOf/new_param/properties/c")]


def test_path_parameters_are_merged_and_overridden() -> None:
    spec = _spec({}, paths={"/x/{id}": {
        "parameters": [{"name": "id", "in": "path", "required": True},
                       {"name": "q", "in": "query"}],
        "get": {"parameters": [{"name": "q", "in": "query", "required": True}], "responses": {}},
    }})
    doc = _doc(spec)
    assert doc.get("api:endpoints/GET ~1x~1{id}/parameters/path/id").attrs == {
        "in": "path", "name": "id", "required": True}
    assert doc.get("api:endpoints/GET ~1x~1{id}/parameters/query/q").attrs == {
        "in": "query", "name": "q", "required": True}


def test_a_parameter_ref_replaced_by_an_equal_inline_parameter_is_no_change() -> None:
    param = {"name": "per_page", "in": "query", "schema": {"type": "integer"}}

    def spec(use: dict[str, Any]) -> Document:
        return _doc({**_spec({}, paths={"/x": {"get": {"parameters": [use], "responses": {}}}}),
                     "components": {"parameters": {"per-page": param}}})

    assert diff(spec({"$ref": "#/components/parameters/per-page"}), spec(param)) == []
    assert [(c.op, c.attr) for c in diff(spec({"$ref": "#/components/parameters/per-page"}),
                                         spec({**param, "required": True}))] == [("modified", "required")]


def test_scoped_rule_overrides_profile() -> None:
    spec = _spec({"E": {"enum": ["b", "a"]}, "F": {"enum": ["b", "a"]}})
    doc = _doc(spec, OpenAPIConfig(rules=[{"match": "api:schemas/F", "sort_enums": False}]))
    assert doc.get("api:schemas/E").attrs["enum"] == ["a", "b"]
    assert doc.get("api:schemas/F").attrs["enum"] == ["b", "a"]


def test_namespace_is_configurable() -> None:
    doc = _doc(_spec({"S": {"type": "string"}, "T": {"$ref": "#/components/schemas/S"}}),
               OpenAPIConfig(namespace="pub"))
    assert doc.get("pub:schemas/T").attrs == {"ref": "pub:schemas/S"}


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

def test_nodes_carry_yaml_source_lines() -> None:
    doc = extract_file(ROOT / "examples/payments_v2.yaml")
    lines = (ROOT / "examples/payments_v2.yaml").read_text().splitlines()
    for sel, needle in [("api:schemas/Money", "Money:"), ("api:schemas/Money/properties/amount", "amount:"),
                        ("api:endpoints/POST ~1payments", "post:")]:
        src = doc.get(sel).source
        assert src.file.endswith("payments_v2.yaml")
        assert needle in lines[src.line - 2] + lines[src.line - 1]   # key line or first body line


def test_load_json_and_reject_non_openapi(tmp_path: Path) -> None:
    spec = _spec({"S": {"type": "number", "minimum": 1e5}})
    (tmp_path / "s.json").write_text(json.dumps(spec))
    assert extract_file(tmp_path / "s.json").get("api:schemas/S").attrs["minimum"] == 1e5

    (tmp_path / "other.yaml").write_text("asyncapi: 3.0.0\n")
    with pytest.raises(ValueError, match="not an OpenAPI 3.x or Swagger 2.0 document"):
        load_spec(tmp_path / "other.yaml")


SWAGGER = ROOT / "tests" / "swagger2"


def test_swagger_2_extracts_like_its_openapi_3_version() -> None:
    v2, v3 = extract_file(SWAGGER / "petstore_v2.yaml"), extract_file(SWAGGER / "petstore_v3.yaml")
    assert v2.get("api").attrs.pop("swagger") == "2.0" and v3.get("api").attrs.pop("openapi") == "3.0.3"
    assert diff(v2, v3) == []
    assert len(list(v2.walk())) > 80                     # every part listed in the converter took part


def test_swagger_2_shared_body_takes_the_operations_media_types(tmp_path: Path) -> None:
    (tmp_path / "s.yaml").write_text("""swagger: "2.0"
info: {title: t, version: "1"}
parameters:
  pet: {name: pet, in: body, schema: {type: object}}
paths:
  /json: {post: {parameters: [{$ref: "#/parameters/pet"}], responses: {"200": {description: ok}}}}
  /xml:
    post:
      consumes: [application/xml]
      parameters: [{$ref: "#/parameters/pet"}]
      responses: {"200": {description: ok}}
""")
    doc = extract_file(tmp_path / "s.yaml")
    assert doc.get("api:endpoints/POST ~1json/request").attrs["ref"] == "api:requestBodies/pet"
    assert doc.get("api:endpoints/POST ~1xml/request/content/application~1xml/schema") is not None
    assert doc.get("api:requestBodies/pet/content/application~1json/schema") is not None


def test_swagger_2_literal_data_stays_as_written() -> None:
    data = {"name": "a.txt", "type": "file", "x-nullable": True, "$ref": "#/definitions/Pet"}
    s = {"type": "object", "example": data, "default": data, "enum": [data], "x-meta": data,
         "properties": {"f": {"type": "file", "example": data}}}
    out = swagger2.convert({"swagger": "2.0", "definitions": {"S": s}})["components"]["schemas"]["S"]
    assert out["example"] == out["default"] == out["enum"][0] == out["x-meta"] == data
    assert out["properties"]["f"] == {"type": "string", "format": "binary", "example": data}


def test_swagger_2_nodes_point_into_the_2_0_file() -> None:
    doc, lines = extract_file(SWAGGER / "petstore_v2.yaml"), (SWAGGER / "petstore_v2.yaml").read_text().splitlines()
    for sel, needle in [("api:schemas/Pet", "Pet:"), ("api:endpoints/POST ~1pets~1{id}~1photo", "post:"),
                        ("api:endpoints/GET ~1pets/responses/200", '"200":')]:
        src = doc.get(sel).source
        assert src.file.endswith("petstore_v2.yaml")
        assert needle in lines[src.line - 2] + lines[src.line - 1]   # key line or first body line


def test_swagger_2_without_an_equivalent_is_warned(tmp_path: Path) -> None:
    (tmp_path / "s.yaml").write_text("""swagger: "2.0"
info: {title: t, version: "1"}
paths:
  /x:
    get:
      schemes: [http]
      parameters:
        - {name: ids, in: query, type: array, items: {type: string}, collectionFormat: tsv}
        - {name: tags, in: formData, type: array, items: {type: string}, collectionFormat: tsv}
      responses:
        "200":
          description: ok
          schema: {type: object}
          headers: {X-Ids: {type: array, items: {type: string}, collectionFormat: pipes}}
          examples: {text/csv: "a,b"}
  /y:
    get:
      responses:
        "200": {description: ok, schema: {$ref: "#/paths/~1x/get/responses/200/schema"}}
securityDefinitions:
  o: {type: oauth2, flow: device, tokenUrl: https://example.com/token, scopes: {}}
""")
    with pytest.warns(UserWarning) as caught:
        doc = extract_file(tmp_path / "s.yaml")
    messages = [str(w.message) for w in caught]
    assert any("s.yaml:8: Swagger 2.0 collectionFormat tsv in query has no OpenAPI 3" in m for m in messages)
    assert any("s.yaml:9: Swagger 2.0 collectionFormat tsv in formData has no OpenAPI 3" in m for m in messages)
    assert any("Swagger 2.0 schemes ['http'] without a host has no OpenAPI 3 equivalent" in m for m in messages)
    assert any("collectionFormat pipes in a header has no OpenAPI 3 equivalent" in m for m in messages)
    assert any("examples for text/csv, not a media type the response has: dropped" in m for m in messages)
    assert any("oauth2 flow 'device' is unknown: read as implicit" in m for m in messages)
    assert any("$ref #/paths/~1x/get/responses/200/schema points into a 2.0 structure" in m for m in messages)
    assert doc.get("api:endpoints/GET ~1x/parameters/query/ids") is not None



def test_syntax_errors_name_the_file_line_and_column(tmp_path: Path) -> None:
    (tmp_path / "bad.yaml").write_text("openapi: 3.1.0\npaths: [1\ninfo: {}\n")
    with pytest.raises(ValueError, match=r"bad\.yaml:3:5: .*expected ',' or '\]'"):
        load_spec(tmp_path / "bad.yaml")
    (tmp_path / "bad.json").write_text('{"openapi": "3.1.0"\n "info": {}}')
    with pytest.raises(ValueError, match=r"bad\.json:2:2: Expecting ',' delimiter"):
        load_spec(tmp_path / "bad.json")


def test_c1_control_characters_are_replaced_with_a_warning(tmp_path: Path) -> None:
    (tmp_path / "c1.yaml").write_text("openapi: 3.1.0\ninfo:\n  title: t\n  description: caf\x83 \x9d\n")
    with pytest.warns(UserWarning, match=r"c1\.yaml:4: control characters replaced with U\+FFFD \(2 in all\)"):
        spec = load_spec(tmp_path / "c1.yaml")
    assert spec["info"]["description"] == "caf\ufffd \ufffd"


def test_yaml_is_read_with_libyaml_when_installed_and_pyyaml_when_it_refuses(tmp_path: Path) -> None:
    from specprism.extractors.openapi import _LOADERS

    assert [b.__mro__[1] for b in _LOADERS] == list(dict.fromkeys(
        (getattr(yaml, "CSafeLoader", yaml.SafeLoader), yaml.SafeLoader)))
    (tmp_path / "tab.yaml").write_text("openapi: 3.1.0\ninfo:\n  title: t\n  description: |-\n    a\n    \t\n    b\n")
    assert load_spec(tmp_path / "tab.yaml")["info"]["description"] == "a\n\t\nb"


def test_empty_names_round_trip_and_diff() -> None:
    from specprism.core.serialize import read

    path = GOLDEN / "empty_names/input.yaml"
    doc = extract_file(path)
    assert read(dump(doc))[0].root == doc.root
    assert doc.get("api:schemas/Form/properties/~e").attrs == {"type": "string"}
    assert doc.resolve("api:endpoints/POST ~1forms/request/content/~e/schema/properties/~e") is not None
    other = extract_file(path, OpenAPIConfig())
    other.get("api:schemas/Form/properties/~e").attrs["type"] = "integer"
    assert [(c.op, c.selector) for c in diff(doc, other)] == [("modified", "api:schemas/Form/properties/~e")]


def test_a_parameter_without_a_name_is_skipped_with_a_warning(tmp_path: Path) -> None:
    (tmp_path / "s.yaml").write_text("openapi: 3.1.0\ninfo: {title: t, version: '1'}\npaths:\n  /x:\n    get:\n"
                                     "      parameters:\n        - {name: '', in: query}\n        - {name: q}\n"
                                     "      responses: {'204': {description: d}}\n")
    with pytest.warns(UserWarning) as caught:
        doc = extract_file(tmp_path / "s.yaml")
    assert [str(w.message).split("s.yaml:")[1] for w in caught] == [
        "7: parameter without 'in' or 'name': skipped", "8: parameter without 'in' or 'name': skipped"]
    assert doc.get("api:endpoints/GET ~1x/parameters") is None


def test_info_keys_never_collide_with_top_level_keys() -> None:
    api = extract({"openapi": "3.1.0", "x-team": "top",
                   "info": {"title": "t", "version": "1", "description": "d", "x-team": "info",
                            "contact": {"name": "c"}}})
    assert api.attrs == {"openapi": "3.1.0", "x-team": "top", "info.x-team": "info", "info.title": "t",
                         "info.version": "1", "info.contact.name": "c", "doc": "d"}


def test_source_keys_starting_with_at_stay_ordinary_attrs() -> None:
    def schema(**keys: Any) -> dict[str, Any]:
        api = extract(_spec({"S": {"type": "object", **keys}}))
        return api.children["schemas"].children["S"].attrs

    assert schema(**{"@context": "https://schema.org", "@kind": "x"}) == {
        "type": "object", "x-@context": "https://schema.org", "x-@kind": "x"}
    a, b = (Document.new(extract(_spec({"S": {"@id": v}}))) for v in ("1", "2"))
    assert [c.attr for c in diff(a, b)] == ["x-@id"]                       # diffed like any other
    with pytest.raises(ValueError, match="would both be"):
        schema(**{"@id": "a", "x-@id": "b"})


def test_usage_rules_give_unreferenced_components_a_direction() -> None:
    spec = _spec({"Event": {"type": "object", "properties": {"usage": {"$ref": "#/components/schemas/Usage"}}},
                  "Usage": {"type": "object"}, "Body": {"type": "object"}},
                 paths={"/x": {"post": {"requestBody": {"content": {"application/json": {
                     "schema": {"$ref": "#/components/schemas/Body"}}}}, "responses": {}}}})

    def used(config: OpenAPIConfig | None = None) -> dict[str, Any]:
        doc = _doc(spec, config)
        return {name: doc.get(f"api:schemas/{name}").attrs.get("@used_in") for name in ("Event", "Usage", "Body")}

    assert used() == {"Event": None, "Usage": None, "Body": ["input"]}
    assert used(OpenAPIConfig(usage=[UsageRule(match="api:schemas/Event", used_in=["output"]),
                                     UsageRule(match="api:schemas/B*", used_in=["output"])])) == {
        "Event": ["output"], "Usage": ["output"], "Body": ["input", "output"]}   # through refs; added to operations'


@pytest.mark.parametrize("rule", [{"match": "api:~e*", "used_in": ["output"]}, {"match": "api:**", "used_in": []},
                                  {"match": "api:**", "used_in": ["sideways"]}])
def test_usage_rules_are_validated(rule: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        OpenAPIConfig.model_validate({"usage": [rule]})


# -- refs into other files ------------------------------------------------------

def _write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


def _project(root: Path, files: Files | None = None, path: str = "api/openapi.yaml") -> Document:
    """The OpenAPI source *path* of a project at *root*, read through *files* (the working tree by default)."""
    source = Source(namespace="api", extractor="openapi", path=path)
    return Document.new(OpenAPI().extract(source, files or DirFiles(root), root), producer="test", inputs=[])


SPLIT = {
    "api/openapi.yaml": """openapi: 3.1.0
info: {title: pets, version: "1"}
paths:
  /pets:
    post:
      requestBody:
        content:
          application/json:
            schema: {$ref: "#/components/schemas/Pet"}
      responses:
        default:
          content:
            application/json:
              schema: {$ref: "../common/Error.yaml#/Error"}
components:
  schemas:
    Pet: {$ref: "schemas/Pet.yaml"}
    Error: {$ref: "../common/Error.yaml#/Error"}
""",
    "api/schemas/Pet.yaml": """type: object
properties:
  name: {type: string}
  owner: {$ref: "#/$defs/Owner"}
  error: {$ref: "../openapi.yaml#/components/schemas/Error"}
$defs:
  Owner: {type: string}
""",
    "common/Error.yaml": "Error:\n  type: object\n  properties:\n    code: {type: integer}\n",
}


def test_refs_into_other_files_are_read_relative_to_the_file_they_are_in(tmp_path: Path) -> None:
    doc = _project(_write(tmp_path, SPLIT), path="./api/openapi.yaml")
    pet = doc.get("api:schemas/Pet")
    assert pet.source.file == "api/schemas/Pet.yaml"
    assert doc.get("api:schemas/Pet/properties/owner").attrs["type"] == "string"
    assert doc.get("api:schemas/Pet/properties/error").attrs == {"ref": "api:schemas/Error"}   # back to the spec
    request = doc.get("api:endpoints/POST ~1pets/request/content/application~1json/schema")
    assert request.attrs["ref"] == "api:schemas/Pet"
    code = doc.get("api:endpoints/POST ~1pets/responses/default/content/application~1json/schema/properties/code")
    assert code.attrs["type"] == "integer" and code.source.file == "common/Error.yaml"


def test_a_change_in_another_file_is_reported_once_where_the_component_is(tmp_path: Path) -> None:
    a = _project(_write(tmp_path / "a", SPLIT))
    b = _project(_write(tmp_path / "b", SPLIT | {"api/schemas/Pet.yaml": SPLIT["api/schemas/Pet.yaml"].replace(
        "name: {type: string}", "name: {type: integer}")}))
    assert [str(c.selector) for c in diff(a, b)] == ["api:schemas/Pet/properties/name"]


def test_a_ref_cycle_across_files_ends(tmp_path: Path) -> None:
    root = _write(tmp_path, {
        "openapi.yaml": "openapi: 3.1.0\ninfo: {title: t, version: '1'}\npaths: {}\n"
                        "components:\n  schemas:\n    A: {$ref: a.yaml}\n",
        "a.yaml": "type: object\nproperties:\n  b: {$ref: b.yaml}\n",
        "b.yaml": "type: object\nproperties:\n  a: {$ref: a.yaml}\n",
    })
    doc = extract_file(root / "openapi.yaml")
    assert doc.get("api:schemas/A/properties/b/properties/a").attrs == {"$ref": "a.yaml"}


@pytest.mark.parametrize(("ref", "why"), [
    ("https://example.com/a.yaml", "URLs are not fetched"),
    ("../outside.yaml", "outside the project"),
    ("missing.yaml", ".*missing.yaml not read"),
    ("other.yaml#/Nope", "#/Nope not found in"),
])
def test_refs_that_are_not_followed_are_kept_and_warned(tmp_path: Path, ref: str, why: str) -> None:
    (tmp_path / "outside.yaml").write_text("type: string\n")
    root = _write(tmp_path / "p", {"other.yaml": "Yes: {type: string}\n",
                                   "openapi.yaml": "openapi: 3.1.0\ninfo: {title: t, version: '1'}\npaths: {}\n"
                                                   f"components:\n  schemas:\n    A: {{$ref: '{ref}'}}\n"})
    with pytest.warns(UserWarning, match=rf"openapi\.yaml:6: \$ref .* not followed: {why}"):
        doc = extract_file(root / "openapi.yaml")
    assert doc.get("api:schemas/A").attrs == {"$ref": ref}


def test_refs_into_other_files_are_read_at_a_git_revision(tmp_path: Path) -> None:
    import subprocess

    root = _write(tmp_path, SPLIT)
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "v1"]):
        subprocess.run(["git", "-C", str(root), *args], check=True)
    (root / "api/schemas/Pet.yaml").write_text("type: string\n")          # the working tree moves on
    at_head, now = _project(root, GitFiles(root, "HEAD")), _project(root)
    assert at_head.get("api:schemas/Pet/properties/name") and not now.get("api:schemas/Pet/properties")


def test_a_spec_outside_the_reader_root_follows_refs_inside_its_own_directory(tmp_path: Path) -> None:
    root = _write(tmp_path, SPLIT)
    with pytest.warns(UserWarning, match="outside the project"):        # absolute path: api/ is the boundary
        doc = extract_file(root / "api/openapi.yaml")
    assert doc.get("api:schemas/Pet/properties/owner").attrs["type"] == "string"


def test_parameter_and_header_defaults_read_as_absent(tmp_path: Path) -> None:
    def spec(query: str, path: str, header: str) -> Path:
        f = tmp_path / f"s{len(list(tmp_path.iterdir()))}.yaml"
        f.write_text(f"""openapi: 3.0.3
info: {{title: t, version: "1"}}
paths:
  /x/{{id}}:
    get:
      parameters:
        - {{name: ids, in: query, schema: {{type: array}}{query}}}
        - {{name: id, in: path, required: true, schema: {{type: string}}{path}}}
      responses:
        "200":
          description: ok
          headers: {{X-Ids: {{schema: {{type: array}}{header}}}}}
""")
        return f

    plain = extract_file(spec("", "", ""))
    written = extract_file(spec(", style: form, explode: true", ", style: simple, explode: false",
                                ", style: simple, explode: false"))
    assert diff(plain, written) == []
    other = extract_file(spec(", explode: false", ", style: label", ", explode: true"))
    params = "api:endpoints/GET ~1x~1{id}/parameters"
    assert other.get(f"{params}/query/ids").attrs["explode"] is False
    assert other.get(f"{params}/path/id").attrs["style"] == "label"
    assert other.get("api:endpoints/GET ~1x~1{id}/responses/200/headers/x-ids").attrs["explode"] is True


def test_refs_into_a_schema_point_at_its_node(tmp_path: Path) -> None:
    # each level holds two refs into the next: copied in place, 2**12 copies
    deep = "#/components/schemas/Root/properties"
    levels = {f"n{i}": {"type": "object", "properties": {"l": {"$ref": f"{deep}/n{i + 1}"},
                                                         "r": {"$ref": f"{deep}/n{i + 1}"}}}
              for i in range(12)} | {"n12": {"type": "string"}}
    spec = {"openapi": "3.0.3", "info": {"title": "t", "version": "1"}, "paths": {},
            "components": {"schemas": {"Root": {"type": "object", "properties": levels},
                                       "Alt": {"allOf": [{"title": "Base", "type": "object"}],
                                               "properties": {"p": {"$ref": "#/components/schemas/Alt/allOf/0"}}},
                                       "Or": {"oneOf": [{"type": "null"}, {"enum": ["a"]}, {"enum": ["b"]}],
                                              "properties": {"q": {"$ref": "#/components/schemas/Or/oneOf/1"}}}}}}
    (tmp_path / "s.yaml").write_text(json.dumps(spec))
    doc = extract_file(tmp_path / "s.yaml")
    assert sum(1 for _ in doc.walk()) < 100
    assert doc.get("api:schemas/Root/properties/n0/properties/l").attrs["ref"] == "api:schemas/Root/properties/n1"
    # the one-member allOf is folded into Alt, so there is no node to point at
    assert doc.get("api:schemas/Alt/properties/p").attrs["$ref"] == "#/components/schemas/Alt/allOf/0"
    # a member named by its position, which the folded null member shifts, is copied
    assert doc.get("api:schemas/Or/properties/q").attrs == {"enum": ["a"]}
    spec["components"]["schemas"]["Root"]["properties"] = {k: v for k, v in levels.items() if k >= "n10"}
    expanded = _doc(spec, OpenAPIConfig(rules=[{"match": "**", "expand_refs": True}]))
    assert expanded.get("api:schemas/Root/properties/n10/properties/l/properties/r").attrs == {"type": "string"}


def test_ref_siblings_are_dropped_only_when_asked_and_ignored_by_the_version() -> None:
    sibling = {"$ref": "#/components/schemas/Pet", "readOnly": True, "description": "the pet"}
    spec = _spec({"Pet": {"type": "object"}, "Owner": {"type": "object", "properties": {"pet": sibling}}})
    drop = OpenAPIConfig(rules=[{"match": "**", "drop_ref_siblings": True}])
    pet = "api:schemas/Owner/properties/pet"
    assert _doc(spec).get(pet).attrs == {"ref": "api:schemas/Pet", "readOnly": True, "doc": "the pet"}
    assert _doc(spec, drop).get(pet).attrs["readOnly"] is True          # 3.1 allows siblings
    for version in ({"openapi": "3.0.3"}, {"swagger": "2.0"}):
        old = {**{k: v for k, v in spec.items() if k != "openapi"}, **version}
        assert _doc(old).get(pet).attrs["readOnly"] is True              # kept by default
        assert _doc(old, drop).get(pet).attrs == {"ref": "api:schemas/Pet"}
    # also where allOf members are read through their refs to be merged
    spec["components"]["schemas"]["Owner"] = {"allOf": [{**sibling, "$ref": "#/components/schemas/Pet"},
                                                        {"type": "object", "properties": {"a": {"type": "string"}}}]}
    flat = OpenAPIConfig(rules=[{"match": "**", "drop_ref_siblings": True, "flatten_allof": True,
                                 "expand_refs": True}])
    old = {**{k: v for k, v in spec.items() if k != "openapi"}, "openapi": "3.0.3"}
    assert "readOnly" not in _doc(old, flat).get("api:schemas/Owner").attrs
    assert _doc(old, flat.model_copy(update={"rules": [
        r.model_copy(update={"drop_ref_siblings": False}) for r in flat.rules]})).get(
        "api:schemas/Owner").attrs["readOnly"] is True
