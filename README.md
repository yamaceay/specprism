<img src="https://raw.githubusercontent.com/yamaceay/specprism/main/docs/assets/specprism-icon.png" alt="" width="96" align="right">

# specprism

**Know what changed in your API and code, why, and whether it may ship.**

specprism reads your API specs (OpenAPI, Swagger 2.0) and your code into one
tree, compares two versions of it, lets your team record *why* things
changed, and fails CI only on breaking changes nobody has explained. It also
checks that the spec and the code agree with each other.

![specprism check fails on an unexplained breaking change, the team's know-how explains it, and the same check passes](https://raw.githubusercontent.com/yamaceay/specprism/main/examples/demo.gif)

```
openapi.yaml, src/**/*.py ─▶ one tree ─▶ changes ─▶ explained by know-how? ─▶ how severe? ─▶ ✅ / ❌ + report
```

- **Structural, not textual.** Changes are reported per field and per
  attribute, at stable addresses called *selectors*
  (`api:schemas/Payment/properties/amount`), not as YAML line diffs.
  Reordering, formatting and shared `$ref`s do not create noise.
- **Know-how.** A small YAML file records intended changes, renames and
  internal parts. Explained changes still show up in the report, with the
  reason, but no longer fail the check.
- **Spec ↔ code drift.** Link a schema to the model behind it, and
  specprism reports where the two disagree (`amount: integer` in the spec,
  `Decimal` in the code). The code's side comes from your framework's own
  export (JSON Schema or OpenAPI), or from rules or your own reader.
- **Works where you already are.** Compares git revisions without a
  checkout, writes Markdown for PR comments and SARIF for code scanning, and
  exits non-zero for CI.

**Why "know-how"?** Every team knows things about its API that the spec
doesn't say: this field was renamed on purpose, that endpoint is internal,
this change was announced to clients months ago. "Annotations" undersells
it, and "expertise" sounds grand: it is your team's specific knowledge of
why a change is fine, written into the repo next to the spec and reviewed
like code. specprism fails CI only on breaking changes nobody has explained,
and `knowhow lint` flags an explanation that matches no real change.

**What it reads today**

| source | how |
|---|---|
| OpenAPI 3.0 / 3.1, Swagger 2.0 | every path, operation, parameter, schema and `$ref`; Swagger 2.0 is read as its OpenAPI 3.0 equivalent |
| code in any framework | through the OpenAPI document the framework exports. Run end to end: FastAPI, Django (drf-spectacular, Django Ninja), Litestar, NestJS, TypeSpec; from those projects' docs, not yet run: Spring, ASP.NET Core, Go's swag, Rust's utoipa ([Any framework](https://github.com/yamaceay/specprism/blob/main/docs/frameworks.md)) |
| Python | statically (never imported), driven by rules; built-in presets for Pydantic, dataclasses and Typer |
| JSON Schema | a schema or a bundle with `$defs`, such as the export of Pydantic, msgspec or marshmallow models |
| a tree file | written by your own script, in any language (the format `specprism extract` writes) |

Code in other languages is read through its framework's export, which knows
the code better than any parser of it would. For code that no export or rule
describes, write the tree yourself or ship a plugin: see
[Writing a reader](https://github.com/yamaceay/specprism/blob/main/docs/architecture.md#writing-a-reader).

## Tried on Stripe, OpenAI, GitHub and APIs.guru

On eleven monthly versions of Stripe's 5 MB OpenAPI spec, specprism flags
every breaking change Stripe documents for its 2026-09-30 release that the
spec shows (new response enum values are warnings unless you ask otherwise),
and its breaking findings in the "additive" monthly versions are all removed
fields ([case study](https://yamaceay.github.io/specprism/case-studies/stripe/)). On 150 consecutive commits of OpenAI's spec,
it stays silent on every documentation-only commit and flags every removal
on the wire, while rewrites that mean the same thing (`enum: [x]` as
`const: x`, restructured `allOf`) are not changes
([case study](https://yamaceay.github.io/specprism/case-studies/openai/)). A check takes 1.5 to 3 seconds.

Inside one dated version of GitHub's 14 MB spec, where GitHub promises no
breaking changes, its three breaking findings over 60 commits are all real
slips ([case study](https://yamaceay.github.io/specprism/case-studies/github/)). Across the APIs.guru
directory, 4,137 of 4,138 specs from 701 providers (OpenAPI 3 and Swagger
2.0) load and diff cleanly, and all 1,480 version pairs check
([case study](https://yamaceay.github.io/specprism/case-studies/apisguru/)).
Read against swagger2openapi's conversion, 487 of 500 Swagger 2.0 specs
agree with no breaking finding when keys next to a `$ref` are ignored, as
the version says; the other 13 differ for known reasons, such as the media
type assumed when a spec names none
([case study](https://yamaceay.github.io/specprism/case-studies/swagger2openapi/)).

On four FastAPI projects that commit their generated spec, specprism ran
each project's own export at 40 commits and compared it with the committed
file: three stayed in sync throughout, and in the fourth it names the
response field that was missing from the spec for 26 merges, while the
project's own guard sat in a CI job that was already failing for another
reason ([case study](https://yamaceay.github.io/specprism/case-studies/fastapi-drift/)).

Six changes that other tools are on record getting wrong (false alarms on
refactored `allOf`, an enum written as `const`, a missed new required field)
are kept as tests, so specprism's verdict on each is pinned
([hard cases](https://yamaceay.github.io/specprism/case-studies/hard-cases/)).

## Quick start

In a repository with one spec at its root (`openapi.yaml`, `openapi.json`,
`swagger.yaml`, ...), there is nothing to set up:

```bash
uvx specprism check --base origin/main   # your branch vs main: exit 1 on an unexplained breaking change
```

When the code produces the spec, one command sets up both checks, and one
run does both: breaking changes in the spec the code produces since main, and
drift from the committed spec (without `--base`, drift only):

```bash
uvx specprism init --fastapi app.main:app --spec openapi.yaml       # FastAPI
uvx specprism check --base origin/main --export "python scripts/export_openapi.py"

uvx specprism init --export "python manage.py spectacular --file build/openapi.yaml --validate" \
    --output build/openapi.yaml --spec openapi.yaml                 # Django REST framework
uvx specprism check --base origin/main --export "python manage.py spectacular --file build/openapi.yaml --validate"
```

Any other framework that writes its spec with a command works the same way:
the commands are in [Any framework](https://github.com/yamaceay/specprism/blob/main/docs/frameworks.md).

Until the files `init` writes are on main, the check warns and checks drift
only, so the pull request that adds them can pass. Once they are merged, the
same command also checks breaking changes against main.

`uvx` comes with [uv](https://docs.astral.sh/uv/). To keep specprism
installed (Python 3.11 or newer):

```bash
uv tool install specprism    # or: pipx install specprism
```

## Try the examples

```bash
git clone https://github.com/yamaceay/specprism && cd specprism && uv sync

# Two versions of an API: 4 unexplained breaking changes -> exit 1
uv run specprism check examples/payments_v1.yaml examples/payments_v2.yaml

# The same, with the team's know-how: all explained -> exit 0
uv run specprism check examples/payments_v1.yaml examples/payments_v2.yaml \
    --knowhow examples/payments.knowhow.yaml

# A spec and its Pydantic models, read through their JSON Schema export: one field disagrees
cd examples/spec-and-code && uv run specprism check -c specprism.exported.yaml -f text
```

More in [examples/README.md](https://github.com/yamaceay/specprism/blob/main/examples/README.md).

## Use it in your repository

A spec at the root needs no configuration (see [Quick start](#quick-start));
know-how goes in `knowhow/`. For anything else, write a project file:

```bash
specprism init                      # writes a starter specprism.yaml: list your sources
specprism extract                   # look at the tree it builds
specprism check --base origin/main  # your working tree vs main
```

For a FastAPI app, one command sets up both checks: breaking changes in the
spec the app produces, and drift between that and a committed spec:

```bash
specprism init --fastapi app.main:app --spec openapi.yaml
specprism check --export "python scripts/export_openapi.py"                   # spec vs code
specprism check --base origin/main --export "python scripts/export_openapi.py" # and vs main
```

Any other framework that writes its spec with a command (Spring, ASP.NET
Core, NestJS, Django, Litestar, Go's swag, Rust's utoipa, TypeSpec) works
the same way, with no reader for its language:

```bash
specprism init --export "./gradlew generateOpenApiDocs" --output build/openapi.json --spec openapi.yaml
specprism check --export "./gradlew generateOpenApiDocs"
```

The export command for each framework is in
[Any framework](https://github.com/yamaceay/specprism/blob/main/docs/frameworks.md).

`specprism.yaml` says what to read:

```yaml
version: 1
sources:
  - {namespace: api, extractor: openapi, path: openapi.yaml}
  - {namespace: impl, extractor: jsonschema, path: build/models.schema.json}
knowhow: knowhow/                   # *.knowhow.yaml files
```

`build/models.schema.json` is your models' own JSON Schema export (one
build step; for Pydantic, `models_json_schema`), so inheritance, aliases,
constraints and enums come out exactly. Without a build step, the `pyrules`
extractor reads Python statically instead; see
[Writing a reader](https://github.com/yamaceay/specprism/blob/main/docs/architecture.md#writing-a-reader).

When `check` fails, either fix the change or explain it in `knowhow/`:

```yaml
version: 3
entries:
  - id: payment-method-oneof
    kind: known_change
    match: "api:schemas/PaymentMethod"
    reason: Merged-fields object replaced by oneOf, so invalid combinations are rejected.
    scope: new                      # applies to this pull request only, retires once merged
```

To run it on every pull request, add the GitHub Action after `actions/checkout`:

```yaml
      - uses: yamaceay/specprism@v0.15.0
```

It compares the PR with its base branch, comments the report on the PR and fails on unexplained breaking changes.
Inputs, outputs and code scanning are in [docs/ci.md](https://github.com/yamaceay/specprism/blob/main/docs/ci.md).

## Commands

| command | does |
|---------|------|
| `specprism init` | write a starter `specprism.yaml`; `--fastapi app.main:app` sets up a FastAPI app, `--export CMD --output FILE` any other framework |
| `specprism extract` | print the tree; `-o baseline.yaml` stores it as a baseline |
| `specprism show SELECTOR` | print one node |
| `specprism diff --base REV` | what changed (`-f text\|changes\|json\|md\|sarif`) |
| `specprism check --base REV` | diff + know-how + policy (+ drift); exit 1 on unexplained breaking changes |
| `specprism check` | without `--base`: spec ↔ code drift in the working tree |
| `specprism knowhow lint\|stale\|migrate` | keep know-how files correct and current |
| `specprism rules lint\|test` | write and try rules for Python code |

`--base` and `--head` take a git revision, a directory or a stored
baseline; `--head` defaults to the working tree. With two spec files
instead of a project (`specprism check old.yaml new.yaml`), no
configuration is needed. `--export CMD` runs a command that writes generated
sources (such as an app's OpenAPI export) in the working tree and in a
temporary checkout of a git `--base`, before reading them. Exit codes: `0` ok, `1` check failed, `2` usage or
configuration error.

## Documentation

| | |
|---|---|
| [Tutorial](https://github.com/yamaceay/specprism/blob/main/TUTORIAL.md) | every feature: projects, selectors, extractors, diff settings, know-how, drift, policy, reports, Python API |
| [Examples](https://github.com/yamaceay/specprism/blob/main/examples/README.md) | runnable examples |
| [CI](https://github.com/yamaceay/specprism/blob/main/docs/ci.md) | GitHub Actions setup |
| [MCP](https://github.com/yamaceay/specprism/blob/main/docs/mcp.md) | use it from your AI tool |
| [Architecture and extending](https://github.com/yamaceay/specprism/blob/main/docs/architecture.md) | how it works inside; how to add an extractor or commands |
| [Decision records](https://github.com/yamaceay/specprism/blob/main/docs/adr/README.md) | why it is built this way |
| [Contributing](https://github.com/yamaceay/specprism/blob/main/CONTRIBUTING.md) | setup, tests, style, pull requests |
| [Changelog](https://github.com/yamaceay/specprism/blob/main/CHANGELOG.md) | what changed in each release |

## Status

specprism is young (0.x). Its formats freeze at 1.0: `specprism.yaml`,
know-how and policy files, selectors, the IR, the `json` and SARIF reports,
the CLI and its exit codes, the Action's inputs and outputs, and the MCP
tools. Until then a minor version may change them, and every such change
gets an "Upgrading" note in the
[changelog](https://github.com/yamaceay/specprism/blob/main/CHANGELOG.md)
that says what to edit; a patch version never changes a format. Feedback and
issues are welcome.

Use it from your AI tool: `specprism mcp` is an MCP server (read-only, local),
listed in the [MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.yamaceay/specprism)
and in [HOL Guard](https://hol.org/guard/extensions/mcp.specprism).
See [docs/mcp.md](https://github.com/yamaceay/specprism/blob/main/docs/mcp.md).

[![specprism MCP server – quality and maintenance score on Glama](https://glama.ai/mcp/servers/yamaceay/specprism/badges/card.svg)](https://glama.ai/mcp/servers/yamaceay/specprism)
[![Reviewed by HOL Guard](https://img.shields.io/badge/HOL_Guard%20|%20specprism-2E5AAC?logo=shield&logoColor=white)](https://hol.org/guard/extensions/mcp.specprism)

<!-- mcp-name: io.github.yamaceay/specprism -->
