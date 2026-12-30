# Contributing to specprism

Thanks for helping. This page tells you how to set up, what a good change
looks like, and how to get it merged. How the code fits together, and the
interfaces you can implement, are in
[docs/architecture.md](docs/architecture.md).

## Set up

You need Python 3.11+, git and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/yamaceay/specprism && cd specprism
uv sync                          # the package and the dev tools
uv run pytest                    # all tests (the MCP tests skip without the extra)
uv run ruff check src tests      # lint
uv run mkdocs serve              # the docs site at http://127.0.0.1:8000
```

MCP tests need `uv sync --extra mcp`; they skip otherwise. They run the
server in process, plus once over stdio.

## Where to start

- **A bug:** add a failing test first, then fix it.
- **A new source format:** write an extractor
  ([how](docs/architecture.md#an-extractor)), with golden tests.
- **Python projects your rules do not cover:** add a preset in
  `src/specprism/presets/`, or improve a built-in one.
- **New behaviour in comparing, explaining or judging:** open an issue
  first; these change what users rely on, and may need a decision record.

## What a good change looks like

- **Small and complete:** code, tests and docs together, in one pull request
  per topic.
- **Tests.** Every behaviour has a test. Extractors have golden tests
  (`tests/golden/<case>/`); rewrite the expected files with
  `uv run pytest --update-golden` and review the diff. CLI tests assert exit
  codes. Examples in `examples/` are run by the tests, so keep them working.
- **Deterministic output.** The same input gives the same bytes: no reliance
  on dict or file order, hash seeds or the current time.
- **Configurable, not hard-coded.** If teams could disagree about whether two
  things are "the same", make it a profile or rule option and keep today's
  behaviour as the default ([ADR 0002](docs/adr/0002-configurable-sameness.md)).
- **The core stays offline and model-free.** Nothing under `core/`,
  `extractors/`, `service.py` or `cli.py` imports `specprism.mcp`, and no
  part of specprism calls a model
  ([ADR 0006](docs/adr/0006-ai-integration-through-mcp.md)).
- **Errors say where.** Configuration and parse errors are `ValueError`s with
  the file (and line); the CLI reports them with exit code 2.

### Benchmarks on real APIs

`bench/stripe.sh`, `bench/openai.sh` and `bench/github.sh` run specprism over
the published history of those APIs (see the case studies in the docs;
`bench/commits.sh` does it for any OpenAPI file in a git repository). They download a
few hundred MB and take minutes, so CI does not run them, and tests never
depend on a vendor's spec: when a benchmark finds a problem, the fix comes
with a small hand-written fixture that shows the pattern. Run them yourself
when you change the diff, the policy or an extractor, and before a release.
`bench/oasdiff.sh WORKDIR` runs oasdiff on the pairs one of those benchmarks
left in WORKDIR, for the comparison in the case studies.
`bench/apisguru.sh` loads every spec in the APIs.guru directory (about
4,100, OpenAPI 3 and Swagger 2.0) and checks consecutive versions of each API: run it when you
change how specs are read.
`bench/swagger2openapi.sh` checks 500 Swagger 2.0 specs against their
conversion by swagger2openapi (run in Docker): run it when you change how
Swagger 2.0 is read.
`bench/fastapi_drift.sh` runs four FastAPI projects' own export scripts at
40 commits each, in Docker containers because the code is theirs, and checks
each export against the spec committed with it: run it when you change
`init --fastapi` or the drift checks.

```bash
uv venv ~/.cache/sp-bench && uv pip install --python ~/.cache/sp-bench/bin/python .
SPECPRISM=~/.cache/sp-bench/bin/specprism bench/openai.sh ~/.cache/sp-bench/openai
```

The copy is not editable, so edits made while a benchmark runs do not mix
into its results. Pass the same work directory again to reuse the download.
`UNTIL=<commit>` pins `bench/commits.sh` (and so `openai.sh` and `github.sh`)
and `bench/stripe.sh` to a last commit, so a rerun compares the same pairs:
the case studies name the commits they used.

Releases are cut with the scripts in `scripts/`: see
[Releasing](https://github.com/yamaceay/specprism/blob/main/docs/releasing.md).

### Code style

- Every module starts with a docstring: its name, one line on what it does,
  then the format or rules it implements. Users read these; keep them true.
- Modern, typed Python (3.11+, `from __future__ import annotations`,
  `X | None`, `match` where it reads better).
- Configuration models are Pydantic with `extra="forbid"`, so typos in YAML
  are errors.
- Short, plain names and small functions; no dead code, no speculative
  options. Comments say *why*, not *what*.
- `ruff check` passes.

### Docs

User-facing changes update `TUTORIAL.md` (it is also the docs site's
tutorial page) and, for interfaces, [docs/architecture.md](docs/architecture.md).
`uv run mkdocs build --strict` must pass.

### Decision records

Add one under [docs/adr/](docs/adr/README.md) when a change alters an
interface, a default, or a promise to users: context, decision,
consequences, in a page or less.

## Issues

Bug reports and ideas use the issue templates: a bug report asks for the
specprism version, the command and a spec snippet that shows it. Issues
labelled [`good first issue`](https://github.com/yamaceay/specprism/labels/good%20first%20issue)
are a good place to start. Security problems go
through private reporting, not issues: see
[SECURITY.md](https://github.com/yamaceay/specprism/blob/main/SECURITY.md).

## Commits and pull requests

- Branch from `main`; one topic per branch.
- Commit messages: a short imperative subject (`Add a dotenv extractor`),
  a blank line, then what changed and why.
- Before you open the pull request:

  ```bash
  uv run pytest && uv run ruff check src tests && uv run mkdocs build --strict
  ```

- In the description, say what changes for users and how you tested it.
  Mention follow-ups you left out on purpose.
