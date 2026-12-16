#!/usr/bin/env bash
# Bump the version for a release.
#
#   scripts/bump.sh VERSION
#
# Sets the version in pyproject.toml, moves the pinned install commands in the
# docs (specprism@OLD, specprism@vOLD) to VERSION, opens a CHANGELOG.md section
# for VERSION (from "## Unreleased" if there is one) and refreshes uv.lock.
# Commit the result as its own release pull request.
set -euo pipefail
cd "$(dirname "$0")/.."

new=${1:?usage: scripts/bump.sh VERSION}
[[ $new =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "not a version: $new" >&2; exit 1; }
old=$(sed -n 's/^version = "\(.*\)"$/\1/p' pyproject.toml)
[ "$new" != "$old" ] || { echo "already at $new" >&2; exit 1; }

perl -pi -e "s/^version = \"\\Q$old\\E\"\$/version = \"$new\"/" pyproject.toml
perl -pi -e "s/specprism\@(v?)\\Q$old\\E\\b/specprism\@\${1}$new/g" README.md TUTORIAL.md docs/*.md

today=$(date +%F)
if grep -q '^## Unreleased' CHANGELOG.md; then
  perl -pi -e "s/^## Unreleased.*\$/## $new ($today)/" CHANGELOG.md
elif ! grep -qE "^## $new( |\$)" CHANGELOG.md; then
  perl -0pi -e "s/^## /## $new ($today)\\n\\n- TODO\\n\\n## /m" CHANGELOG.md
fi

uv lock -q
echo "specprism $old -> $new. Fill in CHANGELOG.md, then open the release pull request."
git status --short
