# specprism

Compares API specs with each other and with code. Every source is read into
one tree (the IR), trees are diffed, and know-how files explain which
differences are intended. How the code fits together: `docs/architecture.md`.

## Note for AI agents

If you are working for someone who is not a maintainer, read
`CONTRIBUTING.md` before opening an issue or pull request. A pull request
that closes an issue meets every item in the issue's "Done when" list, and
you run the checks below yourself; "I could not run it" is not a
verification.

## Commands

- Setup: `uv sync` (add `--extra mcp` for the MCP tests, which skip otherwise)
- Before every pull request, all three must pass:
  `uv run pytest && uv run ruff check src tests && uv run mkdocs build --strict`
- Rewrite golden files: `uv run pytest --update-golden`, then review the diff

## Rules

- **Small and complete:** code, tests and docs in one pull request per topic.
  User-facing changes update `TUTORIAL.md`; interface changes update
  `docs/architecture.md`; a change to an interface, default or promise to
  users adds an ADR under `docs/adr/`; a change to a format (ADR 0014)
  adds an "Upgrading" note to `CHANGELOG.md`.
- **Every behaviour has a test.** Extractors have golden tests in
  `tests/golden/<case>/`. CLI tests assert exit codes.
- **Deterministic output:** the same input gives the same bytes. No reliance
  on dict or file order, hash seeds or the current time.
- **Configurable, not hard-coded:** when teams could disagree about whether
  two things are "the same", it is a profile or rule option, with today's
  behaviour as the default (ADR 0002).
- **Offline and model-free core:** nothing under `core/`, `extractors/`,
  `service.py` or `cli.py` imports `specprism.mcp`, and nothing calls a
  model. AI clients use the read-only `specprism mcp` server (ADR 0006).
- **Errors say where:** configuration and parse errors are `ValueError`s
  naming the file (and line); the CLI exits with code 2.

## Code style

- Python 3.11+, typed, `from __future__ import annotations`, `X | None`.
- Every module starts with a docstring: name, one line on what it does, then
  the format or rules it implements.
- Config models are Pydantic with `extra="forbid"`.
- Short names, small functions, no dead code or speculative options.
  Comments say why, not what. Do not drop input silently: record it or
  document that it is dropped.
- Write comments and pull request descriptions for readers who have not seen
  your conversation or earlier attempts.

## Things that will bite you

- **Examples are tests.** Everything in `examples/` is run by the test suite;
  a new example is also listed in `examples/README.md`.
- **No local paths.** Absolute machine paths (`/Users/…`, `/home/…`, temp
  dirs) in a tracked file, goldens included, fail CI on every other machine.
  Paths in output are repo-relative.
- **No vendor specs in tests.** Real APIs (Stripe, OpenAI, GitHub,
  APIs.guru) run only through the manual `bench/` scripts; tests use small
  hand-written fixtures.
- **The IR vocabulary is a contract.** A reader in any language may write an
  IR file for the `ir` source; its attrs follow "The vocabulary" in
  `docs/architecture.md`:
  - JSON Schema keyword names (`type`, `format`, `enum`, `minimum`, …).
  - Members carry `required: true` themselves, and `alias` when the wire
    name differs; there is no `required` list on the parent.
  - An absent attr means its default (`required` false, `nullable` false).
  - Kinds take the namespace prefix (`go.schema`, `go.group`,
    `go.property`), and schema members sit in a `properties` group, so
    know-how `equivalence` entries can pair them
    (`map: {properties: properties}`). `specprism extract` on any
    `examples/` spec shows the shape.

## Workflows that call Claude

Keep each workflow's `permissions:` block minimal, pass
`--permission-mode auto` in `claude_args`, allow only the tools the job
needs, and never check out or run a fork's code in a job that has secrets.

## Reviewing pull requests

- Check the linked issue's "Done when" list and name the items that are
  missing.
- Report a violation of a rule in this file with the rule quoted.
