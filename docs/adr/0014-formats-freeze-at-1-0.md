# 0014. Formats freeze at 1.0; until then each change says how to upgrade

**Status:** accepted

## Context

specprism is 0.x, and its formats have changed between minor versions:
know-how went from version 2 to 3, refs into a schema changed the IR
(ADR 0008), and `same_as` joined the reports (ADR 0012). Users who keep
know-how files, baselines and CI parsers need to know what they can rely
on, and the README only said formats "may still change". CI scripts depend
on the CLI's flags and exit codes at least as much as on the reports,
workflows pin the Action and copy its inputs, and agents (and HOL Guard's
policy) are keyed on the MCP server's tool names.

## Decision

- **What is a format:**
  - `specprism.yaml`, know-how and policy files, and selectors;
  - the IR, and so stored baselines;
  - the `json` and SARIF reports (and `changes`, which holds the same
    records);
  - the CLI: commands, flags and exit codes (0 ok, 1 unexplained or
    failed, 2 error);
  - the GitHub Action's inputs and outputs;
  - the MCP server's tool names, arguments and result shapes.

  `md`, `plain` and `text` are for people and may change in any version.
  Adding something (a field, a flag, an input, a tool) changes no format,
  and is listed as an addition.
- **Until 1.0** a minor version may change a format, and every such change
  gets an "Upgrading" note in the changelog that says what to edit (or
  that nothing needs editing). A patch version never changes a format.
- **After 1.0** a change that breaks a format needs a new major version,
  and anything to be removed first gives a deprecation warning for at
  least one minor version.

## Consequences

- A pull request that changes a format also writes its Upgrading note,
  like its ADR and its tests.
- The README, the docs index and the changelog say this in one sentence.
