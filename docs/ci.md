# CI

`specprism check` exits 1 when a change at a `fail_on` severity (default:
`breaking`) is not explained by know-how, and writes a Markdown report that
fits a PR comment.

## GitHub Actions

```yaml
# .github/workflows/specprism.yml
name: specprism

on: pull_request

permissions:
  contents: read
  pull-requests: write          # to comment; not granted to PRs from forks

jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: yamaceay/specprism@v0.15.0
```

That compares the PR with its base branch where the PR branched from it
(fetching as much history as that takes in a shallow checkout), so what
was merged to the branch since does not count against the PR. It posts the
report as one PR comment that is updated on every push (one per project: a
second step with another `working-directory` or `args` gets its own,
headed by them), adds it to the job summary, and fails the job on unexplained changes at a
`fail_on` severity. The action's tag picks the specprism version
(`@v0.8.0` runs specprism 0.8.0).

| input | default | |
|---|---|---|
| `args` | | extra `specprism check` arguments, e.g. `--knowhow knowhow/`, or two spec files to compare instead of a base |
| `base` | the PR's base branch | git revision, directory or baseline file; a branch (`origin/...`) is compared where the PR branched from it |
| `working-directory` | `.` | where `specprism.yaml` lives |
| `comment` | `true` | PR comment (skipped with a warning on forks; the report stays in the job summary) |
| `summary` | `true` | job summary |
| `fail` | `true` | fail on exit code 1; errors (exit code 2) always fail |
| `version` | the action's tag | specprism version from PyPI |
| `from` | | install from a pip spec or path instead (e.g. `.`) |
| `export` | | shell command that writes generated sources first (`--export`): in the PR's working tree and in a temporary checkout of the base |

Outputs: `exit-code` (0, 1 or 2) and `report` (path of the Markdown report),
for later steps:

```yaml
      - uses: yamaceay/specprism@v0.15.0
        id: specprism
        with:
          args: --knowhow knowhow/
          fail: "false"
      - if: steps.specprism.outputs.exit-code == '1'
        run: echo "needs an explanation before release"
```

For a FastAPI app set up with `specprism init --fastapi` (see the
[tutorial](https://github.com/yamaceay/specprism/blob/main/TUTORIAL.md#spec--code-drift)),
install the app first, so the export can import it:

```yaml
      - uses: actions/checkout@v7
      - uses: actions/setup-python@v6
        with: {python-version: "3.12"}
      - run: pip install -e .
      - uses: yamaceay/specprism@v0.15.0
        with:
          export: python scripts/export_openapi.py
```

The pull request that adds a spec passes: the spec is not on the base
yet, so all of it is added, with a warning (ADR 0017).
The pull request that adds the setup checks drift only, because its base
has no `specprism.yaml` to export from; it says so in the log. Once it is
merged, later pull requests are checked for breaking changes too.

The same steps by hand, without the action, are `uvx specprism@0.15.0 check
--base "$(git merge-base HEAD "origin/${{ github.base_ref }}")" --format md -o specprism.md`
after a checkout with `fetch-depth: 0`.

- Run it on `pull_request`. `pull_request_target` checks out the base
  branch, not the pull request, so there would be nothing to compare; the
  action stops with an error there. Checking out the PR's head under
  `pull_request_target` runs its code (and `export` runs its commands)
  with the base repository's secrets: never do that for a fork.
- A failure to install specprism is an error (exit code 2), not a finding.

- The project file (`specprism.yaml`) and know-how are read from the PR's
  working tree; only the sources (and the know-how ids, for `scope: new`
  entries) are read at `--base`.
- Without the base history (a shallow clone, or a base in another repository),
  commit a baseline made with `specprism extract -o baseline.yaml` and pass
  `--base baseline.yaml` instead.
- Exit code 2 (bad config, unparsable spec, unknown revision) also fails the
  job, with the error in the log.
- To explain a change, add a `known_change` (or `equivalence`) entry to the
  know-how directory in the same PR (with `scope: new`, it retires once
  merged); run
  `specprism knowhow lint --base origin/main --ci` to check it.

## Code scanning (SARIF)

To see changes as code-scanning alerts on the spec lines instead of (or as
well as) a comment, add:

```yaml
      - name: SARIF
        if: always()
        run: |
          uvx specprism@0.15.0 check \
            --base "origin/${{ github.base_ref }}" --format sarif -o specprism.sarif || true

      - uses: github/codeql-action/upload-sarif@v4
        if: always()
        with:
          sarif_file: specprism.sarif
          category: specprism
```

This needs `security-events: write`. Explained and suppressed changes are
uploaded as suppressed results, so only unexplained ones raise alerts.

