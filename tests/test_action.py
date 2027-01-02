"""
test_action.py  -  The GitHub Action's script (scripts/action.sh), outside Actions.

A throwaway git remote holds the catalog example: v1 on `main`, v2 on a PR
branch. The PR is checked out shallow, as actions/checkout does by default. Fake
`uvx` (runs this checkout's specprism and records how it was asked to install
it) and fake `gh` (records the comment API calls) go first on PATH.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
EX = ROOT / "examples"
SCRIPT = ROOT / "scripts" / "action.sh"

pytestmark = pytest.mark.skipif(
    not (shutil.which("bash") and shutil.which("git")), reason="needs bash and git"
)

PROJECT = "version: 1\nsources:\n  - namespace: api\n    extractor: openapi\n    path: openapi.yaml\n"

FAKE_UVX = f"""#!/usr/bin/env bash
echo "uvx $*" >> "$FAKES/uvx.log"
while [[ $# -gt 0 && "$1" != specprism ]]; do shift; done
shift
exec "{Path(sys.executable).parent / 'specprism'}" "$@"
"""

FAKE_GH = """#!/usr/bin/env bash
printf '%s\\n' "$*" | head -n 1 >> "$FAKES/gh.log"
if [[ "$*" == *--method* && -f "$FAKES/readonly" ]]; then echo "HTTP 403" >&2; exit 1; fi
if [[ "$*" == *--paginate* && -f "$FAKES/existing" ]]; then cat "$FAKES/existing"; fi
for a in "$@"; do [[ "$a" == body=* ]] && printf '%s' "${a#body=}" > "$FAKES/body"; done
"""


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def pr(tmp_path: Path) -> Path:
    return _pr(tmp_path, PROJECT)


def _pr(tmp_path: Path, project: str, *, on_main: bool = True) -> Path:
    """A shallow checkout of the PR branch; *project* is committed on main, or only on the branch."""
    remote = tmp_path / "remote"
    remote.mkdir()
    git(remote, "init", "-q", "-b", "main")
    shutil.copy(EX / "catalog_v1.yaml", remote / "openapi.yaml")
    if on_main:
        (remote / "specprism.yaml").write_text(project)
    git(remote, "add", ".")
    git(remote, "commit", "-qm", "v1")
    git(remote, "checkout", "-qb", "feature")
    (remote / "specprism.yaml").write_text(project)
    shutil.copy(EX / "catalog_v2.yaml", remote / "openapi.yaml")
    shutil.copy(EX / "catalog.knowhow.yaml", remote / "knowhow.yaml")
    git(remote, "add", ".")
    git(remote, "commit", "-qm", "v2")
    work = tmp_path / "work"
    git(tmp_path, "clone", "-q", "--depth", "1", "--single-branch", "-b", "feature",
        remote.as_uri(), str(work))

    fakes = tmp_path / "fakes"
    fakes.mkdir()
    for name, body in (("uvx", FAKE_UVX), ("gh", FAKE_GH)):
        (fakes / name).write_text(body)
        (fakes / name).chmod(0o755)
    return work


def action(work: Path, **inputs: str) -> tuple[int, dict[str, str], Path]:
    fakes = work.parent / "fakes"
    out, summary = fakes / "output.txt", fakes / "summary.md"
    env = {
        **os.environ,
        "PATH": f"{fakes}{os.pathsep}{os.environ['PATH']}",
        "FAKES": str(fakes),
        "RUNNER_TEMP": str(fakes),
        "GITHUB_OUTPUT": str(out),
        "GITHUB_STEP_SUMMARY": str(summary),
        "GITHUB_REPOSITORY": "owner/repo",
        "GITHUB_BASE_REF": "main",
        "SPECPRISM_PR": "7",
        "SPECPRISM_ACTION_REF": "v0.7.1",
        **{f"SPECPRISM_{k.upper()}": v for k, v in inputs.items()},
    }
    for path in (out, summary, fakes / "gh.log", fakes / "uvx.log"):
        path.write_text("")
    proc = subprocess.run(["bash", str(SCRIPT)], cwd=work, env=env, capture_output=True, text=True)
    (fakes / "stderr.txt").write_text(proc.stderr)
    outputs = dict(line.split("=", 1) for line in out.read_text().splitlines() if "=" in line)
    return proc.returncode, outputs, fakes


def log(fakes: Path, name: str) -> str:
    return (fakes / f"{name}.log").read_text()


def test_unexplained_breaking_change_fails_and_comments(pr: Path) -> None:
    code, outputs, fakes = action(pr)
    assert code == 1
    assert outputs["exit-code"] == "1"
    report = Path(outputs["report"]).read_text()
    assert "1 unexplained breaking change" in report
    assert report in (fakes / "summary.md").read_text()
    # The base branch wasn't in the shallow checkout; the script fetched it.
    assert "--base origin/main" in log(fakes, "uvx")
    assert "--method POST repos/owner/repo/issues/7/comments" in log(fakes, "gh")


def test_second_push_updates_the_same_comment(pr: Path) -> None:
    action(pr)
    (pr.parent / "fakes" / "existing").write_text("4242\n")
    _, _, fakes = action(pr)
    assert "--method PATCH repos/owner/repo/issues/comments/4242" in log(fakes, "gh")
    assert "--method POST" not in log(fakes, "gh")


def test_knowhow_explains_it_and_the_check_passes(pr: Path) -> None:
    code, outputs, _ = action(pr, args="--knowhow knowhow.yaml")
    assert (code, outputs["exit-code"]) == (0, "0")
    assert "no unexplained blocking changes" in Path(outputs["report"]).read_text()


def test_fail_false_reports_without_failing(pr: Path) -> None:
    code, outputs, fakes = action(pr, fail="false", comment="false")
    assert (code, outputs["exit-code"]) == (0, "1")
    assert log(fakes, "gh") == ""


def test_fork_without_write_access_only_warns(pr: Path) -> None:
    (pr.parent / "fakes" / "readonly").touch()
    code, _, _ = action(pr, args="--knowhow knowhow.yaml")
    assert code == 0


def test_two_spec_files_need_no_base(pr: Path) -> None:
    shutil.copy(EX / "catalog_v1.yaml", pr / "old.yaml")
    code, outputs, fakes = action(pr, args="old.yaml openapi.yaml --knowhow knowhow.yaml", pr="")
    assert (code, outputs["exit-code"]) == (0, "0")
    assert "--base" not in log(fakes, "uvx")


def test_missing_base_branch_is_an_error(pr: Path) -> None:
    code, outputs, _ = action(pr, base="origin/nope", comment="false")
    assert code == 2
    assert "exit-code" not in outputs


@pytest.mark.parametrize(
    ("inputs", "install"),
    [
        ({}, "--from specprism==0.7.1 specprism"),                        # the action's tag
        ({"version": "0.6.0"}, "--from specprism==0.6.0 specprism"),
        ({"action_ref": "main"}, "uvx --quiet specprism check"),         # not a release: latest
        ({"from": "."}, "--from . specprism"),
    ],
)
def test_which_specprism_is_installed(pr: Path, inputs: dict[str, str], install: str) -> None:
    _, _, fakes = action(pr, comment="false", args="--knowhow knowhow.yaml", **inputs)
    assert install in log(fakes, "uvx")


def test_a_report_too_long_for_a_comment_is_cut_at_a_line(pr: Path) -> None:
    fields = "".join(f"        f{n:04}: {{type: string}}\n" for n in range(2500))
    spec = "openapi: 3.1.0\ninfo: {{title: t, version: '1'}}\npaths: {{}}\ncomponents:\n  schemas:\n" \
           "    Big:\n      type: object\n      properties:\n{}"
    (pr / "old.yaml").write_text(spec.format("        f: {type: string}\n"))
    (pr / "new.yaml").write_text(spec.format(fields))
    code, outputs, fakes = action(pr, args="old.yaml new.yaml")
    report, body = Path(outputs["report"]).read_text(), (fakes / "body").read_text()
    assert len(report) > 65536 and code == 1
    assert len(body) <= 65536
    assert body.startswith("<!-- specprism-action -->\n\n" + report[:1000])
    assert body.endswith("…cut here: the full report is in the workflow run.")
    assert "--method POST" in log(fakes, "gh")


def test_export_runs_before_the_check_on_both_sides(pr: Path) -> None:
    # The export makes both sides v1, so the breaking change in the committed spec is gone.
    code, outputs, fakes = action(pr, export=f"cp '{EX / 'catalog_v1.yaml'}' openapi.yaml")
    assert "--export" in log(fakes, "uvx")
    assert (code, outputs["exit-code"]) == (0, "0")


def test_the_pr_that_adds_the_setup_checks_drift_only(tmp_path: Path) -> None:
    # main has the spec but no specprism.yaml yet, so nothing there can be exported: the first PR
    # passes on drift alone (here none), though v1 -> v2 is breaking, and says why.
    project = PROJECT.replace("path: openapi.yaml", "path: build/openapi.yaml")
    work = _pr(tmp_path, project, on_main=False)
    code, outputs, fakes = action(work, export="mkdir -p build && cp openapi.yaml build/openapi.yaml")
    assert (code, outputs["exit-code"]) == (0, "0")
    assert "origin/main has no specprism.yaml yet: checking drift only" in (fakes / "stderr.txt").read_text()


def test_the_pr_that_adds_the_spec_and_the_project_passes(tmp_path: Path) -> None:
    # main has neither yet: the spec is new in this PR, so all of it is added (info).
    remote = tmp_path / "remote"
    remote.mkdir()
    git(remote, "init", "-q", "-b", "main")
    (remote / "README.md").write_text("hi\n")
    git(remote, "add", ".")
    git(remote, "commit", "-qm", "init")
    git(remote, "checkout", "-qb", "feature")
    shutil.copy(EX / "catalog_v1.yaml", remote / "openapi.yaml")
    (remote / "specprism.yaml").write_text(PROJECT)
    git(remote, "add", ".")
    git(remote, "commit", "-qm", "the spec and the project")
    work = tmp_path / "work"
    git(tmp_path, "clone", "-q", "--depth", "1", "--single-branch", "-b", "feature", remote.as_uri(), str(work))
    fakes = tmp_path / "fakes"
    fakes.mkdir()
    for name, body in (("uvx", FAKE_UVX), ("gh", FAKE_GH)):
        (fakes / name).write_text(body)
        (fakes / name).chmod(0o755)
    code, outputs, fakes = action(work, comment="false")
    assert (code, outputs["exit-code"]) == (0, "0")
    assert "api is new in this change" in (fakes / "stderr.txt").read_text()   # the base may be a commit

