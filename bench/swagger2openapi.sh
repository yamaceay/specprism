#!/usr/bin/env bash
# Compare how specprism reads Swagger 2.0 with swagger2openapi's conversion of it.
#
#   bench/swagger2openapi.sh [WORKDIR] [JOBS]
#
# WORKDIR   where to clone APIs.guru and write results (default: a new temporary directory)
# JOBS      parallel checks (default: the number of CPUs)
# SPECPRISM the command to run (default: specprism)
#
# Takes the 500 Swagger 2.0 specs in bench/swagger2openapi.sample.txt, drawn at
# random from the 2,168 in APIs.guru at the pinned commit below, converts each
# with swagger2openapi in a Docker container (third-party code: no files from
# this machine besides the specs, read-only, and the output directory), and
# checks the original (base) against the conversion (head) with `specprism
# check`.  If specprism reads 2.0 the way the converter converts it, the check
# finds nothing.  Two columns: the default project, and the same with the
# `drop_ref_siblings` canonicalization switch on everywhere.  The `swagger`
# and `openapi` attrs of the `api` node always differ and are not counted.
# Prints both columns and the most common findings that are not info;
# WORKDIR/results.json holds every spec.  Not run in CI: see CONTRIBUTING.md.
set -euo pipefail

work=${1:-$(mktemp -d)}
jobs=${2:-$(getconf _NPROCESSORS_ONLN)}
specprism=${SPECPRISM:-specprism}
commit=f04b8d0        # APIs.guru, 2026-04-20
# Pinned by digest; the converter and its YAML parser are pinned by version.
image=node:22-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e
packages="swagger2openapi@7.0.8 yaml@2.9.1"
sample=$(cd "$(dirname "$0")" && pwd)/swagger2openapi.sample.txt

mkdir -p "$work/specs" "$work/out"
repo=$work/openapi-directory
[ -d "$repo" ] || git clone -q --filter=blob:none --no-checkout https://github.com/APIs-guru/openapi-directory "$repo"
while read -r path; do
  f=$work/specs/$(tr / _ <<< "$path")
  [ -f "$f" ] || git -C "$repo" show "$commit:$path" > "$f"
done < "$sample"

docker run --rm -i -v "$work/specs:/specs:ro" -v "$work/out:/out" "$image" sh -c "
  cd /tmp && npm install -q --no-audit --no-fund $packages >/dev/null 2>&1 && node - /specs /out" <<'JS'
const s2o = require('/tmp/node_modules/swagger2openapi'), yaml = require('/tmp/node_modules/yaml');
const fs = require('fs'), [dir, out] = process.argv.slice(2);
(async () => {
  let ok = 0, failed = 0;
  for (const name of fs.readdirSync(dir).sort()) {
    try {
      const r = await s2o.convertObj(yaml.parse(fs.readFileSync(`${dir}/${name}`, 'utf8')),
                                     {patch: true, warnOnly: true, resolveInternal: false});
      fs.writeFileSync(`${out}/${name}.json`, JSON.stringify(r.openapi)); ok++;
    } catch (e) { failed++; console.error(name, e.message); }
  }
  console.error(`converted ${ok}, failed ${failed}`);
})();
JS

python3 - "$work" "$jobs" "$specprism" <<'PY'
import json, shutil, subprocess, sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

work, jobs, specprism = Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
COLUMNS = {
    "default": "version: 1\nsources:\n  - {namespace: api, extractor: openapi, path: spec.yaml}\n",
    "drop_ref_siblings": "version: 1\nsources:\n  - namespace: api\n    extractor: openapi\n"
                         "    path: spec.yaml\n    rules:\n      - {match: \"**\", drop_ref_siblings: true}\n",
}
for column, config in COLUMNS.items():
    (work / "config" / column).mkdir(parents=True, exist_ok=True)
    (work / "config" / column / "specprism.yaml").write_text(config)


def check(spec: Path) -> dict:
    row, converted = {"spec": spec.name}, work / "out" / f"{spec.name}.json"
    if not converted.exists():
        return row | {"status": "not converted"}
    pair = work / "pairs" / spec.name
    for side, source in (("a", spec), ("b", converted)):
        (pair / side).mkdir(parents=True, exist_ok=True)
        shutil.copy(source, pair / side / "spec.yaml")
    for column in COLUMNS:
        run = subprocess.run([specprism, "check", "-c", str(work / "config" / column / "specprism.yaml"),
                              "--base", str(pair / "a"), "--head", str(pair / "b"), "-f", "json"],
                             capture_output=True, text=True, timeout=600)
        if run.returncode == 2:
            row[column] = {"error": run.stderr.strip().splitlines()[-1:]}
            continue
        row[column] = [{k: f.get(k) for k in ("severity", "op", "kind", "attr", "selector")}
                       for f in json.loads(run.stdout)["findings"]
                       if not (f["selector"] == "api" and f.get("attr") in ("swagger", "openapi"))]
    return row


with ThreadPoolExecutor(jobs) as pool:
    rows = list(pool.map(check, sorted((work / "specs").iterdir())))
(work / "results.json").write_text(json.dumps(rows, indent=1))

print(f"{len(rows)} specs, {sum('status' in r for r in rows)} not converted")
for column in COLUMNS:
    ok = [r[column] for r in rows if isinstance(r.get(column), list)]
    errors = sum(isinstance(r.get(column), dict) for r in rows)
    severity = Counter(f["severity"] for fs in ok for f in fs)
    print(f"\n== {column}: {len(ok)} checked, {errors} errors")
    print(f"  no breaking finding            {sum(not any(f['severity'] == 'breaking' for f in fs) for fs in ok)}")
    print(f"  no breaking finding or warning {sum(all(f['severity'] == 'info' for f in fs) for fs in ok)}")
    print(f"  no finding at all              {sum(not fs for fs in ok)}")
    print(f"  findings: {severity['breaking']} breaking, {severity['warning']} warning, {severity['info']} info")
    kinds = Counter((f["severity"], f["op"], f["kind"], f["attr"]) for fs in ok for f in fs if f["severity"] != "info")
    for (sev, op, kind, attr), n in kinds.most_common(8):
        print(f"  {n:5}  {sev} {op} {kind}{' ' + attr if attr else ''}")
PY
