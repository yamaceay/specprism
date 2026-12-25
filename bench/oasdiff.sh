#!/usr/bin/env bash
# Compare specprism with oasdiff on the pairs a benchmark already checked.
#
#   bench/oasdiff.sh WORKDIR
#
# WORKDIR  a work directory left by bench/stripe.sh, bench/openai.sh or
#          bench/github.sh (specs in WORKDIR/specs, specprism's reports in
#          WORKDIR/out/<a>__<b>.json)
# OASDIFF  the command to run (default: oasdiff; https://github.com/oasdiff/oasdiff)
#
# Runs `oasdiff breaking` on each pair and prints both tools' verdicts: would
# a CI gate fail (specprism: an unexplained breaking finding; oasdiff: an
# error), and how many findings each reports.  oasdiff reports a change once
# per endpoint it reaches and specprism once where it is made, so compare the
# verdicts, and read the findings, rather than comparing the counts.  oasdiff's
# reports go to WORKDIR/oasdiff.  Not run in CI: see CONTRIBUTING.md.
set -euo pipefail

work=${1:?usage: bench/oasdiff.sh WORKDIR}
oasdiff=${OASDIFF:-oasdiff}
mkdir -p "$work/oasdiff"
"$oasdiff" --version

python3 - "$work" "$oasdiff" <<'PY'
import json, subprocess, sys, time
from pathlib import Path

work, oasdiff = Path(sys.argv[1]), sys.argv[2]
specs = {p.stem: p for p in (work / "specs").iterdir()}
pairs = sorted((work / "out").glob("*__*.json"), key=lambda p: p.stat().st_mtime)

print(f"{'pair':44} {'specprism':>18} {'oasdiff':>24}")
print(f"{'':44} {'gate breaking warn':>18} {'gate  error  warn  msgs':>24}")
fails = {"specprism": 0, "oasdiff": 0}
for report in pairs:
    a, b = report.stem.split("__")
    n = json.loads(report.read_text())["summary"]
    sp = {k: v["unexplained"] + v["explained"] for k, v in n.items()}
    out = work / "oasdiff" / report.name
    start = time.monotonic()
    p = subprocess.run([oasdiff, "breaking", str(specs[a]), str(specs[b]), "-f", "json"],
                       capture_output=True, text=True)
    secs = time.monotonic() - start
    found = json.loads(p.stdout or "[]") if p.returncode == 0 else None
    if found is None:
        print(f"{report.stem[:44]:44} oasdiff failed: {p.stderr.strip()[:80]}")
        continue
    out.write_text(json.dumps(found, indent=1))
    errors = [f for f in found if f["level"] == 3]
    warns = [f for f in found if f["level"] == 2]
    msgs = len({(f["id"], f["text"]) for f in errors})
    gate = {"specprism": sp["breaking"] > 0, "oasdiff": bool(errors)}
    for tool, failed in gate.items():
        fails[tool] += failed
    mark = lambda failed: "FAIL" if failed else "ok"
    print(f"{report.stem[:44]:44} {mark(gate['specprism']):>4} {sp['breaking']:8} {sp['warning']:5}"
          f"   {mark(gate['oasdiff']):>4} {len(errors):6} {len(warns):5} {msgs:5}  ({secs:.1f}s)")
print(f"\npairs where the gate fails: specprism {fails['specprism']}, oasdiff {fails['oasdiff']}, "
      f"of {len(pairs)}")
PY
