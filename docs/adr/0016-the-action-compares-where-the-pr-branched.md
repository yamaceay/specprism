# 0016. The Action compares a pull request where it branched

**Status:** accepted

## Context

Three ways the Action gave a verdict nobody should trust:

- It compared the pull request with the tip of its base branch. A PR
  branched before a breaking change was merged to main then seemed to undo
  that change, so a docs-only PR went red. On `pull_request`, GitHub checks
  out a merge commit made against main as it was, and main can move on
  before the job fetches it, with the same result.
- `uvx` exits with 1 when it cannot install specprism (a version not on
  PyPI, a network error), and exit code 1 is "unexplained changes": an
  install failure was reported as findings.
- On `pull_request_target`, GitHub checks out the base branch, not the
  pull request. Compared with the base, that always passes, so a breaking
  change went through green.

## Decision

- In a pull request (`GITHUB_BASE_REF` is set), a base that is a branch
  (`origin/<branch>`, the default) is compared at the merge base of the
  checkout and that branch. In a shallow checkout the Action fetches more
  history of both (50, then 500 commits, then all) until they meet, and
  logs which commit it compares with. Any other base (a tag, a commit, a
  directory, a baseline file) is used as given.
- The Action installs specprism (`specprism --version`) before the check;
  if that fails, it is an error (exit 2) that quotes uv's message. An exit
  code of 1 without a report is also an error.
- On `pull_request_target`, if the checked-out commit is `GITHUB_SHA` (the
  base branch's last commit), the Action stops with an error that says to
  use `pull_request`, or to check out the PR's head, which runs its code.

## Consequences

- A PR's verdict depends only on the PR, not on what else was merged since
  it branched.
- Exit code 1 means findings, and exit code 0 means the PR was compared.
- `exit-code` and `report` keep their meaning; the `base` input's default
  is unchanged, and an explicit revision is still compared as given.
