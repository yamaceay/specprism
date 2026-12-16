#!/usr/bin/env bash
# Build the release files and check them; optionally upload them.
#
#   scripts/pypi.sh             build into dist/ and check
#   scripts/pypi.sh --test      ... then upload to TestPyPI
#   scripts/pypi.sh --publish   ... then upload to PyPI
#
# Checks: the version matches the tag being built (in CI), twine check --strict,
# no caches in the source package, and the installed wheel runs. Uploads use
# `uv publish`: set UV_PUBLISH_TOKEN to an API token for the project. PyPI
# releases normally come from the release workflow (scripts/tag.sh), which
# uploads without a token (trusted publishing).
set -euo pipefail
cd "$(dirname "$0")/.."

die() { echo "$*" >&2; exit 1; }
version=$(sed -n 's/^version = "\(.*\)"$/\1/p' pyproject.toml)
if [ "${GITHUB_REF_TYPE:-}" = tag ]; then
  [ "$GITHUB_REF_NAME" = "v$version" ] || die "tag $GITHUB_REF_NAME does not match version $version"
fi

rm -rf dist
uv build -q --no-sources
uvx -q twine check --strict dist/*
! tar -tzf dist/*.tar.gz | grep -E '/\.(hypothesis|pytest_cache|ruff_cache|venv)/' || die "caches in the source package"
got=$(uv run -q --isolated --no-project --with dist/*.whl specprism --version)
[ "$got" = "specprism $version" ] || die "the wheel says '$got', not 'specprism $version'"
echo "dist/ is ready: $(ls dist | tr '\n' ' ')"

case ${1:-} in
  "") ;;
  --test) uv publish --publish-url https://test.pypi.org/legacy/ dist/* ;;
  --publish) uv publish dist/* ;;
  *) die "unknown option: $1" ;;
esac
