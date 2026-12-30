# 0012. A change that repeats a linked change takes its verdict

**Status:** accepted

## Context

A project set up with `init --fastapi --spec` or `init --export --spec`
reads the committed spec as `api` and the code's export as `impl`, and its
drift checks say the two must agree. Against `--base`, both sides are
compared, so one change to the API was reported twice: under `api` and
under `impl` once the spec was updated, or as a change and a drift finding
at the same node before. Worse, a team that explained an intended breaking
change with a `known_change` on the `api` selector, as the docs say, still
failed the check: the `impl` copy stayed unexplained.

Reading `impl` only for drift would hide real breaks: the drift checks
compare a few attrs (`required`, `type` of properties, constraints), while
the built-in policy also calls a parameter's `type`, a request body or
`security` breaking. So `impl`'s own changes stay, and only exact repeats
are recognised.

## Decision

An `equivalence` drift check may set `mirrors: a`. Then a change on its
`b` side is a copy when another finding has the same op, attr, old and new
value at the matching node: the node on the `a` side that the entry links,
maps or pairs with it, or the same path below one (linked in A for a
removed node, in B otherwise); or a drift finding of a mirroring entry at
the copy's own node. Anything else, however similar, is not a copy.

- **Verdict.** A copy of an `a` change takes its status, know-how, reasons
  and notes, so one `known_change` explains both. A copy of a drift finding
  keeps its own. Every copy stays a finding, and `verdict.ok`, and so the
  exit code, comes from all findings as before.
- **Records.** A copy gets `same_as: {selector, drift}` in the `changes`,
  `json` and `sarif` formats (`drift` only for a copy of a drift finding).
  This adds a field and changes no existing one: one record per finding, as
  before, and the same summary counts.
- **Display.** `md` shows a copy on its original's line: `also in impl`,
  or `modified · drift`. A line takes the status and severity of its worst
  finding, failing first, and `md` counts lines, so its headline and table
  can be lower than the `json` summary, but a line fails exactly when one of
  its findings does.

`mirrors` is off by default (ADR 0002), so hand-written drift checks keep
today's behaviour. `init` writes it in the drift checks it generates, and
`knowhow lint` suggests it for a drift check whose two sides are read by
the same extractor.

## Consequences

- In a generated setup, an intended breaking change needs one
  `known_change`, on the committed spec, and each change shows once.
- Tools reading `json` or SARIF keep working; ones that count records see
  both copies, as before, and can group them by `same_as`.
- Setups made by `init` before 0.15 add `mirrors: a` to both entries of
  `knowhow/drift.knowhow.yaml`, or rerun `init --force`.
