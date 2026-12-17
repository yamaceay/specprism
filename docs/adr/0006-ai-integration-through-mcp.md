# 0006. AI integration through MCP, not built-in drafting

**Status:** accepted (0.6.0); supersedes [0004](0004-ai-drafting-is-an-experimental-extra.md)

## Context

[ADR 0004](0004-ai-drafting-is-an-experimental-extra.md) added drafting
with a model as an experimental extra: `specprism ai` sent the unexplained
changes and the people's texts to a provider (Anthropic by default) and kept
the drafts that passed a set of checks. That made specprism an AI client,
with provider plugins, API keys, model names, prompts to tune and SDK
versions to follow. It saw only the texts passed to it by hand, while
the agent in a developer's editor already sees the pull request, the issue,
the design notes and the code. And it worked only with the providers we
wrote.

The valuable part was never the prompt. It was the checks: an entry
validates, explains a real change, quotes a source text word for word and
passes lint, and `provenance: ai-draft` stays until `reviewed_by` is set.

## Decision

- Remove `specprism.ai`: the `specprism ai` commands, the `ai` extra, the
  `specprism.providers` entry-point group and the Anthropic adapter.
  specprism never calls a model.
- Add `specprism mcp` (the `mcp` extra): a local, stdio, read-only MCP
  server that offers specprism's deterministic operations as tools. Any AI
  client brings its own model and uses them.
- The draft checks become the `validate_knowhow` tool. Any agent or person
  can call it on a proposed entry, with no model involved.
- The guidance that was in the system prompts becomes MCP prompts
  (`explain_changes`, `write_rule`, `review_pr`), so it still reaches the model.
- The server never writes: agents save files with their own tools, so each
  change goes through the client's approval. Every path must resolve inside
  the project root.
- The core and the server share one typed API, `specprism.service`.
  The CLI is a thin layer over it.

## Consequences

- People without an AI client lose one-command drafting. They write
  know-how by hand as before, and every check still runs in `knowhow lint`
  and `check`.
- The core stays deterministic and offline, and now that holds for the whole
  package. The MCP SDK, with its web stack, is installed only with the extra.
  No core module imports `specprism.mcp`.
- `Provenance` (`source: ai-draft`, `model`, `quote`, `reviewed_by`) and the
  lint rule "AI draft without reviewed_by" stay in the core: agents that
  write through MCP mark their entries as drafts. `model` is free text naming
  the tool or model that drafted the entry.
- Write tools, sampling (the server asking the client's model to draft) and
  HTTP transport are left out: each would bring back a part of what this
  decision removes.
