# specprism tutorial

specprism turns API specs (and, later, code) into one canonical tree, diffs two
versions of it structurally, matches every change against what your team
already knows, and gives a verdict that CI can act on. Nothing in this path
calls a model.

| Stage   | Input                         | Output                                 |
|---------|-------------------------------|----------------------------------------|
| Extract | source files + config         | canonical tree                         |
| Diff    | two trees                     | `Change` records                       |
| Explain | changes + know-how            | explained / suppressed / unexplained   |
| Judge   | changes + policy              | severity per change, exit code         |
| Report  | all of the above              | text, YAML, JSON, Markdown             |

## Contents

1. [Install](#1-install)
2. [Quick start: two spec files](#2-quick-start-two-spec-files)
3. [Projects and git revisions](#3-projects-and-git-revisions)
4. [The tree and selectors](#4-the-tree-and-selectors)
5. [The OpenAPI extractor](#5-the-openapi-extractor)
6. [The pyrules extractor (Python)](#6-the-pyrules-extractor-python)
7. [Diff settings](#7-diff-settings)
8. [Know-how](#8-know-how)
9. [Policy](#9-policy)
10. [Reports and exit codes](#10-reports-and-exit-codes)
11. [Python API](#11-python-api)

---

## 1. Install

```bash
uv tool install specprism
specprism --help
```

From a checkout: `uv sync`, then `uv run specprism ...`.

## 2. Quick start: two spec files

```bash
specprism extract examples/payments_v2.yaml            # the canonical tree as YAML
specprism show 'api:schemas/Payment' examples/payments_v2.yaml
specprism diff examples/payments_v1.yaml examples/payments_v2.yaml             # unified YAML diff
specprism diff examples/payments_v1.yaml examples/payments_v2.yaml -f changes  # Change records
specprism check examples/payments_v1.yaml examples/payments_v2.yaml \
    --knowhow examples/payments.knowhow.yaml                                   # verdict, Markdown
```

Without know-how, `check` exits 1: four breaking changes are unexplained.
With `examples/payments.knowhow.yaml` every breaking change is explained and it
exits 0.

For `check` and `diff`, either spec can be a file at a git revision.
Write `REV:PATH` with the path relative to the current directory. You can
compare your edits with the last commit or read both specs from git
without a project file.

```bash
specprism check HEAD:examples/payments_v1.yaml examples/payments_v1.yaml
specprism diff HEAD:examples/payments_v1.yaml HEAD:examples/payments_v2.yaml
```

An existing file with a colon in its name takes precedence. Windows paths
such as `C:/specs/openapi.yaml` and `C:\specs\openapi.yaml` always refer to files on disk.

## 3. Projects and git revisions

A repository with one spec at its root, named `openapi.yaml`, `openapi.yml`,
`openapi.json`, `swagger.yaml`, `swagger.yml` or `swagger.json`, needs no
setup: with no project file, specprism reads that spec as `api` and
`knowhow/`, if it exists, as know-how, and says so in a warning
([ADR 0010](docs/adr/0010-a-root-spec-is-a-project.md)). With two such
files, or for anything else, write a project file.

A source whose file is not at the base is looked up where the base kept
that namespace: a renamed spec is compared with its old file, with a
warning. If the base had no such spec, as in the pull request that adds
it, the source is new in that change: all of it is added (info), with a
warning, instead of an error
([ADR 0017](docs/adr/0017-a-source-new-in-the-change.md)). A path missing
on both sides is still an error.

A `specprism.yaml` at the repository root lists the sources. `specprism init`
writes a starter file to edit:

```yaml
version: 1
sources:
  - namespace: api            # top-level name in the tree and in selectors
    extractor: openapi
    path: openapi.yaml
    profile: standard         # other keys are extractor options (section 5)
  - namespace: code
    extractor: pyrules        # section 6
    include: ["src/**/*.py"]
    rules: [preset:pydantic, rules/python.rules.yaml]
diff: {profile: standard}     # section 7
knowhow: knowhow/             # a file, or a directory of *.knowhow.yaml
policy: policy.yaml           # section 9
```

Then compare revisions without checking anything out:

```bash
specprism check --base origin/main                  # working tree vs origin/main
specprism check --base v1.4.0 --head v1.5.0
specprism check                                     # one revision: drift and expect only
specprism extract --rev HEAD~3
```

`--base` / `--head` / `--rev` accept a git revision, a directory with the
same layout, or a stored baseline (below). `--head` defaults to the working
tree. If a name is both a path and a git revision, specprism stops and asks
you to choose: `./name` for the path, `name^{commit}` for the revision. Know-how, policy and pyrules rule files are read from the working tree:
they describe the change, or how to look at the code, not either side of it.

**Generated sources.** Some sources exist only after a command runs, such
as a FastAPI app's OpenAPI export, which is not committed. `--export`
runs that command before reading. It runs in the working tree and, for a
git `--base` or `--head`, in a temporary checkout of that revision, which is
removed afterwards:

```bash
specprism check --base origin/main --export "python scripts/export_openapi.py"
```

The command runs only when it is passed: never from `specprism.yaml`, and
never from the MCP server. It runs in the project directory with your
environment, so the app's dependencies must be installed. A command that
fails stops the check (exit code 2) and shows the last lines of its output.

**Stored baseline.** Where CI cannot reach the base revision, commit the
extracted tree and compare against it:

```bash
specprism extract -o baseline.yaml              # at the release; commit the file
specprism check --base baseline.yaml
```

`extract` writes a `$specprism:` header with a fingerprint of the source
settings (and the know-how ids, for `scope: new`). Reading the baseline with
other settings, such as another extractor profile or `--expand-refs`, is an
error, as the diff would be about the settings, not the change: re-extract it.
The fingerprint does not cover the content of pyrules rule files; re-extract
the baseline after changing them.

## 4. The tree and selectors

Every extractor produces nodes with a `kind`, a `name` (unique among
siblings), comparable `attrs`, and `children`. Long prose lives in
`attrs.doc`. Attrs named `@...` are **derived**: computed by the extractor,
not written in the source (such as `@used_in`, section 9). They appear in
`extract` output and policies can read them, but the diff ignores them
unless a diff rule names them (`attrs: ["@used_in"], compare: set`).

A **selector** addresses one node: `<namespace>:<seg>/<seg>/...`. Inside a
segment `~` is written `~0` and `/` is written `~1`:

```
api:schemas/Payment/properties/amount
api:endpoints/POST ~1payments/request
```

**Patterns** (know-how and policy only) add `*` (within one segment) and `**`
(any depth, including none); the namespace may be `*`:

```
api:schemas/*/properties/internal_*
*:endpoints/*/responses/**
```

## 5. The OpenAPI extractor

It reads OpenAPI 3.0 and 3.1, and Swagger 2.0. A 2.0 spec is converted to its
OpenAPI 3.0 equivalent in memory first, so it gets the same tree, selectors
and policy: a body parameter becomes `request`, `definitions` become
`schemas`, and so on. The `api` node keeps `swagger: "2.0"` as an attr, so a
spec migrated from 2.0 to 3.0 diffs as only what the migration changed.
Parts with no 3.0 equivalent (`collectionFormat: tsv`, a `$ref` deep into a
2.0 path) are warned about with their file and line. Where neither the
operation nor the document gives `consumes` or `produces`, `application/json`
is assumed. 2.0 names no default, and swagger2openapi uses `*/*`, so a
migration made with it shows that one media type change. A parameter's
`x-example` becomes its `example`.

Attrs at the value OpenAPI gives them when absent are left out, so writing a
default out is not a change: `required: false`, `nullable: false`, and a
parameter's `style: form, explode: true` in a query (`style: simple` in a
path or header).

```
api                                     openapi.api        info.*, openapi, servers, security
  schemas/<Name>                        openapi.schema
    properties/<name>                   openapi.property   required: true when required
    items | additionalProperties | ...  openapi.schema
    oneOf | anyOf | allOf/<variant>     openapi.schema     keyed by ref name, title or type
  parameters|requestBodies|responses|headers|securitySchemes|examples|links/<Name>
  endpoints/<METHOD> <path>             openapi.operation
    parameters/<in>/<name>              openapi.parameter  in, name; path-level parameters merged in
    request/content/<media type>/schema
    responses/<status>/{headers/<name>, content/<media type>/schema}
    callbacks/<name>/<METHOD> <expr>
  webhooks/<METHOD> <name>
  tags/<name>
```

- **References.** A `$ref` to `#/components/...` becomes `ref: api:schemas/Money`
  and the component is emitted once, so a change to a shared schema is
  reported once. A `$ref` into a schema works the same way:
  `#/components/schemas/Pet/properties/name` becomes
  `ref: api:schemas/Pet/properties/name`. `expand_refs` copies both kinds
  where they are used (ADR 0008).
- **Specs split across files.** `$ref: ./schemas/Pet.yaml` and
  `$ref: ../common/Error.yaml#/Error` are read relative to the file they are
  in, from the same revision as the spec, and their content is inlined there.
  So `components: {schemas: {Pet: {$ref: ./schemas/Pet.yaml}}}` is still one
  component, reported once. URLs are never fetched: a URL, a missing file or
  a path outside the project is kept as written, with a warning.
- **Variants** are keyed by name, so reordering `oneOf` is not a change.
- **Always normalized:** `false` defaults (`deprecated: false` = absent),
  stated schema defaults (`additionalProperties: true`, `items: {}`,
  `minLength: 0` = absent),
  sorted `type` / `tags`, lower-cased header names, ints kept as ints.

Configurable clean-up, as a profile plus scoped rules (last match wins):

| switch          | strict | standard (default) | lenient |
|-----------------|:------:|:------------------:|:-------:|
| `fold_nulls`    |        | ✓                  | ✓       |
| `sort_enums`    |        | ✓                  | ✓       |
| `const_as_enum` |        | ✓                  | ✓       |
| `unwrap_unions` |        | ✓                  | ✓       |
| `invert_not`    |        | ✓                  | ✓       |
| `flatten_allof` |        |                    | ✓       |
| `expand_refs`   |        |                    |         |
| `drop_ref_siblings` |    |                    |         |

```yaml
sources:
  - namespace: api
    extractor: openapi
    path: openapi.yaml
    profile: standard
    rules:
      - match: "api:endpoints/**"   # inline components under endpoints only
        expand_refs: true
```

`drop_ref_siblings` drops the keys next to a `$ref` in a Swagger 2.0 or
OpenAPI 3.0 spec, which those versions say are ignored. 3.1 allows them, so
it keeps them. The switch is off in every profile. Code generators such as
AutoRest read `readOnly` or `description` next to a `$ref`, and converters
such as swagger2openapi drop them, so by default a migration shows what was
lost. Turn it on to compare only what the version itself defines.

On the command line, `--expand-refs` and `--flatten-allof` add a
`match: "**"` rule to every OpenAPI source (two spec files are an implicit
project with one OpenAPI source in namespace `api`).

`fold_nulls` turns 3.0 `nullable: true`, 3.1 `type: [X, "null"]` and a
`{type: "null"}` member of `anyOf` / `oneOf` into `nullable: true`.
The next three replace a schema by its plainer equal: `const_as_enum` writes
`const: x` as `enum: [x]`, `unwrap_unions` turns a `oneOf` / `anyOf` /
`allOf` with one member into that member, and `invert_not` turns
`not: {type: [array, string]}` into the types it leaves
(`[boolean, null, number, object]`).

## 6. The pyrules extractor (Python)

`pyrules` inventories Python code without importing it (`ast` only). A rule
file says what to match and what to emit:

```yaml
# rules/python.rules.yaml
version: 1
rules:
  - id: commands
    group: commands                    # code:commands/<name>
    match:
      node: class                      # class | function | call | assign
      bases_any: [BaseCommand]
      name_regex: ".*Command$"
    name: "{qualname}"                 # default; module-qualified: app.commands.RefundCommand
    attrs:
      command_name: "{class_attr:name}"
    collect:
      methods: public_methods

  - id: env-vars
    group: env
    match: {node: call, callee_any: [os.getenv, os.environ.get]}
    name: "{arg:0}"                    # literal args only; others are skipped with a warning
    attrs: {default: "{arg:1}"}
```

| predicate            | applies to       | matches                                                   |
|----------------------|------------------|-----------------------------------------------------------|
| `name_regex`         | all              | the name (the callee text for calls)                      |
| `in_module_glob`     | all              | the dotted module name                                    |
| `bases_any`          | class            | a base, also through project classes it extends           |
| `has_class_attr`     | class            | the class body assigns that name                          |
| `decorated_with_any` | class, function  | a decorator (`@d` or `@d(...)`)                           |
| `callee_any`         | call             | the called name                                           |

Name lists are globs, tried on the name as written (`pd.BaseModel`) and as
resolved through the file's imports (`pydantic.BaseModel`); relative imports
and module-level aliases are followed, nothing more.

Placeholders: `{name}`, `{qualname}`, `{module}` (all), `{bases}`,
`{class_attr:X}` (class), `{decorator_arg:D:i}` (class, function),
`{arg:i}`, `{kwarg:k}` (call), `{value}` (assign). A template that is one
placeholder keeps the value's type; non-literal values are kept as source
text and mark the node `dynamic: true`.

Collectors: `annotated_assignments` (fields: `type`, `default`, `required`,
`doc`, `alias`; understands `Field(...)` / `field(...)`), `public_methods`,
`decorated_methods: [names]`, `class_constants`, `enum_members`,
`function_signature` (ordered parameters: `kind`, `annotation`, `default`,
`required`).

Presets ship with the package: `preset:pydantic`, `preset:dataclasses`,
`preset:typer`. Source options: `include`, `exclude`, `rules`, `roots`
(prefixes stripped to get module names, default `[src]`). Two matches with
the same name in one group are an error that names both locations.

```bash
specprism rules lint rules/python.rules.yaml preset:pydantic   # schema, predicates, placeholders, regexes
specprism rules test rules/python.rules.yaml --include 'src/**/*.py'   # what each rule matches
```

The built-in policy for `py.*` kinds treats removed or renamed items,
changed types / signatures / bases, reordered positional parameters and new
required fields or parameters as **breaking**; changed defaults and values
as **warning**.

## 7. Diff settings

What counts as "the same value", and whether renames are detected, is a
profile plus scoped rules:

```yaml
diff:
  profile: standard          # strict | standard | lenient
  rules:
    - match: "api:**"
      attrs: [doc]
      compare: ignore        # exact | numeric | set | casefold | target | ignore
    - match: "api:schemas/**"
      renames: {enabled: true, threshold: 0.8}
  prose: [doc, title]        # describe, not define: see "target" below
```

`strict` compares exactly (`1` ≠ `1.0`); `standard` compares numbers by value;
`lenient` treats lists as sets, ignores `doc`, and detects renames.
`standard` and `lenient` also pair renamed `oneOf` / `anyOf` / `allOf`
members (their names come from a `title` or ref target): a member whose
content is unchanged is not reported, one that changed is a `renamed` pair
with its changes (`ignore_identical: true` in a rule's `renames`).
`standard` and `lenient` compare `ref` by **target**: a ref re-pointed to
another schema is only a change if the two schemas differ in more than
`prose` attrs (refs inside them are compared the same way), so moving a field
to an identical copy of its schema is not reported. When the schemas do
differ, their differences are reported where the ref is used (a field added
to the new schema is `added` at `…/properties/<ref holder>/properties/<field>`),
and judged by that place's direction. An inline schema replaced by a ref, or
the reverse, is compared by content the same way. `strict` compares the names.

Two rule fields say what child groups mean. `merge: [allOf]` (members that all
apply): when an `allOf` changes shape, the node is compared as if its members,
through refs, were merged into it, so properties moved into a shared base
schema are not changes. `unions: [oneOf, anyOf]` (members that are
alternatives): a field that becomes a union holding what it was is reported
as the new members `added` (judged like new `enum` values: a warning in a
response, where readers may meet a shape they don't know; safe in a request),
and a `oneOf` that becomes an `anyOf` is the group `renamed` (looser), with
its members compared. `standard` and
`lenient` set both; `strict` neither.

No profile
detects renames under `code:` on its own; the `specprism init` template adds
a rule for it (refactors rename code often), which you can keep or delete.
`--ignore-attr doc` and `--detect-renames` on the command line add the
matching rules on top of the project's.

## 8. Know-how

```yaml
version: 3
entries:
  - id: payment-method-oneof           # unique; shown in reports
    kind: known_change
    match: "api:schemas/PaymentMethod"  # pattern; also matches descendants
    ops: [modified, removed]            # optional
    versions: {from: "1.0.0", to: "2.0.0"}   # optional; info.version of A / B
    reason: Merged-fields object replaced by oneOf.
    refs: ["ADR-012"]
    provenance: {source: human, author: jane}
    scope: new                          # optional: only while new (below)
```

| kind           | fields                       | effect                                                        |
|----------------|------------------------------|---------------------------------------------------------------|
| `note`         | `match`, `text`              | shown next to matching changes                                |
| `known_change` | `match`, `ops`, `versions`, `reason` | marks matching changes *explained*                    |
| `suppress`     | `match`, `reason`            | marks matching changes *suppressed* (out of the gate)         |
| `equivalence`  | `a`, `b`, `reason`           | explains `removed` under `a`, `added` under `b`, renames a→b  |
| `equivalence` with `map` / `compare` | `a`, `b`, `map`, `pair_by`, `compare`, `type_map`, `require`, `mirrors` | drift check within one revision (below) |
| `expect`       | `selector`, `exists`         | fails the check unless the node exists (or not) in B          |

For each change: any `suppress` wins, then any `known_change` / `equivalence`,
otherwise the change is *unexplained*.

**Scope.** Code has no version number for `versions` to check. Instead, any
entry may set `scope: new`: it then applies only while it is new, i.e. while
the know-how at `--base` has no entry with its `id`. An entry written in a
pull request explains that pull request (or a release diff that spans it) and
retires once merged, so it cannot explain a later change at the same selector.
The default, `scope: always`, applies whenever the entry matches.

```bash
specprism knowhow lint knowhow/ --spec openapi.yaml   # ids, selectors that match nothing, AI drafts
specprism knowhow lint --base origin/main --ci        # project mode; unreviewed AI drafts are errors
specprism knowhow stale --base v1.4.0 --head v1.5.0   # known_change entries that explain nothing
specprism knowhow migrate old.knowhow.yaml --a v1.yaml --b v2.yaml -o new.knowhow.yaml
```

Nothing here calls a model. To have your AI tool draft entries, add
`specprism mcp` to it as an MCP server and use its `explain_changes` prompt.
The agent runs `check`, reads the texts you point it to (PR description,
ADRs), and drafts entries marked `provenance: {source: ai-draft, ...}` and
`scope: new`. It checks them with the `validate_knowhow` tool, which is
model-free, and shows them to you before saving. You review each one and set
`reviewed_by`. See [Use it from your AI tool](docs/mcp.md).

`migrate` converts v2 files (dotted paths, `variants[i]`) to v3 selectors;
with `--a` / `--b` it resolves variant indices and follows refs into the
components.

### Spec ↔ code drift

An `equivalence` with `map` or `compare` says that two nodes of **one
revision** must agree, e.g. an OpenAPI schema and the model behind it.

**FastAPI in one command.** A FastAPI app produces its own OpenAPI
document (`app.openapi()`), so the code's side is that export:

```bash
specprism init --fastapi app.main:app --spec openapi.yaml
specprism check --export "python scripts/export_openapi.py"
```

`init --fastapi` writes three files:
- `scripts/export_openapi.py` writes `build/openapi.json` from the app.
  Keep `build/` out of git.
- `specprism.yaml` reads the committed spec as `api` and the export as
  `impl`.
- `knowhow/drift.knowhow.yaml` says the two must agree. It reports an
  endpoint, parameter, status code, schema or property on one side only,
  and a type, `required` flag or constraint that differs. Its
  `mirrors: a` makes a change that repeats in the export show once, and
  one `known_change` on `api` explains both.

Without `--spec`, there is no committed spec: the export is `api`, and
`check --base origin/main --export ...` reports breaking changes in the spec
the code produces. Both are ordinary project and know-how files, so edit
them like any other.

Until these files are on main, there is nothing at the base to export:
`check --base origin/main --export ...` warns, checks drift only, and exits
by that. So the pull request that adds them can pass, and later ones are
checked against main (ADR 0011). The CI setup is in
[docs/ci.md](docs/ci.md#github-actions).

**Any framework with an export command.** Spring, ASP.NET Core, NestJS,
Django, Litestar, Go's swag, Rust's utoipa and TypeSpec all write their
OpenAPI (or Swagger 2.0) document with a command. Give `init` that command
and the file it writes:

```bash
specprism init --export "./gradlew generateOpenApiDocs" --output build/openapi.json --spec openapi.yaml
specprism check --export "./gradlew generateOpenApiDocs"
```

This writes the same project and drift checks as `--fastapi` (their ids
start with `export-`), but no script: the command is your own. It appears
only in a comment in `specprism.yaml`, which never names a command, so
`check` needs `--export` each time. The command for each framework is in
[Any framework](docs/frameworks.md).

The rest of this section builds such checks by hand, for other frameworks
and for models that are read on their own.

**The code's side, from its own export.** Most frameworks export their
models as JSON Schema or OpenAPI, and that export knows inheritance,
aliases, constraints and enums exactly. Add the export to the build and read
it as a source:

```python
# scripts/export_models.py: Pydantic v2
import json
from pathlib import Path
from pydantic.json_schema import models_json_schema
from app.models import Payment, Refund

_, schema = models_json_schema([(m, "validation") for m in (Payment, Refund)])
Path("build/models.schema.json").write_text(json.dumps(schema, indent=1))
```

```yaml
# specprism.yaml
sources:
  - {namespace: api, extractor: openapi, path: openapi.yaml}
  - {namespace: impl, extractor: jsonschema, path: build/models.schema.json}
```

```yaml
# knowhow/models.knowhow.yaml
  - id: models
    kind: equivalence
    a: "api:schemas/{model}"
    b: "impl:schemas/{model}"
    require: [a]                     # every spec schema needs a model
    map: {properties: properties}
    compare: [type, required, enum, minimum, maximum, minLength, maxLength, pattern]
  - id: model-shape
    kind: equivalence
    a: "api:schemas/{model}"
    b: "impl:schemas/{model}"
    compare: [additionalProperties]  # extra="forbid" exports additionalProperties: false
```

`type` already compares nullability (`string` vs `string | null`), so
`nullable` needs no entry of its own. `specprism check` (no `--base`) then
reports where they disagree, e.g.
`amountCents maximum: 500 → 100000` or `status enum: [new, paid, void] →
[new, paid]`. An export of the framework's OpenAPI (FastAPI's `app.openapi()`,
drf-spectacular, springdoc) works the same way as a second `openapi` source,
and also covers routes: link `api:endpoints/{op}` with `impl:endpoints/{op}`
and `require: [a, b]` to report routes and status codes on one side only.
The export only exists after the build: check it within one revision, or
commit it to compare it across revisions.

**Without a build step**, the `pyrules` extractor reads Python statically
(section 6); its Pydantic preset reads fields written in the class body, not
inherited fields, alias generators or `Field` constraints. For code no
export or rule describes, write the tree yourself: see "Writing a reader"
in the architecture docs. The entry below links such a model:

```yaml
  - id: payment-model
    kind: equivalence
    a: "api:schemas/Payment"
    b: "code:models/app.models.Payment"
    map: {fields: properties}        # child path under b: child path under a
    pair_by: [alias]                 # optional: pair by Field(alias=...), else by name
    compare: [type, required]
    type_map: type_map.yaml          # or inline: {profile: lenient}
```

`specprism check` checks every such entry in B (the head). Members of each
mapped group are paired by the first `pair_by` attr they have, else by name
(the OpenAPI name is the wire name, which for an aliased Pydantic field is its
alias; `alias_generator` is not read). A member found on only one side is
reported as drift (`added` under `b` or `removed` under `a`), and so is each
pair whose `compare` attrs disagree:

```
- ❌ **drift** `code:models/app.models.Payment/fields/amount` · type: `integer` → `Decimal`
  <sub>drift check: payment-model</sub>
```

**Many pairs in one entry.** `{name}` in `a` and `b` captures part of a
segment, and nodes whose captures agree are linked:

```yaml
  - id: models
    kind: equivalence
    a: "api:schemas/{model}"
    b: "code:models/app.models.{model}"      # also e.g. app.models.{model}Schema
    map: {fields: properties}
    compare: [type, required]
    require: [a]                             # every schema needs a model
```

Both sides must capture the same names; `{{` and `}}` are literal braces (as
in `api:endpoints/GET ~1payments~1{{id}}`). `require` lists the sides whose
nodes need a counterpart: the default is both for an entry without captures
and neither with them, as many models have no counterpart. `*` is not allowed
in drift checks. Without `map`, the linked nodes are compared with each other. Attrs other than `type` use the project's diff comparators
(section 7), and an absent attr means its default: `false` for flags, `true`
for `additionalProperties`. When only one side is a `ref`, its attrs are read
through the schema it points to.
A drift check does not explain changes between revisions. To accept a
finding, use know-how as for any change (`suppress` or `known_change` on the
`b` selector), or change its severity in the policy.

**`mirrors: a`.** `b`'s changes that exactly repeat a linked `a` change take
its verdict and are shown once. When both sides are read the same way (a
committed spec and the code's export of it), the same change turns up under
`api` and under `impl`, against `--base`; with `mirrors: a`, a
`known_change` on the `api` selector explains both, and the report shows
one line, `also in impl`. A change and a drift finding at the same node
(the code changed, the spec not yet) show as one `modified · drift` line.
"Exactly" means the same op, attr, old and new value at the linked node; a
change only in the code, such as a parameter's `type` that the drift check
does not compare, is still reported on its own. `json` and SARIF keep one
record per finding, with `same_as` on the copy. `knowhow lint` suggests
the option where it applies (ADR 0012).

`type` goes through the **type map**. Each side is spelled `type` or
`type/format`, or by the name its `ref` points to, or as the union of its
`oneOf` / `anyOf` members. `nullable: true`, `Optional[X]` and `X | None` make
a spelling nullable. Element types come from `items` (`array[string]`) and
`additionalProperties` (`object[string, integer]`) on the OpenAPI side and
from generic arguments (`list[str]`, `dict[str, int]`) on the Python side.

```yaml
# type_map.yaml (path relative to the know-how file)
version: 1
profile: standard        # strict | standard | lenient
pairs:                   # extra same-type spellings, symmetric
  string/uuid: UUID4
  integer: [PositiveInt, conint]
```

| profile    | behaviour |
|------------|-----------|
| `strict`   | spellings as written; only your pairs; element types must be given on both sides or neither |
| `standard` | reads Python annotations (`Optional`, `Union`, `Annotated`, `"X"`, `a.b.X` → `X`); built-in pairs such as `integer`↔`int`, `string/date-time`↔`datetime`, `string/decimal`↔`Decimal`, `array`↔`list`; a format no pair names is dropped (`integer/int64`↔`int`); element types are compared when both sides give them (`tuple[X, ...]` has element type `X`) |
| `lenient`  | standard, without comparing nullability or element types, and formats may always be dropped |

## 9. Policy

```yaml
version: 1
defaults: true                # start from the built-in policies
rules:
  - match: "api:schemas/Internal*/**"
    severity: info
  - match: "api:endpoints/*/request/**"
    when: {op: added, attr_new: {required: true}}
    severity: breaking
fail_on: [breaking]
drift_severity: breaking      # where drift findings start
```

`when` keys: `op`, `kind` (globs), `attr`, `attr_old`, `attr_new` (attrs of
the node in A / B; for an added group, of any member), `context` (an attr of
the changed node or its nearest ancestor that has it, A and B merged: e.g.
`context: {"@used_in": [output]}`; quote `@` names in YAML), `drift`. Rules apply on top of
the built-ins and the **last** matching rule wins; anything unmatched is
`info`. Drift findings start at `drift_severity` and only rules with
`drift: true` apply to them:

```yaml
  - match: "code:models/**"
    when: {drift: true, op: added}       # a field the spec does not list
    severity: warning
```

The built-in OpenAPI policy (`src/specprism/policies/openapi.yaml`):

- removed or renamed anything, changes of `type`, `format`, `ref`, `in`,
  `style`, `security`, ... → **breaking**; except a removed or renamed
  component (`api:schemas/X`, ...) → **info**: it is only on the wire where
  something refers to it, and each such use is reported where it is (a ref
  now pointing to a different schema, or left dangling)
- a new required property / parameter / header, or one made required →
  **breaking**; dropping `required` → **breaking**
- constraint changes (`enum`, `minimum`, `maxLength`, `nullable`,
  `additionalProperties`, `deprecated`, ...) → **warning**, and a stated limit
  narrowed → **breaking**: an upper bound (`maximum`, `maxLength`, ...)
  decreased, a lower bound (`minimum`, `minLength`, ...) increased, an `enum`
  value or `nullable` removed. A limit that appears where there was none stays
  a **warning**: the API may have enforced it all along. A policy rule tells
  which way a value moved with `when.delta` (`added`, `removed`, `increased`,
  `decreased`).

Then the direction matters. The extractor marks data the API reads (endpoint
requests and parameters, webhook and callback responses) and data it writes
(endpoint responses, webhook and callback requests and parameters) with the
derived attr `@used_in`: `input` or `output`. Components get the directions
of the data that refers to them, following references (`$ref`s and
discriminator mappings) through other components.

- What the API writes may grow and tighten: additions, newly required fields
  and tightened constraints (new or narrowed limits) → **info**. A loosened
  constraint (a new `enum` value, `nullable` added, a larger `maxLength`)
  stays **warning**: readers may not expect the new values.
- What the API reads may loosen: dropping `required` and loosened constraints
  → **info**.
- A component used both ways, or not at all, stays conservative: anything
  that breaks either side is **breaking**. A component gaining a new user is
  not itself reported as a change.

Data the operations don't show, such as event payloads a client receives
over a WebSocket, can be given its direction in the OpenAPI source: matching
components get `used_in`, and pass it on through their references, as if an
operation referred to them.

```yaml
sources:
  - namespace: api
    extractor: openapi
    path: openapi.yaml
    usage:
      - match: "api:schemas/LiveSession*"   # sent to clients
        used_in: [output]                    # input, output, or both
```

To fail on new `enum` values in responses (as some APIs promise), add one rule:

```yaml
rules:
  - when: {attr: enum, delta: added, context: {"@used_in": [output]}}
    severity: breaking
```

The `pyrules` built-ins are described in section 6.

## 10. Reports and exit codes

`--format`: `text` (unified YAML diff, the default for `diff`, followed by
drift findings and violated expectations), `changes`
(YAML), `json`, `md` (made for PR comments), `plain` (the same for a
terminal), and `sarif` for code scanning. Without `--format`, `check`
writes `plain` to a terminal and `md` to a file or a pipe (ADR 0013). In
both, a finding's marker says what it does to the check: ❌ (`✗`)
unexplained and failing, ⚠️ (`!`) or ℹ️ (`·`) unexplained at a severity
that does not fail, ✅ (`✓`) explained, 🔇 (`-`) suppressed. `md` puts repeated findings on one line with a
count and three examples (the same edit, such as `maximum: null → 100` on 97
parameters, or a node of the same name removed in many places); `changes`,
`json` and `sarif` keep one record per change. In SARIF each change is located at its node in B
(YAML sources record line numbers; `extract --with-source` shows them), and
explained or suppressed changes carry a suppression with the know-how reason.
Suppressed changes are hidden unless `--show-suppressed`.

A copy under `mirrors: a` (section 8) carries `same_as` in `changes` and
`json`, and in SARIF under `properties`: `{selector: ...}` names the
finding it repeats, and `drift: <entry id>` is added when that is a drift
finding. The selector is enough to find it, because a copy has the same
`op`, `attr`, `old` and `new` as its original by definition. The original
is one of the records, unless it is suppressed and hidden.

| code | meaning                                                                 |
|------|-------------------------------------------------------------------------|
| 0    | ok                                                                      |
| 1    | `check`: unexplained change or drift at a `fail_on` severity, or a failed `expect`; `diff --exit-code`: anything changed; `knowhow lint`: errors |
| 2    | usage, configuration, parse or git error                                |

See [CI](docs/ci.md) for a GitHub Actions workflow.

## 11. Python API

```python
from specprism.core.diff import diff
from specprism.core.knowhow import Knowhow
from specprism.core.policy import judge
from specprism.core.report import render
from specprism.extractors.openapi import extract_file

a = extract_file("examples/payments_v1.yaml")
b = extract_file("examples/payments_v2.yaml")
verdict = judge(diff(a, b), a, b, Knowhow.load("examples/payments.knowhow.yaml"))
print(render("md", verdict, a, b))
print(verdict.ok, [f.change.selector for f in verdict.failing])
```

`knowhow.drift(kh, doc)` returns the drift findings of one document; pass
them to `judge` together with (or instead of) the diff.

`specprism.service` is what the CLI and the MCP server call: the commands as
functions that take the CLI's inputs (spec files, or a project and revisions)
and return values. `service.evaluate(base="origin/main", check=True).verdict`
is `specprism check --base origin/main` without the printing.
