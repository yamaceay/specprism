"""
prompts.py  -  MCP prompts: how an agent writes know-how and rules with the tools.

The client's model does the writing; specprism supplies the facts (``check``,
``show``, ``list_nodes``) and the checks (``validate_knowhow``,
``test_rules``, ``lint_rules``).  Nothing is saved by the server: the agent
shows its proposal and saves it with its own file tools once the user agrees.
"""

from __future__ import annotations

KNOWHOW_GUIDE = """\
How to write know-how entries (YAML, `version: 3`; schema: specprism://schema/knowhow):
- `known_change`: a text explains an intended change. `match` is a selector
  pattern: a change's selector or an ancestor of it; `*` matches within one
  segment, `**` any depth. Optional `ops` (added, removed, modified, moved,
  renamed) limits it to those operations. `reason`: one or two plain sentences.
- `note`: a text gives context a reviewer needs but does not justify the
  change. `match` and `text`.
- `equivalence`: a text says something was renamed or moved: `a` is the
  removed node (in A), `b` the added node (in B), and `reason`.
Rules:
- Cite only selectors that occur in the check findings (or patterns that match
  them); never invent one. Prefer the most specific selector that covers the
  changes a text explains. Use `show` or `list_nodes` when unsure.
- Propose entries only where a text clearly says why a change was made. One
  entry per distinct explanation; do not repeat existing entries. If no text
  explains a change, propose nothing for it.
- Give every entry a short kebab-case `id`, `scope: new`, `refs: [<text name>]`
  and `provenance: {source: ai-draft, model: <your model name>, quote: <the
  sentence of the text that justifies it, copied verbatim>}`.
- The entries are drafts until a person reviews them and sets
  `provenance.reviewed_by`; `specprism knowhow lint --ci` fails until then.
"""


def explain_changes(base: str, head: str = "", texts: str = "") -> str:
    pair = f"base `{base}`" + (f" and head `{head}`" if head else " and the working tree")
    given = (f"The texts that explain the change: {texts}." if texts
             else "Ask the user which texts explain the change (pull request body, ADRs, release notes) "
                  "and where they are, unless they are clear from the context.")
    return f"""\
Explain the unexplained changes between {pair} with specprism know-how entries.

1. Call the specprism `check` tool with base `{base}`{f" and head `{head}`" if head else ""} (it returns
   unexplained findings by default; page with `offset` while `next_offset` is set).
2. {given} Read them.
3. Draft `known_change`, `note` and `equivalence` entries for the changes the texts explain.
4. Call `validate_knowhow` with the entries, the same base and head, and `texts` as
   {{name: path}}. Fix or drop every entry that is not valid, and validate again.
5. Show the valid entries to the user. Save them to the project's know-how
   (a `*.knowhow.yaml` file) only when the user agrees, then run `check` again.

{KNOWHOW_GUIDE}"""


def write_rule(example: str, description: str) -> str:
    return f"""\
Write a specprism pyrules rule that matches {description}.

The example definition is `{example}` (path.py:Name). Read it, then write the
most general rule that matches the example and the things the description
means, and nothing else: prefer structural predicates (`bases_any`,
`decorated_with_any`, `callee_any`) to name regexes. The rule file format is
specprism://schema/rules; the presets (`preset:pydantic`, ...) are examples.

1. Draft a rule file (`version: 1`, `rules: [...]`).
2. Call `test_rules` with its YAML text, and `include` globs if the code is not
   under src/. Compare the hits with the description; refine the rule and test
   again until they match: the example among them, nothing unrelated.
3. Call `lint_rules` and fix every error.
4. Show the rule and its hits to the user, and save it only when they agree.
"""


def review_pr(base: str, head: str = "") -> str:
    return f"""\
Review the API and code changes between `{base}` and `{head or "the working tree"}` for a reviewer.

1. Call the specprism `check` tool with base `{base}`{f" and head `{head}`" if head else ""} and
   `status: [unexplained, explained, suppressed]`; page until `next_offset` is null.
2. Summarise as the Markdown report does: the verdict first, then the
   findings grouped by namespace and severity (breaking, warning, info).
   Lead with breaking unexplained findings, then other unexplained ones;
   give explained ones one line each with their know-how reason; mention
   suppressed ones only as a count. Group repeated findings (the same edit on
   many nodes) into one line with a count and a few examples.
3. For each unexplained breaking finding, say what a client would notice and
   what would explain or fix it (a know-how entry, or a change to the spec).
"""
