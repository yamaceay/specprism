"""
index.py  -  Parse Python files (never import them) into matchable items.

Every class, function, call, and module- or class-level assignment becomes
an :class:`Item`.  Names are resolved through the file's module-level
imports and definitions only (``import pydantic as pd`` makes ``pd.BaseModel``
resolve to ``pydantic.BaseModel``); there is no type inference.  ``bases_any``
also follows bases that are classes of the corpus itself, so a model that
extends a project base model still matches.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from functools import cached_property

from .model import Match, NodeType


@dataclass
class Module:
    path: str
    name: str
    is_package: bool
    text: str
    tree: ast.Module = field(init=False)
    aliases: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        try:
            self.tree = ast.parse(self.text, filename=self.path)
        except SyntaxError as e:
            raise ValueError(f"{self.path}:{e.lineno}: {e.msg}") from None
        for stmt in self.tree.body:
            match stmt:
                case ast.Import(names=names):
                    for a in names:       # `import a.b` binds `a`; `import a.b as c` binds a.b
                        bound = a.asname or a.name.split(".")[0]
                        self.aliases[bound] = a.name if a.asname else bound
                case ast.ImportFrom(module=mod, level=level, names=names):
                    base = self._absolute(mod or "", level)
                    for a in names:
                        self.aliases[a.asname or a.name] = f"{base}.{a.name}" if base else a.name
                case ast.ClassDef(name=n) | ast.FunctionDef(name=n) | ast.AsyncFunctionDef(name=n):
                    self.aliases[n] = f"{self.name}.{n}"

    def _absolute(self, mod: str, level: int) -> str:
        if not level:
            return mod
        parts = self.name.split(".")
        keep = len(parts) - level + (1 if self.is_package else 0)
        return ".".join([*parts[:max(keep, 0)], *([mod] if mod else [])])

    def text_of(self, node: ast.AST) -> str:
        return ast.get_source_segment(self.text, node) or ast.unparse(node)

    def names(self, expr: ast.expr) -> set[str]:
        """The expression as written and, for a dotted name, as resolved through imports."""
        written = ast.unparse(expr)
        head, _, rest = written.partition(".")
        if not all(p.isidentifier() for p in written.split(".")) or head not in self.aliases:
            return {written}
        return {written, self.aliases[head] + (f".{rest}" if rest else "")}

    def resolved(self, expr: ast.expr) -> str:
        return max(self.names(expr), key=len)


@dataclass
class Item:
    kind: NodeType
    node: ast.AST
    module: Module
    scope: tuple[str, ...]           # enclosing classes / functions
    name: str
    in_class: bool                   # defined directly in a class body

    @property
    def qualname(self) -> str:
        return ".".join([self.module.name, *self.scope, self.name] if self.kind != "call"
                        else [self.module.name, *self.scope])

    @property
    def where(self) -> str:
        return f"{self.module.path}:{self.node.lineno}"  # type: ignore[attr-defined]

    def decorators(self) -> list[ast.expr]:
        return list(getattr(self.node, "decorator_list", []))


def callee(expr: ast.expr) -> ast.expr:
    return expr.func if isinstance(expr, ast.Call) else expr


class _Indexer(ast.NodeVisitor):
    def __init__(self, module: Module) -> None:
        self.module, self.items, self.scope = module, [], []      # scope: (name, is_function)

    def add(self, kind: NodeType, node: ast.AST, name: str) -> None:
        in_class = bool(self.scope) and not self.scope[-1][1]
        self.items.append(Item(kind, node, self.module, tuple(n for n, _ in self.scope), name, in_class))

    def _scoped(self, node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef, kind: NodeType) -> None:
        self.add(kind, node, node.name)
        self.scope.append((node.name, kind == "function"))
        self.generic_visit(node)
        self.scope.pop()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._scoped(node, "class")

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._scoped(node, "function")

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._scoped(node, "function")

    def visit_Call(self, node: ast.Call) -> None:
        self.add("call", node, ast.unparse(node.func))
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign | ast.AnnAssign) -> None:
        if not any(is_fn for _, is_fn in self.scope):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Name):
                    self.add("assign", node, t.id)
        self.generic_visit(node)

    visit_AnnAssign = visit_Assign


class Corpus:
    """All items of a set of modules, with cross-file class lookup."""

    def __init__(self, modules: Iterable[Module]) -> None:
        self.modules = list(modules)
        self.items: list[Item] = []
        for m in self.modules:
            indexer = _Indexer(m)
            indexer.visit(m.tree)
            self.items += indexer.items

    @cached_property
    def classes(self) -> dict[str, Item]:
        return {i.qualname: i for i in self.items if i.kind == "class"}

    def of(self, kind: NodeType) -> Iterator[Item]:
        return (i for i in self.items if i.kind == kind)

    def bases_match(self, item: Item, patterns: list[str], seen: frozenset[str] = frozenset()) -> bool:
        for base in item.node.bases:  # type: ignore[attr-defined]
            names = item.module.names(base)
            if any_glob(names, patterns):
                return True
            parent = self.classes.get(item.module.resolved(base))
            if parent and parent.qualname not in seen and self.bases_match(
                    parent, patterns, seen | {item.qualname}):
                return True
        return False

    def matches(self, m: Match, item: Item) -> bool:
        if item.kind != m.node:
            return False
        if m.name_regex is not None and not re.fullmatch(m.name_regex, item.name):
            return False
        if m.in_module_glob is not None and not fnmatchcase(item.module.name, m.in_module_glob):
            return False
        if m.bases_any is not None and not self.bases_match(item, m.bases_any):
            return False
        if m.has_class_attr is not None and class_attr(item, m.has_class_attr) is None:
            return False
        if m.decorated_with_any is not None and not any(
                any_glob(item.module.names(callee(d)), m.decorated_with_any) for d in item.decorators()):
            return False
        return m.callee_any is None or any_glob(item.module.names(item.node.func),  # type: ignore[attr-defined]
                                                m.callee_any)


def any_glob(names: set[str], patterns: list[str]) -> bool:
    return any(fnmatchcase(n, p) for n in names for p in patterns)


def class_attr(item: Item, name: str) -> ast.expr | None:
    """The value assigned to *name* in the class body (``None`` if absent or bare-annotated)."""
    for stmt in item.node.body:  # type: ignore[attr-defined]
        targets = (stmt.targets if isinstance(stmt, ast.Assign)
                   else [stmt.target] if isinstance(stmt, ast.AnnAssign) and stmt.value else [])
        if any(isinstance(t, ast.Name) and t.id == name for t in targets):
            return stmt.value  # type: ignore[union-attr]
    return None
