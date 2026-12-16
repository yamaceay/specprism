#!/usr/bin/env bash
# Run specprism on consecutive commits of OpenAI's public OpenAPI spec.
#
#   bench/openai.sh [WORKDIR] [COMMITS]
#
# WORKDIR   where to clone and write results (default: a new temporary directory)
# COMMITS   how many of the latest commits that touched the spec (default: 151)
# SPECPRISM the command to run (default: specprism)
#
# OpenAI makes one commit per change, with a message that says what it does,
# so each line shows the commit's subject next to its findings by severity.
# Each pair's JSON report goes to WORKDIR/out.  Not run in CI: see
# docs/contributing.md.
set -euo pipefail

work=${1:-$(mktemp -d)}
count=${2:-151}
specprism=${SPECPRISM:-specprism}
file=openapi.json

mkdir -p "$work/specs" "$work/out"
if [ ! -d "$work/repo" ]; then
  git clone -q --filter=blob:none --no-checkout https://github.com/openai/openai-openapi "$work/repo"
fi

commits=$(git -C "$work/repo" log --format=%h -n "$count" -- "$file" | awk '{a[NR]=$0} END {for (i=NR; i>0; i--) print a[i]}')
for c in $commits; do
  [ -f "$work/specs/$c.json" ] || git -C "$work/repo" show "$c:$file" > "$work/specs/$c.json"
done

printf '%-8s %8s %8s %8s %6s  %s\n' commit breaking warning info time subject
prev=
for c in $commits; do
  if [ -n "$prev" ]; then
    start=$(date +%s)
    "$specprism" check "$work/specs/$prev.json" "$work/specs/$c.json" -f json -o "$work/out/${prev}__$c.json" > /dev/null 2>&1 || true
    secs=$(( $(date +%s) - start ))
    subject=$(git -C "$work/repo" log -1 --format=%s "$c")
    python3 - "$work/out/${prev}__$c.json" "$c" "$secs" "$subject" <<'PY'
import json, sys
s = json.load(open(sys.argv[1]))["summary"]
n = {k: v["unexplained"] + v["explained"] for k, v in s.items()}
print(f"{sys.argv[2]:8} {n['breaking']:8} {n['warning']:8} {n['info']:8} {sys.argv[3]:>5}s  {sys.argv[4][:70]}")
PY
  fi
  prev=$c
done
echo "reports: $work/out"
