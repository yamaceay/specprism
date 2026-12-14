# 0001. One canonical tree; extractors and command groups are plugins

**Status:** accepted (v2)

## Context

specprism compares API specs and code. Each source format (OpenAPI, Python,
later SQL, protobuf, ...) has its own structure, but diffing, explaining
(know-how), judging (policy) and reporting should work the same for all of
them, and adding a format should not touch that machinery.

## Decision

- Every source is turned into one tree of `Node`s (`kind`, `name`, `attrs`,
  `children`, `ordered`, `source`) under a namespace (`api`, `code`, ...).
  Nodes are addressed by **selectors** (`api:schemas/Payment/properties/amount`).
- Everything after extraction (diff, know-how, drift, policy, reports) sees
  only the tree and selectors, never a source format.
- An **extractor** is a class with `id` and
  `extract(source, files, root) -> Node`, registered under the
  `specprism.extractors` entry-point group.
- A **command group** is a Typer app registered under the `specprism.cli`
  entry-point group; `specprism` adds it when it can be imported.

## Consequences

- A new format is one module plus an entry point; no core change.
- Format knowledge that the core needs anyway (built-in policies per kind,
  the type map's JSON Schema ↔ Python pairs) lives in data files or
  documented tables, keyed by `kind`, not in code branches.
- Extractors must be deterministic and canonicalize cheaply (sorted
  unordered children, no line numbers in compared attrs), or diffs get noisy.
