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
        with:
          fetch-depth: 0        # the base revision must be available

      - uses: astral-sh/setup-uv@v10.4.2

      - name: Check the contract
        id: check
        run: |
          set +e
          uvx --from git+https://github.com/yamaceay/specprism@v0.4.0 specprism check \
            --base "origin/${{ github.base_ref }}" --format md -o specprism.md
          echo "code=$?" >> "$GITHUB_OUTPUT"

      - name: Comment on the PR
        if: always() && hashFiles('specprism.md') != ''
        env:
          GH_TOKEN: ${{ github.token }}
        run: >
          gh pr comment "${{ github.event.pull_request.number }}"
          --body-file specprism.md --edit-last --create-if-none

      - name: Fail on unexplained breaking changes
        if: steps.check.outputs.code != '0'
        run: exit "${{ steps.check.outputs.code }}"
```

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
          uvx --from git+https://github.com/yamaceay/specprism@v0.4.0 specprism check \
            --base "origin/${{ github.base_ref }}" --format sarif -o specprism.sarif || true

      - uses: github/codeql-action/upload-sarif@v4
        if: always()
        with:
          sarif_file: specprism.sarif
          category: specprism
```

This needs `security-events: write`. Explained and suppressed changes are
uploaded as suppressed results, so only unexplained ones raise alerts.

