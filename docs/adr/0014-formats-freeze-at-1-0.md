# 0014. Formats freeze at 1.0; until then each change says how to upgrade

**Status:** accepted

## Context

specprism is 0.x, and its formats have changed between minor versions:
know-how went from version 2 to 3, refs into a schema changed the IR
(ADR 0008), and `same_as` joined the reports (ADR 0012). Users who keep
know-how files, baselines and CI parsers need to know what they can rely
on, and the README only said formats "may still change".

## Decision

- **What is a format:** `specprism.yaml`, know-how and policy files,
  selectors, the IR (and so stored baselines), and the `json` and SARIF
  reports. `md` and `plain` are for people and may change at any time.
- **At 1.0 they freeze:** after it, a change that breaks one needs a new
  major version.
- **Until then** a minor version may change them, and every such change
  gets an "Upgrading" note in the changelog that says what to edit (or
  that nothing needs editing). A field added to a report is listed as an
  addition.

## Consequences

- A pull request that changes a format also writes its Upgrading note,
  like its ADR and its tests.
- The README, the docs index and the changelog say this in one sentence.
