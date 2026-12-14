# 0003. Know-how scoping (`scope: new`) and stored baselines

**Status:** accepted (v2)

## Context

A `known_change` explains a change. For specs, `versions: {from, to}` limits
an entry to one release, but code has no version number, so an entry could
explain later, unrelated changes at the same selector forever. Separately,
some CI setups cannot reach the base revision (shallow clones, other repos).

Scoping by commit (`since: <sha>`) was considered and rejected: in a pull
request, the sha of the commit that makes the change is not known when the
entry is written.

## Decision

- Any know-how entry may set `scope: new`: it applies only while the base
  revision's know-how has no entry with its `id`. It explains its pull
  request (or a release diff spanning it) and retires once merged.
- `--base` / `--head` / `--rev` also accept a **stored baseline**: the output
  of `specprism extract`, whose `$specprism` header holds a fingerprint of
  the source settings and the know-how ids. Reading it with other settings
  is an error.

## Consequences

- `id` is the unit of know-how; renaming an id makes an entry "new" again.
- The fingerprint does not cover pyrules rule-file contents; a baseline must
  be re-extracted after changing rules (documented).
