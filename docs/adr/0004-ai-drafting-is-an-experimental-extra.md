# 0004. AI drafting is an experimental, opt-in extra outside the core

**Status:** superseded by [0006](0006-ai-integration-through-mcp.md) (0.6.0 removed `specprism ai`)

## Context

A language model can save time writing know-how ("why did this change?")
and pyrules rules ("find all classes like this one"). But the check must
stay deterministic, reviewable and usable offline, without a model
dependency, credentials or data leaving the machine, and the project should
not be presented as an AI tool.

## Decision

- Drafting lives in `specprism.ai` and is installed only with the extra
  (`pip install 'specprism[ai]'`). Its commands are the `specprism ai`
  group, added through the `specprism.cli` entry point only when the extra
  imports. No core module imports `specprism.ai`.
- The model only **writes drafts**. A drafted entry is kept only if it
  validates, applies to one of the given changes, quotes its source text
  verbatim and passes lint. Drafts carry `provenance: {source: ai-draft,
  model, quote}` and `scope: new`; `knowhow lint --ci` fails until a person
  sets `reviewed_by`.
- `diff`, `check` and every other core command never call a model.
- The feature is labelled experimental in the CLI help and docs, and is
  mentioned once, briefly, in the README.

## Consequences

- The core test suite passes without the extra; AI tests skip.
- The provenance fields and the `--ci` lint rule stay in the core: they
  describe data that may appear in any repository, and CI usually runs
  without the extra.
- Providers are plugins (`specprism.providers`, one method:
  `complete(system, user, json_schema) -> str`); the Anthropic one is the
  default. What is sent to a model is documented in `docs/ai.md`.
