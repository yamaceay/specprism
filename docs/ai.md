# Drafting with a model (experimental)

!!! warning "Experimental"
    This extra may change or be removed without notice. Nothing else in
    specprism depends on it ([ADR 0004](adr/0004-ai-drafting-is-an-experimental-extra.md)).

An **opt-in extra**, outside the core: with it, specprism can ask a language
model to **draft** know-how entries and pyrules rules. The model writes YAML;
the static toolchain decides whether a draft is kept; a person reviews and
commits it. Without the extra there is no `specprism ai` command and no
model dependency; the core commands (`extract`, `diff`, `check`, `knowhow`,
`rules`, ...) never call a model either way.

```bash
pip install 'specprism[ai]'      # adds the `specprism ai` commands
ant auth login                   # or: export ANTHROPIC_API_KEY=...
```

## `specprism ai draft-knowhow`

```bash
specprism ai draft-knowhow --base origin/main \
    --from pr_body.md --from docs/adr/ADR-012.md \
    -o knowhow/drafts/pr-431.knowhow.yaml
```

The model is asked for `known_change`, `note` and `equivalence` entries for
the changes no know-how explains yet. Each proposal is **kept only if**:

1. it validates as a know-how entry,
2. it explains (or, for a note, annotates) at least one of those changes,
3. its `quote` appears verbatim in one of the `--from` texts, and
4. it passes `knowhow lint`.

Proposals that fail are listed on stderr with the reason. A kept entry gets
a fresh id if its own is taken, `refs` naming the text it quotes,
`scope: new` (it retires once merged), and
`provenance: {source: ai-draft, model: ..., quote: ...}`. Review each entry,
add `reviewed_by` to its provenance and move it into your know-how;
`specprism knowhow lint --ci` fails while an AI draft has no `reviewed_by`.

`--explain-only` drafts notes only and writes them as a Markdown PR comment,
labelled as unreviewed; nothing is written to the know-how.

## `specprism ai draft-rules`

```bash
specprism ai draft-rules --example src/app/commands/refund.py:RefundCommand \
    --describe "all CLI commands; I care about their name attr and public methods" \
    -o rules/commands.rules.yaml
```

The model returns one rule. It is validated (an invalid rule is sent back
once with the error), then **run on your code without the model**: the
command prints the number of matches and the first 20 (`--limit`), and warns
if the rule does not match the example. Try it further with
`specprism rules test rules/commands.rules.yaml`.

## What is sent to the model

Only what the draft needs, and only by the two `specprism ai` commands.

| command | sent | not sent |
|---------|------|----------|
| `ai draft-knowhow` | the unexplained change records (selector, op, kind, attr, old and new value; values can contain spec text such as descriptions); the full text of each `--from` file, with its path; the id, kind and selectors of existing know-how entries; the instructions and the answer schema | spec files, source files, source locations, know-how reasons and notes, explained or suppressed changes |
| `ai draft-rules` | for the example only: its kind, name, module, file path, decorators, bases (as written and resolved), the names of its class attributes and methods (or of its parameters); the `--describe` text; the rule language reference and the answer schema | function and method bodies, attribute values, other files |

The `anthropic` provider sends this to the Claude API (default model
`claude-opus-5-5`, `--model` to change it) with structured outputs, so the
answer follows the schema; it is validated again locally. If the model
declines a request, the API may retry it on a fallback model it chooses
(`fallbacks: default`); the model that answered is the one recorded.

## Other providers

A provider is a class with a `model` attribute and one method,
`complete(system, user, json_schema) -> str`, registered under the
`specprism.providers` entry-point group and chosen with `--provider`:

```toml
[project.entry-points."specprism.providers"]
mine = "my_package.provider:MyProvider"
```

Tests use a fake provider that returns canned JSON, so the drafting logic is
tested without a network.
