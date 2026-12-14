"""
cli.py  -  ``specprism ai``: drafting with a model (the experimental ``ai`` extra).

Added to the ``specprism`` command only when the extra is installed
(``pip install 'specprism[ai]'``); the core commands never call a model.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import anthropic  # noqa: F401  (the extra: without it this group is not offered)
import typer

from ..cli import (
    Base,
    CheckSpecs,
    Config,
    DetectRenames,
    Globs,
    Head,
    IgnoreAttr,
    KnowhowOpt,
    Output,
    PolicyOpt,
    Tuning,
    errors,
    evaluate,
    show_hits,
    write,
)
from ..core.gitio import files_at
from ..core.serialize import dump_obj
from ..extractors.pyrules import corpus
from . import Provider, get
from . import knowhow as ai_knowhow
from . import rules as ai_rules

app = typer.Typer(no_args_is_help=True,
                  help="Experimental: draft know-how and pyrules rules with a model; drafts are checked, "
                       "then reviewed.")

ProviderOpt = Annotated[str, typer.Option("--provider", help="Model provider")]
ModelOpt = Annotated[str | None, typer.Option("--model", help="Model id (default: the provider's)")]


def provider(name: str, model: str | None) -> Provider:
    return get(name, model)


@app.command("draft-knowhow")
@errors
def draft_knowhow(texts: Annotated[list[Path], typer.Option(
                      "--from", help="A text that explains the change: PR body, ADR, notes (repeatable)")],
                  specs: CheckSpecs = None, base: Base = None, head: Head = None, config: Config = None,
                  knowhow: KnowhowOpt = None, policy: PolicyOpt = None, ignore_attr: IgnoreAttr = None,
                  detect_renames: DetectRenames = False,
                  explain_only: Annotated[bool, typer.Option(
                      "--explain-only", help="Draft notes only, as a Markdown PR comment")] = False,
                  provider_name: ProviderOpt = "anthropic", model: ModelOpt = None, output: Output = None) -> None:
    """Draft know-how entries for unexplained changes from people's texts; review before use."""
    tuning = Tuning(tuple(ignore_attr or ()), detect_renames=detect_renames)
    j = evaluate(specs, base, head, config, knowhow, policy, tuning, check=True)
    changes = [f.change for f in j.verdict.findings if f.status == "unexplained"]
    if not changes:
        typer.echo("nothing to explain: every change is explained or suppressed", err=True)
        return
    llm = provider(provider_name, model)
    found = ai_knowhow.draft(llm, changes, {str(p): p.read_text(encoding="utf-8") for p in texts},
                             j.knowhow, j.a, j.b, kinds=["note"] if explain_only else ai_knowhow.KINDS)
    for why in found.dropped:
        typer.echo(f"dropped {why}", err=True)
    if explain_only:
        write(ai_knowhow.markdown(found, llm.model), output)
    else:
        write(f"# AI draft ({llm.model}): review each entry, set provenance.reviewed_by, then commit.\n"
              + dump_obj({"version": 3, "entries": found.entries}), output)
    typer.echo(f"{len(found.entries)} drafted, {len(found.dropped)} dropped, "
               f"for {len(changes)} unexplained change{'s' * (len(changes) != 1)}", err=True)


@app.command("draft-rules")
@errors
def draft_rules(example: Annotated[str, typer.Option("--example", help="path.py:Name of a definition to match")],
                describe: Annotated[str, typer.Option("--describe", help="What to match, and what to record")],
                include: Globs = None, exclude: Globs = None,
                roots: Annotated[list[str] | None, typer.Option("--root", help="Module root")] = None,
                limit: Annotated[int, typer.Option("--limit", help="Matches shown")] = 20,
                provider_name: ProviderOpt = "anthropic", model: ModelOpt = None, output: Output = None) -> None:
    """Draft a pyrules rule from an example and a description; shows what it matches."""
    found = corpus(files_at(Path.cwd(), None), include or [], exclude or [], roots or ["src"])
    llm = provider(provider_name, model)
    d = ai_rules.draft(llm, found, example, describe)
    typer.echo(d.explanation, err=True)
    show_hits(f"{d.rule['id']} -> {d.rule['group']}", d.matches, limit, err=True)
    if not d.example_matched:
        typer.echo(f"warning: the rule does not match the example {example}", err=True)
    write(f"# AI draft ({llm.model}) from {example}: review it, then try it with 'specprism rules test'.\n"
          + dump_obj({"version": 1, "rules": [d.rule]}), output)
