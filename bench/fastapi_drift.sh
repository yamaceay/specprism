#!/usr/bin/env bash
# Measure drift between the OpenAPI spec that FastAPI projects commit and the
# one their code produces, over their history.
#
#   bench/fastapi_drift.sh [WORKDIR] [COMMITS] [REPO...]
#
# WORKDIR   where to clone and write results (default: a new temporary directory)
# COMMITS   commits per repo, the latest up to the pinned one that change the spec
#           or the API code (default: 40, as in the case study)
# REPO      only these repos from the table below (default: all)
# SPECPRISM the command to run (default: specprism)
#
# Each project's own export command runs in a Docker container: the code is
# third-party, so it gets a fresh checkout of each commit, its dependencies
# installed from the network, and no files from this machine besides the
# read-only clone, the output directory and a uv cache of its own.  Containers
# run as linux/amd64, like CI runners: some locked packages have no wheels for
# other platforms (on Apple Silicon they run under emulation, and slowly).
# Then, on this machine, `specprism init --fastapi --spec` sets up each
# commit's results as a user would, and `specprism check --export` compares
# the committed spec (api) with the export (impl).  Prints per repo how many
# commits drift and what kind of drift it is; WORKDIR/results.json holds
# every commit.  Not run in CI: see CONTRIBUTING.md.
set -euo pipefail

work=${1:-$(mktemp -d)}
commits=${2:-40}
shift $(( $# > 2 ? 2 : $# ))
specprism=${SPECPRISM:-specprism}
# Pinned by digest, so uv and Python do not change under the script.
image=ghcr.io/astral-sh/uv:python3.12-bookworm@sha256:85d4cb1afa769a7338e095b927bee941cf5ec92266c7424b3f6c0f2748567248

# name | clone url | last commit | committed spec | paths whose commits count | install | export (writes $OUT)
# Fields are split on "|", so commands use no pipes (nor ||).
# Installs use the commit's own lock file (uvlock / poetrylock DIR EDITABLE, defined in the
# container; EDITABLE "-" installs no project), so the export runs with the versions the
# project had then: a newer FastAPI or Pydantic writes some schemas differently.
REPOS=(
  "speaking-meeting-bot|https://github.com/Meeting-BaaS/speaking-meeting-bot|ee20807b08fd8733ae72e0c10f1d27d4382ce4e7|openapi.json|app core config openapi.json|poetrylock . .|python scripts/export_openapi.py && cp openapi.json \$OUT"
  "scale-agentex|https://github.com/scaleapi/scale-agentex|703c6a2a0a6713c8dc022590db506dd278a428fe|agentex/openapi.yaml|agentex/src agentex/openapi.yaml|uvlock . agentex|cd agentex && python scripts/generate_openapi_spec.py -o \$OUT"
  "hachi|https://github.com/OpenGigantic/hachi|aa39ba87798e407c0c69fc3ceb80fed37f7244d2|openapi/hachi-openapi.json|src/hachi/gateway openapi/hachi-openapi.json|uvlock . .|HOME=/tmp/home hachi gateway-openapi --output \$OUT"
  'nextjs-fastapi-template|https://github.com/vintasoftware/nextjs-fastapi-template|a61016a20a61cbe1aef4d0f40a223bc30975dd74|nextjs-frontend/openapi.json|fastapi_backend fastapi-backend nextjs-frontend/openapi.json|b=fastapi_backend; [[ -d fastapi-backend ]] && b=fastapi-backend; if [[ -f $b/uv.lock ]]; then uvlock $b -; else poetrylock $b -; fi|b=fastapi_backend; [[ -d fastapi-backend ]] && b=fastapi-backend; cd $b && cp .env.example .env 2>/dev/null; rm -f ../nextjs-frontend/openapi.json; m=app.commands; [[ -d commands ]] && m=commands; DATABASE_URL=postgresql+asyncpg://u:p@localhost/db ACCESS_SECRET_KEY=x RESET_PASSWORD_SECRET_KEY=x VERIFICATION_SECRET_KEY=x TEST_DATABASE_URL=postgresql+asyncpg://u:p@localhost/test ALGORITHM=HS256 OPENAPI_OUTPUT_FILE=$OUT python -m $m.generate_openapi_schema; if [[ ! -s $OUT ]]; then cp ../nextjs-frontend/openapi.json $OUT; fi'
)
# Not included: google/turbinia, whose export imports dfVFS, which its Docker image installs
# from system packages rather than from a lock file.

mkdir -p "$work/repos" "$work/out"
for row in "${REPOS[@]}"; do
  IFS='|' read -r name url until spec paths install export <<< "$row"
  if [[ $# -gt 0 && ! " $* " =~ " $name " ]]; then continue; fi
  repo="$work/repos/$name" out="$work/out/$name"
  [[ -d "$repo" ]] || git clone -q "$url" "$repo"
  # shellcheck disable=SC2086
  git -C "$repo" log --first-parent --format=%H -n "$commits" "$until" -- $paths > "$work/$name.commits"
  mkdir -p "$out"
  echo "== $name: $(wc -l < "$work/$name.commits" | tr -d ' ') commits" >&2
  docker run --rm --platform linux/amd64 -v "$repo:/src:ro" -v "$out:/out" -v "specprism-drift-uv-$name:/root/.cache/uv" \
    -v "$work/$name.commits:/commits:ro" -e SPEC="$spec" -e INSTALL="$install" -e EXPORT="$export" \
    "$image" bash -c '
      reqs() {       # an old sdist may need setuptools (with pkg_resources, gone in 81) to build
        uv pip install -q -r /tmp/req.txt ||
          { uv pip install -q "setuptools<81" wheel && uv pip install -q --no-build-isolation -r /tmp/req.txt; }
      }
      uvlock() {
        (cd "$1" && uv export -q --frozen --no-hashes --all-packages --no-emit-workspace --all-extras --all-groups \
          --format requirements-txt -o /tmp/req.txt) && reqs &&
          { [[ "$2" == - ]] || uv pip install -q --no-deps -e "$2"; }
      }
      poetrylock() {
        (cd "$1" && uvx -q --from "poetry>=2" --with poetry-plugin-export poetry export -q --without-hashes \
          --all-extras --all-groups -f requirements.txt -o /tmp/req.txt) && reqs &&
          { [[ "$2" == - ]] || uv pip install -q --no-deps -e "$2"; }
      }
      git config --global --add safe.directory "*"
      git clone -q /src /w && cd /w
      while read -r sha; do
        d=/out/$sha; mkdir -p "$d"; ext=${SPEC##*.}
        git checkout -qf "$sha" && git clean -qfdx
        git show "$sha:$SPEC" > "$d/committed.$ext" 2>/dev/null || { echo nospec > "$d/status"; continue; }
        rm -rf /venv && uv venv -q /venv && export VIRTUAL_ENV=/venv PATH=/venv/bin:$PATH
        if ! (eval "$INSTALL") > "$d/install.log" 2>&1; then echo install > "$d/status"; continue; fi
        if ! (export OUT="$d/exported.$ext"; eval "$EXPORT") > "$d/export.log" 2>&1 || [[ ! -s "$d/exported.$ext" ]]; then
          echo export > "$d/status"; continue
        fi
        echo ok > "$d/status"
      done < /commits' >&2
done

python3 -I - "$work" "$specprism" <<'PY'
import json, subprocess, sys
from collections import Counter
from pathlib import Path

work, specprism = Path(sys.argv[1]), sys.argv[2]
results = []
for out in sorted((work / "out").iterdir()):
    order = (work / f"{out.name}.commits").read_text().split()
    for i, sha in enumerate(order):
        d = out / sha
        status = (d / "status").read_text().strip() if (d / "status").exists() else "missing"
        row = {"repo": out.name, "commit": sha, "age": i, "status": status}
        if status == "ok":
            ext = next(d.glob("committed.*")).suffix
            subprocess.run([specprism, "init", "--fastapi", "app:app", "--spec", f"committed{ext}", "--force"],
                           cwd=d, capture_output=True, check=True)
            conf = d / "specprism.yaml"     # a YAML export goes in a .yaml file, as a user would set it up
            conf.write_text(conf.read_text().replace("build/openapi.json", f"build/openapi{ext}"))
            export = f"mkdir -p build && cp exported{ext} build/openapi{ext}"   # the container ran the real one
            run = subprocess.run([specprism, "check", "-f", "json", "--export", export],
                                 cwd=d, capture_output=True, text=True)
            if run.returncode == 2:
                row |= {"status": "error", "error": run.stderr.strip().splitlines()[-1:]}
            else:
                found = [f for f in json.loads(run.stdout)["findings"] if f.get("drift")]
                row["drift"] = [{"selector": f["selector"], "op": f["op"], "attr": f.get("attr")} for f in found]
                same = subprocess.run([specprism, "diff", "--exit-code", f"committed{ext}", f"exported{ext}"],
                                      cwd=d, capture_output=True)
                row["identical"] = same.returncode == 0      # the same API, as specprism reads it
                row["bytes"] = (d / f"committed{ext}").read_bytes() == (d / f"exported{ext}").read_bytes()
        results.append(row)
(work / "results.json").write_text(json.dumps(results, indent=1))


def kind(f: dict) -> str:
    sel = f["selector"].split(":", 1)[1]
    where = ("parameter" if "/parameters/" in sel else "status code" if "/responses/" in sel
             else "endpoint" if sel.startswith("endpoints/") else "schema")
    return f"{where} {'differs: ' + f['attr'] if f['op'] == 'modified' else 'on one side only'}"


for repo in sorted({r["repo"] for r in results}):
    rows = [r for r in results if r["repo"] == repo]
    ok = [r for r in rows if "drift" in r]
    drifting = [r for r in ok if r["drift"]]
    print(f"\n{repo}: {len(rows)} commits, {len(ok)} exported, {len(drifting)} with drift, "
          f"{sum(not r['identical'] for r in ok)} not identical, "
          f"{sum(not r['bytes'] and not r['drift'] for r in ok)} without drift but not byte for byte the same")
    for status, n in Counter(r["status"] for r in rows if "drift" not in r).items():
        print(f"  not measured ({status}): {n}")
    for k, n in Counter(kind(f) for r in drifting for f in r["drift"]).most_common(8):
        print(f"  {n:5}  {k}")
PY
