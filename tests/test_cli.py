"""
test_cli.py  -  Commands and exit codes, on spec files and on a git project.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import warnings
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from specprism import service
from specprism.cli import app
from specprism.core.config import Project
from specprism.core.gitio import DirFiles, classify

ROOT = Path(__file__).parent.parent
EX = ROOT / "examples"
V1, V2, KH = str(EX / "payments_v1.yaml"), str(EX / "payments_v2.yaml"), str(EX / "payments.knowhow.yaml")

runner = CliRunner()


def run(*args: str, code: int = 0) -> str:
    result = runner.invoke(app, list(args))
    assert result.exit_code == code, result.output
    return result.stdout


def fail(*args: str) -> str:
    """Run a command that must exit with 2; return its error output."""
    result = runner.invoke(app, list(args))
    assert result.exit_code == 2, result.output
    return result.stderr


# ---------------------------------------------------------------------------
# Two spec files
# ---------------------------------------------------------------------------

def test_check_exit_codes() -> None:
    assert "✅" in run("check", V1, V2, "--knowhow", KH)
    assert "❌" in run("check", V1, V2, code=1)
    run("check", V1, V1)


def test_diff_formats_and_exit_code() -> None:
    assert "+++ " in run("diff", V1, V2)
    changes = yaml.safe_load(run("diff", V1, V2, "-f", "changes"))
    removed = {"op": "removed", "selector": "api:schemas/Payment/properties/status"}
    assert removed.items() <= changes[10].items()
    assert json.loads(run("diff", V1, V2, "-f", "json"))["ok"] is False
    run("diff", V1, V2, "--exit-code", code=1)
    run("diff", V1, V1, "--exit-code")


def test_ignore_attr_and_v1_flag() -> None:
    def ops(*extra: str) -> list[str]:
        return [c["attr"] for c in yaml.safe_load(run("diff", V1, V2, "-f", "changes", *extra))
                if c["op"] == "modified"]

    assert "doc" in ops()
    assert "doc" not in ops("--ignore-attr", "doc")
    assert ops("--ignore-attr", "doc") == ops("--no-descriptions")


def test_switches_layer_on_the_config() -> None:
    assert "ref: api:schemas/Money" in run("show", "api:schemas/Payment", V2)
    assert "ref: api:schemas/Money" not in run("show", "api:schemas/Payment", V2, "--expand-refs")
    changes = run("diff", V1, V2, "-f", "changes", "--detect-renames", "--ignore-attr", "doc")
    ops = {c["op"] for c in yaml.safe_load(changes)}
    assert "renamed" in ops
    run("extract", V2, "--rev", "HEAD", code=2)


def test_sarif(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(Path(V2).parent.parent)   # URIs are relative to the working directory
    log = json.loads(run("check", V1, V2, "--knowhow", KH, "-f", "sarif"))
    results = log["runs"][0]["results"]
    assert log["version"] == "2.1.0" and results
    assert all("suppressions" in r for r in results if r["properties"]["severity"] == "breaking")
    assert all(r["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] == "examples/payments_v2.yaml"
               for r in results)


def test_show_suppressed() -> None:
    hidden = run("diff", V1, V2, "-f", "changes", "--knowhow", KH)
    shown = run("diff", V1, V2, "-f", "changes", "--knowhow", KH, "--show-suppressed")
    assert "InternalAuditEntry" not in hidden and "suppressed" in shown


def test_extract_show_and_parse_alias() -> None:
    assert "\napi:\n  kind: openapi.api" in run("extract", V2)
    assert "ref: api:schemas/Money" in run("show", "api:schemas/Payment", V2)
    run("show", "api:schemas/Nope", V2, code=2)
    assert "minimum: 0.01" in run("show", "api:schemas/Payment/properties/amount/properties/amount", V2)
    assert run("parse", V2).startswith("api:")


@pytest.mark.parametrize("args", [
    ["check"],                                     # no project, no specs
    ["diff", V1],                                  # one spec
    ["check", V1, "missing.yaml"],                 # unreadable
    ["check", V1, V2, "--knowhow", V1],            # not know-how
    ["check", V1, V2, "-f", "nope"],               # bad option value
])
def test_usage_errors_exit_2(args: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    run(*args, code=2)


def test_knowhow_lint_and_migrate(tmp_path: Path) -> None:
    run("knowhow", "lint", KH, "--spec", V1, "--spec", V2)
    bad = tmp_path / "bad.knowhow.yaml"
    bad.write_text(yaml.safe_dump({"version": 3, "entries": [
        {"id": "x", "kind": "note", "match": "api:nope", "text": "t"},
        {"id": "x", "kind": "note", "match": "api", "text": "t"}]}))
    result = runner.invoke(app, ["knowhow", "lint", str(bad), "--spec", V1])
    assert result.exit_code == 1 and "duplicate id" in result.output and "matches no node" in result.output

    old = ROOT / "tests/golden/knowhow_migrate/payments.v2.yaml"
    out = run("knowhow", "migrate", str(old), "--a", V1, "--b", V2)
    assert yaml.safe_load(out)["version"] == 3


# ---------------------------------------------------------------------------
# Project + git revisions
# ---------------------------------------------------------------------------

@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    if shutil.which("git") is None:
        pytest.skip("git not installed")

    def git(*args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                       cwd=tmp_path, check=True, capture_output=True)

    (tmp_path / "specprism.yaml").write_text(yaml.safe_dump({
        "version": 1,
        "sources": [{"namespace": "api", "extractor": "openapi", "path": "spec/openapi.yaml"}],
        "knowhow": "knowhow",
    }))
    (tmp_path / "spec").mkdir()
    (tmp_path / "knowhow").mkdir()
    shutil.copy(V1, tmp_path / "spec/openapi.yaml")
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "v1")
    shutil.copy(V2, tmp_path / "spec/openapi.yaml")
    shutil.copy(KH, tmp_path / "knowhow/payments.knowhow.yaml")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_spec_at_a_revision(repo: Path) -> None:
    path = "spec/openapi.yaml"
    at_head = f"HEAD:{path}"
    run("check", at_head)
    run("check", at_head, V1)
    assert "api:schemas/Payment/properties/status" in run("check", at_head, path, code=1)  # v1 -> v2
    assert run("diff", at_head, at_head, "--exit-code") == ""
    assert f"+++ {at_head}\n" in run("diff", path, at_head, "--exit-code", code=1)


@pytest.mark.parametrize("spec", ["no-such-rev:spec/openapi.yaml", "HEAD:spec/missing.yaml"])
def test_missing_spec_at_a_revision_names_both_parts(repo: Path, spec: str) -> None:
    assert f"error: {spec}:" in fail("check", spec, "spec/openapi.yaml")


@pytest.mark.parametrize("spec", ["C:/specs/openapi.yaml", r"C:\specs\openapi.yaml"])
def test_windows_drive_is_not_a_revision(repo: Path, spec: str) -> None:
    assert "no such file" in fail("check", spec, "spec/openapi.yaml")


@pytest.mark.skipif(os.name == "nt", reason="Windows file names cannot contain a colon")
def test_existing_spec_with_a_colon_wins(repo: Path) -> None:
    shutil.copy(V2, repo / "HEAD:openapi.yaml")
    run("check", "HEAD:openapi.yaml", V2)


def _new_spec_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, project: bool) -> Path:
    """A repository whose HEAD has no spec; the working tree adds one (and a project file)."""
    if shutil.which("git") is None:
        pytest.skip("git not installed")
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True)
    Path("README.md").write_text("hi\n")
    subprocess.run(["git", "add", "."], check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], check=True)
    shutil.copy(V1, "openapi.yaml")
    if project:
        Path("specprism.yaml").write_text(yaml.safe_dump({"version": 1, "sources": [
            {"namespace": "api", "extractor": "openapi", "path": "openapi.yaml"}]}))
    return tmp_path


@pytest.mark.filterwarnings("ignore:no specprism.yaml")
@pytest.mark.parametrize("project", [True, False])      # a project file, or the spec at the root alone
def test_a_spec_new_in_this_change_is_all_added(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                  project: bool) -> None:
    _new_spec_repo(tmp_path, monkeypatch, project=project)
    with pytest.warns(UserWarning, match="openapi.yaml is not at HEAD: api is new in this change"):
        report = run("check", "--base", "HEAD", "-f", "json")
    assert json.loads(report)["ok"] is True                 # everything in it is added: info


def test_a_source_missing_on_both_sides_or_an_unknown_revision_is_still_an_error(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _new_spec_repo(tmp_path, monkeypatch, project=True)
    Path("openapi.yaml").unlink()
    assert "openapi.yaml" in fail("check", "--base", "HEAD")          # a typo, not a new source
    shutil.copy(V1, "openapi.yaml")
    with warnings.catch_warnings():
        warnings.simplefilter("error")                      # no "is new" for a revision that is not there
        assert "nope" in fail("check", "--base", "nope")


def _commit(msg: str) -> None:
    subprocess.run(["git", "add", "-A"], check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", msg], check=True)


def _api_project(path: str) -> None:
    Path("specprism.yaml").write_text(yaml.safe_dump({"version": 1, "sources": [
        {"namespace": "api", "extractor": "openapi", "path": path}]}))


@pytest.mark.parametrize("base_project", [True, False])  # the base names the spec, or finds it at the root
def test_a_renamed_spec_is_compared_with_the_base_s_old_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                             base_project: bool) -> None:
    # Renamed and broken in one change: treating api.yaml as new would hide v1 -> v2.
    _new_spec_repo(tmp_path, monkeypatch, project=base_project)
    _commit("v1 at openapi.yaml")
    Path("openapi.yaml").rename("api.yaml")
    shutil.copy(V2, "api.yaml")
    _api_project("api.yaml")
    with pytest.warns(UserWarning, match="api.yaml is not at HEAD: comparing it with openapi.yaml"):
        assert "❌" in run("check", "--base", "HEAD", code=1)


def test_a_namespace_the_base_had_elsewhere_but_not_on_disk_is_new(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The base's project file names a spec it lacks: nothing there to compare with.
    _new_spec_repo(tmp_path, monkeypatch, project=False)
    Path("openapi.yaml").unlink()
    _api_project("gone.yaml")
    _commit("a project naming a spec that is not there")
    shutil.copy(V1, "api.yaml")
    _api_project("api.yaml")
    with pytest.warns(UserWarning, match="api is new in this change"):
        run("check", "--base", "HEAD")


def test_a_broken_base_project_file_says_where(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _new_spec_repo(tmp_path, monkeypatch, project=False)
    Path("openapi.yaml").unlink()
    Path("specprism.yaml").write_text("sources: [\n")
    _commit("broken")
    shutil.copy(V1, "api.yaml")
    _api_project("api.yaml")
    assert "HEAD:specprism.yaml" in fail("check", "--base", "HEAD")


def test_a_directory_counts_as_present(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    assert service._has(DirFiles(tmp_path), "src") and not service._has(DirFiles(tmp_path), "missing")


def test_project_check_against_revisions(repo: Path) -> None:
    run("check", "--base", "HEAD")                                  # working tree vs HEAD
    (repo / "knowhow/payments.knowhow.yaml").unlink()
    assert "❌" in run("check", "--base", "HEAD", code=1)
    run("check", "--base", "nope-rev", code=2)
    assert run("extract", "--rev", "HEAD").startswith("$specprism:\n  ir: 1\n  fingerprint: ")
    assert "version: 1.0.0" in run("show", "api", "--rev", "HEAD")
    assert run("knowhow", "stale", "--base", "HEAD") == ""


def test_revision_is_never_read_as_a_git_option(repo: Path) -> None:
    # read as an option, `git show --output=o:./spec/openapi.yaml` would write that file
    (repo / "o:." / "spec").mkdir(parents=True)
    for args in (["check", "--base=--output=o"], ["check", "--head=--output=o"], ["extract", "--rev=--output=o"]):
        assert "error:" in fail(*args)
    assert not (repo / "o:." / "spec" / "openapi.yaml").exists()


def test_a_name_that_is_both_a_directory_and_a_revision_must_be_disambiguated(repo: Path) -> None:
    subprocess.run(["git", "branch", "v1"], cwd=repo, check=True)
    (repo / "v1/spec").mkdir(parents=True)
    shutil.copy(V1, repo / "v1/spec/openapi.yaml")
    message = fail("check", "--base", "v1")
    assert "both a directory and a git revision" in message and "./v1" in message and "v1^{commit}" in message
    run("check", "--base", "./v1")                                  # the directory
    run("check", "--base", "v1^{commit}")                           # the branch
    assert classify(repo, None) == "worktree" and classify(repo, "HEAD") == "revision"
    assert classify(repo, "./v1") == "directory" and classify(repo, "specprism.yaml") == "file"


def test_project_lint_resolves_in_both_revisions(repo: Path) -> None:
    run("knowhow", "lint", "--base", "HEAD")


def test_bad_project_exits_2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "specprism.yaml").write_text(yaml.safe_dump({
        "version": 1, "sources": [{"namespace": "api", "extractor": "nope", "path": "x"}]}))
    assert "unknown extractor" in runner.invoke(app, ["check", "--base", "."]).output
    run("check", "--base", ".", code=2)


def test_stored_baseline_stands_in_for_a_revision(repo: Path) -> None:
    baseline = repo / "baseline.yaml"
    run("extract", "--rev", "HEAD", "-o", str(baseline))
    assert run("check", "--base", str(baseline)) == run("check", "--base", "HEAD").replace(
        "HEAD", str(baseline))
    result = runner.invoke(app, ["check", "--base", str(baseline), "--expand-refs"])
    assert result.exit_code == 2 and "other source settings" in result.output
    baseline.write_text(baseline.read_text().split("\napi:\n", 1)[1].join(["api:\n", ""]))
    with pytest.warns(UserWarning, match="no fingerprint"):
        run("check", "--base", str(baseline))


def test_scope_new_entries_retire_once_committed(repo: Path) -> None:
    kh = repo / "knowhow/payments.knowhow.yaml"
    data = yaml.safe_load(kh.read_text())
    data["entries"] = [{**e, "scope": "new"} for e in data["entries"]]
    kh.write_text(yaml.safe_dump(data))
    run("check", "--base", "HEAD")                                   # new relative to HEAD
    subprocess.run(["git", "add", "knowhow"], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "kh"],
                   cwd=repo, check=True)
    assert "❌" in run("check", "--base", "HEAD", code=1)              # the base has them now
    baseline = repo / "baseline.yaml"
    run("extract", "--rev", "HEAD", "-o", str(baseline))
    assert "payment-method-oneof" in yaml.safe_load(baseline.read_text())["$specprism"]["knowhow"]
    run("check", "--base", str(baseline), code=1)


def test_a_directory_with_one_spec_needs_no_project_file(repo: Path) -> None:
    # The repo fixture's spec moves to ./openapi.yaml and its project file goes: a standard setup.
    subprocess.run(["git", "mv", "spec/openapi.yaml", "openapi.yaml"], check=True, capture_output=True)
    subprocess.run(["git", "rm", "-q", "specprism.yaml"], check=True, capture_output=True)
    subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=t", "commit", "-qm", "flat"], check=True)
    with pytest.warns(UserWarning, match="reading openapi.yaml as the spec and knowhow/ as know-how"):
        run("check", "--base", "HEAD")                                    # v1 -> v2, explained by knowhow/
    (repo / "swagger.json").write_text("{}")
    assert "found openapi.yaml and swagger.json" in fail("check", "--base", "HEAD")


def test_init_writes_a_valid_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    run("init")
    project = Project.load(tmp_path / "specprism.yaml")
    assert [r.match for r in project.diff.rules] == ["code:**"]
    assert "exists" in runner.invoke(app, ["init"]).output
    run("init", "--force")


EXPORT = "mkdir -p build && cp spec/openapi.yaml build/openapi.yaml"


def test_export_runs_in_the_working_tree_and_a_checkout_of_the_base(repo: Path) -> None:
    # spec/openapi.yaml is v1 at HEAD and v2 in the working tree; the project reads only the export
    config = yaml.safe_load((repo / "specprism.yaml").read_text())
    config["sources"][0]["path"] = "build/openapi.yaml"
    (repo / "specprism.yaml").write_text(yaml.safe_dump(config))
    assert "build/openapi.yaml" in fail("check", "--base", "HEAD")
    run("check", "--base", "HEAD", "--export", EXPORT)               # v1 -> v2, explained by know-how
    assert "op: modified" in run("diff", "--base", "HEAD", "--export", EXPORT, "-f", "changes")
    worktrees = subprocess.run(["git", "worktree", "list"], capture_output=True, text=True, check=True)
    assert len(worktrees.stdout.splitlines()) == 1                    # the checkout is gone


def test_export_gets_the_folder_it_writes_to(repo: Path) -> None:
    # An exporter that does not make build/ (drf-spectacular's --file, say): build/ is ignored, so it is
    # in neither a fresh clone nor the checkout of the base.
    config = yaml.safe_load((repo / "specprism.yaml").read_text())
    config["sources"][0]["path"] = "build/openapi.yaml"
    (repo / "specprism.yaml").write_text(yaml.safe_dump(config))
    run("check", "--base", "HEAD", "--export", "cp spec/openapi.yaml build/openapi.yaml")
    assert (repo / "build").is_dir()


def _env(root: Path, cfg: str | None) -> tuple[Path, Path]:
    """A Python environment at *root* with a scripts directory and, if *cfg*, a pyvenv.cfg."""
    (root / "bin").mkdir(parents=True)
    if cfg is not None:
        (root / "pyvenv.cfg").write_text(cfg)
    return root, root / "bin"


def test_the_change_that_adds_the_setup_is_checked_for_drift_only(repo: Path) -> None:
    # HEAD has the spec but no specprism.yaml: the export cannot run there, so the first pull request
    # that adds the setup checks drift only, and later ones are checked against their base.
    def git(*args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                       check=True, capture_output=True)

    git("rm", "-q", "--cached", "specprism.yaml")
    git("commit", "-qm", "no setup yet")
    (repo / "knowhow/payments.knowhow.yaml").unlink()                 # v1 -> v2 stays unexplained
    assert "❌" in run("check", "--base", "HEAD", code=1)             # no export: the base is compared
    config = yaml.safe_load((repo / "specprism.yaml").read_text())
    config["sources"][0]["path"] = "build/openapi.yaml"
    (repo / "specprism.yaml").write_text(yaml.safe_dump(config))
    with pytest.warns(UserWarning, match="HEAD has no specprism.yaml yet: checking drift only"):
        run("check", "--base", "HEAD", "--export", EXPORT)           # nothing at the base to compare
    assert "nope" in fail("check", "--base", "nope", "--export", EXPORT)   # not a revision: still an error
    git("add", "specprism.yaml")
    git("commit", "-qm", "the setup")
    assert "❌" in run("check", "--base", "HEAD", "--export", EXPORT, code=1)   # merged: v1 -> v2 compared


def test_check_writes_plain_text_to_a_terminal_and_markdown_elsewhere(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    args = ["check", str(EX / "catalog_v1.yaml"), str(EX / "catalog_v2.yaml")]
    assert run(*args, code=1).startswith("❌ **specprism:")                 # not a terminal: md
    monkeypatch.setattr("specprism.cli._terminal", lambda: True)
    plain = runner.invoke(app, args)
    assert plain.exit_code == 1 and plain.stdout.startswith("✗ specprism:") and "**" not in plain.stdout
    run(*args, "-o", str(tmp_path / "r.md"), code=1)                         # a file: md
    assert (tmp_path / "r.md").read_text().startswith("❌ **specprism:")
    assert run(*args, "-f", "md", code=1).startswith("❌ **")                # asked for: as asked


def test_export_runs_in_the_callers_environment(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # uvx runs specprism in a throwaway environment and puts it first on PATH; the export must not
    # get its python.
    prefix, scripts = _env(repo.parent / "uvx-env", "uv = 0.14.0\nrelocatable = true\n")
    (scripts / "whereami").write_text("#!/bin/sh\necho isolated\n")
    (scripts / "whereami").chmod(0o755)
    monkeypatch.setenv("PATH", f"{scripts}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    monkeypatch.setattr(service, "_own_env", lambda: (str(scripts), str(prefix)))
    assert "exited with 9" in fail("check", "--export", "command -v whereami || exit 9")


def test_export_env_drops_only_a_tool_environment(tmp_path: Path) -> None:
    def path(prefix: Path, scripts: Path, **extra: str) -> str:
        environ = {"PATH": os.pathsep.join([str(scripts), "/usr/bin"])} | extra
        return service.export_env(environ, str(scripts), str(prefix))["PATH"]

    tool = _env(tmp_path / "tool", "uv = 0.14.0\nrelocatable = true\n")
    assert path(*tool) == "/usr/bin"                                        # uvx: dropped
    assert path(*tool, VIRTUAL_ENV=str(tool[0])).startswith(str(tool[1]))   # activated: kept
    venv = _env(tmp_path / "venv", "uv = 0.14.0\ninclude-system-site-packages = false\n")
    assert path(*venv).startswith(str(venv[1]))                             # uv venv, pip install: kept
    plain = _env(tmp_path / "plain", None)
    assert path(*plain).startswith(str(plain[1]))     # setup-python, Docker, conda: no pyvenv.cfg, kept


def test_export_errors_say_where(repo: Path) -> None:
    assert "--export at the working tree: 'exit 3' exited with 3" in fail("check", "--export", "exit 3")
    # the know-how file is new in the working tree, so only the checkout of HEAD lacks it
    error = fail("check", "--base", "HEAD", "--export", "test -f knowhow/payments.knowhow.yaml || echo no >&2; "
                 "test -f knowhow/payments.knowhow.yaml")
    assert error.startswith("error: --export at HEAD: ") and error.endswith("exited with 1:\nno\n")
    assert "with a project" in fail("check", V1, V2, "--export", "true")
    run("extract", "--output", "base.yaml")
    assert "working tree or a git revision" in fail("check", "--base", "base.yaml", "--export", "true")


APP = """class _App:
    def openapi(self):
        return {"openapi": "3.1.0", "info": {"title": "t", "version": "1"}, "paths": {"/pets": {"get": {
            "responses": {"200": {"description": "ok"}}}}}}


app = _App()
"""


def test_init_fastapi_sets_up_the_export_and_drift_checks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "app").mkdir()
    (tmp_path / "app/main.py").write_text(APP)
    spec = {"openapi": "3.1.0", "info": {"title": "t", "version": "1"}, "paths": {"/pets": {"post": {
        "responses": {"201": {"description": "made"}}}}}}
    (tmp_path / "openapi.yaml").write_text(yaml.safe_dump(spec))
    run("init", "--fastapi", "app.main:app", "--spec", "openapi.yaml")
    assert sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*") if p.suffix in (".yaml", ".py")) == [
        "app/main.py", "knowhow/drift.knowhow.yaml", "openapi.yaml", "scripts/export_openapi.py", "specprism.yaml"]
    export = f"'{sys.executable}' scripts/export_openapi.py"
    report = run("check", "--export", export, code=1)
    assert "`api:endpoints/POST ~1pets` · no counterpart" in report
    assert "`impl:endpoints/GET ~1pets` · no counterpart" in report
    spec["paths"]["/pets"] = {"get": {"responses": {"200": {"description": "ok"}}}}
    (tmp_path / "openapi.yaml").write_text(yaml.safe_dump(spec))
    run("check", "--export", export)
    assert "exist" in fail("init", "--fastapi", "app.main:app")
    run("init", "--fastapi", "app.main:app", "--force")               # without --spec: the export is the spec
    assert Project.load(tmp_path / "specprism.yaml").sources[0].path == "build/openapi.json"


SWAG = {"swagger": "2.0", "info": {"title": "t", "version": "1"}, "paths": {"/pets": {"get": {
    "parameters": [{"name": "limit", "in": "query", "type": "integer"}],
    "responses": {"200": {"description": "ok"}}}}}}


def test_init_export_sets_up_any_framework(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The command stands in for a framework's own export; this one writes Swagger 2.0, as Go's swag does.
    monkeypatch.chdir(tmp_path)
    (tmp_path / "gen").mkdir()
    (tmp_path / "gen/swagger.json").write_text(json.dumps(SWAG))
    command = "mkdir -p docs && cp gen/swagger.json docs/swagger.json"
    committed = {"openapi": "3.0.3", "info": {"title": "t", "version": "1"}, "paths": {"/pets": {"get": {
        "parameters": [{"name": "limit", "in": "query", "schema": {"type": "integer"}}],
        "responses": {"200": {"description": "ok"}}}}}}
    (tmp_path / "openapi.yaml").write_text(yaml.safe_dump(committed))
    result = runner.invoke(app, ["init", "--export", command, "--output", "docs/swagger.json",
                                 "--spec", "openapi.yaml"])
    assert result.exit_code == 0, result.output
    assert f"Next: specprism check --export '{command}'" in result.output
    assert sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*.yaml")) == [
        "knowhow/drift.knowhow.yaml", "openapi.yaml", "specprism.yaml"]
    assert command in (tmp_path / "specprism.yaml").read_text()          # in a comment only
    assert "export-endpoints" in (tmp_path / "knowhow/drift.knowhow.yaml").read_text()
    run("check", "--export", command)                                     # 2.0 export and 3.0 spec agree
    committed["paths"]["/pets"]["get"]["parameters"][0]["required"] = True
    (tmp_path / "openapi.yaml").write_text(yaml.safe_dump(committed))
    assert "drift check: export-endpoints" in run("check", "--export", command, code=1)
    run("init", "--export", command, "--output", "docs/swagger.json", "--force")   # the export is the spec
    project = Project.load(tmp_path / "specprism.yaml")
    assert [s.path for s in project.sources] == ["docs/swagger.json"]


def test_init_options_are_checked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert "--spec needs --fastapi or --export" in fail("init", "--spec", "openapi.yaml")
    assert "expected module:attribute" in fail("init", "--fastapi", "app.main")
    assert "--export needs --output" in fail("init", "--export", "make openapi")
    assert "--output needs --export" in fail("init", "--output", "build/openapi.json")
    assert "exclude each other" in fail("init", "--fastapi", "app.main:app", "--export", "x", "--output", "y")


def test_a_missing_file_says_so_plainly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert fail("check", "old.yaml", "new.yaml") == "error: no such file: old.yaml\n"   # relative, not resolved
    (tmp_path / "specs").mkdir()
    assert fail("extract", "--config", "specs") == "error: is a directory, not a file: specs\n"


def test_version() -> None:
    assert run("--version").startswith("specprism 0.")


def test_a_command_group_of_ours_without_its_extra_says_how_to_install_it(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from importlib.metadata import EntryPoint

    from specprism import cli

    missing = EntryPoint("mcp", "specprism.not_installed:app", cli.PLUGINS)          # load() raises ImportError
    foreign = EntryPoint("other", "elsewhere.not_installed:app", cli.PLUGINS)
    monkeypatch.setattr(cli, "entry_points", lambda group: [missing, foreign])
    monkeypatch.setattr(app, "registered_commands", list(app.registered_commands))
    for args, code in ((["mcp", "--root", "x"], 2), (["other"], 2), (["--help"], 0)):
        monkeypatch.setattr("sys.argv", ["specprism", *args])
        with pytest.raises(SystemExit) as exit:
            cli.main()
        assert exit.value.code == code
    out = capsys.readouterr()
    assert "error: install with: uv tool install 'specprism[mcp]'" in out.err
    assert "No such command 'other'" in out.err and "mcp" in out.out
