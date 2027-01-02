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
if [[ -f "$FAKES/noinstall" ]]; then echo "error: No solution found when resolving tool dependencies" >&2; exit 1; fi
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


def action(work: Path, env: dict[str, str] | None = None, **inputs: str) -> tuple[int, dict[str, str], Path]:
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
        **(env or {}),
    }
    for path in (out, summary, fakes / "gh.log", fakes / "uvx.log"):
        path.write_text("")
    proc = subprocess.run(["bash", str(SCRIPT)], cwd=work, env=env, capture_output=True, text=True)
    (fakes / "stderr.txt").write_text(proc.stderr)
    (fakes / "stdout.txt").write_text(proc.stdout)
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
    # The base branch wasn't in the shallow checkout; the script fetched it, and compares with
    # the commit the PR branched from (here main's tip).
    main = subprocess.run(["git", "rev-parse", "--short=12", "origin/main"], cwd=pr, capture_output=True,
                          text=True).stdout.strip()
    assert f"check --base {main} " in log(fakes, "uvx")
    assert f"comparing with {main}, where this branch forked from origin/main" in (fakes / "stdout.txt").read_text()
    assert "--method POST repos/owner/repo/issues/7/comments" in log(fakes, "gh")


def test_second_push_updates_the_same_comment(pr: Path) -> None:
    action(pr)
    (pr.parent / "fakes" / "existing").write_text("4242\n")
    _, _, fakes = action(pr)
    assert "--method PATCH repos/owner/repo/issues/comments/4242" in log(fakes, "gh")
    assert "--method POST" not in log(fakes, "gh")


def test_each_project_in_a_pr_has_its_own_comment(pr: Path) -> None:
    # Two jobs (or steps) in one PR, one per project: neither overwrites the other's comment.
    _, _, fakes = action(pr)
    assert (fakes / "body").read_text().startswith("<!-- specprism-action -->\n\n❌")   # the default: as before
    _, _, fakes = action(pr, args="--knowhow knowhow.yaml")
    body = (fakes / "body").read_text()
    marker = body.splitlines()[0]
    assert marker.startswith("<!-- specprism-action: ") and "--knowhow" not in marker
    assert body.startswith(f"{marker}\n\n`--knowhow knowhow.yaml`\n\n")
    assert f'startswith("{marker}")' in log(fakes, "gh")                   # found by its own marker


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
    assert body.startswith("<!-- specprism-action: ") and f"`old.yaml new.yaml`\n\n{report[:1000]}" in body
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
    assert "has no specprism.yaml yet: checking drift only" in (fakes / "stderr.txt").read_text()


def _work(fakes: Path) -> Path:
    return fakes.parent / "work"


def _behind_main(tmp_path: Path) -> Path:
    """A docs-only PR branch, checked out shallow, on a main that has since gained a breaking change."""
    remote = tmp_path / "remote"
    remote.mkdir()
    git(remote, "init", "-q", "-b", "main")
    shutil.copy(EX / "catalog_v1.yaml", remote / "openapi.yaml")
    (remote / "specprism.yaml").write_text(PROJECT)
    git(remote, "add", ".")
    git(remote, "commit", "-qm", "v1")
    git(remote, "checkout", "-qb", "feature")
    (remote / "README.md").write_text("docs\n")
    git(remote, "add", ".")
    git(remote, "commit", "-qm", "docs only")
    git(remote, "checkout", "-q", "main")
    shutil.copy(EX / "catalog_v2.yaml", remote / "openapi.yaml")
    git(remote, "commit", "-qam", "v2 on main, after the PR branched")
    work = tmp_path / "work"
    git(tmp_path, "clone", "-q", "--depth", "1", "--single-branch", "-b", "feature", remote.as_uri(), str(work))
    fakes = tmp_path / "fakes"
    fakes.mkdir()
    for name, body in (("uvx", FAKE_UVX), ("gh", FAKE_GH)):
        (fakes / name).write_text(body)
        (fakes / name).chmod(0o755)
    return work


def test_a_pr_behind_main_is_compared_where_it_branched(tmp_path: Path) -> None:
    # Against main's tip, the docs-only PR would seem to undo main's v1 -> v2 and fail.
    code, outputs, fakes = action(_behind_main(tmp_path), comment="false")
    assert (code, outputs["exit-code"]) == (0, "0")
    fork = subprocess.run(["git", "rev-parse", "--short=12", "HEAD~1"], cwd=_work(fakes), capture_output=True,
                          text=True).stdout.strip()
    assert f"check --base {fork} " in log(fakes, "uvx")                    # where the PR branched


def test_a_failed_install_is_an_error_not_a_finding(pr: Path) -> None:
    (pr.parent / "fakes" / "noinstall").touch()
    code, outputs, fakes = action(pr, comment="false")
    assert code == 2 and "exit-code" not in outputs
    out = (fakes / "stdout.txt").read_text()
    assert "could not install specprism" in out and "No solution found" in out
    assert "unexplained changes" not in out


def test_pull_request_target_without_the_pr_checked_out_is_an_error(pr: Path) -> None:
    # pull_request_target checks out the base branch: comparing it with itself would pass.
    git(pr, "fetch", "-q", "--depth=1", "origin", "+refs/heads/main:refs/remotes/origin/main")
    git(pr, "checkout", "-q", "--detach", "origin/main")
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=pr, capture_output=True, text=True).stdout.strip()
    code, _, fakes = action(pr, comment="false", env={"GITHUB_EVENT_NAME": "pull_request_target", "GITHUB_SHA": sha})
    assert code == 2
    assert "pull_request_target" in (fakes / "stdout.txt").read_text()
    assert " check " not in log(fakes, "uvx")


def test_the_merge_commit_of_a_pull_request_is_compared_with_its_first_parent(tmp_path: Path) -> None:
    # pull_request checks out refs/pull/N/merge: the PR merged into main as it was. When main moves on
    # before the job runs, the comparison is still with that main, not its new tip.
    remote = tmp_path / "remote"
    remote.mkdir()
    git(remote, "init", "-q", "-b", "main")
    shutil.copy(EX / "catalog_v1.yaml", remote / "openapi.yaml")
    (remote / "specprism.yaml").write_text(PROJECT)
    git(remote, "add", ".")
    git(remote, "commit", "-qm", "v1")
    git(remote, "checkout", "-qb", "feature")
    (remote / "README.md").write_text("docs\n")
    git(remote, "add", ".")
    git(remote, "commit", "-qm", "docs only")
    git(remote, "checkout", "-q", "--detach", "main")
    git(remote, "merge", "-q", "--no-ff", "-m", "Merge feature into main", "feature")
    git(remote, "update-ref", "refs/pull/7/merge", "HEAD")
    git(remote, "checkout", "-q", "main")
    shutil.copy(EX / "catalog_v2.yaml", remote / "openapi.yaml")
    git(remote, "commit", "-qam", "v2 on main, after the merge commit was made")
    work = tmp_path / "work"
    git(tmp_path, "init", "-q", str(work))
    git(work, "remote", "add", "origin", remote.as_uri())
    git(work, "fetch", "-q", "--depth=1", "origin", "+refs/pull/7/merge:refs/remotes/pull/7/merge")
    git(work, "checkout", "-q", "--detach", "refs/remotes/pull/7/merge")
    fakes = tmp_path / "fakes"
    fakes.mkdir()
    for name, body in (("uvx", FAKE_UVX), ("gh", FAKE_GH)):
        (fakes / name).write_text(body)
        (fakes / name).chmod(0o755)
    code, outputs, _ = action(work, comment="false")
    assert (code, outputs["exit-code"]) == (0, "0")


def test_a_merge_base_deeper_than_the_deepening_steps_is_found_in_the_whole_history(tmp_path: Path) -> None:
    # 600 commits on the PR branch put the merge base past the 50 and 500 commit steps.
    work = _behind_main(tmp_path)
    remote = tmp_path / "remote"
    git(remote, "checkout", "-q", "feature")
    def rev(name: str) -> str:
        return subprocess.run(["git", "rev-parse", name], cwd=remote, capture_output=True, text=True).stdout.strip()

    tree, tip = rev("HEAD^{tree}"), rev("HEAD")
    for n in range(600):
        tip = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", tree, "-p", tip,
                              "-m", f"docs {n}"], cwd=remote, capture_output=True, text=True, check=True).stdout.strip()
    git(remote, "update-ref", "refs/heads/feature", tip)
    git(remote, "checkout", "-q", "main")
    git(work, "fetch", "-q", "--depth=1", "origin", "+refs/heads/feature:refs/remotes/origin/feature")
    git(work, "checkout", "-q", "--detach", "origin/feature")
    code, outputs, fakes = action(work, comment="false")
    assert (code, outputs["exit-code"]) == (0, "0")
    assert "where this branch forked from origin/main" in (fakes / "stdout.txt").read_text()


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
