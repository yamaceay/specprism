# 0005. Derived attrs: computed facts live in the tree, marked with `@`

**Status:** accepted

## Context

Some facts that policies need are not written in any source file but
computed by an extractor, such as which side of an API refers to a shared
component (`@used_in`). Stored as ordinary attrs, they show up as changes:
a schema gaining a new user produced a `modified ... used_in` line in every
report, which was noise. Kept outside the tree, they would need a second
data path into policies and stored baselines.

## Decision

An attr whose name starts with `@` is **derived**. It is stored in the tree
like any other attr, so `extract` output, stored baselines and policy rules
(`when.context`, `attr_old`, `attr_new`) see it. The diff ignores derived
attrs in every profile; a diff rule that names one in `attrs` reports it
again, and a rule for "all attrs" does not. Text reports leave them out of
the YAML diff. `@kind` and `@ordered` stay reserved for the diff's
pseudo-attrs and cannot be stored.

## Consequences

- Extractors can add computed facts without creating report noise or new
  interfaces; the `@` prefix tells readers which attrs are not in the source.
- Changes to a derived fact never fail a check on their own; policies use
  them only as context for real changes.
- `@` names must be quoted in YAML (`context: {"@used_in": [output]}`).
