#!/usr/bin/env bash
# Run specprism on consecutive commits of one OpenAPI file in a public git repository.
#
#   bench/commits.sh REPO FILE [WORKDIR] [COMMITS]
#
# REPO      the repository URL;  FILE  the spec's path in it (.json or .yaml)
# WORKDIR   where to clone and write results (default: a new temporary directory)
# COMMITS   how many of the latest commits that touched FILE (default: 151)
# SPECPRISM the command to run (default: specprism)
# UNTIL     the last commit to use (default: HEAD), so the selection does not move
#
# Each line shows a commit's subject next to its findings by severity, which
# suits APIs that make one commit per change (bench/openai.sh) or promise no
# breaking change within a file (bench/github.sh).  Each pair's JSON report goes
# to WORKDIR/out.  Not run in CI: see docs/contributing.md.
set -euo pipefail

repo=${1:?usage: bench/commits.sh REPO FILE [WORKDIR] [COMMITS]}
file=${2:?usage: bench/commits.sh REPO FILE [WORKDIR] [COMMITS]}
work=${3:-$(mktemp -d)}
count=${4:-151}
specprism=${SPECPRISM:-specprism}
until=${UNTIL:-HEAD}
ext=${file##*.}

mkdir -p "$work/specs" "$work/out"
if [ ! -d "$work/repo" ]; then
  git clone -q --filter=blob:none --no-checkout "$repo" "$work/repo"
fi

commits=$(git -C "$work/repo" log --format=%h -n "$count" "$until" -- "$file" | awk '{a[NR]=$0} END {for (i=NR; i>0; i--) print a[i]}')
for c in $commits; do
  [ -f "$work/specs/$c.$ext" ] || git -C "$work/repo" show "$c:$file" > "$work/specs/$c.$ext"
done

printf '%-8s %8s %8s %8s %6s  %s\n' commit breaking warning info time subject
prev=
for c in $commits; do
  if [ -n "$prev" ]; then
    start=$(date +%s)
    "$specprism" check "$work/specs/$prev.$ext" "$work/specs/$c.$ext" -f json -o "$work/out/${prev}__$c.json" > /dev/null 2>&1 || true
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
