"""
values.py  -  Placeholders and collectors: turn matched items into IR values.

Every value is a literal (``ast.literal_eval`` of a scalar, or a list / tuple
of scalars) or, failing that, its source text flagged as dynamic.
"""

from __future__ import annotations

import ast
from collections.abc import Callable

from ...core.ir import AttrValue, Node, SourceRef
from .index import Item, Module, any_glob, callee, class_attr
from .model import PLACEHOLDER, Collect

Value = tuple[AttrValue, bool]          # (value, dynamic)

FIELD_CALLS = ["Field", "*.Field", "field", "*.field"]     # pydantic.Field, dataclasses.field


def literal(expr: ast.expr | None, module: Module) -> Value | None:
    if expr is None:
        return None
    try:
        v = ast.literal_eval(expr)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return module.text_of(expr), True
    if isinstance(v, tuple):
        v = list(v)
    scalar = (str, int, float, bool, type(None))
    if isinstance(v, scalar) or (isinstance(v, list) and all(isinstance(x, scalar) for x in v)):
        return v, False
    return module.text_of(expr), True


def make_node(kind: str, name: str, item: Item, at: ast.AST, attrs: dict[str, Value | None]) -> Node:
    """A node with the given attrs; ``None`` values are left out, dynamic ones flag the node."""
    kept = {k: v for k, v in attrs.items() if v is not None}
    out: dict[str, AttrValue] = {k: val for k, (val, _) in kept.items()}
    if any(dyn for _, dyn in kept.values()):
        out["dynamic"] = True
    src = SourceRef(file=item.module.path, line=at.lineno,  # type: ignore[attr-defined]
                    end_line=getattr(at, "end_lineno", None))
    return Node(kind=kind, name=name, attrs=out, source=src)


def _text(item: Item, expr: ast.expr | None) -> Value | None:
    return None if expr is None else (item.module.text_of(expr), False)


# ---------------------------------------------------------------------------
# Placeholders
# ---------------------------------------------------------------------------

def placeholder(item: Item, ph: str) -> Value | None:
    key, *args = ph.split(":")
    node, module = item.node, item.module
    match key:
        case "name":
            return item.name, False
        case "qualname":
            return item.qualname, False
        case "module":
            return module.name, False
        case "bases":
            return [module.resolved(b) for b in node.bases], False  # type: ignore[attr-defined]
        case "class_attr":
            return literal(class_attr(item, args[0]), module)
        case "decorator_arg":
            pattern, index = args[0], int(args[1])
            for d in item.decorators():
                if isinstance(d, ast.Call) and any_glob(module.names(d.func), [pattern]):
                    return literal(d.args[index], module) if index < len(d.args) else None
            return None
        case "arg":
            index = int(args[0])
            call_args = node.args  # type: ignore[attr-defined]
            return literal(call_args[index], module) if index < len(call_args) else None
        case "kwarg":
            return literal(next((k.value for k in node.keywords  # type: ignore[attr-defined]
                                 if k.arg == args[0]), None), module)
        case "value":
            return literal(node.value, module)  # type: ignore[attr-defined]
    raise ValueError(f"unknown placeholder {{{ph}}}")


def render(template: str, item: Item) -> Value | None:
    """Fill *template*; ``None`` when a placeholder has no value."""
    if (m := PLACEHOLDER.fullmatch(template)) is not None:
        return placeholder(item, m.group(1))
    values = [placeholder(item, ph) for ph in PLACEHOLDER.findall(template)]
    if any(v is None for v in values):
        return None
    it = iter(values)
    text = PLACEHOLDER.sub(lambda _: str(next(it)[0]), template)  # type: ignore[index]
    return text, any(dyn for _, dyn in values)  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Collectors
# ---------------------------------------------------------------------------

def _body(item: Item) -> list[ast.stmt]:
    return list(getattr(item.node, "body", []))


def _methods(item: Item) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    return [s for s in _body(item) if isinstance(s, ast.FunctionDef | ast.AsyncFunctionDef)]


def _decorators(item: Item, fn: ast.FunctionDef | ast.AsyncFunctionDef) -> Value | None:
    names = [item.module.resolved(callee(d)) for d in fn.decorator_list]
    return (names, False) if names else None


def annotated_assignments(item: Item, _: list[str]) -> list[Node]:
    out = []
    for s in _body(item):
        if not (isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name)):
            continue
        annotation = item.module.text_of(s.annotation)
        if annotation.split("[")[0].split(".")[-1] in ("ClassVar", "KW_ONLY", "InitVar"):
            continue
        attrs: dict[str, Value | None] = {"type": (annotation, False)}
        default: ast.expr | None = s.value
        if isinstance(s.value, ast.Call) and any_glob(item.module.names(s.value.func), FIELD_CALLS):
            kw = {k.arg: k.value for k in s.value.keywords if k.arg}
            positional = s.value.args[0] if s.value.args else None
            default = kw.get("default", positional)
            if isinstance(default, ast.Constant) and default.value is Ellipsis:
                default = None
            if default is None and "default_factory" in kw:
                attrs["default"] = (f"{item.module.text_of(kw['default_factory'])}()", True)
            attrs["doc"] = literal(kw.get("description"), item.module)
            attrs["alias"] = literal(kw.get("alias"), item.module)
        if "default" not in attrs:
            attrs["default"] = literal(default, item.module)
        attrs["required"] = (True, False) if attrs["default"] is None else None
        out.append(make_node("py.field", s.target.id, item, s, attrs))
    return out


def public_methods(item: Item, _: list[str]) -> list[Node]:
    return [make_node("py.method", fn.name, item, fn, {
        "signature": (signature(fn, item.module), False),
        "async": (True, False) if isinstance(fn, ast.AsyncFunctionDef) else None,
        "decorators": _decorators(item, fn),
    }) for fn in _methods(item) if not fn.name.startswith("_")]


def decorated_methods(item: Item, names: list[str]) -> list[Node]:
    return [make_node("py.method", fn.name, item, fn, {
        "decorators": _decorators(item, fn),
        "args": ([p.arg for p, _, _ in _rows(fn, method=True)], False),
    }) for fn in _methods(item)
        if any(any_glob(item.module.names(callee(d)), names) for d in fn.decorator_list)]


def _assignments(item: Item) -> list[tuple[str, ast.stmt, ast.expr]]:
    return [(t.id, s, s.value) for s in _body(item) if isinstance(s, ast.Assign)
            for t in s.targets if isinstance(t, ast.Name)]


def class_constants(item: Item, _: list[str]) -> list[Node]:
    return [make_node("py.constant", n, item, s, {"value": literal(v, item.module)})
            for n, s, v in _assignments(item) if n.isupper()]


def enum_members(item: Item, _: list[str]) -> list[Node]:
    bases = {n for b in item.node.bases for n in item.module.names(b)}  # type: ignore[attr-defined]
    if not any_glob(bases, ["enum.*", "*Enum", "*Flag"]):
        return []
    return [make_node("py.member", n, item, s, {"value": literal(v, item.module)})
            for n, s, v in _assignments(item) if not (n.startswith("_") and n.endswith("_"))]


def _rows(fn: ast.FunctionDef | ast.AsyncFunctionDef, method: bool,
          ) -> list[tuple[ast.arg, str, ast.expr | None]]:
    """``(param, kind, default)`` in order; a method's ``self`` / ``cls`` is left out."""
    a = fn.args
    positional = [*a.posonlyargs, *a.args]
    defaults = [None] * (len(positional) - len(a.defaults)) + list(a.defaults)
    rows: list[tuple[ast.arg, str, ast.expr | None]] = [
        (p, "positional_only" if i < len(a.posonlyargs) else "positional_or_keyword", d)
        for i, (p, d) in enumerate(zip(positional, defaults, strict=True))]
    if method and rows and rows[0][0].arg in ("self", "cls"):
        rows = rows[1:]
    if a.vararg:
        rows.append((a.vararg, "var_positional", None))
    rows += [(p, "keyword_only", d) for p, d in zip(a.kwonlyargs, a.kw_defaults, strict=True)]
    if a.kwarg:
        rows.append((a.kwarg, "var_keyword", None))
    return rows


def function_signature(item: Item, _: list[str]) -> list[Node]:
    if item.kind == "function":
        fn, method = item.node, item.in_class
    else:
        fn, method = next((m for m in _methods(item) if m.name == "__init__"), None), True
    if fn is None:
        return []
    return [make_node("py.param", p.arg, item, p, {
        "kind": (kind, False),
        "annotation": _text(item, p.annotation),
        "default": literal(d, item.module),
        "required": (True, False) if d is None and not kind.startswith("var") else None,
    }) for p, kind, d in _rows(fn, method)]  # type: ignore[arg-type]


def signature(fn: ast.FunctionDef | ast.AsyncFunctionDef, module: Module) -> str:
    returns = f" -> {module.text_of(fn.returns)}" if fn.returns else ""
    return f"({ast.unparse(fn.args)}){returns}"


COLLECT: dict[str, Callable[[Item, list[str]], list[Node]]] = {
    "annotated_assignments": annotated_assignments,
    "public_methods": public_methods,
    "decorated_methods": decorated_methods,
    "class_constants": class_constants,
    "enum_members": enum_members,
    "function_signature": function_signature,
}


def collect(item: Item, spec: Collect) -> tuple[list[Node], bool]:
    """Children for one collector, and whether their order matters."""
    return COLLECT[spec.collector](item, spec.names), spec.collector == "function_signature"
