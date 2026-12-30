# specprism

**Know what changed in your API and code, why, and whether it may ship.**

specprism reads your API specs (OpenAPI, Swagger 2.0) and your code into one
tree, compares two versions of it, lets your team record *why* things
changed, and fails CI only on breaking changes nobody has explained. It also
checks that the spec and the code agree with each other.

```
openapi.yaml, src/**/*.py ─▶ one tree ─▶ changes ─▶ explained by know-how? ─▶ how severe? ─▶ ✅ / ❌ + report
```

**What it reads today**

| source | how |
|---|---|
| OpenAPI 3.0 / 3.1, Swagger 2.0 | every path, operation, parameter, schema and `$ref`; Swagger 2.0 is read as its OpenAPI 3.0 equivalent |
| code in any framework | through the OpenAPI document the framework exports: FastAPI, Django, Litestar, Spring, ASP.NET Core, NestJS, Go's swag, Rust's utoipa ([Any framework](frameworks.md)) |
| Python | statically (never imported), driven by rules; built-in presets for Pydantic, dataclasses and Typer |
| JSON Schema | a schema or a bundle with `$defs`, such as the export of Pydantic, msgspec or marshmallow models |
| a tree file | written by your own script, in any language (the format `specprism extract` writes) |

Code in other languages is read through its framework's export, which knows
the code better than any parser of it would. For code that no export or rule
describes, write the tree yourself or ship a plugin: see
[Writing a reader](architecture.md#writing-a-reader).

## Tried on Stripe, OpenAI, GitHub and APIs.guru

On eleven monthly versions of Stripe's 5 MB OpenAPI spec, specprism flags
every breaking change Stripe documents for its 2026-09-30 release that the
spec shows (new response enum values are warnings unless you ask otherwise),
and its breaking findings in the "additive" monthly versions are all removed
fields ([case study](case-studies/stripe.md)). On 150 consecutive commits of OpenAI's spec,
it stays silent on every documentation-only commit and flags every removal
on the wire, while rewrites that mean the same thing (`enum: [x]` as
`const: x`, restructured `allOf`) are not changes
([case study](case-studies/openai.md)). A check takes 1.5 to 3 seconds.

Inside one dated version of GitHub's 14 MB spec, where GitHub promises no
breaking changes, its three breaking findings over 60 commits are all real
slips ([case study](case-studies/github.md)). Across the APIs.guru
directory, 4,137 of 4,138 specs from 701 providers (OpenAPI 3 and Swagger
2.0) load and diff cleanly, and all 1,480 version pairs check
([case study](case-studies/apisguru.md)).
Read against swagger2openapi's conversion, 487 of 500 Swagger 2.0 specs
agree with no breaking finding when keys next to a `$ref` are ignored, as
the version says; the other 13 differ for known reasons, such as the media
type assumed when a spec names none
([case study](case-studies/swagger2openapi.md)).

On four FastAPI projects that commit their generated spec, specprism ran
each project's own export at 40 commits and compared it with the committed
file: three stayed in sync throughout, and in the fourth it names the
response field that was missing from the spec for 26 merges, while the
project's own guard sat in a CI job that was already failing for another
reason ([case study](case-studies/fastapi-drift.md)).

## Install

```bash
uv tool install specprism    # Python 3.11+
```

## Start here

- [Examples](examples.md): runnable in two minutes.
- [Tutorial](tutorial.md): every feature, step by step.
- [Any framework](frameworks.md): check the spec your code produces, in
  Python, Java, C#, TypeScript, Go or Rust.
- [CI](ci.md): check every pull request with GitHub Actions.
- [Case studies](case-studies/index.md): specprism on real API histories
  and FastAPI projects.
- [Architecture and extending](architecture.md): how it works inside, and
  how to add a source format or commands.
- [Decision records](adr/README.md) and [Contributing](contributing.md).

specprism is young (0.x). Its formats freeze at 1.0: `specprism.yaml`,
know-how and policy files, selectors, the IR, the `json` and SARIF reports,
the CLI and its exit codes, the Action's inputs and outputs, and the MCP
tools. Until then a minor version may change them, and the
[changelog](changelog.md) says what to edit for each change; a patch version
never changes a format.
