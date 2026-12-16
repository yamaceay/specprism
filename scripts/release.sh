#!/usr/bin/env bash
# Publish the GitHub release for a pushed tag.
#
#   scripts/release.sh [VERSION]      (default: the version in pyproject.toml)
#
# The notes link the release pull request (the "(#N)" in the tagged commit's
# subject) and copy the version's CHANGELOG.md section; the version's files in
# dist/ are attached. A pre-release version (0.6.0rc1) makes a GitHub
# pre-release, which does not become the latest release and is not on PyPI. The release workflow
# runs this after the PyPI upload; run it by hand only if that step failed.
# Needs gh, logged in (GH_TOKEN in CI).
set -euo pipefail
cd "$(dirname "$0")/.."

version=${1:-$(sed -n 's/^version = "\(.*\)"$/\1/p' pyproject.toml)}
tag=v$version
git rev-parse -q --verify "refs/tags/$tag" >/dev/null || { echo "no tag $tag" >&2; exit 1; }

kind=--latest
[[ ! $version =~ [a-z] ]] || kind=--prerelease
notes=$(mktemp)
pr=$(git log -1 --format=%s "$tag^{commit}" | sed -n 's/.*(#\([0-9]*\))$/\1/p')
{
  [ -z "$pr" ] || printf 'Release pull request: #%s\n\n' "$pr"
  if [ "$kind" = --prerelease ]; then
    printf 'Pre-release, not on PyPI. Install: `uv tool install git+https://github.com/yamaceay/specprism@%s`\n\n' "$tag"
  else
    printf 'Install: `uv tool install specprism==%s` ([PyPI](https://pypi.org/project/specprism/%s/))\n\n' "$version" "$version"
  fi
  scripts/changelog.sh "$version"
} > "$notes"

shopt -s nullglob
gh release create "$tag" --verify-tag "$kind" --title "specprism $version" \
  --notes-file "$notes" dist/specprism-"$version"[-.]*
