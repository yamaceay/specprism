# 0011. The change that adds the setup is checked for drift only

**Status:** accepted

## Context

`check --base origin/main --export CMD` runs the export command in the
working tree and in a checkout of the base (ADR 0009). In the change that
adds specprism to a repository, the base has neither the project file nor
what the command needs (`init --fastapi` writes `scripts/export_openapi.py`),
so the export fails there and `check` exits with 2. That change is the
first pull request a team sees from specprism, and the Action turned it red
on every repository set up the way the README says.

## Decision

When `check` or `diff` gets `--export` and `--base` names a git revision
that has no project file (`specprism.yaml`, or the file `--config` names),
the base is not read: the working tree is compared with itself, so drift
checks run and comparisons against the base report nothing. A warning
says so: "origin/main has no specprism.yaml yet: checking drift only;
breaking changes are checked once this setup is merged". The exit code
comes from what ran.

The rule decides on a fact, not on the export failing: any other failure
of the export at the base stays an error. Without `--export`, a base
without the project file is read as before, since its committed specs can
still be compared.

## Consequences

- The pull request that adds the setup passes unless its own code and spec
  disagree; from the next one on, the full check runs.
- A breaking change made in that same pull request goes unreported. The
  warning says so, in the Action's log and in the terminal.
- No new option: the case is recognised, not configured.
