# 0017. A source that is new in the change is all added

**Status:** accepted

## Context

A pull request that adds a spec, with or without a `specprism.yaml`,
stopped with exit code 2: the base revision has no such file (`path
'openapi.yaml' exists on disk, but not in 'main'`). That is the first pull
request many teams open with specprism, and the Action turned it red. ADR
0011 covers the case where the export cannot run at the base; a spec that
is not there at all is another.

## Decision

When the base is a git revision that exists (or a directory), a source
whose `path` is in the head but not at the base is new in this change: the
base is read without it, so everything in it is `added` (info under the
built-in policy), and a warning says so: "openapi.yaml is not at main: api
is new in this change, so all of it is added". A directory counts as
present.

A source missing on both sides is still an error (a wrong path), and so is
an unknown revision or a stored baseline without the source.

## Consequences

- The pull request that adds a spec passes unless a policy makes added
  nodes fail; from the next one on, the spec is compared as usual.
- A base named by mistake (a tag from before the spec existed) gives a
  warning and no findings instead of an error; the warning names it.
- Sources with only `include` patterns are unaffected: matching nothing at
  the base already reads as empty.
