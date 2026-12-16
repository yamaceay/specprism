# Changelog

All notable changes. Versions follow [semantic versioning](https://semver.org/);
while the version is 0.x, minor versions may change formats.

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

A rewrite around one canonical tree; see the [README](README.md) and the
[Tutorial](TUTORIAL.md).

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
