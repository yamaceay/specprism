# Architecture decision records

Each record states one decision, why it was made, and what follows from it.
Add a record when a change alters an interface, a default, or a promise to
users; copy the shape of an existing one and take the next number. A record
is not edited once accepted: a later record supersedes it.

| #    | decision | status |
|------|----------|--------|
| [0001](0001-one-tree-and-plugins.md) | One canonical tree; extractors and command groups are plugins | accepted |
| [0002](0002-configurable-sameness.md) | "Sameness" is configured with profiles and rules, never hard-coded | accepted |
| [0003](0003-know-how-lifecycle.md) | Know-how scoping (`scope: new`) and stored baselines | accepted |
| [0004](0004-ai-drafting-is-an-experimental-extra.md) | AI drafting is an experimental, opt-in extra outside the core | superseded by 0006 |
| [0005](0005-derived-attrs.md) | Derived attrs: computed facts live in the tree, marked with `@` | accepted |
| [0006](0006-ai-integration-through-mcp.md) | AI integration through MCP, not built-in drafting | accepted |
| [0007](0007-readers.md) | Readers: standard exports first, rules second, your own third | accepted |
| [0008](0008-refs-into-a-schema.md) | A ref into a schema points at its node | accepted |
| [0009](0009-export-commands.md) | Generated sources come from a command that is passed explicitly | accepted |
| [0010](0010-a-root-spec-is-a-project.md) | One spec at the root is a project | accepted |
| [0011](0011-the-pr-that-adds-the-setup.md) | The change that adds the setup is checked for drift only | accepted |
| [0012](0012-mirrored-changes.md) | A change that repeats a linked change takes its verdict | accepted |
| [0013](0013-plain-text-in-a-terminal.md) | `check` writes plain text to a terminal | accepted |
| [0014](0014-formats-freeze-at-1-0.md) | Formats freeze at 1.0; until then each change says how to upgrade | accepted |
| [0015](0015-rev-path-specs.md) | Spec arguments can name files at git revisions | accepted |
| [0016](0016-the-action-compares-where-the-pr-branched.md) | The Action compares a pull request where it branched | accepted |
| [0017](0017-a-source-new-in-the-change.md) | A source that is new in the change is all added | accepted |
