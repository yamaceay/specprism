# 0013. `check` writes plain text to a terminal

**Status:** accepted

## Context

`check` wrote Markdown by default, made for a PR comment. Run by hand in a
terminal, the first thing a new user sees, it showed table pipes, `**`,
backticks, `<details>` and `<sub>` tags. Every unexplained finding also
carried ❌, the info ones included, though only `fail_on` severities fail
the check.

## Decision

- A new format, `plain`: the same content, grouping and counts as `md`
  (copies on their original's line, repeated findings with a count),
  without Markdown, with aligned counts and single-width markers.
- `check` without `--format` writes `plain` when stdout is a terminal and
  there is no `--output`, else `md` as before. Pipes, files, CI logs and
  the Action (which passes `--format md`) are unchanged; `--format`
  always wins.
- In `md` and `plain`, a finding's marker says what it does to the check:
  ❌ / `✗` unexplained at a `fail_on` severity; ⚠️ / `!` and ℹ️ / `·`
  unexplained at a severity that does not fail; ✅ / `✓` explained;
  🔇 / `-` suppressed.

## Consequences

- The same input still gives the same bytes for a given format; only the
  default depends on where stdout goes, as with `git` or `ls`.
- Tools that read `check`'s stdout through a pipe get `md` as before. A
  tool that greps `md` for ❌ to count unexplained findings now counts only
  failing ones; the summary table and `json` are unchanged.
- `diff` keeps `text` (a unified diff of the trees) as its default.
