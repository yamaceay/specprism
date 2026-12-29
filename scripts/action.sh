#!/usr/bin/env bash
# Runs `specprism check` for the GitHub Action (action.yml): picks the
# version, makes sure the base revision is there, writes the report to the job
# summary and a PR comment, and sets the exit code. Plain bash + git + gh + uv,
# so it can be tested outside Actions (tests/test_action.py).
set -uo pipefail

die() { echo "::error title=specprism::$*"; exit 2; }
warn() { echo "::warning title=specprism::$*"; }
on() { [[ "${1,,}" == "true" ]]; }

# --- which specprism -------------------------------------------------------
version="${SPECPRISM_VERSION:-}"
ref="${SPECPRISM_ACTION_REF:-}"
if [[ -z "$version" && "$ref" =~ ^v([0-9]+\.[0-9]+\.[0-9]+([ab]|rc)?[0-9]*)$ ]]; then
  version="${BASH_REMATCH[1]}"
fi
if [[ -n "${SPECPRISM_FROM:-}" ]]; then
  run=(uvx --quiet --from "$SPECPRISM_FROM" specprism)
elif [[ -n "$version" ]]; then
  run=(uvx --quiet --from "specprism==$version" specprism)
else
  run=(uvx --quiet specprism)
fi

# --- arguments -------------------------------------------------------------
# Split the args input like a shell would, without evaluating it.
args=()
if [[ -n "${SPECPRISM_ARGS:-}" ]]; then
  while IFS= read -r -d '' a; do args+=("$a"); done < <(
    python3 -c 'import shlex, sys
for a in shlex.split(sys.argv[1]): sys.stdout.write(a + "\0")' "$SPECPRISM_ARGS"
  ) || die "could not parse args: $SPECPRISM_ARGS"
fi

# Two spec files in args means "compare these"; otherwise compare with a base.
specs=0
for a in "${args[@]}"; do [[ "$a" == -* ]] && break; [[ -f "$a" ]] && specs=$((specs + 1)); done

base="${SPECPRISM_BASE:-}"
if [[ -z "$base" && $specs -lt 2 && -n "${GITHUB_BASE_REF:-}" ]]; then
  base="origin/$GITHUB_BASE_REF"
fi
if [[ "$base" == origin/* ]] && ! git rev-parse --verify --quiet "$base^{commit}" >/dev/null; then
  # A shallow checkout has no base branch; one commit of it is enough.
  branch="${base#origin/}"
  git fetch --quiet --no-tags --depth=1 origin "+refs/heads/$branch:refs/remotes/origin/$branch" \
    || die "could not fetch the base branch '$branch'"
fi
[[ -n "$base" ]] && args=(--base "$base" "${args[@]}")
[[ -n "${SPECPRISM_EXPORT:-}" ]] && args+=(--export "$SPECPRISM_EXPORT")

# --- run -------------------------------------------------------------------
report="${RUNNER_TEMP:-${TMPDIR:-/tmp}}/specprism-report.md"
rm -f "$report"
echo "+ ${run[*]} check ${args[*]}"
"${run[@]}" check "${args[@]}" --format md --output "$report"
code=$?
echo "exit-code=$code" >> "${GITHUB_OUTPUT:-/dev/null}"
[[ -s "$report" ]] && echo "report=$report" >> "${GITHUB_OUTPUT:-/dev/null}"

if [[ -s "$report" ]]; then
  cat "$report"
  if on "${SPECPRISM_SUMMARY:-true}" && [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
    cat "$report" >> "$GITHUB_STEP_SUMMARY"
  fi
  # One comment per PR, found by a hidden marker and updated on each push.
  if on "${SPECPRISM_COMMENT:-true}" && [[ -n "${SPECPRISM_PR:-}" ]]; then
    # A comment holds at most 65,536 characters: cut a longer report at a line.
    marker="<!-- specprism-action -->"
    body="$(python3 - "$report" "$marker" <<'PY'
import sys
text, room = open(sys.argv[1], encoding="utf-8").read(), 65000
if len(text) > room:
    text = text[:text.rfind("\n", 0, room)] + "\n\n…cut here: the full report is in the workflow run.\n"
print(f"{sys.argv[2]}\n\n{text}")
PY
)"
    repo="${GITHUB_REPOSITORY:?}"
    id="$(gh api "repos/$repo/issues/$SPECPRISM_PR/comments" --paginate \
          --jq ".[] | select(.body | startswith(\"$marker\")) | .id" 2>/dev/null | tail -n 1)"
    if [[ -n "$id" ]]; then
      gh api --method PATCH "repos/$repo/issues/comments/$id" -f body="$body" >/dev/null
    else
      gh api --method POST "repos/$repo/issues/$SPECPRISM_PR/comments" -f body="$body" >/dev/null
    fi || warn "could not comment on the PR (forks get a read-only token; the report is in the job summary)"
  fi
fi

case "$code" in
  0) ;;
  1) on "${SPECPRISM_FAIL:-true}" && { echo "::error title=specprism::unexplained changes at a fail_on severity"; exit 1; } ;;
  *) exit "$code" ;;
esac
exit 0
