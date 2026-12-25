# Examples

Run these from the repository root after `uv sync` (or drop `uv run` if
`specprism` is installed). The tests run the same files, so they stay
working.

| example | what it shows |
|---------|---------------|
| `payments_v1.yaml` → `payments_v2.yaml` + `payments.knowhow.yaml` | an API release: breaking changes, explained by know-how |
| `catalog_v1.yaml` → `catalog_v2.yaml` + `catalog.knowhow.yaml` | a second API release, with notes and suppressions |
| `spec-and-code/` | a project: an OpenAPI spec and the Pydantic models behind it, checked for drift |

## 1. Compare two versions of an API

```bash
uv run specprism diff examples/payments_v1.yaml examples/payments_v2.yaml            # what changed (YAML diff)
uv run specprism diff examples/payments_v1.yaml examples/payments_v2.yaml -f changes  # one record per change
```

## 2. Gate a release

Without know-how, the breaking changes fail the check (exit code 1):

```bash
uv run specprism check examples/payments_v1.yaml examples/payments_v2.yaml
```

```
❌ **specprism: 4 unexplained breaking changes**
...
```

The know-how file records why they were made, so the check passes:

```bash
uv run specprism check examples/payments_v1.yaml examples/payments_v2.yaml \
    --knowhow examples/payments.knowhow.yaml
uv run specprism check examples/catalog_v1.yaml examples/catalog_v2.yaml \
    --knowhow examples/catalog.knowhow.yaml
```

Other report formats: `-f text`, `-f changes`, `-f json`, `-f md` (the
default for `check`, made for PR comments), and `-f sarif -o out.sarif` for
code scanning.

## 3. Look inside

```bash
uv run specprism extract examples/payments_v2.yaml                  # the whole tree
uv run specprism show 'api:schemas/Money' examples/payments_v2.yaml # one node, by selector
uv run specprism knowhow lint examples/payments.knowhow.yaml \
    --spec examples/payments_v1.yaml --spec examples/payments_v2.yaml   # selectors that match nothing, duplicate ids
```

## 4. Spec and code in one project

`spec-and-code/` holds an OpenAPI spec (`openapi.yaml`, namespace `api`) and
the Pydantic models behind it (`src/app/models.py`). One field deliberately
disagrees: `amount` is an integer in the spec and a `Decimal` in the code.
The code is read in two ways.

**Through the models' own export (recommended).** `export_models.py` writes
`build/models.schema.json` with Pydantic's `models_json_schema`; a project
adds that to its build. `specprism.exported.yaml` reads it as a `jsonschema`
source (namespace `impl`), and `exported.knowhow.yaml` links every spec
schema to the model of the same name:

```bash
cd examples/spec-and-code
uv run python export_models.py                          # refresh the export (it is committed)
uv run specprism check -c specprism.exported.yaml -f text
```

```
drift models: impl:schemas/Payment/properties/amount type: integer -> number | string (unexplained breaking)
```

Pydantic exports `Decimal` as a number or a string. The know-how pairs
`string/uuid` with `string/uuid4`, the format Pydantic gives `UUID4`: a
difference the team accepts costs one line.

**Statically, without a build step.** `specprism.yaml` reads `src/` with
`pyrules` and the Pydantic preset (namespace `code`), and `links.knowhow.yaml`
links `api:schemas/Payment` to `app.models.Payment`:

```bash
uv run specprism check -f text
```

```
drift payment-model: code:models/app.models.Payment/fields/amount type: integer -> Decimal (unexplained breaking)
```

```bash
uv run specprism check                                       # the same, as a Markdown report
uv run specprism show 'code:models/app.models.Payment'       # what was read from the Python code
uv run specprism rules test preset:pydantic --include 'src/**/*.py'   # which classes the rules match
uv run specprism knowhow lint                                # the links resolve
```

Fix it by changing `amount` in `openapi.yaml` to
`{type: string, format: decimal}` and run the check again.

## 5. Compare against git revisions or a stored baseline

In your own repository, with a `specprism.yaml` (`specprism init` writes a
starter):

```bash
specprism check --base origin/main               # working tree vs origin/main, no checkout needed
specprism check --base v1.4.0 --head v1.5.0      # two tags
specprism extract -o baseline.yaml               # store today's tree ...
specprism check --base baseline.yaml             # ... and compare against it later
```
