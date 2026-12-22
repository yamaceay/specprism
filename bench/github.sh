#!/usr/bin/env bash
# specprism on consecutive commits of GitHub's REST API description, version 2026-03-10.
# GitHub makes breaking changes only in a new dated version, so each breaking
# finding is a false alarm or a slip.
#
#   bench/github.sh [WORKDIR] [COMMITS]      (default: 61 commits; see bench/commits.sh)
exec "$(dirname "$0")/commits.sh" https://github.com/github/rest-api-description \
  descriptions/api.github.com/api.github.com.2026-03-10.json "${1:-}" "${2:-61}"
