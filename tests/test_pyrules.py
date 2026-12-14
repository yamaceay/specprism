"""
test_pyrules.py  -  The pyrules extractor: golden fixture project, rules, values, policy.
"""

from __future__ import annotations

import shutil
import subprocess
import textwrap
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from specprism.cli import app
from specprism.core.config import Project
from specprism.core.diff import diff
from specprism.core.gitio import DirFiles, files_at
from specprism.core.ir import Document
from specprism.core.policy import judge
from specprism.core.serialize import dump
from specprism.extractors import build
from specprism.extractors.pyrules import corpus, extract, module_name
from specprism.extractors.pyrules.index import Corpus, Module
from specprism.extractors.pyrules.model import RuleFile
from specprism.extractors.pyrules.values import render

PROJECT = Path(__file__).parent / "golden" / "pyrules" / "project"
runner = CliRunner()


def _build(root: Path) -> Document:
    project = Project.load(root / "specprism.yaml")
    return build(project, files_at(project.root, None))


def test_golden_project(update_golden: bool) -> None:
    with pytest.warns(UserWarning, match=r"config.py:17: name '\{arg:0\}' has no literal value"):
        actual = dump(_build(PROJECT))
    expected = PROJECT / "expected.yaml"
    if update_golden:
        expected.write_text(actual, encoding="utf-8")
    assert actual == expected.read_text(encoding="utf-8")


def _rules(*rules: dict[str, Any]) -> RuleFile:
    return RuleFile.model_validate({"version": 1, "rules": list(rules)})


def _corpus(**files: str) -> Corpus:
    return Corpus(Module(path, *module_name(path, ["src"]), textwrap.dedent(text))
                  for path, text in files.items())


def _ns(rules: RuleFile, **files: str) -> dict[str, Any]:
    return yaml.safe_load(dump(Document.new(extract(rules, _corpus(**files), "code"))))["code"]


MODELS = {"match": {"node": "class", "bases_any": ["pydantic.BaseModel"]},
          "id": "m", "group": "models", "collect": {"fields": "annotated_assignments"}}


# ---------------------------------------------------------------------------
# Matching and names
# ---------------------------------------------------------------------------

def test_aliases_relative_imports_and_project_bases() -> None:
    ns = _ns(_rules(MODELS), **{
        "src/app/__init__.py": "",
        "src/app/base.py": "import pydantic as pd\nclass Base(pd.BaseModel):\n    id: int\n",
        "src/app/sub/__init__.py": "from ..base import Base\nclass A(Base):\n    x: int\n",
        "src/app/sub/b.py": ("from . import A\nfrom .. import base\n"
                             "class B(A): ...\nclass C(base.Base): ...\n"),
        "src/other.py": "class BaseModel: ...\nclass D(BaseModel): ...\n",
    })
    assert sorted(ns["children"]["models"]["children"]) == [
        "app.base.Base", "app.sub.A", "app.sub.b.B", "app.sub.b.C"]


@pytest.mark.parametrize("path, expected", [
    ("src/app/models.py", ("app.models", False)),
    ("src/app/__init__.py", ("app", True)),
    ("lib/x.py", ("lib.x", False)),
])
def test_module_name(path: str, expected: tuple[str, bool]) -> None:
    assert module_name(path, ["src"]) == expected


def test_duplicate_names_report_both_locations() -> None:
    rules = _rules({**MODELS, "name": "{name}"})
    files = {"src/a.py": "from pydantic import BaseModel\nclass X(BaseModel): ...\n",
             "src/b.py": "\n\nfrom pydantic import BaseModel\nclass X(BaseModel): ...\n"}
    with pytest.raises(ValueError, match=r"duplicate name 'X' in group 'models': src/a.py:2 and src/b.py:4"):
        extract(rules, _corpus(**files), "code")


def test_syntax_errors_name_the_file() -> None:
    with pytest.raises(ValueError, match=r"src/bad.py:1"):
        _corpus(**{"src/bad.py": "class (:\n"})


@pytest.mark.parametrize("template, expected", [
    ("{arg:0}", ("A", False)),
    ("{arg:1}", (3, False)),
    ("{arg:2}", (["x", 1], False)),
    ("{kwarg:k}", ("some.call()", True)),
    ("{arg:0}-{arg:1}", ("A-3", False)),
    ("{arg:9}", None),
    ("{arg:9}-{arg:0}", None),
    ("{module}.{name}", ("m.env.get", False)),
])
def test_placeholders(template: str, expected: Any) -> None:
    c = _corpus(**{"src/m.py": "env.get('A', 3, ('x', 1), k=some.call())\n"})
    item = next(c.of("call"))
    assert render(template, item) == expected


# ---------------------------------------------------------------------------
# Rule file validation and lint
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad", [
    {"match": {"node": "class"}, "name": "{nope}"},
    {"match": {"node": "class"}, "name": "{arg:0}"},
    {"match": {"node": "call"}, "name": "{arg:x}"},
    {"match": {"node": "class"}, "name": "{class_attr}"},
    {"match": {"node": "class", "name_regex": "("}},
    {"match": {"node": "call", "bases_any": ["A"]}},
    {"match": {"node": "module"}},
    {"match": {"node": "class", "typo": 1}},
    {"match": {"node": "class"}, "collect": {"x": "nope"}},
    {"match": {"node": "class"}, "collect": {"x": "decorated_methods"}},
    {"match": {"node": "class"}, "collect": {"x": {"public_methods": ["a"]}}},
    {"match": {"node": "call"}, "collect": {"x": "annotated_assignments"}},
])
def test_invalid_rules_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        _rules({"id": "r", "group": "g", **bad})


def test_duplicate_rule_ids_rejected() -> None:
    with pytest.raises(ValueError, match="duplicate rule ids"):
        _rules({"id": "r", "group": "a", "match": {"node": "class"}},
               {"id": "r", "group": "b", "match": {"node": "class"}})


def test_presets_load_and_are_valid() -> None:
    rules = RuleFile.load(["preset:pydantic", "preset:dataclasses", "preset:typer"], Path("."))
    assert [r.id for r in rules.rules] == ["pydantic-models", "dataclasses", "typer-commands"]
    with pytest.raises(ValueError, match="not found"):
        RuleFile.load(["preset:nope"], Path("."))


EXPECTED_WARNING = "ignore:env-vars.*no literal value:UserWarning"


@pytest.mark.filterwarnings(EXPECTED_WARNING)
def test_rules_cli(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(PROJECT)
    out = runner.invoke(app, ["rules", "test", "rules.yaml", "--exclude", "**/tests/**"])
    assert out.exit_code == 0 and "handlers -> handlers: 1 match" in out.stdout
    lint = runner.invoke(app, ["rules", "lint", "rules.yaml", "preset:typer"])
    assert lint.exit_code == 0 and "several rules" in lint.output
    bad = tmp_path / "bad.yaml"
    bad.write_text("version: 1\nrules:\n  - {id: x, group: g, match: {node: call}, name: '{bases}'}\n")
    assert runner.invoke(app, ["rules", "lint", str(bad)]).exit_code == 1


# ---------------------------------------------------------------------------
# Diff + policy over code, at git revisions
# ---------------------------------------------------------------------------

@pytest.mark.filterwarnings(EXPECTED_WARNING)
def test_code_changes_are_judged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if shutil.which("git") is None:
        pytest.skip("git not installed")
    root = tmp_path / "p"
    shutil.copytree(PROJECT, root, ignore=shutil.ignore_patterns("expected.yaml"))

    def git(*args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                       cwd=root, check=True, capture_output=True)

    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "base")
    models = root / "src/app/models.py"
    models.write_text(models.read_text()
                      .replace('    currency: str = "EUR"\n', '    currency: str\n')
                      .replace("    payment_id: str\n", ""))

    base = build(Project.load(root / "specprism.yaml"), files_at(root, "HEAD"))
    head = _build(root)
    assert base.get("code:models/app.models.Refund/fields/payment_id") is not None
    findings = {(f.change.op, f.change.selector, f.change.attr): f.severity
                for f in judge(diff(base, head), base, head).findings}
    assert findings == {
        ("modified", "code:models/app.models.Payment/fields/currency", "default"): "warning",
        ("modified", "code:models/app.models.Payment/fields/currency", "required"): "breaking",
        ("removed", "code:models/app.models.Refund/fields/payment_id", None): "breaking",
    }

    monkeypatch.chdir(root)
    result = runner.invoke(app, ["check", "--base", "HEAD", "-f", "changes"])
    assert result.exit_code == 1 and "payment_id" in result.stdout


def test_dir_files_listing_skips_hidden_and_caches(tmp_path: Path) -> None:
    for p in ("a.py", ".git/x.py", "pkg/__pycache__/m.pyc", "pkg/m.py"):
        (tmp_path / p).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / p).write_text("")
    assert DirFiles(tmp_path).paths() == ["a.py", "pkg/m.py"]
    assert [m.path for m in corpus(DirFiles(tmp_path), ["pkg/**"], [], ["src"]).modules] == ["pkg/m.py"]
