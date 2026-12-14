# 0002. "Sameness" is configured with profiles and rules, never hard-coded

**Status:** accepted (v2)

## Context

Whether two values are "the same" depends on the team: is `1` the same as
`1.0`, are list orders significant, is a removed field plus an added look-alike a
rename, is `integer/int64` the same type as `int`? Hard-coding any answer is
wrong for someone.

## Decision

Every such behaviour is a named **profile** (`strict`, `standard`,
`lenient`) plus **rules** scoped by selector patterns, where the last
matching rule wins. This holds for diff comparators and rename detection
(`diff:`), OpenAPI canonicalization (`profile`/`rules` on the source), type
equivalence in drift checks (`type_map`), and severities (`policy`).
Defaults are visible in config (`specprism init` writes them), not buried.

## Consequences

- New comparison behaviour comes as a profile or rule option, with the
  current behaviour as the default.
- Command-line switches (`--ignore-attr`, `--detect-renames`, ...) are
  appended as rules, so they override the project file predictably.
