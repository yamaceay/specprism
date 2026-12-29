# Case study: hard cases from other tools' issue trackers

Breaking-change detectors are judged on the cases they get wrong. These are
six changes reported against oasdiff, openapi-diff and openapi-changes: false
alarms that fail CI on a change that breaks nobody, and a missed break that
lets one through. Each is reduced to a minimal pair of specs under
[`tests/hard_cases/`](https://github.com/yamaceay/specprism/tree/main/tests/hard_cases),
and the test suite pins specprism's verdict on every pair, with default
settings and no know-how. So this page stays true from release to release.

| case | the change | reported against | right verdict | specprism |
|---|---|---|---|---|
| [description-only](#description-only) | descriptions inside a `oneOf` edited | oasdiff [#1403](https://github.com/oasdiff/oasdiff/issues/1403) (1.37.0, closed) | passes | passes (2 info) |
| [allof-split](#allof-split) | a schema split into `allOf` of two schemas | openapi-diff [#192](https://github.com/OpenAPITools/openapi-diff/issues/192) (closed) | passes | passes (1 info) |
| [ref-wrapped-in-allof](#ref-wrapped-in-allof) | a `$ref` wrapped in a one-member `allOf` | openapi-changes [#294](https://github.com/pb33f/openapi-changes/issues/294) (open) | passes | passes (no change) |
| [enum-moved-into-allof](#enum-moved-into-allof) | a response enum narrowed through the parent's `allOf` | oasdiff [#1309](https://github.com/oasdiff/oasdiff/issues/1309) (open) | passes | passes (1 info) |
| [enum-to-const](#enum-to-const) | `enum: [card]` rewritten as `const: card` | oasdiff [#1309](https://github.com/oasdiff/oasdiff/issues/1309) (open) | passes | passes (no change) |
| [required-next-to-allof](#required-next-to-allof) | a request property made required next to `allOf` | oasdiff [#1383](https://github.com/oasdiff/oasdiff/issues/1383) (open) | fails | fails (fixed while writing this page) |

"Closed" means the tool has fixed it since; the versions are the ones in the
reports. We did not rerun the other tools for this page. Reproduce any row
with:

```bash
specprism check tests/hard_cases/<case>/a.yaml tests/hard_cases/<case>/b.yaml
```

## description-only

Two schemas inside a response's `oneOf` (itself inside an `allOf`) get a new
description. oasdiff 1.37.0 reported `response-property-one-of-added`, an
error. specprism compares descriptions as prose: two `doc` changes, info.

## allof-split

`Working` (`foo`, `bar`) becomes `allOf` of an inline `foo` and a new `Bar`
schema with `bar`. The response carries the same data. openapi-diff reported
"Changed property type: (object -> object)" and "broke backward
compatibility". specprism compares an `allOf` as its merged
members, so `Working` is unchanged; the new `Bar` schema is info.

## ref-wrapped-in-allof

A request property `status: {$ref: Status}` becomes
`status: {allOf: [{$ref: Status}]}`. openapi-changes reported the enum and
the type as removed (the report is about AsyncAPI; the fixture is the same
change in OpenAPI). specprism reads a one-member `allOf` as the member
itself: no change.

## enum-moved-into-allof

A response property `color: {enum: [red, green, blue]}` loses its `enum`, and
the parent schema gains `allOf: [{properties: {color: {enum: [red]}}}]`. The
response got narrower, which no reader minds. oasdiff judges each keyword
where it is, so it reports the enum as removed. specprism merges the `allOf`
into the property it constrains and reports `enum` narrowed to `[red]` in
data the API writes: info.

## enum-to-const

In OpenAPI 3.1, `enum: [card]` and `const: card` say the same thing.
specprism reads `const` as a one-value `enum`, so the rewrite is no change.

## required-next-to-allof

The missed break. A request schema built as `allOf` of a base schema and an
inline member gains `required: [parts]` next to the `allOf`, the shape NSwag
and FastEndpoints emit for derived types. Callers that omit `parts` now fail.
oasdiff reports nothing, with or without `--flatten-allof`.

specprism saw the change but judged it only a warning, so CI passed here
too. Writing this page found it, and the fix came with it: names required
next to `allOf` now follow the rules for `required`. A new one in a request
is breaking, and so is a dropped one in a response.
