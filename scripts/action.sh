#!/usr/bin/env bash
# Runs `specprism check` for the GitHub Action (action.yml): picks the
# version, makes sure the base revision is there, writes the report to the job
# summary and a PR comment, and sets the exit code. Plain bash + git + gh + uv,
# so it can be tested outside Actions (tests/test_action.py).
#
# In a pull request, a base branch (origin/<branch>) is compared where the PR
# branched from it (their merge base), so commits merged to the branch since
# do not show up as the PR undoing them.  Failing to install specprism, or a
# pull_request_target run that did not check out the PR, is an error (exit 2),
# never a finding or a pass.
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

"${run[@]}" --version >/dev/null 2>"${RUNNER_TEMP:-${TMPDIR:-/tmp}}/specprism-install.txt" \
  || die "could not install specprism (${run[*]}): $(tail -n 3 "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/specprism-install.txt")"

# pull_request_target checks out the base branch (GITHUB_SHA is its last commit):
# compared with the base, it would always pass.
if [[ "${GITHUB_EVENT_NAME:-}" == pull_request_target && -n "${GITHUB_SHA:-}" \
      && "$(git rev-parse HEAD 2>/dev/null)" == "$GITHUB_SHA" ]]; then
  die "pull_request_target checks out the base branch, not the pull request, so there is nothing to compare. \
Run on pull_request, or check out the PR's head first (that runs its code, and --export runs its commands: \
never with secrets for a fork)."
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
if [[ "$base" == origin/* ]]; then
  branch="${base#origin/}"
  refspec="+refs/heads/$branch:refs/remotes/origin/$branch"
  if ! git rev-parse --verify --quiet "$base^{commit}" >/dev/null; then
    # A shallow checkout has no base branch: fetch its tip.
    git fetch --quiet --no-tags --depth=1 origin "$refspec" || die "could not fetch the base branch '$branch'"
  fi
  if [[ -n "${GITHUB_BASE_REF:-}" ]]; then
    # Where the PR branched: fetch more history of both sides until they meet.
    head=$(git rev-parse HEAD)
    fork=$(git merge-base HEAD "$base" 2>/dev/null)
    for depth in 50 500 0; do                  # 0: all of it
      [[ -z "$fork" && "$(git rev-parse --is-shallow-repository)" == true ]] || break
      if (( depth )); then
        git fetch --quiet --no-tags --deepen="$depth" origin "$refspec" "$head" 2>/dev/null
      else
        git fetch --quiet --no-tags --unshallow origin "$refspec" "$head" 2>/dev/null
      fi
      fork=$(git merge-base HEAD "$base" 2>/dev/null)
    done
    [[ -n "${fork:-}" ]] || die "could not find where this branch forked from $base"
    echo "::notice title=specprism::comparing with $(git rev-parse --short=12 "$fork"), where this branch forked from $base"
    base=$(git rev-parse --short=12 "$fork")
  fi
fi
[[ -n "$base" ]] && args=(--base "$base" "${args[@]}")
[[ -n "${SPECPRISM_EXPORT:-}" ]] && args+=(--export "$SPECPRISM_EXPORT")

# --- run -------------------------------------------------------------------
report="${RUNNER_TEMP:-${TMPDIR:-/tmp}}/specprism-report.md"
rm -f "$report"
echo "+ ${run[*]} check ${args[*]}"
"${run[@]}" check "${args[@]}" --format md --output "$report"
code=$?
# check writes its report whenever it judged the changes: exit 1 without one is a failure to run.
(( code == 1 )) && [[ ! -s "$report" ]] && die "specprism exited with 1 but wrote no report"
echo "exit-code=$code" >> "${GITHUB_OUTPUT:-/dev/null}"
[[ -s "$report" ]] && echo "report=$report" >> "${GITHUB_OUTPUT:-/dev/null}"

if [[ -s "$report" ]]; then
  cat "$report"
  if on "${SPECPRISM_SUMMARY:-true}" && [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
    cat "$report" >> "$GITHUB_STEP_SUMMARY"
  fi
  # One comment per PR and project, found by a hidden marker and updated on each push. The project
  # is the working directory and args; the default one keeps the marker that has no key, so comments
  # made before there were keys are still updated.
  if on "${SPECPRISM_COMMENT:-true}" && [[ -n "${SPECPRISM_PR:-}" ]]; then
    where="$(git rev-parse --show-prefix 2>/dev/null)"
    project="$(printf '%s' "${where%/} ${SPECPRISM_ARGS:-}" | xargs)"
    marker="<!-- specprism-action -->" label=""
    if [[ -n "$project" ]]; then
      marker="<!-- specprism-action: $(printf '%s' "$project" | git hash-object --stdin | cut -c1-12) -->"
      label="$project"
    fi
    # A comment holds at most 65,536 characters: cut a longer report at a line.
    body="$(python3 - "$report" "$marker" "$label" <<'PY'
import sys
text, room = open(sys.argv[1], encoding="utf-8").read(), 65000
if len(text) > room:
    text = text[:text.rfind("\n", 0, room)] + "\n\n…cut here: the full report is in the workflow run.\n"
label = sys.argv[3].replace("`", "'")
print(f"{sys.argv[2]}\n\n" + (f"`{label}`\n\n" if label else "") + text)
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
