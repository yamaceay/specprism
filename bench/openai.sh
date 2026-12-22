#!/usr/bin/env bash
# specprism on consecutive commits of OpenAI's public OpenAPI spec (one commit per change).
#
#   bench/openai.sh [WORKDIR] [COMMITS]      (default: 151 commits; see bench/commits.sh)
exec "$(dirname "$0")/commits.sh" https://github.com/openai/openai-openapi openapi.json "$@"
