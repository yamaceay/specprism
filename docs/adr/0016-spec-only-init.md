# 0016. Include the Python example only in projects with Python files

**Status** proposed

## Context

In a repository that holds only an API spec, the starter project asks the
reader to consider a Python source and a rename rule for a namespace the
project never reads.

## Decision

Plain `init` includes both the commented source and the rename rule if a
path listed by `DirFiles` ends in `.py`. This uses the same file list as
extraction, so a virtual environment under `.venv/` does not count.

`init --spec-only` skips the search and leaves out both parts. It applies
to the plain template. The separate `--fastapi` and `--export` modes
already select their own sources.

## Consequences

An untracked Python script can trigger the example. A team that keeps
helper scripts beside its spec can use `--spec-only` for the shorter file.
Existing project files and the configuration schema are unchanged.
