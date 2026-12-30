# Case study: the APIs.guru directory

[APIs.guru](https://github.com/APIs-guru/openapi-directory) collects public
API descriptions from 701 providers, written by hand or by many different
generators. The other case studies follow one API in depth; this one tests
breadth: does specprism read whatever people actually publish?

The snapshot (2026-04-20) holds 1,970 OpenAPI 3 specs and 2,168 Swagger 2.0
specs. specprism reads Swagger 2.0 since 0.11.0; before, the runs covered
OpenAPI 3 only. For every spec:

- **against itself:** `specprism diff --exit-code spec spec` must load it and
  find nothing;
- **against its previous version:** consecutive versions of the same API
  (`adyen.com/CheckoutService/37` → `38`) must go through `specprism check`:
  295 OpenAPI 3 pairs, 1,184 Swagger 2.0 pairs, and one pair that migrates
  from Swagger 2.0 to OpenAPI 3.

Each run gets 120 seconds. This tests robustness, not verdicts: nobody has
written down which of these version pairs break what.

## Results

OpenAPI 3:

| | 0.6.0 | 0.7.0 | 0.11.0 |
|---|---:|---:|---:|
| specs that load and diff empty against themselves | 1,946 (98.8%) | 1,967 (99.8%) | **1,969 (99.9%)** |
| version pairs that check | 294 (99.7%) | 295 (100%) | **295 (100%)** |
| median time against itself | 0.57 s | 0.40 s | |

Swagger 2.0, first read in 0.11.0:

| | 0.11.0 | 0.12.0 |
|---|---:|---:|
| specs that load and diff empty against themselves | 2,159 of 2,168 (99.6%) | **2,168 of 2,168 (100%)** |
| version pairs that check | 1,176 of 1,184 (99.3%) | **1,184 of 1,184 (100%)** |
| pairs from Swagger 2.0 to OpenAPI 3 that check | 1 of 1 | **1 of 1** |

Over both formats, the median time against itself is 0.29 s. The slowest
spec, Microsoft Graph beta (26 MB), takes about 60 s against itself on its
own; with every CPU busy running the other specs it gets close to the
120 s limit (105 s in one run, just over it in another).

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

Nine versions of `azure.com/network-applicationGateway` (Swagger 2.0), and
eight pairs between them, ran over 120 s in 0.11.0. These specs refer deep
inside other schemas (`#/definitions/X/properties/ipConfiguration/...`),
and such a ref was copied in place; the copies held more such refs, so one
262 KB file grew to 15.8 million lines and took 283 s. Since 0.12.0 such a
ref points at the node it names, as a component ref does
([ADR 0008](../adr/0008-refs-into-a-schema.md)): the same file takes 0.3 s.

The two Microsoft Graph specs that 0.7.0 left over (26 MB of YAML with 7,419
paths) pass since [#36](https://github.com/yamaceay/specprism/pull/36): the
default text output diffed two canonical YAML dumps of 1.4 million lines
each, and Python's `difflib` alone took minutes there. Anchoring the line
diff on unique lines, as patience diff does, brings it under a second.

## Reproduce

```bash
git clone https://github.com/yamaceay/specprism && cd specprism
bench/apisguru.sh                # or: bench/apisguru.sh <workdir> <parallel jobs>
```

The script clones the directory (about 800 MB) at the snapshot's commit,
`f04b8d0` (2026-04-20), so later runs read the same specs; it runs both checks on every
spec, prints the success rates per format, the slowest specs and the
failures grouped by message, and writes every run to `results.json`. It
isn't part of CI: see
[Contributing](../contributing.md#benchmarks-on-real-apis).
