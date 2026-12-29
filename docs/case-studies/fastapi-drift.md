# Case study: drift in FastAPI projects

FastAPI writes an OpenAPI spec from the code, and many projects commit that
spec so that clients, generated types and reviewers can read it. Does the
committed file match the code? We took four public projects that commit
their spec next to a script that exports it, ran that script at each of
their last 40 commits that touched the API, and compared the result with
the spec committed at the same commit, using the drift checks
`specprism init --fastapi --spec` writes (specprism at commit
[`8f4974d`](https://github.com/yamaceay/specprism/commit/8f4974d)).

## Results

| project | commits | measured | drift | guard in CI |
|---|---:|---:|---:|---|
| [scaleapi/scale-agentex](https://github.com/scaleapi/scale-agentex), July–Nov 2026 | 40 | 40 | 0 | export, then `git diff --exit-code` |
| [vintasoftware/nextjs-fastapi-template](https://github.com/vintasoftware/nextjs-fastapi-template), Dec 2024–Aug 2025 | 36 | 27 | 0 | pre-commit hook, also run in CI, regenerates the spec |
| [Meeting-BaaS/speaking-meeting-bot](https://github.com/Meeting-BaaS/speaking-meeting-bot), July–Dec 2026 | 40 | 10 | 0 | snapshot test |
| [OpenGigantic/hachi](https://github.com/OpenGigantic/hachi), Dec 23–29 2026 | 40 | 39 | **18** | export, then regenerated TypeScript types must be unchanged |

Every project guards its spec, and three of the four matched their code on
every commit we could measure. Where specprism found no drift, the two files
were also byte for byte the same (the script compares the bytes of each
pair): in this sample, a byte-for-byte guard such as `git diff --exit-code`
would not have raised a false alarm either.

## The drift in hachi

[PR #1049](https://github.com/OpenGigantic/hachi/pull/1049) (merged as
`fa55a436`) added `scan_status`, an enum with a default, to the `FileMeta`
response model, and did not regenerate the spec. specprism reports it at
that merge:

```text
- ❌ **drift** `impl:schemas/FileMeta/properties/scan_status` · no counterpart
  <sub>drift check: fastapi-schemas</sub>
```

The committed spec lacked the field for the next 26 merges to `main`, over
two days, until a CI fix,
[PR #1093](https://github.com/OpenGigantic/hachi/pull/1093) (merged as
`aa39ba87`), regenerated it. 18 of those merges are among the commits we
measured; the other 21 measured hachi commits, before #1049 and from #1093
on, had no drift. hachi's own guard caught it too: its "Verify generated API
artifacts are current" step failed from that first merge on. But the job it
runs in was already failing on a type error before that merge, so its
status did not change, and it stayed red until the fix.

The lesson is about where a drift check sits rather than which tool runs it:
a guard inside a job that is already red is no guard. A drift check of its
own, required to pass, keeps the signal apart from unrelated failures and
names the field. `specprism check --export` is that check (see
[CI](../ci.md)); with `--base` it also reports what the branch changes.

## Not measured

- **Commits without a spec** (9 template, 26 meeting-bot commits): before
  the project started committing one.
- **Installs that failed** (4 meeting-bot commits from July to October 2026):
  their lock file pins grpcio-tools 1.30, which does not build on Python
  3.12, the version the study uses.
- **An export that failed** (1 hachi commit): it imports
  `hachi.gateway.routes.jarvis`, a module not in the repository, so that
  commit's code could not have run either.
- **Two projects left out:** google/turbinia, whose export imports dfVFS,
  which only its Docker image installs, from system packages; and
  NVIDIA's nemo-helix, whose export needs the whole platform installed.

Four projects that already guard their spec are a small, favourable sample:
projects with no guard were not studied, because without an export script
there is no agreed way to produce the spec. The study shows what drift looks
like when it gets through, not how often it does.

## Method

`bench/fastapi_drift.sh WORKDIR` reproduces these numbers. It pins each
project's last commit, so the selection does not move as the projects do:
the 40 latest first-parent commits up to that one that touch the API code or
the spec. Each project's code runs in a Docker container from
`ghcr.io/astral-sh/uv:python3.12-bookworm`, pinned by digest in the script
(linux/amd64, Python 3.12), with a uv cache of its own so no project reads
another's files. On Apple Silicon these containers run under emulation, and
slowly. The container checks out each commit, installs the dependencies from
that commit's own lock file (`uv.lock` or `poetry.lock`) and runs the
project's own export. Installing the versions locked at the time matters:
newer FastAPI and Pydantic versions write file uploads as `format: binary`, and a first
run that installed the latest versions reported drift in hachi on every
commit. On the host, each commit gets the files `specprism init --fastapi
--spec` writes, and `specprism check --export` compares the committed spec
with the export. `WORKDIR/results.json` lists every commit with its status,
findings and whether the two files are byte for byte the same. To use the
same specprism:

```bash
uv venv sp && uv pip install --python sp/bin/python "specprism @ git+https://github.com/yamaceay/specprism@8f4974d"
SPECPRISM=sp/bin/specprism bench/fastapi_drift.sh WORKDIR
```
