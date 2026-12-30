# Case study: Swagger 2.0, read by specprism and by swagger2openapi

specprism reads a Swagger 2.0 document as its OpenAPI 3.0 equivalent. The
standard converter between the two is
[swagger2openapi](https://github.com/Mermade/oas-kit). If specprism reads 2.0
the way that converter converts it, then `specprism check` of a 2.0 spec
(base) against its conversion (head) finds nothing. We ran that check on 500
Swagger 2.0 specs from APIs.guru, and read every finding that is not info.

## Results

| | default | `drop_ref_siblings` |
|---|---:|---:|
| specs with no breaking finding | 464 (92.8%) | **487 (97.4%)** |
| specs with no breaking finding and no warning | 360 (72.0%) | **485 (97.0%)** |
| specs with no finding at all | 18 | 41 |
| breaking findings | 176 | 75 |
| warnings | 430 | 13 |
| info findings | 108,670 | 102,076 |

All 500 specs converted and checked; the whole run takes about a minute on
eight cores. The first run, on specprism 0.13.0, gave the same numbers.

## The default column: keys next to a `$ref`

Most of the default column's findings (417 `readOnly` warnings and 111
breaking `type` findings) come from one pattern in Azure specs:
`{$ref: ..., type: object, readOnly: true, description: ...}`. Swagger 2.0
and OpenAPI 3.0 say that keys next to a `$ref` are ignored, and
swagger2openapi drops them. Tools such as AutoRest still read them, so by
default specprism reports their loss. The `drop_ref_siblings` switch
([tutorial](../tutorial.md#5-the-openapi-extractor)) compares only what the
version defines, and the second column is the same run with it on for every
node.

## What stays with `drop_ref_siblings`

Each remaining finding has a known cause, and none is a misreading:

| findings | specs | cause |
|---:|---:|---|
| 38 breaking | 6 | **Operations with no `produces`**, on the operation or the document. Swagger 2.0 defines no default; specprism assumes `application/json` (as the tutorial says), swagger2openapi `*/*`. In whapi's spec, swagger2openapi also splits one response, with the schema under `*/*` and the example under `application/json`. |
| 28 breaking, 4 warnings | 5 | **A `$ref` deep into a path or another response** (`#/paths/...`): swagger2openapi resolves it and inlines the target; specprism keeps the ref and warns. In bethmardutho's spec the inlined targets show up as `type` and `enum` set where the ref was. |
| 9 breaking | 2 | **Security scheme names that OpenAPI 3 does not allow** (eBay's `Client Credentials`, pims.io's `Basic Auth`): swagger2openapi renames them with underscores. |
| 9 warnings | 2 | **`allowReserved`**, which swagger2openapi sets from Azure's `x-ms-skip-url-encoding`. |

The info findings are almost all vendor extensions (69%) and examples
(30%): swagger2openapi rewrites `x-ms-examples` into `examples` and refs
inside `x-ms-odata`, and writes examples in another shape (`example`
against `examples.response.value`). specprism keeps vendor extensions as
written.

## How it got here

On earlier versions the same comparison found more. On 0.11.0 it took
about 50 minutes, two specs ran out of memory, and 439 of 498 specs had no
breaking finding. Then:

- 0.12.0: a ref into a schema points at its node
  ([ADR 0008](../adr/0008-refs-into-a-schema.md)), which took one Azure
  network spec from 326 s and 3.6 GB to 0.4 s; `style` and `explode` at
  their defaults count as absent, which removed 94 breaking findings in 9
  specs; `x-example` became `example`.
- 0.13.0: removing a whole component group counts as info, like removing
  each component, which removed 20 breaking findings; and the
  `drop_ref_siblings` switch, for the second column.

## Method

`bench/swagger2openapi.sh WORKDIR` reproduces these numbers:

- **Specs:** the 500 in `bench/swagger2openapi.sample.txt`, drawn at random
  from the 2,168 Swagger 2.0 specs in APIs.guru at commit `f04b8d0`
  (2026-04-20), and read at that commit.
- **Converter:** swagger2openapi 7.0.8, `convertObj` with
  `{patch: true, warnOnly: true, resolveInternal: false}`, run in a
  `node:22-slim` container pinned by digest, with yaml 2.9.1 to parse.
- **specprism:** 0.14.1. Each spec and its conversion go into two
  directories, read as `--base` and `--head` of a project with one OpenAPI
  source; the second column's project adds
  `rules: [{match: "**", drop_ref_siblings: true}]`.
- **Counting:** the `swagger` and `openapi` attrs of the `api` node always
  differ and are not counted. `WORKDIR/results.json` lists every finding of
  every spec in both columns.

```bash
uv venv sp && uv pip install --python sp/bin/python specprism==0.14.1
SPECPRISM=sp/bin/specprism bench/swagger2openapi.sh WORKDIR
```
