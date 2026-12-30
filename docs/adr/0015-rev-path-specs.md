# 0015. Spec arguments can name files at git revisions

**Status:** proposed

## Context

Project comparisons read the same source paths at each revision. When a
spec moves or a repository has several specs, comparing just two files
used to mean copying the old file out of git first.

## Decision

`check` and `diff` accept `REV:PATH` wherever they take a spec argument.
An existing file wins. A drive letter, colon and slash or backslash
always start a local path. Otherwise the first colon separates the git
revision from a path relative to the current directory.

## Consequences

Either side can come from git without a checkout or a project file.
The same reader as for `--base` resolves relative references at that
revision. If the revision or path is missing, the command names both in
the error and exits with code 2.
