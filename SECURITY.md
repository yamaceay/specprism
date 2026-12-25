# Security

## Reporting a vulnerability

Please report it privately: on GitHub, open the repository's **Security**
tab and choose **Report a vulnerability**. Don't open a public issue. You'll
get an answer within a week; once a fix is released, the advisory is
published with credit to you, unless you prefer otherwise.

## Supported versions

Fixes go into the latest release. specprism is 0.x: update to the newest
version to get them.

## What specprism promises

These are the properties a report would most likely be about:

- **It never runs the code it reads.** Python is parsed, never imported;
  OpenAPI, JSON Schema and tree files are data.
- **It never fetches anything.** A `$ref` to a URL is not followed; a `$ref`
  outside the project is not read. Both are kept as written, with a warning.
- **The MCP server is read-only** and only reads files inside the project.
- **The GitHub Action** passes its inputs to the script as environment
  variables, never into the shell, and uses the workflow's token only to
  comment on the pull request. On pull requests from forks it gets a
  read-only token and skips the comment.
- **Releases** go to PyPI through trusted publishing from the release
  workflow; no API token is stored.
