# 0007. Readers: standard exports first, rules second, your own third

**Status:** accepted (0.10.0)

## Context

Comparing a spec with the code behind it needs a reader for the code. Every
codebase describes its data in its own way: Pydantic models with inheritance
and alias generators, dataclasses, untyped classes, getters and setters,
builders, metaclasses, runtime configuration. A static reader that tries to
follow all of them falls behind its frameworks, and a reader that runs the
code would make specprism execute what a pull request changes.

Most frameworks already describe their data in a standard format. FastAPI,
django-ninja, drf-spectacular, springdoc, Swashbuckle and NestJS write
OpenAPI. Pydantic, msgspec and marshmallow write JSON Schema. An outside
review measured the difference: on one Pydantic model, the static preset
found none of 4 planted mismatches and raised 3 false alarms, while
Pydantic's own JSON Schema export found all 4 with none.

## Decision

- **specprism owns the contract, not the readers.** The contract is the
  tree (`Node`), the attr vocabulary (JSON Schema keyword names; an absent
  attr means its default; see `core/vocabulary.py`), linking and comparison.
  specprism never generates a spec from code and never runs user code.
- **Readers fill the contract in, and the effort is proportional to how far
  a codebase deviates from the standard:**
  1. **A standard export:** no reader code at all. The build writes OpenAPI
     (an `openapi` source) or JSON Schema (a `jsonschema` source). Whether
     that runs the team's code is their choice, in their CI.
  2. **Declarative rules** (`pyrules` and its presets): for teams that want
     static reading without a build step. One unusual pattern costs one rule.
  3. **Their own reader:** a tree file written by any script in any language
     (the `ir` source), or a Python plugin on the `specprism.extractors`
     entry point. A script emits only what it wants compared.
- **The `ir` file format is versioned:** a `$specprism: {ir: N}` header. A
  file without a known version is refused, with the versions this specprism
  reads. specprism reads every version it has published, at least until
  1.0. `specprism extract` writes the version, so its output is a valid `ir`
  file. The format's JSON Schema is published (MCP: `specprism://schema/ir`).
- **`specprism.testing`** gives reader authors an in-memory file set, an
  extraction helper and a tree comparison with a diff.

## Consequences

- The `pydantic` preset stays as it is: a quick start, with its limits
  stated. It is not extended to cover inheritance, alias generators, `Field`
  constraints or `model_config`: the export covers those exactly. That can
  be revisited if teams that cannot add a build step ask for it.
- Routes come from the framework's OpenAPI export, as a second `openapi`
  source; specprism has no route reader for FastAPI, Flask or Django.
- A file the build generates exists only in the working tree. It serves
  drift within one revision; to compare it across revisions, commit it like a
  lockfile.
- Readers that follow the vocabulary are compared with an OpenAPI spec by
  know-how `equivalence` entries, with no mapping of their own.
