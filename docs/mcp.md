# Use it from your AI tool (MCP)

`specprism mcp` is a [Model Context Protocol](https://modelcontextprotocol.io)
server. Your AI tool (Claude Code, Claude Desktop, Cursor, ...) brings its own
model and its own context: the pull request, the issue, the design notes, the
code. specprism adds its deterministic operations as tools: check two
revisions, show a node, validate a know-how entry before it is saved, test
a rule. specprism itself never calls a model
([ADR 0006](adr/0006-ai-integration-through-mcp.md)).

## Install

The server needs the `mcp` extra:

```bash
uv tool install 'specprism[mcp]'
```

Without it, `specprism mcp` prints this install command and exits 2. The rest
of specprism never needs the extra.

## Connect a client

Claude Code, in the repository you want to check:

```bash
claude mcp add specprism -- specprism mcp
# or, without installing it first:
claude mcp add specprism -- uvx --from 'specprism[mcp]' specprism mcp
```

Other clients take a JSON entry like this one:

```json
{"mcpServers": {"specprism": {"command": "uvx", "args": ["--from", "specprism[mcp]", "specprism", "mcp"]}}}
```

Without the extra, uv can add the `mcp` dependency for the run: this is the
command the [MCP Registry](#listings) entry describes.

```bash
uvx --with 'mcp>=2.3,<3' specprism mcp
```

The server talks over stdio. Its project root is the directory it starts in,
or `--root PATH`. Tool inputs are what the CLI takes: two spec files, or a
project (`specprism.yaml`, the default) with `base` / `head` revisions.

## Safety

- **Read-only.** Every tool is marked `readOnlyHint`. None writes a file.
  The agent saves what it drafts with its own file tools, so every change
  goes through your client's usual approval.
- **Confined to the root.** Every path a tool is given must resolve inside
  the project root, symlinks included. `../x`, `/etc/passwd` and a link out
  of the root are refused. A revision that names no path there is a git
  revision, read with `git show` without checking it out.
- **Local.** stdio only, no network calls, no credentials.

## Tools

Big results come in pages: `limit` (default 100, at most 1000) and `offset`.
Every page gives `total` and `next_offset`, which is null on the last page. Bad
input returns a tool error with the CLI's error message. Warnings come back in
the result.

| tool | what it is for |
|------|----------------|
| `check` | Run `specprism check` between base and head (or two spec files): diff, know-how, policy and drift. Use it to find the changes nobody has explained yet; the verdict and exit code are those of the CLI. |
| `diff` | List the structural changes between base and head (or two spec files), without know-how or policy. Use check instead to see which changes are explained and how severe they are. |
| `show` | Show one node of the canonical tree: kind, attrs, children and where it comes from. Selectors from check or diff work as they are, also those that pass through a $ref. |
| `list_nodes` | List the selectors (and kinds) of the nodes matching a pattern. Use it to explore a tree, or to find the right selector for a know-how entry. |
| `validate_knowhow` | Check proposed know-how entries before saving them: they must parse, pass lint, explain at least one change between base and head, take a free id, and quote a given text verbatim if they have a provenance.quote. Call this before writing any entry to a file. |
| `lint_knowhow` | Lint know-how files: unique ids, provenance, and literal selectors that exist in the specs or in the revisions (both base and head when given). |
| `stale_knowhow` | List the known_change entries that explain nothing between base and head: candidates to remove. |
| `test_rules` | Run pyrules rules on the project's Python files and list what they match, without writing anything. Iterate on a rule with this until it matches exactly the intended definitions. |
| `lint_rules` | Check a pyrules rule file: schema, predicates and placeholders per node type, regexes, shared groups. |

`check` returns the findings as `specprism check -f json` records. By default
it returns only the unexplained ones; filter with `status`, `severity` and
`selector_prefix`. `counts` always covers every finding. `show` prints the
node down to `depth` levels (default 2); deeper children appear by name only.

`validate_knowhow` runs the checks that keep an AI draft honest, without a
model. For each proposed entry it reports:

- `valid`, and the `errors` that make an entry invalid: it does not parse,
  lint finds an error, its id is taken (by existing know-how or another
  proposed entry), it explains or annotates none of the changes, or its
  `provenance.quote` is not word for word in any of the given `texts`
  (whitespace is ignored);
- `lint`: every lint issue, warnings too (an AI draft without `reviewed_by`
  is one);
- `explains`: the selectors of the changes it explains, suppresses or
  annotates;
- `quote_found_in`: the names of the texts that contain its quote.

An `expect` entry must hold in head. A drift check (an `equivalence` with
`map` or `compare`) is only linted.

## Resources

| URI | content |
|-----|---------|
| `specprism://schema/knowhow` | JSON Schema of a know-how file |
| `specprism://schema/rules` | JSON Schema of a pyrules rule file |
| `specprism://schema/policy` | JSON Schema of a policy file |
| `specprism://docs/selectors` | selector and pattern syntax, escaping (`~0`, `~1`, `~2`) |
| `specprism://docs/vocabulary` | the attr names readers share (JSON Schema keywords) and what an absent attr means |
| `specprism://project` | the root's `specprism.yaml`, defaults filled in |

## Prompts

| prompt | arguments | what the agent does |
|--------|-----------|---------------------|
| `explain_changes` | `base`, `head`?, `texts`? | runs `check`, reads the texts, drafts `known_change` / `note` / `equivalence` entries marked `provenance: {source: ai-draft, model, quote}` and `scope: new`, validates them, shows them before saving |
| `write_rule` | `example`, `description` | drafts a pyrules rule from an example definition, iterates with `test_rules`, runs `lint_rules`, shows it before saving |
| `review_pr` | `base`, `head`? | runs `check` and summarises breaking and unexplained findings for a reviewer |

## Listings

- **MCP Registry**, as `io.github.yamaceay/specprism`: the official registry
  that clients and other directories read from. The entry is
  [`server.json`](https://github.com/yamaceay/specprism/blob/main/server.json);
  the release workflow publishes it after each PyPI upload
  ([releasing](releasing.md)).
- **HOL Guard**, as [`mcp.specprism`](https://hol.org/guard/extensions/mcp.specprism):
  a reviewed entry for Guard's tool-call policy. Its risk classes are local
  file and source reads.
- **Glama**, as [`yamaceay/specprism`](https://glama.ai/mcp/servers/yamaceay/specprism):
  a directory that scores servers on quality and maintenance.

A listing is not a security review: the guarantees are the ones under
[Safety](#safety).

## Example: explain the unexplained changes in a pull request

In Claude Code, on the branch of a pull request, with the PR description
saved in `pr.md`:

> Use the specprism explain_changes prompt with base origin/main and texts pr.md.

The agent calls `check` with `base: origin/main`, reads `pr.md`, and drafts
entries such as:

```yaml
version: 3
entries:
  - id: payment-method-oneof
    kind: known_change
    match: "api:schemas/PaymentMethod"
    reason: Merged-fields object replaced by oneOf, so card and bank fields cannot be sent together.
    refs: [pr.md]
    scope: new
    provenance:
      source: ai-draft
      model: <the agent's model>
      quote: We replace the merged PaymentMethod object with a oneOf of CardPayment, BankTransfer and DigitalWallet, so that card and bank fields can no longer be sent together.
```

It calls `validate_knowhow` with the entries, the same base, and
`texts: {pr.md: pr.md}`. It fixes or drops whatever is not valid, then shows
you the rest. Once you agree, it saves them to your know-how file and calls
`check` again. A person still reviews each entry and sets
`provenance.reviewed_by`; until then `specprism knowhow lint --ci` fails.
