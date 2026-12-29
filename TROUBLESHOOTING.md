# Troubleshooting

This guide covers common problems with specprism, which reads OpenAPI specs and code into one tree and reports what changed between two versions.

## The command is not found

- Confirm that you are using Python 3.11 or newer.
- Install specprism again with uv tool install specprism or pipx install specprism.
- Open a new terminal and run specprism --help to check that the command is on your path.

## A spec does not load

- Check that the file is an OpenAPI 3.0 or 3.1, or a Swagger 2.0 spec: one of the top-level keys `openapi: 3.x` or `swagger: "2.0"`.
- Validate that the YAML or JSON parses before running specprism again.
- Run specprism extract to see whether the tree can be built before running a diff or check.

## The check fails with exit code 1

Exit code 1 means the check found an unexplained breaking change. Either fix the change or explain it in a know-how entry, then run specprism knowhow lint to confirm that the entry matches a real change.

## The check fails with exit code 2

Exit code 2 means a usage or configuration error. Check the command arguments, the sources listed in specprism.yaml and the paths those sources point to.

## Still stuck

Open an issue with your specprism and Python versions, the exact command you ran, the exit code and a small spec that reproduces the problem.
