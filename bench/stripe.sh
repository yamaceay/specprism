#!/usr/bin/env bash
# Run specprism on consecutive versions of Stripe's public OpenAPI spec.
#
#   bench/stripe.sh [WORKDIR] [VERSIONS]
#
# WORKDIR   where to clone and write results (default: a new temporary directory)
# VERSIONS  how many of the latest versions to compare (default: 11)
# SPECPRISM the command to run (default: specprism)
# UNTIL     the last commit to use (default: HEAD), so the selection does not move
#
# Prints one line per pair (findings by severity, time) and writes each pair's
# JSON and Markdown report to WORKDIR/out.
set -euo pipefail

work=${1:-$(mktemp -d)}
count=${2:-11}
specprism=${SPECPRISM:-specprism}
until=${UNTIL:-HEAD}
file=latest/openapi.spec3.json

mkdir -p "$work/specs" "$work/out"
if [ ! -d "$work/repo" ]; then
  git clone -q --filter=blob:none --no-checkout https://github.com/stripe/openapi "$work/repo"
fi

# One spec per version name (the last commit wins when a version was published twice).
git -C "$work/repo" log --format='%h %s' "$until" -- "$file" | awk '{print $1, $NF}' | head -n $((count * 2)) |
  while read -r commit version; do
    [ -f "$work/specs/$version.json" ] || git -C "$work/repo" show "$commit:$file" > "$work/specs/$version.json"
  done
versions=$(ls "$work/specs" | sort | tail -n "$count")

printf '%-44s %8s %8s %8s %6s\n' pair breaking warning info time
prev=
for v in $versions; do
  if [ -n "$prev" ]; then
    pair="${prev%.json}__${v%.json}"
    start=$(date +%s)
    "$specprism" check "$work/specs/$prev" "$work/specs/$v" -f json -o "$work/out/$pair.json" > /dev/null || true
    secs=$(( $(date +%s) - start ))
    "$specprism" check "$work/specs/$prev" "$work/specs/$v" -f md -o "$work/out/$pair.md" > /dev/null || true
    python3 - "$work/out/$pair.json" "$pair" "$secs" <<'PY'
import json, sys
s = json.load(open(sys.argv[1]))["summary"]
n = {k: v["unexplained"] + v["explained"] for k, v in s.items()}
print(f"{sys.argv[2]:44} {n['breaking']:8} {n['warning']:8} {n['info']:8} {sys.argv[3]:>5}s")
PY
  fi
  prev=$v
done
echo "reports: $work/out"
