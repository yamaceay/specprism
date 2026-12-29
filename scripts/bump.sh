#!/usr/bin/env bash
# Bump the version for a release.
#
#   scripts/bump.sh VERSION      e.g. 0.6.0, or a pre-release: 0.6.0a1, 0.6.0b1, 0.6.0rc1
#
# Sets the version in pyproject.toml, moves the pinned install commands in the
# docs (specprism@X.Y.Z, specprism@vX.Y.Z) to VERSION unless it is a
# pre-release, sets the versions in server.json (MCP Registry; stable versions
# only, since the registry reads them from PyPI), opens a CHANGELOG.md section for VERSION (from "## Unreleased"
# if there is one) and refreshes uv.lock. Commit the result as its own release
# pull request.
set -euo pipefail
cd "$(dirname "$0")/.."

new=${1:?usage: scripts/bump.sh VERSION}
[[ $new =~ ^[0-9]+\.[0-9]+\.[0-9]+((a|b|rc)[0-9]+)?$ ]] || { echo "not a version: $new (X.Y.Z or X.Y.Z{a,b,rc}N)" >&2; exit 1; }
old=$(sed -n 's/^version = "\(.*\)"$/\1/p' pyproject.toml)
[ "$new" != "$old" ] || { echo "already at $new" >&2; exit 1; }

perl -pi -e "s/^version = \"\\Q$old\\E\"\$/version = \"$new\"/" pyproject.toml
[[ $new =~ [a-z] ]] ||   # the docs stay on the latest stable version
  perl -pi -e "s/specprism\@(v?)\\d+\\.\\d+\\.\\d+(?!\\w|\\.\\d)/specprism\@\${1}$new/g" README.md TUTORIAL.md docs/*.md

[[ $new =~ [a-z] ]] ||   # server.json points at a PyPI release
  perl -pi -e "s/\"version\": \"\\d+\\.\\d+\\.\\d+\"/\"version\": \"$new\"/g" server.json

today=$(date +%F)
if grep -q '^## Unreleased' CHANGELOG.md; then
  perl -pi -e "s/^## Unreleased.*\$/## $new ($today)/" CHANGELOG.md
elif ! grep -qE "^## $new( |\$)" CHANGELOG.md; then
  perl -0pi -e "s/^## /## $new ($today)\\n\\n- TODO\\n\\n## /m" CHANGELOG.md
fi

uv lock -q
echo "specprism $old -> $new. Fill in CHANGELOG.md, then open the release pull request."
git status --short
