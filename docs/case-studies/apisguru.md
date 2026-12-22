# Case study: the APIs.guru directory

[APIs.guru](https://github.com/APIs-guru/openapi-directory) collects public
API descriptions from 701 providers, written by hand or by many different
generators. The other case studies follow one API in depth; this one tests
breadth: does specprism read whatever people actually publish?

The snapshot (2026-04-20) holds 1,970 OpenAPI 3 specs and 2,168 Swagger 2.0
specs, which specprism doesn't read. For every OpenAPI 3 spec:

- **against itself:** `specprism diff --exit-code spec spec` must load it and
  find nothing;
- **against its previous version:** consecutive versions of the same API
  (`adyen.com/CheckoutService/37` → `38`, 295 pairs) must go through
  `specprism check`.

Each run gets 120 seconds. This tests robustness, not verdicts: nobody has
written down which of these version pairs break what.

## Results

| | 0.6.0 | 0.7.0 |
|---|---:|---:|
| specs that load and diff empty against themselves | 1,946 (98.8%) | **1,967 (99.8%)** |
| version pairs that check | 294 (99.7%) | **295 (100%)** |
| median time against itself | 0.57 s | 0.40 s |

## What 0.6.0 failed on

| problem | specs | fixed in 0.7.0 by |
|---|---:|---|
| YAML read as YAML 1.1: impossible dates (`second must be in 0..59`), an unquoted `=`, scanner errors | 10 | reading YAML 1.2 (OpenAPI 3 asks for it) on libyaml |
| a property, media type or parameter named `""` | 5 | the selector segment `~e` |
| a parameter without a name | 2 | skipping it with a warning |
| C1 control characters in descriptions | 2 | replacing them with U+FFFD, with a warning |
| an example with keys of mixed types (`1:` and `no:`) | 1 | serializing keys as strings |
| longer than 120 s | 3 | partly: see below |
| malformed YAML | 1 | nothing to fix; the error now names the line (`bunq.com/1.0/openapi.yaml:1143:2`) |

Errors that remain now say where: `file:line:column` for YAML and JSON.

## What is left

- `bunq.com`: the file is not valid YAML.
- The two Microsoft Graph specs, 26 MB of YAML with 7,419 paths: loading,
  extracting and comparing take about 30 seconds, but the default text output
  diffs two canonical YAML dumps of 1.4 million lines each, and Python's
  `difflib` alone took minutes there. Anchoring the line diff on unique
  lines, as patience diff does, brings it under a second
  ([#36](https://github.com/yamaceay/specprism/pull/36)). `check` and the
  other formats were not affected.

## Reproduce

```bash
git clone https://github.com/yamaceay/specprism && cd specprism
bench/apisguru.sh                # or: bench/apisguru.sh <workdir> <parallel jobs>
```

The script clones the directory (about 800 MB), runs both checks on every
OpenAPI 3 spec, prints the success rates, the slowest specs and the
failures grouped by message, and writes every run to `results.json`. It
isn't part of CI: see
[Contributing](../contributing.md#benchmarks-on-real-apis).
