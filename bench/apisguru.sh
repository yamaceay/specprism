#!/usr/bin/env bash
# Run specprism on every spec in the APIs.guru directory (OpenAPI 3 and Swagger 2.0).
#
#   bench/apisguru.sh [WORKDIR] [JOBS]
#
# WORKDIR   where to clone (about 800 MB) and write results (default: a new temporary directory)
# JOBS      parallel runs (default: the number of CPUs)
# SPECPRISM the command to run (default: specprism)
#
# Each spec is diffed against itself, which must load and find nothing; then
# consecutive versions of the same API (adyen.com/AccountService/4 -> 5) go
# through `check`.  Each run has 120 s.  Prints the success rates, the
# slowest specs and the failures grouped by message; WORKDIR/results.json
# holds every run.  Rates are given per format; a pair from a Swagger 2.0
# version to an OpenAPI 3 one is a migration.  The specs are those of
# APIs.guru at a pinned commit (the snapshot the case study names): an
# existing clone in WORKDIR is moved to it.  Not run in CI: see
# CONTRIBUTING.md.
set -euo pipefail

work=${1:-$(mktemp -d)}
jobs=${2:-$(getconf _NPROCESSORS_ONLN)}
specprism=${SPECPRISM:-specprism}

commit=f04b8d0bcd39c52e1cf3ad7a5fe744709832ae49    # APIs.guru, 2026-04-20

mkdir -p "$work"
repo=$work/openapi-directory
[ -d "$repo" ] || git clone -q --filter=blob:none --no-checkout https://github.com/APIs-guru/openapi-directory "$repo"
git -C "$repo" cat-file -e "$commit^{commit}" 2>/dev/null || git -C "$repo" fetch -q origin "$commit"
git -C "$repo" -c advice.detachedHead=false checkout -q "$commit"

python3 - "$work" "$jobs" "$specprism" <<'PY'
import json, re, subprocess, sys, time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

work, jobs, specprism = Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
apis = work / "openapi-directory" / "APIs"
specs = sorted(p for name in ("openapi.yaml", "swagger.yaml") for p in apis.rglob(name))


def version_key(path: Path) -> list:
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", path.parent.name)]


by_api = defaultdict(list)
for s in specs:
    by_api[s.parent.parent].append(s)
pairs = []
for versions in by_api.values():
    ordered = sorted(versions, key=version_key)
    pairs += zip(ordered, ordered[1:])


def run(kind: str, args: list[Path]) -> dict:
    cmd = [specprism, "diff", "--exit-code", *map(str, args)] if kind == "self" else \
          [specprism, "check", *map(str, args), "-f", "json", "-o", "/dev/null"]
    start = time.monotonic()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        code, err = p.returncode, p.stderr
    except subprocess.TimeoutExpired:
        code, err = None, "timeout after 120 s"
    ok = code == 0 if kind == "self" else code in (0, 1)
    lines = [l for l in err.splitlines() if l.startswith("error:")] or err.strip().splitlines()[-1:]
    return {"kind": kind, "specs": [str(a.relative_to(apis)) for a in args], "ok": ok, "code": code,
            "seconds": round(time.monotonic() - start, 2), "error": "" if ok else (lines[0] if lines else "")}


with ThreadPoolExecutor(jobs) as pool:
    results = list(pool.map(lambda job: run(*job), [("self", [s, s]) for s in specs] +
                            [("pair", [a, b]) for a, b in pairs]))
(work / "results.json").write_text(json.dumps(results, indent=1))

def group(r: dict) -> str:
    kinds = sorted({Path(s).stem for s in r["specs"]})
    return "migration" if len(kinds) > 1 else kinds[0]


for kind, label in (("self", "specs that load and diff empty against themselves"),
                    ("pair", "version pairs that check")):
    for g in ("openapi", "swagger", "migration"):
        if rs := [r for r in results if r["kind"] == kind and group(r) == g]:
            ok = sum(r["ok"] for r in rs)
            print(f"{label} ({g}): {ok} / {len(rs)} ({100 * ok / len(rs):.1f}%)")
times = sorted(r["seconds"] for r in results if r["kind"] == "self")
print(f"self-diff time: median {times[len(times) // 2]} s, p95 {times[int(len(times) * .95)]} s, max {times[-1]} s")
for r in sorted(results, key=lambda r: -r["seconds"])[:5]:
    print(f"  {r['seconds']:7.1f} s  {r['kind']}  {r['specs'][-1]}")

failed = [r for r in results if not r["ok"]]
if failed:
    def shape(msg: str) -> str:            # the message without file names, numbers and quoted values
        msg = re.sub(r"\S+\.(yaml|json)(:\d+)*", "<file>", msg)
        return re.sub(r"'[^']*'|\"[^\"]*\"|\d+", "_", msg)[:110]
    print(f"\nfailures ({len(failed)}):")
    for msg, n in Counter(shape(r["error"]) for r in failed).most_common():
        example = next(r for r in failed if shape(r["error"]) == msg)
        print(f"{n:5}  {msg}\n       e.g. {example['specs'][-1]}")
PY
