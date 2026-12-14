"""
pyrules  -  Python sources -> IR, driven by a rule file (static: ``ast`` only).

Source configuration::

    - namespace: code
      extractor: pyrules
      include: ["src/**/*.py"]          # default: every .py file
      exclude: ["**/tests/**"]
      rules: [preset:pydantic, rules/python.rules.yaml]
      roots: [src]                      # stripped to get module names (default: [src])

Rule files are read from the working tree, so both sides of a diff use the
same rules.  Presets ship with the package (``preset:pydantic``,
``preset:dataclasses``, ``preset:typer``).

Layout: ``<namespace>/<group>/<name>`` (``py.class`` / ``py.function`` /
``py.call`` / ``py.assign``), with one ``py.group`` child per ``collect``
entry.  A name that is not a literal is skipped with a warning; two matches
with the same name in one group are an error naming both locations.
"""

from __future__ import annotations

import warnings
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from ...core.config import Source
from ...core.gitio import Files, select
from ...core.ir import Node
from .index import Corpus, Item, Module
from .model import Names, Rule, RuleFile
from .values import collect, make_node, render

GROUP = "py.group"


class PyRulesConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rules: Names
    roots: list[str] = ["src"]


def module_name(path: str, roots: list[str]) -> tuple[str, bool]:
    """Dotted module name for *path*, and whether it is a package ``__init__``."""
    rel = next((path[len(r) + 1:] for r in roots if path.startswith(r.rstrip("/") + "/")), path)
    parts = rel.removesuffix(".py").split("/")
    package = parts[-1] == "__init__"
    return ".".join(parts[:-1] if package else parts), package


def corpus(files: Files, include: list[str], exclude: list[str], roots: list[str]) -> Corpus:
    paths = select(files.paths(), include or ["**/*.py"], exclude)
    return Corpus(Module(p, *module_name(p, roots), files.read(p)) for p in paths if p.endswith(".py"))


@dataclass(frozen=True)
class Hit:
    rule: Rule
    item: Item
    node: Node


def hits(rules: RuleFile, corpus: Corpus) -> Iterator[Hit]:
    """Every rule match as a finished node, in rule then source order."""
    for rule in rules.rules:
        for item in corpus.of(rule.match.node):
            if not corpus.matches(rule.match, item):
                continue
            name = render(rule.name, item)
            if name is None or name[1] or not str(name[0]):
                warnings.warn(f"{rule.id}: {item.where}: name {rule.name!r} has no literal value; skipped",
                              stacklevel=2)
                continue
            node = make_node(f"py.{item.kind}", str(name[0]), item, item.node,
                         {k: render(t, item) for k, t in rule.attrs.items()})
            for group, spec in rule.collect.items():
                children, ordered = collect(item, spec)
                if children:
                    g = node.add(Node(kind=GROUP, name=group, ordered=ordered))
                    for child in children:
                        g.add(child)
            yield Hit(rule, item, node)


def extract(rules: RuleFile, corpus: Corpus, namespace: str) -> Node:
    ns = Node(kind="py.namespace", name=namespace)
    for hit in hits(rules, corpus):
        group = ns.children.get(hit.rule.group) or ns.add(Node(kind=GROUP, name=hit.rule.group))
        if (twin := group.children.get(hit.node.name)) is not None:
            a, b = twin.source, hit.node.source
            raise ValueError(f"{hit.rule.id}: duplicate name {hit.node.name!r} in group "
                             f"{hit.rule.group!r}: {a.file}:{a.line} and {b.file}:{b.line}")  # type: ignore[union-attr]
        group.add(hit.node)
    return ns


class PyRules:
    """Plugin entry point."""

    id = "pyrules"

    def extract(self, source: Source, files: Files, root: Path) -> Node:
        cfg = PyRulesConfig(**source.options)
        rules = RuleFile.load(cfg.rules, root)
        return extract(rules, corpus(files, source.include, source.exclude, cfg.roots), source.namespace)
