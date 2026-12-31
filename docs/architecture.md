# Architecture and extending

This page is for people who want to understand how specprism works inside,
or add to it. It assumes no prior knowledge of the code. For using the tool,
read the [Tutorial](tutorial.md).

## The pipeline

```
 sources                 extract              compare                 explain & judge           report
 ───────                 ───────              ───────                 ───────────────           ──────
 openapi.yaml ─┐
 src/**/*.py  ─┼─ extractors ─▶ Document ─▶ diff(A, B) ──┐
 (git rev or   │   (plugins)    (one tree)  drift(B)  ───┴▶ Change[] ─▶ know-how ─▶ policy ─▶ Verdict ─▶ text / md / plain / sarif / json
  working tree)┘                                                    (explained?)  (severity)
```

1. **Extract.** Each configured *source* is turned into a tree of `Node`s
   by an *extractor*; all of them hang under one root, one namespace each
   (`api`, `code`, ...). That is a `Document`.
2. **Compare.** `diff(A, B)` walks two documents and returns `Change`
   records. `drift(knowhow, B)` compares linked nodes *within* B (spec vs
   code) and returns `Change` records too, marked with `drift`.
3. **Explain.** Know-how entries mark each change *explained*, *suppressed*
   or *unexplained*.
4. **Judge.** The policy gives each change a severity; the `Verdict` fails
   when an unexplained change has a failing severity.
5. **Report.** The verdict is rendered for people or machines.

Only step 1 knows about source formats. Everything else sees the tree and
selectors only ([ADR 0001](adr/0001-one-tree-and-plugins.md)).

## Where things live

```
src/specprism/
  service.py          the operations as a typed API: what the CLI and the MCP server call
  cli.py              the `specprism` command (Typer), thin over service; loads command-group plugins
  starter.py          the files `specprism init` writes (spec only, with a Python example, FastAPI or an export command)
  core/
    ir.py             Node, Document, SourceRef: the tree
    selector.py       Selector ("api:schemas/Payment"), patterns ("api:schemas/*")
    serialize.py      the tree as stable YAML (extract output, baselines)
    config.py         specprism.yaml: Project, Source
    gitio.py          Files: read sources from the working tree, a directory or a git revision;
                      checkout(): a temporary worktree, for --export
    compare.py        diff settings: comparators, profiles, rename detection
    diff.py           diff(A, B) -> list[Change]
    knowhow/          know-how (import everything from specprism.core.knowhow)
      model.py        the file format: entries, validation, loading, scope
      match.py        explain(change) -> explained / suppressed / unexplained; expect, stale
      link.py         selectors with {name} captures
      drift.py        drift(knowhow, doc): spec <-> code disagreements
      lint.py         static checks
      migrate.py      know-how v2 -> v3
    typemap.py        type equivalence for drift checks (OpenAPI <-> Python)
    policy.py         severities, judge() -> Verdict
    report.py         text, changes, json, md, plain, sarif
  extractors/
    __init__.py       the Extractor interface, build(project, files) -> Document
    openapi.py        OpenAPI 3.0 / 3.1
    swagger2.py       Swagger 2.0 -> the OpenAPI 3.0 shape, read by openapi.py
    pyrules/          Python, driven by YAML rules (ast only, never imports code)
  policies/*.yaml     built-in severity rules, one file per extractor
  presets/*.rules.yaml  built-in pyrules rule files (pydantic, dataclasses, typer)
  mcp/                optional (`mcp` extra): `specprism mcp`, a read-only MCP server (docs/mcp.md)
tests/                pytest; golden files under tests/golden/
examples/             runnable examples (see examples/README.md); also used by tests
docs/                 this site; docs/adr/ holds the decision records
```

## The data contracts

These types are what the parts exchange. They are Pydantic models.

### `Node` and `Document` (`core/ir.py`)

| field      | type                         | meaning |
|------------|------------------------------|---------|
| `kind`     | `str`                        | what the node is, prefixed by the extractor: `openapi.schema`, `py.field` |
| `name`     | `str`                        | non-empty, unique among siblings; the selector segment |
| `attrs`    | `dict[str, scalar \| list[scalar]]` | compared values; scalars are `str`, `int`, `float`, `bool`, `None` |
| `children` | `dict[str, Node]`            | keyed by the child's `name` |
| `ordered`  | `bool`                       | whether child order matters (e.g. function parameters) |
| `source`   | `SourceRef \| None`          | `file`, `line`, `end_line`, for reports only; never compared |

A `Document` is a root node whose children are namespaces;
`Document.get(selector)` finds a node, `Document.walk()` visits all.

### The vocabulary (`core/vocabulary.py`)

Attrs that describe data use JSON Schema 2020-12 keyword names, as the
OpenAPI extractor emits them: `type`, `format`, `enum` (`const` becomes a
one-value `enum`), `minimum`, `maximum`, `exclusiveMinimum`,
`exclusiveMaximum`, `minLength`, `maxLength`, `pattern`, `multipleOf`,
`minItems`, `maxItems`, `additionalProperties` (when boolean) and `nullable`.
On members: `required: true`, and `alias` for the wire name when it differs
from the member's name. `type` may be spelled in the reader's own language
(`int`, `Decimal`); know-how's type map translates it.

A node that stands for another one carries `ref`, the other node's
selector: a use of a component (`ref: api:schemas/Money`), or of a node
inside a schema (`ref: api:schemas/Pet/properties/name`, ADR 0008).
Policies and drift checks read such a node through its `ref`, its own attrs
winning. It doesn't take a property's `required`, which belongs to the
property's place in its parent (`Node.lent`).

An attr at its default is left out, so an absent attr means its default:
false for flags (`required`, `nullable`), true for `additionalProperties`,
0 for `minLength`, `minItems` and `minProperties`. A parameter's or
header's `style` and `explode` follow OpenAPI: `style` is `form` in a query
or cookie and `simple` elsewhere, and `explode` is true exactly for `form`.
A reader that follows
these names can be compared with an OpenAPI spec by know-how `equivalence`
entries, with no mapping of its own. MCP clients read the same text at
`specprism://docs/vocabulary`.

### Selectors (`core/selector.py`)

`namespace:seg/seg/...`, where segments are child names. Inside a segment,
`~` is written `~0` and `/` is written `~1`. Patterns (know-how, policy,
diff rules) add `*` (within a segment) and `**` (any depth).

### `Change` (`core/diff.py`)

| field | meaning |
|-------|---------|
| `op` | `added`, `removed`, `modified`, `moved`, `renamed` |
| `selector` | where: in B, or in A for `removed` |
| `kind` | the node's kind |
| `attr`, `old`, `new` | for `modified`: which attr and its values; for `renamed` / `moved`: old and new selector / index |
| `source_a`, `source_b` | source locations, if known |
| `drift` | the id of the know-how entry, for a drift finding |

### `Finding` and `Verdict` (`core/policy.py`)

A `Finding` is a `Change` with its `status` (`explained`, `suppressed`,
`unexplained`), `severity` (`info`, `warning`, `breaking`), and the ids,
reasons and notes of the know-how that matched, and `same_as` when it
repeats another finding under a `mirrors: a` entry (ADR 0012). A `Verdict` holds the
findings, the violated `expect` entries and `fail_on`; `verdict.ok` decides
the exit code.

## Writing a reader

specprism compares trees; a reader turns a codebase into one
([ADR 0007](adr/0007-readers.md)). Pick the cheapest way that describes the
code; the work grows only with how unusual the code is:

| the code | the reader | work |
|----------|------------|------|
| a framework that exports OpenAPI (FastAPI, drf-spectacular, springdoc, NestJS…) | an `openapi` source on the export | one build step |
| models that export JSON Schema (Pydantic, msgspec, marshmallow…) | a `jsonschema` source on the export | one build step |
| Python read statically, conventional patterns | `pyrules` with a preset | none |
| Python with project-specific patterns | `pyrules` rules | one rule per pattern |
| anything else, any language | a script that writes an `ir` file | the lines your quirks need |
| a format of its own, reused across projects | an extractor plugin (below) | a small package |

Whatever the route, attrs that describe data use the shared vocabulary:
JSON Schema keyword names, an absent attr meaning its default
(`core/vocabulary.py`, MCP `specprism://docs/vocabulary`). Then know-how
`equivalence` entries compare the code with the spec with no mapping.

An `ir` file is what `specprism extract` writes: a `$specprism: {ir: 1}`
header, then one namespace (renamed to the source's namespace). Its JSON
Schema is `specprism.core.serialize.IR_SCHEMA` (MCP
`specprism://schema/ir`). specprism reads every format version it has
published, at least until 1.0.

## Extension points

| to add | implement | register under | example |
|--------|-----------|----------------|---------|
| a source format | an **extractor** class | `specprism.extractors` | below |
| a set of Python rules | a `*.rules.yaml` file | `src/specprism/presets/` (built-in) or any path | `presets/pydantic.rules.yaml` |
| default severities for a format | a policy YAML | `src/specprism/policies/<extractor>.yaml` | `policies/openapi.yaml` |
| commands | a **Typer app** | `specprism.cli` | below |

Entry points are declared in the `pyproject.toml` of the package that
provides them, so extensions can live in their own packages.

### An extractor

```python
class Extractor(Protocol):            # specprism.extractors.Extractor
    id: str

    def extract(self, source: Source, files: Files, root: Path) -> Node: ...
```

- `source` is the entry from `specprism.yaml`: `namespace`, `extractor`,
  `path`, `include`, `exclude`, and every other key in `source.options`
  (validate them with your own Pydantic model, `extra="forbid"`).
- `files` reads the revision being extracted: `files.read(path)` and
  `files.paths()`, with POSIX paths relative to the project root. Use it
  instead of `open()`, so `--base origin/main` works without a checkout;
  `specprism.core.gitio.select(paths, include, exclude)` applies globs.
- `root` is the project directory in the working tree, for configuration
  such as rule files (both sides of a diff use the same configuration).
- Return the namespace node: `Node(kind="<id>.namespace", name=source.namespace)`.

A complete extractor for `.env.example` files:

```python
from pathlib import Path

from specprism.core.config import Source
from specprism.core.gitio import Files
from specprism.core.ir import Node, SourceRef


class DotEnv:
    """`.env.example` -> one node per variable, its default as an attr."""

    id = "dotenv"

    def extract(self, source: Source, files: Files, root: Path) -> Node:
        ns = Node(kind="dotenv.namespace", name=source.namespace)
        group = ns.add(Node(kind="dotenv.group", name="vars"))
        for i, line in enumerate(files.read(source.path).splitlines(), start=1):
            key, sep, value = line.partition("=")
            if sep and not key.lstrip().startswith("#"):
                group.add(Node(kind="dotenv.var", name=key.strip(), attrs={"default": value.strip()},
                               source=SourceRef(file=source.path, line=i)))
        return ns
```

```toml
# pyproject.toml of the package that ships it
[project.entry-points."specprism.extractors"]
dotenv = "my_package.dotenv:DotEnv"
```

```yaml
# specprism.yaml
sources:
  - {namespace: env, extractor: dotenv, path: .env.example}
```

And its test, with `specprism.testing` (files in memory, the tree as
`extract` would write it, a diff when it differs):

```python
from specprism.testing import assert_tree, extract


def test_dotenv() -> None:
    node = extract(DotEnv(), {".env.example": "# web\nPORT=8080\n"}, path=".env.example", namespace="env")
    assert_tree(node, """
        kind: dotenv.namespace
        children:
          vars:
            kind: dotenv.group
            children:
              PORT: {kind: dotenv.var, attrs: {default: "8080"}}
    """)
```

Rules for extractors:

- **Deterministic.** The same input gives byte-identical `extract` output,
  whatever the file order or hash seed. Use names, not positions, as keys
  wherever order does not matter; set `ordered=True` where it does.
- **Canonical, cheaply.** Normalize what only looks different (sort sets,
  drop defaults that mean "absent"), and document it in the module
  docstring. Bigger normalizations go behind a profile or option
  ([ADR 0002](adr/0002-configurable-sameness.md)).
- **Kinds are prefixed** with the extractor id, so policies can target them.
- **Problems are errors with locations** (`ValueError("file:line: ...")`);
  the CLI turns them into exit code 2. Recoverable oddities are
  `warnings.warn(...)`.
- Ship a **policy** (`policies/<id>.yaml`) if some changes are breaking for
  your format, and **golden tests** (`tests/golden/<id>/`).

### A command group

Any Typer app registered under `specprism.cli` becomes
`specprism <name> ...`. If importing it raises `ImportError` (a missing
optional dependency), it is left out; one of specprism's own (`mcp`) stays a
command that prints how to install its extra. The operations are in
`specprism.service` (`evaluate`, `diff`, `extract`, `show`, `lint_knowhow`,
`stale_knowhow`, `lint_rules`, `rule_hits`); they return values and raise
`ValueError` for bad input. Helpers from `specprism.cli`:

| helper | does |
|--------|------|
| `evaluate(specs=, base=, head=, config=, knowhow=, policy=, tuning=, check=)` | `service.evaluate`: load A and B like `diff` / `check` do, diff, judge; returns `verdict`, `a`, `b`, `labels`, `knowhow` |
| `write(text, output)` | print, or write to a file |
| `errors` | decorator: expected failures print `error: ...` and exit 2 |
| `show_hits(title, hits, limit)` | print pyrules matches |

When `evaluate` receives `specs`, `service.pair` builds one implicit OpenAPI
project per argument. A local file uses the working tree. For `REV:PATH`,
the extractor gets `PATH` and reads the spec and its relative references
through `GitFiles` at `REV` ([ADR 0015](adr/0015-rev-path-specs.md)).

```python
import typer

from specprism.cli import errors, evaluate, write

app = typer.Typer(help="Count changes by severity.")


@app.command()
@errors
def count(base: str = typer.Option(..., "--base")) -> None:
    """Print how many changes there are per severity since BASE."""
    found = evaluate(base=base).verdict.findings
    write("".join(f"{s}: {sum(f.severity == s for f in found)}\n" for s in ("breaking", "warning", "info")), None)
```

```toml
[project.entry-points."specprism.cli"]
stats = "my_package.cli:app"            # specprism stats count --base origin/main
```

### Using specprism from Python

Everything the CLI does is available as functions; see
[Tutorial, Python API](tutorial.md#11-python-api).
