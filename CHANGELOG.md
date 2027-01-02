# Changelog

All notable changes. Versions follow [semantic versioning](https://semver.org/);
while the version is 0.x, a minor version may change a format, and each
such change has an "Upgrading" note saying what to edit; a patch version
never changes a format. Formats freeze at 1.0 (ADR 0014 lists them).

## Unreleased

### Added

- `check` and `diff` accept `REV:PATH` for either spec file, so you can
  compare a file in git with your working tree or another revision.

### Fixed

- Two Action steps in one pull request, for two projects, shared one
  comment, so the later one overwrote the other. Each `working-directory`
  and `args` now has its own comment, headed by them; the default setup
  keeps its comment.
- The GitHub Action compared a pull request with the tip of its base
  branch, so a PR branched before a breaking change was merged to main (a
  docs-only PR, say) failed as if it undid that change. It now compares
  where the PR branched from the base branch, fetching as much history as
  that takes (ADR 0016).
- The Action reported a failure to install specprism as "unexplained
  changes" (exit code 1); it is now an error (exit code 2) quoting uv's
  message.
- On `pull_request_target`, which checks out the base branch, the Action
  compared the base with itself and passed; it now stops with an error.
- `--export` makes the folder of each source's `path` before it runs the
  command. An ignored `build/` is in neither a fresh clone nor the checkout
  of the base, and some exporters (drf-spectacular's `--file`) do not make
  it, so the check stopped with exit 2.
- A pull request that adds a spec, with or without a `specprism.yaml`,
  stopped with an error because the spec was not at the base yet. A
  source whose file is in the head but not at the base is now read from
  where the base kept its namespace (a renamed spec is compared with its
  old file) or, if the base had none, is new in the change: all of it is
  added (info). Either way a warning says which. A path missing on both
  sides is still an error (ADR 0017).

## 0.15.0 (2026-12-30)

### Added

- `--format plain`: the `md` report without Markdown, with aligned counts.
- `mirrors: a` on an `equivalence` drift check: impl's changes that exactly
  repeat a linked api change take its verdict and are shown once. So one
  `known_change` on the committed spec explains an intended breaking change
  in a FastAPI or `--export` setup, which before also needed one for the
  code's copy. `init --fastapi` and `init --export` write it, and
  `knowhow lint` suggests it (ADR 0012).
- `same_as` on findings in the `changes`, `json` and `sarif` formats, for a
  copy: the finding it repeats. An added field: every finding is still one
  record, and no existing field changed. `md` shows a copy on the line of
  the finding it repeats, and counts lines.

### Changed

- `check` in a terminal (stdout is a terminal, no `--output`) now prints
  `plain` by default; use `-f md` for the old output. Files, pipes and the
  Action, which passes `--format md`, still get `md` (ADR 0013).
- The `md` report marks an unexplained warning ⚠️ and unexplained info ℹ️
  instead of ❌, so only findings that fail the check get ❌. Anyone
  grepping reports for ❌ now finds only failing ones; the summary table
  and `json` are unchanged.

### Upgrading

- A setup made with `init --fastapi` or `init --export` before this
  release: add `mirrors: a` to both entries in
  `knowhow/drift.knowhow.yaml` (or rerun `init` with `--force`).

### Fixed

- The pull request that adds specprism with `init --fastapi` or
  `init --export` no longer fails: with `--export`, a base revision without
  `specprism.yaml` is not exported or read. That run checks drift only and
  warns "origin/main has no specprism.yaml yet: checking drift only";
  later pull requests are checked against their base as before. Any other
  failure of the export at the base is still an error (ADR 0011).

## 0.14.1 (2026-12-30)

### Fixed

- `--export` under `uvx`, and so the GitHub Action's `export` input, ran the
  command with specprism's own isolated environment first on `PATH`, so
  `python scripts/export_openapi.py` could not import the app ("No module
  named 'fastapi'"). The command now runs in the caller's environment, as
  ADR 0009 says: when specprism runs in uv's throwaway tool environment
  (`relocatable = true` in its `pyvenv.cfg`), that environment's scripts are
  left off `PATH`, unless the caller activated it. Every other setup (a
  venv, a plain or conda Python, a Docker image) runs the command as before.

## 0.14.0 (2026-12-30)

### Added

- A repository with one spec at its root (`openapi.yaml`, `openapi.yml`,
  `openapi.json`, `swagger.yaml`, `swagger.yml` or `swagger.json`) needs no
  `specprism.yaml`:
  `check --base origin/main` reads it as `api`, and `knowhow/` as know-how
  if it exists, and says so. With two such files it asks for a project file.
- `specprism init --export CMD --output FILE` sets up any framework that
  writes its OpenAPI or Swagger 2.0 document with a command (Spring with
  springdoc, ASP.NET Core, NestJS, Django, Litestar, Go's swag, Rust's
  utoipa, TypeSpec): a project that reads FILE and, with `--spec`, the same
  drift checks as `--fastapi`. The command is not stored in
  `specprism.yaml`; `check --export CMD` runs it. The new page
  [Any framework](docs/frameworks.md) has the export command for each.

### Fixed

- A missing file says `no such file: PATH`, and a directory given for a file
  says `is a directory, not a file: PATH`, instead of Python's
  `[Errno 2] No such file or directory: '/absolute/path'`. The path is
  relative to the working directory when it is inside it.

Upgrading: nothing changes for projects with a `specprism.yaml`. Without
one, a command that needs a project now reads a single `openapi.*` or
`swagger.*` file at the root instead of stopping with an error (ADR 0010).

## 0.13.0 (2026-12-29)

### Added

- `specprism init --fastapi app.main:app` sets up a FastAPI app: an export
  script that writes the app's OpenAPI document, and a project that reads
  it. With `--spec openapi.yaml`, it also writes drift checks: the committed
  spec and the export must have the same endpoints, parameters, status
  codes and schemas, with the same constraints.
- `check` and `diff` take `--export CMD`, a command that writes generated
  sources. It runs in the working tree and in a temporary checkout of a git
  `--base`, so an export that isn't committed can still be compared across
  revisions. It runs only when passed explicitly, never from
  `specprism.yaml` or the MCP server. (ADR 0009)
- The GitHub Action takes an `export` input that does the same.
- The `drop_ref_siblings` canonicalization switch drops keys next to a
  `$ref` in Swagger 2.0 and OpenAPI 3.0 specs, which those versions say are
  ignored (3.1 keeps them). It is off in every profile: tools read those
  keys, and a converter that drops them is a change worth seeing.

### Fixed

- Removing the last component of a kind (so the whole `requestBodies` or
  `schemas` group goes) was breaking, though removing any one component is
  info: a component is on the wire only where something refers to it, and
  each use is judged where it is. The group now follows its components.
  Removing all endpoints, webhooks or tags stays breaking.

Upgrading: nothing changes for existing projects; `--export`, `init
--fastapi`, the Action's `export` input and `drop_ref_siblings` are new and
used only when given. A spec whose last component of a kind is removed
now reports that as info, like the removal of each component.

## 0.12.0 (2026-12-29)

### Changed

- A `$ref` into a schema (`#/components/schemas/Pet/properties/name`)
  becomes a `ref` to the node it names (`api:schemas/Pet/properties/name`),
  as a component ref does, instead of a copy of it. Copies of copies made
  the tree grow exponentially: a 262 KB Azure spec took 283 s and became
  15.8 million lines, and now takes 0.3 s. A node that refers to a property
  doesn't take that property's `required`, and the ref counts as a use of
  the whole component it starts in for `@used_in`. `expand_refs` still
  copies. For specs with such refs the tree changes, so a stored baseline
  shows it once. (ADR 0008, #75)

### Added

- Swagger 2.0: a parameter's `x-example`, the usual 2.0 extension for its
  example, becomes its OpenAPI 3 `example`, as swagger2openapi does. The
  tutorial says which media type is assumed when a spec gives no
  `consumes` or `produces`.

### Fixed

- A parameter or header that writes out OpenAPI's default `style` and
  `explode` (`style: form, explode: true` on a query parameter, `style:
  simple` on a path parameter or header) is no longer a breaking change
  against one that leaves them out. They mean the same, and both now read
  as absent. A Swagger 2.0 `collectionFormat: multi` parameter therefore
  matches an OpenAPI 3 one that writes only `explode: true`, as
  swagger2openapi does.

Upgrading: specs without refs into a schema extract as before. For specs
with such refs, write stored baselines again (`specprism extract`), or
expect a one-time `ref` change at each use site. A spec that writes out
the default `style`/`explode` loses those attrs from its tree; know-how
that matched them can be removed.

## 0.11.0 (2026-12-29)

### Added

- Swagger 2.0 specs are read: they are converted to the OpenAPI 3.0 shape in
  memory (`extractors/swagger2.py`) and extracted like any 3.0 spec, with the
  same kinds, selectors and policy. A spec migrated from 2.0 to 3.0 diffs as
  only what the migration changed, plus `swagger` and `openapi` on the `api`
  node. Parts with no 3.0 equivalent (`collectionFormat: tsv`, refs deep into
  a 2.0 path) are warned about, never dropped silently. (#54)

Upgrading: nothing changes for OpenAPI 3 specs, so baselines and know-how
need no update. A Swagger 2.0 spec that failed before now loads; the
README, the tutorial and TROUBLESHOOTING.md say how it is read.

## 0.10.3 (2026-12-29)

### Fixed

- A name a request schema requires next to `allOf` (the shape NSwag and
  FastEndpoints emit for derived types) is now breaking when added, as
  `required` is. It was a warning, so CI passed on a new required field.
  Dropping one from a response is breaking too.

### Documentation

- Case study "Hard cases": six changes other tools are on record getting
  wrong, as minimal spec pairs under `tests/hard_cases/` whose verdicts the
  tests pin.
- The README and the docs site show the new icon, and the README the Glama
  badge; `docs/mcp.md` lists Glama.

Upgrading: a check that passed may now fail if a request schema gained a
name in `required` next to its `allOf`. That is a real new obligation for
callers. If it was intended, explain it with a know-how entry as for any
breaking change. Nothing else changes in extraction, diffing or policy.

## 0.10.2 (2026-12-29)

### Added

- `server.json` lists the MCP server in the official MCP Registry as
  `io.github.yamaceay/specprism` (`uvx --with 'mcp>=2.3,<3' specprism mcp`).
  The README carries the registry's `mcp-name` ownership marker, and the
  release workflow publishes `server.json` after the PyPI upload (GitHub
  OIDC, no secret). `scripts/bump.sh` keeps its versions in step.
- `glama.json` names the maintainer, so the Glama directory listing can be
  claimed.

### Documentation

- `docs/mcp.md`: running the server without the `mcp` extra, and where it is
  listed (MCP Registry, HOL Guard).
- `SUPPORT.md` (where to ask, and how to narrow a problem down with
  `extract` and `show`) and `TROUBLESHOOTING.md` (common failures).
- `AGENTS.md` holds the rules for coding agents and reviewers; `CLAUDE.md`
  imports it.

This release mainly brings the ownership marker to PyPI, which the registry
reads before it accepts `server.json`. Extraction, diffing and policy are
unchanged, so baselines and know-how need no update.

## 0.10.1 (2026-12-25)

### Changed

- A Swagger 2.0 document now fails with "Swagger 2.0 is not supported:
  convert it to OpenAPI 3 first" instead of "not an OpenAPI 3.x document".
  The README says so too.

### Documentation

- The README's project example and runnable demo read the code through the
  models' JSON Schema export (the `jsonschema` source), the recommended route;
  `examples/spec-and-code/` shows it next to the static `pyrules` route.
- Spec ↔ code `compare` lists no longer include `nullable`: `type` already
  compares nullability, so it was reported twice.
- `SECURITY.md` (private vulnerability reporting), issue templates, and
  "good first issue" pointers in CONTRIBUTING.
- The README explains the name: a short "Why know-how?" note under the
  feature list.

This release mainly brings the README above to the PyPI project page.

## 0.10.0 (2026-12-25)

### Added

- Two sources for reading code through what it exports, not its source
  ([ADR 0007](https://github.com/yamaceay/specprism/blob/main/docs/adr/0007-readers.md): standard exports first, rules second,
  your own reader third; the work grows only with how unusual the code is):
  - `jsonschema`: a JSON Schema file or a bundle with `$defs`, such as the
    export of Pydantic, msgspec or marshmallow models, read like an OpenAPI
    spec's components. On a Pydantic model with inheritance,
    `alias_generator=to_camel`, `Field(ge=, le=)`, an `Enum`, a `Literal` and
    `extra="forbid"`, drift against the spec reports exactly the four planted
    mismatches, with no false alarms.
  - `ir`: a tree file written by your own script, in any language: the format
    `specprism extract` writes. The format is versioned (`$specprism: {ir: 1}`;
    specprism reads every version it has published, at least until 1.0) and
    its JSON Schema is published (MCP: `specprism://schema/ir`).
- `specprism.testing` for reader authors: files in memory (`MemFiles`),
  `extract` and `assert_tree` (a diff when the tree differs).
- "Writing a reader" in the architecture docs; the Tutorial leads spec ↔ code
  drift with the framework's own export.
- The vocabulary readers share, written down: attrs that describe data use
  JSON Schema keyword names, and an absent attr means the keyword's default.
  In the architecture docs and at the MCP resource `specprism://docs/vocabulary`.

### Changed

- `specprism extract` writes the format version in the header
  (`$specprism: {ir: 1, fingerprint: …}`). Stored baselines without it are
  read as before.

### Fixed

- Drift checks compare what attrs mean:
  - an absent attr means its default, so `additionalProperties: false` on one
    side and nothing on the other now differ (`required: false` and nothing
    still agree);
  - when only one side is a `ref`, its attrs are read through the schema it
    points to, so an inline `enum` is compared with the referenced schema's
    `enum` (before, the referenced side seemed to have none). Its `type`
    agrees if it matches by name (`Money`) or through the ref (`string`).

## 0.9.1 (2026-12-25)

### Fixed

- OpenAPI specs split across files: a `$ref` into another file
  (`./schemas/Pet.yaml`, `../common/Error.yaml#/Error`) was kept as a string,
  so changes in that file went unreported. Such refs are now read relative to
  the file they are in, through the same reader as the spec (a git revision
  reads them at that revision), and locations name the file they come from.
  URLs are never fetched; a URL, a missing file or a path outside the project
  is kept as written, with a warning. Single-file specs extract exactly as
  before.

## 0.9.0 (2026-12-25)

### Added

- OpenAPI sources take `usage` rules: components no operation refers to,
  such as event payloads sent over a WebSocket, get the direction you give
  them (`used_in: [output]`) and are judged by it, instead of conservatively.
  On OpenAI's spec this removes the two false alarms in the oasdiff
  comparison (a type narrowed and a required field added in events clients
  receive).
- `bench/oasdiff.sh`: oasdiff on the pairs a benchmark checked, next to
  specprism's verdicts (see the case study "specprism and oasdiff").

## 0.8.0 (2026-12-25)

### Added

- A GitHub Action: `uses: yamaceay/specprism@v0.8.0` after `actions/checkout`
  compares the pull request with its base branch (fetching it if the checkout
  is shallow), keeps one PR comment up to date, writes the job summary and
  fails on unexplained changes. The action's tag picks the specprism version;
  a report too long for a comment is cut at a line. Inputs: `args`, `base`,
  `working-directory`, `comment`, `summary`, `fail`, `version`, `from`;
  outputs `exit-code` and `report`. See [CI](docs/ci.md).

## 0.7.1 (2026-12-22)

### Fixed

- `diff` in its default text format finishes on very large specs. Past
  100,000 lines its line diff is anchored on lines unique to both sides, as
  patience diff does; difflib alone took minutes there (Microsoft Graph, 1.4
  million lines: 511 s, now under a second). Two equal trees are no longer
  dumped at all. Smaller diffs are unchanged.

## 0.7.0 (2026-12-22)

**Upgrading:** re-extract stored baselines: inline parameters now carry `in`
and `name`, and YAML specs that hold unquoted `Y`, `N`, `yes`, `no`, `on`,
`off`, dates or `017`-style numbers now read as YAML 1.2 says. A check may
now fail where it passed: a required parameter added through a `$ref` is
breaking.

### Fixed

- Adding a `$ref` to a required parameter (or a required request body) is
  breaking at the endpoint, as adding it inline is: policy conditions on attrs
  read a use site through its ref. Before, a shared required parameter added
  to an existing endpoint passed the check.
- A newly added component (`api:parameters/X`, `api:schemas/X`, ...), or a
  new group of them, is info: nothing used it before, and an endpoint that
  starts using it is judged where it does.
- A parameter `$ref` replaced by an equal inline parameter, or the reverse, is
  no change: inline parameters carry `in` and `name`, like components.
- YAML specs are read with the YAML 1.2 core schema (OpenAPI 3 asks for it)
  and with libyaml when available, about 4× faster (PyYAML reads what libyaml
  refuses, such as a tab on a blank line of a block scalar). Unquoted `Y` /
  `no` / `off` stay strings instead of booleans; impossible dates (`2021-13-45`) and
  an unquoted `=` no longer fail to load.
- Syntax errors in a spec name the file, line and column
  (`spec.yaml:1143:2: did not find expected key`); C1 control characters are
  replaced with U+FFFD, with a warning naming the line.
- An example or extension holding a mapping with keys of mixed types (`1:` and
  `a:`) no longer fails to extract.
- Empty names (a property, media type or parameter key `""`) no longer stop
  extraction: in selectors an empty name is the segment `~e`
  (`api:schemas/Form/properties/~e`).
- A parameter without `in` or `name` is skipped with a warning naming its
  line, instead of failing the whole spec.

### Added

- `bench/github.sh`: specprism on GitHub's REST API description, commit by
  commit within one dated version; `bench/commits.sh` for any OpenAPI file in
  a git repository.
- `bench/apisguru.sh`: loads every OpenAPI 3 spec in the APIs.guru directory
  and checks consecutive versions of each API.

## 0.6.0 (2026-12-17)

**Upgrading:** `specprism ai` and the `ai` extra are removed. Use specprism
from your AI tool instead: `uv tool install 'specprism[mcp]'`, then add
`specprism mcp` as an MCP server ([docs/mcp.md](docs/mcp.md)). Know-how files
are unchanged; `provenance: ai-draft` entries still need `reviewed_by`.
specprism now needs pydantic 2.10 or later.

### Added

- `specprism mcp` (the `mcp` extra): a local, read-only MCP server. Its tools
  are `check`, `diff`, `show`, `list_nodes`, `validate_knowhow`,
  `lint_knowhow`, `stale_knowhow`, `test_rules` and `lint_rules`. It also
  serves the JSON Schemas of the file formats and the selector syntax as
  resources, and the prompts `explain_changes`, `write_rule` and `review_pr`.
- `validate_knowhow`: the former draft checks, now usable on any proposed
  entry, with no model involved. An entry must parse, pass lint, explain a
  change, take a free id, and quote its text word for word.
- `specprism.service`: the operations as a typed API, shared by the CLI and
  the MCP server.
- A rule file reference may be the YAML text of a rule file itself.

### Changed

- The JSON Schemas of know-how, policy and rule files accept the short forms
  the files allow: a single value for a list, a `type_map` path, and a
  collector given by name.

### Removed

- `specprism ai draft-knowhow`, `specprism ai draft-rules`, the `ai` extra and
  the `specprism.providers` entry-point group
  ([ADR 0006](docs/adr/0006-ai-integration-through-mcp.md)).

## 0.5.1 (2026-12-16)

**Upgrading:** nothing to re-extract. specprism is on PyPI now:
`uv tool install specprism`, and `uvx specprism@0.5.1` in CI (git installs
still work).

### Added

- Releases go to PyPI: a tag-triggered workflow (`release.yml`, trusted
  publishing) and scripts to bump, tag, build and publish (`scripts/`,
  docs/releasing.md). Pre-release versions (`0.6.0rc1`) are GitHub
  pre-releases only, not uploaded to PyPI.

### Fixed

- The README links work on PyPI; the source package leaves out test caches.

## 0.5.0 (2026-12-16)

**Upgrading:** re-extract stored baselines (new canonical forms).

### Added

- OpenAPI canonicalization (`standard`, `lenient`): `const: x` is
  `enum: [x]`; a one-member `oneOf` / `anyOf` / `allOf` is its member;
  `not: {type: [...]}` is the types it leaves.
- Diff rule fields `merge` and `unions` (set by `standard` and `lenient`):
  an `allOf` that changes shape is compared by what it merges to, and a
  field that becomes a union holding what it was reports only the new
  members.
- `bench/openai.sh`: specprism on OpenAI's spec history, commit by commit.

### Changed

- An inline schema replaced by a ref, or the reverse, is compared by
  content, like a re-pointed ref.
- OpenAPI policy: union members are judged like enum values. Removing one
  is breaking for data the API reads and safe for data it writes; adding
  one is safe for data it reads and a warning for data it writes. `number` → `integer`
  narrows (safe in output), `integer` → `number` widens (safe in input).

### Fixed

- `show`, `knowhow lint` and `expect` find selectors that pass through a
  ref, like the reports do.

## 0.4.1 (2026-12-16)

### Fixed

- A ref re-pointed to a schema that differs was one breaking `ref` change;
  the differences between the two schemas are now reported where the ref is
  used, and judged by that place's direction. Policies read such nodes
  through the ref (`Document.resolve`).

## 0.4.0 (2026-12-16)

**Upgrading:** re-extract stored baselines. Some OpenAPI severities changed.

### Added

- Policy rules: `when.delta` says which way a modified value moved (`added`,
  `removed`, `increased`, `decreased`).
- Diff comparator `target`, used for `ref` by the `standard` and `lenient`
  profiles: a ref re-pointed to an identical schema is not a change
  (`diff.prose` lists the attrs ignored there, `doc` and `title` by default).

### Changed

- OpenAPI policy: constraints are judged by the way data flows. Narrowing a
  limit or removing an `enum` value is breaking for data the API reads;
  tightening is info for data it writes; a new response `enum` value stays a
  warning.
- OpenAPI policy: removing a component is info; its uses are judged where
  they are.
- OpenAPI: operation requests, parameters and responses carry `@used_in`, so
  callbacks are judged by direction too.
- OpenAPI: schema keywords that state their default (`additionalProperties:
  true`, `minLength: 0`, ...) are dropped.
- OpenAPI: union members are paired by content, so a new `title` or ref
  target is not a change.
- Markdown reports group repeated findings. Markdown and SARIF reports show
  the type when a field becomes a union or a ref.

On Stripe's monthly API versions of 2026, breaking findings drop from 83 to 31.

## 0.3.0 (2026-12-15)

**Upgrading:** re-extract stored baselines. Some OpenAPI severities changed
(see Fixed).

### Added

- Policy rules: `when.context` matches an attr of the changed node or its
  nearest ancestor.
- Derived attrs (`@name`): computed by an extractor, readable by policies,
  not diffed unless a diff rule names them. OpenAPI components carry
  `@used_in` (`input`, `output`). Source keys starting with `@` become `x-@...`.

### Changed

- Install commands pin a release tag (`@v0.3.0`).
- OpenAPI: `info` keys are attrs `info.<key>`; before, an `x-` key in both
  `info` and the top level lost one value.

### Fixed

- OpenAPI policy, by the way data flows: optional request fields and
  parameters are info; webhook requests and responses are judged as written
  by the API and the subscriber; components get the rules of the side that
  uses them.
- `--base` / `--head` / `--rev` values can no longer be read as git options.
- A name that is both a path and a git revision is an error instead of
  silently meaning the path.

## 0.2.0 (2026-12-14)

A rewrite around one canonical tree; see the [README](https://yamaceay.github.io/specprism/) and the
[Tutorial](https://yamaceay.github.io/specprism/tutorial/).

### Added

- One tree for every source, addressed by selectors
  (`api:schemas/Payment/properties/amount`); structural diff with
  added / removed / modified / moved / renamed changes.
- Projects (`specprism.yaml`, `specprism init`) with several sources;
  `--base` / `--head` read git revisions without a checkout, directories,
  or a stored baseline (`specprism extract -o baseline.yaml`).
- OpenAPI 3.0 / 3.1 extractor: components emitted once, parameters,
  headers, all methods and media types, order-independent `oneOf`.
- `pyrules`: a rule-driven Python extractor (static, `ast` only) with
  presets for Pydantic, dataclasses and Typer; `rules lint` and `rules test`.
- Know-how v3: `note`, `known_change`, `suppress`, `equivalence`, `expect`,
  matched by selector patterns; `scope: new`; `knowhow lint`, `stale` and
  `migrate` (from v2 files).
- Spec ↔ code drift: `equivalence` entries with `map` / `compare`, a
  configurable type map, alias pairing and `{name}` links.
- Policies with severities per change, `check` exit codes, and reports as
  text, YAML, JSON, Markdown (PR comments) and SARIF (code scanning).
- Configurable sameness everywhere: profiles (`strict`, `standard`,
  `lenient`) plus scoped rules.
- Plugins through entry points: extractors (`specprism.extractors`) and
  command groups (`specprism.cli`).
- Experimental, opt-in: drafting know-how and rules with a model
  (`pip install 'specprism[ai]'`, `specprism ai ...`).

### Changed

- The import package is `specprism`; `parse` is a deprecated alias of
  `extract`, and `diff a.yaml b.yaml` still works on two spec files.

## 0.1.1

- Fixes to the v1 OpenAPI differ: `type` lists, properties named
  `description`, integers kept as integers, `diff --exit-code`.
