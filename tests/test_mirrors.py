"""
test_mirrors.py  -  ``mirrors: a``: changes under b that exactly repeat a linked change under a.

The verdict (a copy takes the api change's status, so one ``known_change``
is enough, and the exit code follows the records) and the display (``md``
shows a copy on its original's line and counts lines) are tested apart.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from specprism.cli import app
from specprism.core.diff import diff
from specprism.core.ir import Document, Node
from specprism.core.knowhow import Knowhow, drift, lint
from specprism.core.policy import Policy, SameAs, Verdict, judge
from specprism.core.report import render

API, IMPL = "api:schemas/Pet/properties/name", "impl:schemas/Pet/properties/name"
LINK = {"id": "pets", "kind": "equivalence", "a": "api:schemas/{model}", "b": "impl:schemas/{model}",
        "map": {"properties": "properties"}, "compare": ["type"], "mirrors": "a"}
EXPLAINED = {"id": "name-type", "kind": "known_change", "match": API, "reason": "name is a number now."}


def _side(ns: str, props: dict[str, dict[str, Any]]) -> Node:
    def group(name: str, *members: Node) -> Node:
        return Node(kind="openapi.group", name=name, children={m.name: m for m in members})

    pet = Node(kind="openapi.schema", name="Pet", attrs={"type": "object"}, children={"properties": group(
        "properties", *(Node(kind="openapi.property", name=n, attrs=a) for n, a in props.items()))})
    return Node(kind="openapi.api", name=ns, children={"schemas": group("schemas", pet)})


def _doc(api: dict[str, dict[str, Any]], impl: dict[str, dict[str, Any]]) -> Document:
    return Document.new(_side("api", api), _side("impl", impl))


STRING, INTEGER = {"name": {"type": "string"}}, {"name": {"type": "integer"}}


def _judge(base: Document, head: Document, *entries: dict[str, Any], policy: Policy | None = None) -> Verdict:
    kh = Knowhow.model_validate({"version": 3, "entries": [LINK, *entries]})
    return judge(diff(base, head) + drift(kh, head), base, head, kh, policy)


def _at(verdict: Verdict, selector: str, drift_id: str | None = None) -> Any:
    [f] = [f for f in verdict.findings if f.change.selector == selector and f.change.drift == drift_id]
    return f


# ---------------------------------------------------------------------------
# The verdict
# ---------------------------------------------------------------------------

def test_a_copy_takes_the_api_change_verdict_so_one_known_change_is_enough() -> None:
    v = _judge(_doc(STRING, STRING), _doc(INTEGER, INTEGER), EXPLAINED)
    copy = _at(v, IMPL)
    assert copy.same_as == SameAs(selector=API)
    assert (copy.status, copy.knowhow, copy.reasons) == ("explained", ["name-type"], ["name is a number now."])
    assert v.ok and len(v.findings) == 2                   # still two records


def test_without_mirrors_the_copy_is_judged_on_its_own() -> None:
    kh = Knowhow.model_validate({"version": 3, "entries": [{**LINK, "mirrors": None}, EXPLAINED]})
    base, head = _doc(STRING, STRING), _doc(INTEGER, INTEGER)
    v = judge(diff(base, head), base, head, kh)
    assert (_at(v, IMPL).same_as, _at(v, IMPL).status, v.ok) == (None, "unexplained", False)


@pytest.mark.parametrize("impl", [
    {"name": {"type": "number"}},                          # another new value
    {"name": {"type": "string", "format": "int64"}},       # another attr
])
def test_only_an_exact_repeat_is_a_copy(impl: dict[str, dict[str, Any]]) -> None:
    v = _judge(_doc(STRING, STRING), _doc(INTEGER, impl), EXPLAINED)
    impl_changes = [f for f in v.findings if f.namespace == "impl" and f.change.drift is None]
    assert impl_changes and all(f.same_as is None and f.status == "unexplained" for f in impl_changes)
    assert not v.ok


def test_a_removed_node_is_linked_in_the_base() -> None:
    gone = {"id": "gone", "kind": "known_change", "match": API, "ops": ["removed"], "reason": "dropped."}
    v = _judge(_doc(STRING, STRING), _doc({}, {}), gone)
    assert (_at(v, IMPL).same_as, _at(v, IMPL).status, v.ok) == (SameAs(selector=API), "explained", True)


def test_a_copy_of_a_drift_finding_keeps_its_own_verdict() -> None:
    v = _judge(_doc(STRING, STRING), _doc(STRING, INTEGER))     # the code changed, the spec did not
    change, finding = _at(v, IMPL), _at(v, IMPL, "pets")
    assert change.same_as == SameAs(selector=IMPL, drift="pets") and finding.same_as is None
    assert (change.status, change.severity, finding.severity) == ("unexplained", "breaking", "breaking")
    v = _judge(_doc(STRING, STRING), _doc(STRING, {**STRING, "age": {"type": "integer"}}))
    age = "impl:schemas/Pet/properties/age"                 # added in the code only: on one side only
    assert _at(v, age).same_as == SameAs(selector=age, drift="pets")


def test_mirrors_needs_a_drift_check() -> None:
    with pytest.raises(ValueError, match="mirrors need map or compare"):
        Knowhow.model_validate({"version": 3, "entries": [
            {"id": "x", "kind": "equivalence", "a": "api:a", "b": "impl:a", "mirrors": "a"}]})


# ---------------------------------------------------------------------------
# The display
# ---------------------------------------------------------------------------

def test_md_shows_a_copy_on_its_original_line_and_counts_lines() -> None:
    base, head = _doc(STRING, STRING), _doc(INTEGER, INTEGER)
    v = _judge(base, head)
    md = render("md", v, base, head)
    assert md.startswith("❌ **specprism: 1 unexplained breaking change**")
    assert "| breaking | 1 | 0 | 0 |" in md and "### `impl`" not in md
    assert f"- ❌ **modified** `{API}` · type: `string` → `integer`\n  <sub>also in `impl`</sub>" in md
    data = json.loads(render("json", v, base, head))       # records: both, the copy says what it repeats
    assert data["summary"]["breaking"]["unexplained"] == 2
    assert [f.get("same_as") for f in data["findings"]] == [None, {"selector": API}]
    sarif = json.loads(render("sarif", v, base, head))["runs"][0]["results"]
    assert [r["properties"].get("same_as") for r in sarif] == [None, {"selector": API}]


def test_md_shows_a_change_and_its_drift_finding_as_one_line_at_the_higher_severity() -> None:
    base, head = _doc(STRING, STRING), _doc(STRING, INTEGER)
    v = _judge(base, head, policy=Policy(drift_severity="warning"))
    md = render("md", v, base, head)
    assert md.startswith("❌ **specprism: 1 unexplained breaking change**")
    assert "| breaking | 1 | 0 | 0 |" in md and "| warning | 0 | 0 | 0 |" in md
    assert md.count(IMPL) == 1 and f"- ❌ **modified · drift** `{IMPL}`" in md
    assert "<sub>drift check: pets</sub>" in md


def test_lint_suggests_mirrors_for_two_sides_read_the_same_way() -> None:
    doc = _doc(STRING, STRING)
    plain = Knowhow.model_validate({"version": 3, "entries": [{**LINK, "mirrors": None}]})
    assert [str(i) for i in lint(plain, [doc])] == [
        "warning: pets: this equivalence links api and impl, read the same way; "
        "add mirrors: a to report repeated changes once"]
    assert lint(Knowhow.model_validate({"version": 3, "entries": [LINK]}), [doc]) == []
    assert lint(plain) == []                                # no documents: nothing to tell


# ---------------------------------------------------------------------------
# End to end: an intended change, explained once, passes
# ---------------------------------------------------------------------------

def test_check_passes_when_the_api_change_is_explained_and_impl_repeats_it(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if shutil.which("git") is None:
        pytest.skip("git not installed")
    monkeypatch.chdir(tmp_path)

    def spec(kind: str) -> str:
        return yaml.safe_dump({"openapi": "3.0.3", "info": {"title": "t", "version": "1"}, "paths": {}, "components": {
            "schemas": {"Pet": {"type": "object", "properties": {"name": {"type": kind}}}}}})

    def git(*args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                       check=True, capture_output=True)

    Path("specprism.yaml").write_text(yaml.safe_dump({"version": 1, "knowhow": "knowhow", "sources": [
        {"namespace": ns, "extractor": "openapi", "path": f"{ns}.yaml"} for ns in ("api", "impl")]}))
    Path("knowhow").mkdir()
    Path("knowhow/drift.knowhow.yaml").write_text(yaml.safe_dump({"version": 3, "entries": [LINK]}))
    for ns in ("api", "impl"):
        Path(f"{ns}.yaml").write_text(spec("string"))
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "v1")
    for ns in ("api", "impl"):
        Path(f"{ns}.yaml").write_text(spec("integer"))
    runner = CliRunner()
    assert runner.invoke(app, ["check", "--base", "HEAD"]).exit_code == 1
    Path("knowhow/intended.knowhow.yaml").write_text(yaml.safe_dump({"version": 3, "entries": [EXPLAINED]}))
    result = runner.invoke(app, ["check", "--base", "HEAD"])
    assert result.exit_code == 0, result.output
    assert "✅" in result.stdout
