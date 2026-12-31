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

The commands are thin wrappers around :mod:`.service`, which does the work.
Command groups from other packages or extras are found through the
``specprism.cli`` entry-point group and added by :func:`main`.  When one of
specprism's own groups cannot load because its extra is not installed, its
name stays a command that says how to install it (``specprism mcp`` needs
``specprism[mcp]``) and exits 2.
"""

from __future__ import annotations

import functools
import sys
import warnings
from collections.abc import Callable
from importlib.metadata import entry_points, version
from pathlib import Path
from typing import Annotated, Any, TypeVar

import typer
import yaml

from . import service, starter
from .core.config import FILENAME
from .core.knowhow import migrate
from .core.policy import Verdict
from .core.report import Format, render
from .core.serialize import dump, dump_obj, node_to_dict
from .extractors.pyrules import Hit
from .extractors.pyrules.model import RuleFile
from .service import ERRORS, Tuning, evaluate, message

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
                  typer.Argument(help="Two spec files (PATH or REV:PATH)", show_default=False)]
CheckSpecs = Annotated[list[Path] | None,
                      typer.Argument(help="One or two spec files (PATH or REV:PATH)", show_default=False)]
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
Export = Annotated[str | None, typer.Option(
    "--export", help="Shell command that writes generated sources (e.g. an app's OpenAPI export), run "
                     "in the working tree and in a temporary checkout of a git --base")]
ExpandRefs = Annotated[bool, typer.Option("--expand-refs", help="OpenAPI: inline components where used")]
FlattenAllOf = Annotated[bool, typer.Option("--flatten-allof", help="OpenAPI: merge allOf of plain objects")]
DetectRenames = Annotated[bool, typer.Option("--detect-renames", help="Pair removed + added look-alikes")]


# ---------------------------------------------------------------------------
# Plumbing
# ---------------------------------------------------------------------------

def errors(fn: F) -> F:
    """Report expected failures as ``error: ...`` with exit code 2."""

    @functools.wraps(fn)
    def run(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except ERRORS as e:
            typer.echo(f"error: {message(e)}", err=True)
            raise typer.Exit(2) from None

    return run  # type: ignore[return-value]


def _show_warning(message: Any, *_: Any, **__: Any) -> None:
    typer.echo(f"warning: {message}", err=True)


warnings.showwarning = _show_warning


def _terminal() -> bool:
    """Whether stdout is a terminal: ``check`` then defaults to ``plain`` (ADR 0013)."""
    return sys.stdout.isatty()


def write(text: str, output: Path | None) -> None:
    if output:
        output.write_text(text, encoding="utf-8")
        typer.echo(f"Written to {output}", err=True)
    else:
        sys.stdout.write(text)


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
    doc, header = service.extract(spec, config, rev, Tuning(expand_refs=expand_refs, flatten_allof=flatten_allof))
    write(dump(doc, with_source=with_source, header=header), output)


def _report(fmt: Format, specs: list[Path] | None, base: str | None, head: str | None,
            config: Path | None, knowhow: list[Path] | None, policy: Path | None, tuning: Tuning,
            show_suppressed: bool, output: Path | None, *, check: bool = False,
            export: str | None = None) -> Verdict:
    j = evaluate(specs, base, head, config, knowhow, policy, tuning, check=check, export=export)
    write(render(fmt, j.verdict, j.a, j.b, labels=j.labels, show_suppressed=show_suppressed), output)
    return j.verdict


@app.command()
@errors
def diff(specs: Specs = None, base: Base = None, head: Head = None, config: Config = None,
         fmt: Annotated[Format, typer.Option("--format", "-f")] = "text",
         knowhow: KnowhowOpt = None, policy: PolicyOpt = None, ignore_attr: IgnoreAttr = None,
         expand_refs: ExpandRefs = False, flatten_allof: FlattenAllOf = False,
         detect_renames: DetectRenames = False, show_suppressed: ShowSuppressed = False,
         output: Output = None, export: Export = None,
         exit_code: Annotated[bool, typer.Option("--exit-code", help="Exit 1 if anything changed")] = False,
         no_descriptions: Annotated[bool, typer.Option("--no-descriptions", hidden=True)] = False) -> None:
    """Show what changed between A and B."""
    tuning = Tuning((*(ignore_attr or ()), *(["doc"] if no_descriptions else [])),
                    expand_refs, flatten_allof, detect_renames)
    verdict = _report(fmt, specs, base, head, config, knowhow, policy, tuning, show_suppressed, output,
                      export=export)
    if exit_code and any(f.status != "suppressed" for f in verdict.findings):
        raise typer.Exit(1)


@app.command()
@errors
def check(specs: CheckSpecs = None, base: Base = None, head: Head = None, config: Config = None,
          fmt: Annotated[Format | None, typer.Option(
              "--format", "-f", help="Default: plain in a terminal, else md")] = None,
          knowhow: KnowhowOpt = None, policy: PolicyOpt = None, ignore_attr: IgnoreAttr = None,
          expand_refs: ExpandRefs = False, flatten_allof: FlattenAllOf = False,
          detect_renames: DetectRenames = False, show_suppressed: ShowSuppressed = False,
          output: Output = None, export: Export = None) -> None:
    """Diff + know-how + policy + drift; exit 1 on unexplained findings at a fail_on severity.

    Without --base (or with one spec file) only HEAD is checked: drift and expect entries.
    """
    tuning = Tuning(tuple(ignore_attr or ()), expand_refs, flatten_allof, detect_renames)
    fmt = fmt or ("plain" if output is None and _terminal() else "md")
    if not _report(fmt, specs, base, head, config, knowhow, policy, tuning, show_suppressed, output,
                   check=True, export=export).ok:
        raise typer.Exit(1)


@app.command()
@errors
def show(selector: Annotated[str, typer.Argument(help="e.g. 'api:schemas/Payment'")],
         spec: Spec = None, config: Config = None, rev: Rev = None, output: Output = None,
         expand_refs: ExpandRefs = False, flatten_allof: FlattenAllOf = False) -> None:
    """Print one node of the tree."""
    node = service.show(selector, spec, config, rev, Tuning(expand_refs=expand_refs, flatten_allof=flatten_allof))
    write(dump_obj({node.name or selector: node_to_dict(node)}), output)


@app.command(hidden=True)
@errors
def parse(spec: Annotated[Path, typer.Argument()], output: Output = None) -> None:
    """Deprecated alias of ``extract SPEC``."""
    typer.echo("note: 'parse' is deprecated; use 'extract'", err=True)
    write(dump(service.extract(spec)[0]), output)


@app.command()
@errors
def init(force: Annotated[bool, typer.Option("--force", help="Overwrite existing files")] = False,
         spec_only: Annotated[bool, typer.Option(
             "--spec-only", help="Skip the Python example and rename rule even if Python files exist")] = False,
         fastapi: Annotated[str | None, typer.Option(
             "--fastapi", help="Set up the FastAPI app module:attribute (e.g. app.main:app), read through its "
                               "OpenAPI export")] = None,
         spec: Annotated[str | None, typer.Option(
             "--spec", help="With --fastapi or --export: the committed spec that the code's export must "
                            "agree with")] = None,
         export: Annotated[str | None, typer.Option(
             "--export", help="Set up any framework through the command that writes its OpenAPI or "
                              "Swagger 2.0 document (e.g. './gradlew generateOpenApiDocs'); needs --output")] = None,
         output: Annotated[str | None, typer.Option(
             "--output", help="With --export: the file the command writes")] = None,
         ) -> None:
    """Write a starter specprism.yaml (and, with --fastapi or --export, drift checks)."""
    out = starter.files(fastapi, spec, export, output, spec_only=spec_only)
    if not force and (found := [p for p in out if Path(p).exists()]):
        raise ValueError(f"{', '.join(found)} exist{'s' * (len(found) == 1)} (use --force to overwrite)")
    for name, text in out.items():
        Path(name).parent.mkdir(parents=True, exist_ok=True)
        Path(name).write_text(text, encoding="utf-8")
        typer.echo(f"Written {name}", err=True)
    typer.echo(starter.next_step(fastapi, export), err=True)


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
    issues = service.lint_knowhow(paths, specs, config, base, head, ci=ci)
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
    for e in service.stale_knowhow(specs, base, head, config, knowhow, tuning):
        typer.echo(f"{e.id}: {e.match}")


@knowhow_app.command("migrate")
@errors
def knowhow_migrate(old: Annotated[Path, typer.Argument(help="Know-how v2 file")],
                    spec_a: Annotated[Path | None, typer.Option("--a", help="Old spec")] = None,
                    spec_b: Annotated[Path | None, typer.Option("--b", help="New spec")] = None,
                    namespace: Annotated[str, typer.Option("--namespace")] = "api",
                    output: Output = None) -> None:
    """Convert a v2 know-how file (dotted paths) to v3 (selectors)."""
    docs = [service.load(service.implicit(p), None) if p else None for p in (spec_a, spec_b)]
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
    issues = service.lint_rules(refs, Path.cwd())
    for issue in issues:
        typer.echo(f"{issue.level}: {issue.message}", err=True)
    if any(i.level == "error" for i in issues):
        raise typer.Exit(1)


@rules_app.command("test")
@errors
def rules_test(refs: RuleRefs,
               include: Globs = None, exclude: Globs = None,
               roots: Annotated[list[str] | None, typer.Option("--root", help="Module root")] = None,
               limit: Annotated[int, typer.Option("--limit", help="Matches shown per rule")] = 20) -> None:
    """Run rules on the files under the current directory and show what they match."""
    found = service.rule_hits(refs, Path.cwd(), include, exclude, roots)
    for rule in RuleFile.load(refs, Path.cwd()).rules:
        show_hits(f"{rule.id} -> {rule.group}", [h for h in found if h.rule.id == rule.id], limit)


def show_hits(title: str, matched: list[Hit], limit: int) -> None:
    typer.echo(f"{title}: {len(matched)} match{'es' * (len(matched) != 1)}")
    for hit in matched[:limit]:
        typer.echo(f"  {hit.node.name}  {hit.item.where}")
    if len(matched) > limit:
        typer.echo(f"  ... {len(matched) - limit} more")


# -- plugins ----------------------------------------------------------------

PLUGINS = "specprism.cli"


def _missing(extra: str) -> Callable[[], None]:
    """A stand-in for a command group of ours whose extra is not installed."""
    def run() -> None:
        typer.echo(f"error: install with: uv tool install 'specprism[{extra}]'", err=True)
        raise typer.Exit(2)

    return run


def main() -> None:
    """The ``specprism`` command: the core commands plus installed command groups."""
    for ep in entry_points(group=PLUGINS):
        try:
            app.add_typer(ep.load(), name=ep.name)
        except ImportError:
            if ep.value.startswith("specprism."):          # one of ours, its extra not installed
                app.command(ep.name, help=f"Needs the '{ep.name}' extra.",
                            context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
                            )(_missing(ep.name))
    app()
