# 0009. Generated sources come from a command that is passed explicitly

**Status:** accepted

## Context

For code-first stacks, the cheapest accurate reader of the code is the
framework's own export: FastAPI's `app.openapi()`, a Pydantic JSON Schema
export (ADR 0007). Such files are build output, usually not committed. To
compare two revisions, the export has to exist at both, so someone has to
run it in a checkout of the base. Until now that was left to each team's
CI script, and the setup cost is what keeps teams from adopting drift
checks.

specprism has never run code from the repository it reads. pyrules reads
Python statically, and the MCP server is read-only (ADR 0006). Running an
export breaks that, so it needs a boundary.

## Decision

`check` and `diff` take `--export CMD`, a shell command that writes
generated sources. specprism runs it in the project directory of the
working tree. For a git `--base` or `--head`, it runs it again in a
temporary `git worktree` of that revision, reads that checkout as a
directory, and removes it afterwards.

The command runs only when a caller passes it:
- `specprism.yaml` can't name one, so cloning a repository and running
  `specprism check` executes nothing;
- the MCP server never passes one, and its tools have no such parameter;
- the GitHub Action passes its `export` input.

`specprism init --fastapi module:attr` writes the export script, the
project file and drift know-how as ordinary files. They are visible and
editable, with nothing built in.

## Consequences

- One command, plus one CI line, sets up breaking-change and drift checks
  for a FastAPI app.
- The export runs with the caller's environment and dependencies. A failing
  command stops the check with exit code 2 and shows its last lines of
  output.
- A revision named by `--export` must be the working tree or a git
  revision; a directory or a stored baseline is refused.
- Other frameworks work the same way with their own export command; a
  starter for one is a new `init` option, not a new mechanism.
