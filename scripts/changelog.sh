#!/usr/bin/env bash
# Print one version's section of CHANGELOG.md, without its heading.
#
#   scripts/changelog.sh [VERSION]      (default: the version in pyproject.toml)
#
# Fails when CHANGELOG.md has no section for VERSION.
set -euo pipefail
cd "$(dirname "$0")/.."

version=${1:-$(sed -n 's/^version = "\(.*\)"$/\1/p' pyproject.toml)}
awk -v v="$version" '
  /^## / { if (found) exit; found = index($0, "## " v " ") == 1 || $0 == "## " v; next }
  found  { print }
  END    { exit !found }
' CHANGELOG.md | sed -e '/./,$!d'   # drop leading blank lines
