# Releasing

Releases go to [PyPI](https://pypi.org/project/specprism/) and to
[GitHub releases](https://github.com/yamaceay/specprism/releases). Pushing a
`v*` tag starts `.github/workflows/release.yml`, which tests, builds, uploads
and publishes the release notes (pre-releases: GitHub only). The scripts in `scripts/` do each step and
also run by hand.

| Script | Does |
|---|---|
| `scripts/bump.sh VERSION` (e.g. `0.6.0`, `0.6.0rc1`) | sets the version, moves pinned install commands, opens the changelog section, refreshes `uv.lock` |
| `scripts/changelog.sh [VERSION]` | prints a version's changelog section |
| `scripts/tag.sh [-y]` | checks main and the changelog, then tags `vVERSION` and pushes the tag |
| `scripts/pypi.sh [--test\|--publish]` | builds `dist/`, checks it (twine, source contents, the installed wheel), optionally uploads |
| `scripts/release.sh [VERSION]` | publishes the GitHub release: link to the release pull request, changelog section, `dist/` files |

## Cutting a release

1. On a branch, run `scripts/bump.sh 0.6.0`, finish the changelog section
   (with an **Upgrading:** note when baselines must be re-extracted) and open
   a pull request with only the release in it.
2. After it is merged, on an up-to-date main: `scripts/tag.sh`.
3. Approve the `pypi` environment in the workflow run if it asks.

After the PyPI upload, the `mcp-registry` job publishes `server.json` to the
[MCP Registry](https://registry.modelcontextprotocol.io) as
`io.github.yamaceay/specprism`. The registry accepts it only if the PyPI
version in it exists and its README contains
`mcp-name: io.github.yamaceay/specprism` (an HTML comment at the end of
README.md). `scripts/bump.sh` sets the versions in `server.json`; the job
stops if they differ from the tag. It logs in with GitHub OIDC, so it needs no
secret. If it fails after PyPI succeeded, fix `server.json` on main and publish
by hand: `mcp-publisher login github` and `mcp-publisher publish`
(rerunnable with `--skip-existing`). Check the result with
`curl "https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.yamaceay/specprism"`.

A version on PyPI cannot be replaced: if something is wrong after the upload,
fix it and release the next patch version.

## Pre-releases

A version ending in `aN`, `bN` or `rcN` (`scripts/bump.sh 0.6.0rc1`) is a
pre-release. It is cut like any release, but goes to GitHub only: the
workflow skips PyPI (and the `pypi` environment), GitHub marks it as a
pre-release rather than the latest release, and the install commands in the
docs stay on the last stable version. Install one from its tag:
`uv tool install git+https://github.com/yamaceay/specprism@v0.6.0rc1`. Each
pre-release gets its own changelog section.

## Trying it first

`scripts/pypi.sh` alone builds and checks without uploading. To see the PyPI
page before a real release, upload to TestPyPI with an API token from
test.pypi.org:

```bash
UV_PUBLISH_TOKEN=pypi-... scripts/pypi.sh --test
uvx --index https://test.pypi.org/simple/ --index-strategy unsafe-best-match specprism --version
```

## One-time setup

- **PyPI:** under Account → Publishing, add a (pending) trusted publisher:
  project `specprism`, owner `yamaceay`, repository `specprism`, workflow
  `release.yml`, environment `pypi`. A pending publisher reserves the name
  until the first upload.
- **GitHub:** Settings → Environments → new environment `pypi`, deployment
  tags limited to `v*`; optionally with yourself as a required reviewer, so
  each upload waits for a click.
