"""
cli.py  -  specprism command-line interface.

Inputs come either from two spec files (``specprism diff a.yaml b.yaml``:
an implicit project with one OpenAPI source in namespace ``api``) or from
``specprism.yaml`` plus revisions: ``--base`` / ``--head`` take a git revision, a directory
or a stored baseline (the output of ``extract``, which records a fingerprint of
the source settings: reading it with other settings is an error); ``--head``
defaults to the working tree.  ``check`` without ``--base`` (or with
one spec file) checks one revision: drift and ``expect`` entries only.

Exit codes: 0 ok, 1 check failed (or differences with ``diff --exit-code``,
or lint errors), 2 usage, configuration or parse error.

Switches such as ``--ignore-attr`` or ``--expand-refs`` are appended to the
project's configuration as rules, so they override it (last rule wins).

Command groups from other packages or extras are found through the
``specprism.cli`` entry-point group and added by :func:`main`; one whose
dependencies are not installed is left out (``specprism ai`` needs
``pip install 'specprism[ai]'``).  :func:`evaluate`, :func:`write`,
:func:`errors` and :func:`show_hits` are the helpers such groups build on.
"""

from __future__ import annotations

import functools
import sys
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from importlib.metadata import entry_points, version
from pathlib import Path
from typing import Annotated, Any, TypeGuard, TypeVar

import typer
import yaml

from .core.compare import DiffRule, RenameSettings
from .core.config import FILENAME, TEMPLATE, Project, Source
from .core.diff import diff as structural_diff
from .core.gitio import Files, classify, files_at
from .core.ir import Document
from .core.knowhow import Knowhow, drift, entry_ids, lint, migrate, stale
from .core.policy import Policy, Verdict, judge
from .core.report import Format, render
from .core.serialize import dump, dump_obj, node_to_dict, read
from .extractors import build, fingerprint
from .extractors.pyrules import Hit, corpus, hits
from .extractors.pyrules.model import RuleFile
from .extractors.pyrules.model import lint as rules_lint_warnings

app = typer.Typer(name="specprism", add_completion=False, no_args_is_help=True,
                  help="Extract specs and code into one canonical tree, diff it, explain it, judge it.")
knowhow_app = typer.Typer(no_args_is_help=True, help="Lint, check and migrate know-how files.")
app.add_typer(knowhow_app, name="knowhow")
rules_app = typer.Typer(no_args_is_help=True, help="Lint and try pyrules rule files.")
app.add_typer(rules_app, name="rules")


def _version(show: bool) -> None:
    if show:
        typer.echo(f"specprism {version('specprism')}")
        raise typer.Exit()


@app.callback()
def _main(_: Annotated[bool, typer.Option("--version", callback=_version, is_eager=True,
                                          help="Show the version and exit")] = False) -> None:
    """Extract specs and code into one canonical tree, diff it, explain it, judge it."""

F = TypeVar("F", bound=Callable[..., Any])

Specs = Annotated[list[Path] | None,
                  typer.Argument(help="Two spec files (instead of a project)", show_default=False)]
CheckSpecs = Annotated[list[Path] | None,
                      typer.Argument(help="One or two spec files (instead of a project)", show_default=False)]
Spec = Annotated[Path | None, typer.Argument(help="Spec file (instead of a project)", show_default=False)]
Config = Annotated[Path | None, typer.Option("--config", "-c", help=f"Project file (default: ./{FILENAME})")]
Base = Annotated[str | None, typer.Option("--base", help="Git revision, directory or baseline file for A")]
Head = Annotated[str | None, typer.Option(
    "--head", help="Git revision, directory or baseline file for B (default: working tree)")]
Rev = Annotated[str | None, typer.Option(
    "--rev", help="Git revision, directory or baseline file (default: working tree)")]
KnowhowOpt = Annotated[list[Path] | None,
                       typer.Option("--knowhow", help="Know-how file or directory (repeatable)")]
PolicyOpt = Annotated[Path | None, typer.Option("--policy", help="Policy file")]
IgnoreAttr = Annotated[list[str] | None, typer.Option("--ignore-attr", help="Attr to ignore (repeatable)")]
ShowSuppressed = Annotated[bool, typer.Option("--show-suppressed", help="List suppressed changes too")]
Output = Annotated[Path | None, typer.Option("--output", "-o", help="Write to a file instead of stdout")]
ExpandRefs = Annotated[bool, typer.Option("--expand-refs", help="OpenAPI: inline components where used")]
FlattenAllOf = Annotated[bool, typer.Option("--flatten-allof", help="OpenAPI: merge allOf of plain objects")]
DetectRenames = Annotated[bool, typer.Option("--detect-renames", help="Pair removed + added look-alikes")]


# ---------------------------------------------------------------------------
# Plumbing
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Tuning:
    """Command-line switches, layered on the project as extra rules (last rule wins)."""

    ignore_attr: tuple[str, ...] = ()
    expand_refs: bool = False
    flatten_allof: bool = False
    detect_renames: bool = False

    def apply(self, project: Project) -> Project:
        canon = {k: True for k in ("expand_refs", "flatten_allof") if getattr(self, k)}
        sources = [
            Source(**{**s.model_dump(), "rules": [*s.options.get("rules", []), {"match": "**", **canon}]})
            if canon and s.extractor == "openapi" else s
            for s in project.sources
        ]
        diff = project.diff.ignoring(*self.ignore_attr)
        if self.detect_renames:
            diff = diff.with_rules(DiffRule(match="**", renames=RenameSettings()))
        return project.model_copy(update={"sources": sources, "diff": diff})


def _message(e: Exception) -> str:
    """The error text without pydantic's documentation links."""
    return "\n".join(line for line in str(e).splitlines()
                     if not line.strip().startswith("For further information"))


def errors(fn: F) -> F:
    """Report expected failures as ``error: ...`` with exit code 2."""

    @functools.wraps(fn)
    def run(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except (ValueError, OSError, SyntaxError, yaml.YAMLError) as e:
            typer.echo(f"error: {_message(e)}", err=True)
            raise typer.Exit(2) from None

    return run  # type: ignore[return-value]


def _show_warning(message: Any, *_: Any, **__: Any) -> None:
    typer.echo(f"warning: {message}", err=True)


warnings.showwarning = _show_warning


def write(text: str, output: Path | None) -> None:
    if output:
        output.write_text(text, encoding="utf-8")
        typer.echo(f"Written to {output}", err=True)
    else:
        sys.stdout.write(text)


def _project(config: Path | None, *, required: bool) -> Project | None:
    path = config or Path(FILENAME)
    if config or path.exists():
        return Project.load(path)
    if required:
        raise ValueError(f"no {FILENAME} here: pass spec files, or --config")
    return None


def _implicit(spec: Path) -> Project:
    """The project behind a bare spec file: one OpenAPI source in namespace ``api``."""
    return Project(sources=[Source(namespace="api", extractor="openapi", path=str(spec))])


def _baseline(project: Project, path: Path) -> tuple[Document, dict[str, Any]]:
    doc, header = read(path.read_text(encoding="utf-8"))
    if (fp := header.get("fingerprint")) is None:
        warnings.warn(f"{path} has no fingerprint: cannot tell whether it matches the source settings",
                      stacklevel=2)
    elif fp != fingerprint(project):
        raise ValueError(f"{path} was extracted with other source settings: re-extract it with "
                         f"'specprism extract -o {path}' (and the same switches)")
    return doc, header


def _load(project: Project, rev: str | None) -> Document:
    if _is_baseline(project, rev):
        return _baseline(project, Path(rev))[0]
    return build(project, files_at(project.root, rev))


def _is_baseline(project: Project, rev: str | None) -> TypeGuard[str]:
    return classify(project.root, rev) == "file"


def _single(spec: Path | None, config: Path | None, rev: str | None, tuning: Tuning) -> Project:
    if spec and rev:
        raise ValueError("--rev needs a project, not a spec file")
    project = _implicit(spec) if spec else _project(config, required=True)
    assert project is not None
    return tuning.apply(project)


def _pair(specs: list[Path] | None, base: str | None, head: str | None, config: Path | None,
          tuning: Tuning, *, single: bool = False) -> tuple[Document, Document, tuple[str, str], Project]:
    """A and B, their labels, and the project whose settings apply.

    With *single*, one spec file or a missing ``--base`` gives A = B.
    """
    if specs:
        if len(specs) not in ((1, 2) if single else (2,)) or base or head:
            raise ValueError(f"pass {'one or ' * single}two spec files, or --base/--head with a project")
        projects = [tuning.apply(_implicit(s)) for s in specs]
        docs = [_load(p, None) for p in projects]
        return docs[0], docs[-1], (str(specs[0]), str(specs[-1])), projects[-1]
    project = _project(config, required=True)
    assert project is not None
    if base is None and not single:
        raise ValueError("--base is required with a project")
    project = tuning.apply(project)
    b, label = _load(project, head), head or "working tree"
    return (b if base is None else _load(project, base)), b, (base or label, label), project


def _knowhow_paths(paths: list[Path] | None, project: Project | None) -> list[Path]:
    return paths or ([project.path(project.knowhow)] if project and project.knowhow else [])  # type: ignore[list-item]


def _knowhow(paths: list[Path] | None, project: Project | None) -> Knowhow:
    return Knowhow.load(*found) if (found := _knowhow_paths(paths, project)) else Knowhow()


def _ids(paths: list[Path] | None, project: Project, files: Files) -> set[str]:
    """Ids of the know-how entries in *files* (a revision of the project)."""
    rels = []
    for p in _knowhow_paths(paths, project):
        try:
            rels.append(p.resolve().relative_to(project.root).as_posix())
        except ValueError:
            continue                                  # outside the project: not versioned with it
    if not rels:
        return set()
    found = [f for f in files.paths() for r in rels
             if f == r or (f.startswith(f"{r}/") and f.endswith(".knowhow.yaml"))]
    return {i for f in found for i in entry_ids(files.read(f))}


def _base_ids(paths: list[Path] | None, project: Project, base: str) -> set[str]:
    """Know-how ids at *base*, for ``scope: new`` entries."""
    if _is_baseline(project, base):
        return set(_baseline(project, Path(base))[1].get("knowhow", []))
    return _ids(paths, project, files_at(project.root, base))


def _policy(path: Path | None, project: Project) -> Policy:
    return Policy.load(path or project.path(project.policy))


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

@app.command()
@errors
def extract(spec: Spec = None, config: Config = None, rev: Rev = None, output: Output = None,
            expand_refs: ExpandRefs = False, flatten_allof: FlattenAllOf = False,
            with_source: Annotated[bool, typer.Option("--with-source", help="Add source: file:line")] = False,
            ) -> None:
    """Extract the canonical tree and print it as YAML; the output can serve as a stored baseline."""
    project = _single(spec, config, rev, Tuning(expand_refs=expand_refs, flatten_allof=flatten_allof))
    header: dict[str, Any] = {"fingerprint": fingerprint(project)}
    if not _is_baseline(project, rev) and (ids := _ids(None, project, files_at(project.root, rev))):
        header["knowhow"] = sorted(ids)
    write(dump(_load(project, rev), with_source=with_source, header=header), output)


@dataclass(frozen=True)
class Judged:
    verdict: Verdict
    a: Document
    b: Document
    labels: tuple[str, str]
    knowhow: Knowhow


def evaluate(specs: list[Path] | None = None, base: str | None = None, head: str | None = None,
             config: Path | None = None, knowhow: list[Path] | None = None, policy: Path | None = None,
             tuning: Tuning = Tuning(), *, check: bool = False) -> Judged:
    """Load A and B as the CLI does, diff them (plus drift with *check*) and judge the changes."""
    a, b, labels, project = _pair(specs, base, head, config, tuning, single=check)
    kh, options = _knowhow(knowhow, project), project.diff.resolve()
    if base:
        kh = kh.active(_base_ids(knowhow, project, base))
    changes = structural_diff(a, b, options) + (drift(kh, b, options) if check else [])
    return Judged(judge(changes, a, b, kh, _policy(policy, project)), a, b, labels, kh)


def _report(fmt: Format, specs: list[Path] | None, base: str | None, head: str | None,
            config: Path | None, knowhow: list[Path] | None, policy: Path | None, tuning: Tuning,
            show_suppressed: bool, output: Path | None, *, check: bool = False) -> Verdict:
    j = evaluate(specs, base, head, config, knowhow, policy, tuning, check=check)
    write(render(fmt, j.verdict, j.a, j.b, labels=j.labels, show_suppressed=show_suppressed), output)
    return j.verdict


@app.command()
@errors
def diff(specs: Specs = None, base: Base = None, head: Head = None, config: Config = None,
         fmt: Annotated[Format, typer.Option("--format", "-f")] = "text",
         knowhow: KnowhowOpt = None, policy: PolicyOpt = None, ignore_attr: IgnoreAttr = None,
         expand_refs: ExpandRefs = False, flatten_allof: FlattenAllOf = False,
         detect_renames: DetectRenames = False, show_suppressed: ShowSuppressed = False,
         output: Output = None,
         exit_code: Annotated[bool, typer.Option("--exit-code", help="Exit 1 if anything changed")] = False,
         no_descriptions: Annotated[bool, typer.Option("--no-descriptions", hidden=True)] = False) -> None:
    """Show what changed between A and B."""
    tuning = Tuning((*(ignore_attr or ()), *(["doc"] if no_descriptions else [])),
                    expand_refs, flatten_allof, detect_renames)
    verdict = _report(fmt, specs, base, head, config, knowhow, policy, tuning, show_suppressed, output)
    if exit_code and any(f.status != "suppressed" for f in verdict.findings):
        raise typer.Exit(1)


@app.command()
@errors
def check(specs: CheckSpecs = None, base: Base = None, head: Head = None, config: Config = None,
          fmt: Annotated[Format, typer.Option("--format", "-f")] = "md",
          knowhow: KnowhowOpt = None, policy: PolicyOpt = None, ignore_attr: IgnoreAttr = None,
          expand_refs: ExpandRefs = False, flatten_allof: FlattenAllOf = False,
          detect_renames: DetectRenames = False, show_suppressed: ShowSuppressed = False,
          output: Output = None) -> None:
    """Diff + know-how + policy + drift; exit 1 on unexplained findings at a fail_on severity.

    Without --base (or with one spec file) only HEAD is checked: drift and expect entries.
    """
    tuning = Tuning(tuple(ignore_attr or ()), expand_refs, flatten_allof, detect_renames)
    if not _report(fmt, specs, base, head, config, knowhow, policy, tuning, show_suppressed, output,
                   check=True).ok:
        raise typer.Exit(1)


@app.command()
@errors
def show(selector: Annotated[str, typer.Argument(help="e.g. 'api:schemas/Payment'")],
         spec: Spec = None, config: Config = None, rev: Rev = None, output: Output = None,
         expand_refs: ExpandRefs = False, flatten_allof: FlattenAllOf = False) -> None:
    """Print one node of the tree."""
    project = _single(spec, config, rev, Tuning(expand_refs=expand_refs, flatten_allof=flatten_allof))
    node = _load(project, rev).resolve(selector)
    if node is None:
        raise ValueError(f"{selector}: no such node")
    write(dump_obj({node.name or selector: node_to_dict(node)}), output)


@app.command(hidden=True)
@errors
def parse(spec: Annotated[Path, typer.Argument()], output: Output = None) -> None:
    """Deprecated alias of ``extract SPEC``."""
    typer.echo("note: 'parse' is deprecated; use 'extract'", err=True)
    write(dump(_load(_single(spec, None, None, Tuning()), None)), output)


@app.command()
@errors
def init(force: Annotated[bool, typer.Option("--force", help="Overwrite an existing file")] = False) -> None:
    """Write a starter specprism.yaml in the current directory."""
    path = Path(FILENAME)
    if path.exists() and not force:
        raise ValueError(f"{FILENAME} exists (use --force to overwrite)")
    path.write_text(TEMPLATE, encoding="utf-8")
    typer.echo(f"Written to {path}; edit its sources, then run 'specprism extract'", err=True)


# -- know-how ---------------------------------------------------------------

@knowhow_app.command("lint")
@errors
def knowhow_lint(paths: Annotated[list[Path] | None,
                                  typer.Argument(help="Know-how files or directories")] = None,
                 specs: Annotated[list[Path] | None,
                                  typer.Option("--spec", help="Spec to resolve selectors in")] = None,
                 config: Config = None, base: Base = None, head: Head = None,
                 ci: Annotated[bool, typer.Option("--ci", help="Unreviewed AI drafts are errors")] = False,
                 ) -> None:
    """Check ids, provenance, and that literal selectors exist in the given specs or revisions."""
    project = None if specs else _project(config, required=False)
    revs = [r for r in (base, head) if r] or [None]
    docs = ([_load(_implicit(s), None) for s in specs or ()]
            or [_load(project, r) for r in revs if project])
    issues = lint(_knowhow(paths, project), docs, ci=ci)
    for issue in issues:
        typer.echo(str(issue), err=True)
    if any(i.level == "error" for i in issues):
        raise typer.Exit(1)


@knowhow_app.command("stale")
@errors
def knowhow_stale(specs: Specs = None, base: Base = None, head: Head = None, config: Config = None,
                  knowhow: KnowhowOpt = None, ignore_attr: IgnoreAttr = None,
                  detect_renames: DetectRenames = False) -> None:
    """List known_change entries that explain nothing between A and B."""
    tuning = Tuning(tuple(ignore_attr or ()), detect_renames=detect_renames)
    a, b, _, project = _pair(specs, base, head, config, tuning)
    kh = _knowhow(knowhow, project)
    if base:
        kh = kh.active(_base_ids(knowhow, project, base))
    for e in stale(kh, structural_diff(a, b, project.diff.resolve()), a, b):
        typer.echo(f"{e.id}: {e.match}")


@knowhow_app.command("migrate")
@errors
def knowhow_migrate(old: Annotated[Path, typer.Argument(help="Know-how v2 file")],
                    spec_a: Annotated[Path | None, typer.Option("--a", help="Old spec")] = None,
                    spec_b: Annotated[Path | None, typer.Option("--b", help="New spec")] = None,
                    namespace: Annotated[str, typer.Option("--namespace")] = "api",
                    output: Output = None) -> None:
    """Convert a v2 know-how file (dotted paths) to v3 (selectors)."""
    docs = [_load(_implicit(p), None) if p else None for p in (spec_a, spec_b)]
    result = migrate(yaml.safe_load(old.read_text(encoding="utf-8")) or {}, *docs, namespace=namespace)
    for w in result.warnings:
        typer.echo(f"warning: {w}", err=True)
    write(dump_obj(result.data), output)


# -- pyrules ----------------------------------------------------------------

RuleRefs = Annotated[list[str], typer.Argument(help="Rule files, or preset:<name>")]
Globs = Annotated[list[str] | None, typer.Option(help="Glob (repeatable)")]


@rules_app.command("lint")
@errors
def rules_lint(refs: RuleRefs) -> None:
    """Check rule files: schema, predicates and placeholders per node type, regexes, shared groups."""
    failed = 0
    for ref in refs:
        try:
            RuleFile.load([ref], Path.cwd())
        except ValueError as e:
            typer.echo(f"error: {_message(e)}", err=True)
            failed += 1
    if not failed:
        for w in rules_lint_warnings(RuleFile.load(refs, Path.cwd())):
            typer.echo(f"warning: {w}", err=True)
    if failed:
        raise typer.Exit(1)


@rules_app.command("test")
@errors
def rules_test(refs: RuleRefs,
               include: Globs = None, exclude: Globs = None,
               roots: Annotated[list[str] | None, typer.Option("--root", help="Module root")] = None,
               limit: Annotated[int, typer.Option("--limit", help="Matches shown per rule")] = 20) -> None:
    """Run rules on the files under the current directory and show what they match."""
    rules = RuleFile.load(refs, Path.cwd())
    found = corpus(files_at(Path.cwd(), None), include or [], exclude or [], roots or ["src"])
    by_rule: dict[str, list[Hit]] = {r.id: [] for r in rules.rules}
    for hit in hits(rules, found):
        by_rule[hit.rule.id].append(hit)
    for rule in rules.rules:
        show_hits(f"{rule.id} -> {rule.group}", by_rule[rule.id], limit)


def show_hits(title: str, matched: list[Hit], limit: int, *, err: bool = False) -> None:
    typer.echo(f"{title}: {len(matched)} match{'es' * (len(matched) != 1)}", err=err)
    for hit in matched[:limit]:
        typer.echo(f"  {hit.node.name}  {hit.item.where}", err=err)
    if len(matched) > limit:
        typer.echo(f"  ... {len(matched) - limit} more", err=err)


# -- plugins ----------------------------------------------------------------

PLUGINS = "specprism.cli"


def main() -> None:
    """The ``specprism`` command: the core commands plus installed command groups."""
    for ep in entry_points(group=PLUGINS):
        try:
            app.add_typer(ep.load(), name=ep.name)
        except ImportError:
            continue                    # an extra that is not installed
    app()
