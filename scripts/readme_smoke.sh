#!/usr/bin/env bash
# Run the README's quick start as a reader would, against a built wheel.
#
#   scripts/readme_smoke.sh WHEEL
#
# Takes every `uvx specprism ...` line of the README's "Quick start" section as
# written, and runs it with `uvx --from WHEEL` in a new git repository: a small
# FastAPI app in its own activated venv, its exported spec committed as
# openapi.yaml on origin/main, and one planted change (a query parameter made
# required).  Each line must exit 0 or 1 (2 is an error, such as an export that
# cannot import the app).  The FastAPI check runs twice, as the README says:
# before the files `init` writes are on origin/main it must warn and report the
# planted change as drift only; after they are pushed (the merge), it must
# also report it as a breaking change.  Lines that need another framework's build (Gradle) are skipped,
# and said so.  Needs uv and the network (uvx installs the wheel's
# dependencies, the venv installs FastAPI).  CI runs it on every pull request.
set -euo pipefail

wheel=$(cd "$(dirname "${1:?usage: scripts/readme_smoke.sh WHEEL}")" && pwd)/$(basename "$1")
readme=$(cd "$(dirname "$0")/.." && pwd)/README.md
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# The README lines, continuations joined.
lines=$(python3 - "$readme" <<'PY'
import re, sys
text = open(sys.argv[1], encoding="utf-8").read()
section = text.split("\n## Quick start\n", 1)[1].split("\n## ", 1)[0]
for block in re.findall(r"```bash\n(.*?)```", section, re.S):
    for line in block.replace("\\\n", " ").splitlines():
        if line.startswith("uvx specprism "):
            print(line)
PY
)
[[ -n "$lines" ]] || { echo "no 'uvx specprism' lines in the README's Quick start" >&2; exit 1; }

uvx() {   # the README's uvx, with specprism from the wheel (refreshed: it may share a cached version)
  if [[ "$1" == specprism ]]; then shift; command uvx -q --refresh-package specprism --from "$wheel" specprism "$@"
  else command uvx "$@"; fi
}

# The reader's repository: a FastAPI app, its spec committed on main, pushed to origin.
cd "$work" && git init -q -b main repo && cd repo
git config user.email smoke@example.invalid && git config user.name smoke
mkdir app && touch app/__init__.py
printf 'from fastapi import FastAPI\n\napp = FastAPI()\n\n\n@app.get("/pets")\ndef pets(limit: int = 10) -> list[str]:\n    return []\n' > app/main.py
printf '.venv/\nbuild/\n' > .gitignore
uv venv -q .venv && uv pip install -q --python .venv/bin/python fastapi
export VIRTUAL_ENV=$PWD/.venv PATH=$PWD/.venv/bin:$PATH
python -c 'import json; from app.main import app; print(json.dumps(app.openapi(), indent=1))' > openapi.yaml
git add -A && git commit -q -m "the app and its spec"
git init -q --bare ../origin.git && git remote add origin ../origin.git && git push -q origin main && git fetch -q origin
sed -i.bak 's/limit: int = 10/limit: int/' app/main.py && rm app/main.py.bak   # the planted change

failed=0 fastapi=
step() {   # run a README line; fail on exit 2 or more
  echo "\$ $1"
  set +e; out=$(eval "$1" 2>&1); code=$?; set -e
  echo "  exit $code"
  if (( code > 1 )); then echo "$out" | tail -5 | sed 's/^/  /'; failed=1; fi
}
expect() {   # expect PATTERN in the last output, or say what was missing
  grep -qE "$1" <<< "$out" || { echo "  expected /$1/ in:"; echo "$out" | tail -8 | sed 's/^/    /'; failed=1; }
}
while IFS= read -r line; do
  if [[ "$line" == *gradlew* ]]; then echo "skipped (needs a Gradle project): $line"; continue; fi
  step "$line"
  if [[ "$line" == *"--export \"python scripts/export_openapi.py\""* ]]; then
    fastapi=$line
    expect "origin/main has no specprism.yaml yet: checking drift only"   # the PR that adds the setup
    expect 'drift\*\* `impl:endpoints/GET ~1pets/parameters/query/limit`'
  fi
done <<< "$lines"

if [[ -z "$fastapi" ]]; then
  echo "the README has no FastAPI check (--export \"python scripts/export_openapi.py\")"; failed=1
else
  git add specprism.yaml scripts knowhow && git commit -q -m "the specprism setup" && git push -q origin HEAD:main
  git fetch -q origin && echo "(the files init wrote are merged to main)"
  step "$fastapi"
  expect 'modified\*\* `impl:endpoints/GET ~1pets/parameters/query/limit`'          # breaking, vs main
  expect 'drift\*\* `impl:endpoints/GET ~1pets/parameters/query/limit`'
  grep -q "checking drift only" <<< "$out" && { echo "  still checking drift only after the merge"; failed=1; }
fi
(( failed == 0 )) && echo "README quick start: ok"
exit $failed
