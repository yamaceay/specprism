# Changelog

All notable changes. Versions follow [semantic versioning](https://semver.org/);
while the version is 0.x, minor versions may change formats.

## Unreleased

### Changed

- OpenAPI: `info` keys are attributes `info.<key>` of the namespace node
  (`info.title`, `info.version`, `info.x-...`) instead of being merged with
  the top-level keys, where an `x-` key present in both silently lost one
  value. `info.description` stays `doc`. Re-extract stored baselines.

### Fixed

- `--base` / `--head` / `--rev` are passed to git after `--end-of-options`:
  a value such as `--output=file` was read as a git option (and could make
  git write a file).
- A name that is both a directory (or file) and a git revision is an error
  that says how to choose (`./name` or `name^{commit}`); the path used to
  win silently.

- Built-in OpenAPI policy: making a request property, parameter or request
  body optional was reported as breaking; it is info (callers are not
  affected). Webhooks are judged by direction: the API writes the request
  (additions are info) and reads the subscriber's response (a new required
  field there is breaking, dropping `required` is info).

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
