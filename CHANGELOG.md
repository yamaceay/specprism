# Changelog

All notable changes. Versions follow [semantic versioning](https://semver.org/);
while the version is 0.x, minor versions may change formats.

## Unreleased

### Added

- Policy rules: `when.delta` matches which way a modified value moved
  (`added` / `removed` values of a list, an attr that appeared or went,
  `increased` / `decreased` numbers).

### Changed

- OpenAPI: schema keywords that state their default are dropped when
  extracting (`additionalProperties`, `unevaluatedProperties`, `items`,
  `additionalItems`, `unevaluatedItems`, `propertyNames` set to `true` or `{}`;
  `minLength`, `minItems`, `minProperties` set to `0`), so writing a default
  out is not a change. Re-extract stored baselines. Removing or renaming a 
  component is **info**; its uses are reported where they are. Together, on 
  Stripe's eight monthly API versions of 2026, breaking findings drop from 83 to 55.
- Diff: the `standard` and `lenient` profiles compare `ref` by its target (new
  comparator `target`). A ref re-pointed to a schema that differs only in
  prose (`doc`, `title`; set with `diff.prose`) is not a change; refs inside
  are followed. `strict` still compares names.
- OpenAPI policy: constraints are judged by direction. A stated limit
  narrowed (upper bound decreased, lower bound increased, `enum` value or
  `nullable` removed) is **breaking**, except where only the API writes the
  data; there, any tightening (new limits too) is **info**. A loosened
  constraint is **info** where the API reads the data and stays **warning**
  elsewhere; a newly stated limit stays **warning** where the API reads it.
  Before, all of them were **warning**, so a removed request `enum` value
  passed the check.
- OpenAPI: each operation's `request`, `parameters` and `responses` carry
  `@used_in` too, and the policy's direction rules use it instead of
  selector patterns, so callbacks are judged by direction as well.
  Re-extract stored baselines.
- Markdown reports put repeated findings on one line with a count and three
  example selectors: the same edit (attr, old and new value) or, for other
  ops, a node of the same name, with the same status and know-how. Groups of
  three or fewer are listed as before; `changes`, `json` and `sarif` keep one
  record per change. Stripe's 2026-12-16 version report shrinks from 3,188 to
  881 lines.
- Markdown and SARIF reports add the effective type of both sides when `type`
  or `ref` appears or disappears, so a field that becomes a union reads
  `type: string → null (type: string → string | tax_rate)`.

## 0.3.0 (2026-12-15)

**Upgrading:** the extracted tree changed (`info.*` attrs, `@used_in`), so
re-extract stored baselines (`specprism extract -o baseline.yaml`). Severities
of some OpenAPI changes changed too (see Fixed); a check that passed may now
fail on a newly required field in a webhook response, and fewer checks fail
on loosened requests or one-sided components.

### Added

- Policy rules: `when.context` matches an attr of the changed node or its
  nearest ancestor that has it, in A and B merged.
- OpenAPI: components reachable from operations carry `@used_in` (`input`,
  `output` or both: whether data the API reads or writes refers to them,
  through `$ref`s and discriminator mappings).
- Derived attrs: attrs named `@...` are computed by an extractor, not read
  from the source. The diff ignores them unless a diff rule names them, and
  text reports leave them out of the YAML diff; `extract` and policies
  (`when.context`) still see them. OpenAPI keywords starting with `@`
  (JSON-LD's `@id`) become `x-@...` attrs, so they stay ordinary, diffed
  attrs.

### Changed

- Install commands and the CI recipe pin a release tag (`@v0.3.0`), since
  formats may change between minor versions.
- OpenAPI: `info` keys are attributes `info.<key>` of the namespace node
  (`info.title`, `info.version`, `info.x-...`) instead of being merged with
  the top-level keys, where an `x-` key present in both silently lost one
  value. `info.description` stays `doc`. Re-extract stored baselines.

### Fixed

- Built-in OpenAPI policy, by the direction data flows:
  - making a request property, parameter or request body optional was
    breaking; it is info (callers are not affected);
  - webhooks: the API writes the request (additions are info) and reads the
    subscriber's response (a new required field is breaking, dropping
    `required` is info);
  - components (`$ref` bodies, so most real specs) were always judged
    conservatively, so the rules above never fired for them; a component
    used on one side only now gets that side's rules.
- `--base` / `--head` / `--rev` are passed to git after `--end-of-options`:
  a value such as `--output=file` was read as a git option (and could make
  git write a file).
- A name that is both a directory (or file) and a git revision is an error
  that says how to choose (`./name` or `name^{commit}`); the path used to
  win silently.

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
