# specprism

**Know what changed in your API and code, why, and whether it may ship.**

specprism reads your API specs (OpenAPI) and your code (Python) into one
tree, compares two versions of it, lets your team record *why* things
changed, and fails CI only on breaking changes nobody has explained. It also
checks that the spec and the code agree with each other.

```
openapi.yaml, src/**/*.py ─▶ one tree ─▶ changes ─▶ explained by know-how? ─▶ how severe? ─▶ ✅ / ❌ + report
```

## Install

```bash
uv tool install git+https://github.com/yamaceay/specprism    # Python 3.11+
```

## Start here

- [Examples](examples.md): runnable in two minutes.
- [Tutorial](tutorial.md): every feature, step by step.
- [CI](ci.md): check every pull request with GitHub Actions.
- [Architecture and extending](architecture.md): how it works inside, and
  how to add a source format or commands.
- [Decision records](adr/README.md) and [Contributing](contributing.md).

specprism is young (0.x); formats may still change between minor versions.
