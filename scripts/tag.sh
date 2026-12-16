#!/usr/bin/env bash
# Tag the merged release commit and push the tag, which starts the release
# workflow (.github/workflows/release.yml: tests, build, PyPI, GitHub release;
# a pre-release version skips PyPI).
#
#   scripts/tag.sh [-y]      (-y: do not ask before pushing)
#
# Run it on master once the release pull request is merged. It checks that the
# tree is clean and in step with origin/master, that the tag is new and that
# CHANGELOG.md has a finished section for the version in pyproject.toml.
set -euo pipefail
cd "$(dirname "$0")/.."

die() { echo "$*" >&2; exit 1; }
version=$(sed -n 's/^version = "\(.*\)"$/\1/p' pyproject.toml)
tag=v$version

[ "$(git branch --show-current)" = master ] || die "not on master"
[ -z "$(git status --porcelain)" ] || die "the working tree is not clean"
git fetch -q --tags origin master
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/master)" ] || die "master is not origin/master: pull first"
! git rev-parse -q --verify "refs/tags/$tag" >/dev/null || die "$tag exists"
notes=$(scripts/changelog.sh "$version") || die "CHANGELOG.md has no section for $version"
! grep -q TODO <<<"$notes" || die "the CHANGELOG.md section for $version still has a TODO"

where="PyPI and GitHub"; [[ ! $version =~ [a-z] ]] || where="GitHub only (pre-release)"
echo "Tagging $(git log -1 --format='%h %s') as $tag, for $where"
if [ "${1:-}" != -y ]; then
  read -rp "Push $tag to origin (publishes to $where)? [y/N] " answer
  [ "$answer" = y ] || die "stopped"
fi
git tag -a "$tag" -m "specprism $version"
git push origin "$tag"
