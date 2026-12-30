# 0010. One spec at the root is a project

**Status:** accepted

## Context

A command that needs a project (`check --base`, `diff --base`, `extract`,
`show`) stopped with "no specprism.yaml here" unless a project file
existed. Most API repositories keep one spec at the root under a standard
name, so the most common first try failed, and the setup a user had to
write first said nothing they didn't already have: one OpenAPI source,
namespace `api`, the know-how in `knowhow/`.

## Decision

With no project file and no `--config`, specprism looks for exactly one of
`openapi.yaml`, `openapi.yml`, `openapi.json`, `swagger.yaml`, `swagger.yml`
and `swagger.json` in the current directory. If there is one, the project
reads it as `api` with the `openapi` extractor, and `knowhow/` as know-how
when that directory exists. A warning says which files it read and that
`specprism init` writes a project file to change that.

With none of these files, or more than one, the error stays, names the
files it found, and suggests `specprism init`. A project file, when there
is one, always wins.

## Consequences

- `specprism check --base origin/main` works in a standard repository with
  no setup, and so does the GitHub Action.
- What is read is never a guess: one name from a fixed list, or an error,
  and the warning keeps it visible.
- Repositories with a spec under another name or path, or with several
  sources, still write `specprism.yaml`.
- Commands that only read a project when there is one (the MCP server,
  `knowhow lint`) are unchanged.
