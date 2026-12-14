"""
migrate.py  -  Convert know-how v2 (dotted paths) to v3 (selectors).

v2 paths such as ``endpoints.payments.post.request.method.variants[1]`` are
turned into selector segments, then resolved through the given documents
(following ``ref`` attrs and turning variant indices into variant names).  A
path found in neither document is kept as a pattern, with a warning.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..ir import Document
from ..selector import Selector, parse
from .model import Knowhow


@dataclass
class Migration:
    data: dict[str, Any]
    warnings: list[str] = field(default_factory=list)


_V1_SEGMENT = re.compile(r"^([^\[]+)(?:\[(\d+)\])?$")
_V1_NAMES = {"additional_properties": "additionalProperties"}
_VARIANT_GROUPS = ("oneOf", "anyOf", "allOf")
_METHODS = frozenset({"get", "put", "post", "delete", "options", "head", "patch", "trace"})


def _v1_segments(path: str) -> list[str]:
    """Turn a v1 dotted path into v2 segments, with ``[i]`` kept as a marker."""
    head, _, rest = path.partition(".")
    tokens = rest.split(".") if rest else []
    if head == "schemas" and tokens:
        segs, tokens = ["schemas", tokens[0]], tokens[1:]
    elif head == "endpoints":
        i = next((i for i, t in enumerate(tokens) if t in _METHODS), None)
        if i is None:
            raise ValueError(f"no HTTP method in {path!r}")
        segs, tokens = ["endpoints", f"{tokens[i].upper()} {'.'.join(tokens[:i])}"], tokens[i + 1:]
        if tokens[:1] == ["request"]:
            segs, tokens = [*segs, "request"], tokens[1:]
        elif tokens[:1] == ["responses"] and len(tokens) > 1:
            segs, tokens = [*segs, "responses", tokens[1]], tokens[2:]
        segs += ["content", "application/json", "schema"]
    else:
        raise ValueError(f"unsupported v1 path {path!r}")
    for t in tokens:
        m = _V1_SEGMENT.match(t)
        name, index = (m.group(1), m.group(2)) if m else (t, None)
        segs.append(_V1_NAMES.get(name, name))
        if index is not None:
            segs.append(f"[{index}]")
    return segs


def _resolve_v1(segs: list[str], doc: Document | None, ns: str) -> str | None:
    """Walk *segs* through *doc*, following ``ref`` attrs and resolving variant indices."""
    if doc is None:
        return None
    sel, node = Selector(ns), doc.root.children.get(ns)
    i = 0
    while i < len(segs) and node is not None:
        seg = segs[i]
        if seg not in node.children and isinstance(target := node.attrs.get("ref"), str):
            sel, node = parse(target), doc.get(target)
            continue
        if seg == "variants" and i + 1 < len(segs):
            group = next((node.children[g] for g in _VARIANT_GROUPS if g in node.children), None)
            names = list(group.children) if group else []
            k = int(segs[i + 1].strip("[]"))
            if k >= len(names):
                return None
            sel, node = sel.child(group.name).child(names[k]), group.children[names[k]]
            i += 2
            continue
        sel, node = sel.child(seg), node.children.get(seg)
        i += 1
    return str(sel) if node is not None else None


def _convert(path: str, docs: list[Document | None], ns: str, warnings: list[str]) -> str:
    segs = _v1_segments(path)
    for doc in docs:
        if found := _resolve_v1(segs, doc, ns):
            return found
    pattern = Selector(ns, tuple("*" if s == "variants" or s.startswith("[") else s for s in segs))
    warnings.append(f"{path}: not found in the given specs; migrated as pattern {pattern}")
    return str(pattern)


def migrate(data: dict[str, Any], a: Document | None = None, b: Document | None = None,
            *, namespace: str = "api") -> Migration:
    """Convert a v2 know-how mapping to v3.  *a* / *b* resolve variant indices and refs."""
    out = Migration({"version": 3, "entries": []})
    ids: set[str] = set()

    def new_id(kind: str, sel: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", sel.rsplit("/", 1)[-1].lower()).strip("-")
        base = f"{kind.replace('_', '-')}-{slug}"
        n, name = 1, base
        while name in ids:
            n += 1
            name = f"{base}-{n}"
        ids.add(name)
        return name

    def conv(path: str, *docs: Document | None) -> str:
        return _convert(path, list(docs), namespace, out.warnings)

    for ann in data.get("annotations") or []:
        kind = ann.get("kind", "note")
        text = (ann.get("reason") or ann.get("note") or "").strip()
        match kind:
            case "equivalence":
                entry = {"kind": kind, "a": conv(ann["path_a"], a, b), "b": conv(ann["path_b"], b, a),
                         "reason": text}
                key = entry["b"]
            case "note" | "known_change" | "suppress":
                key = conv(ann["path"], b, a)
                entry = {"kind": kind, "match": key}
                if kind == "note":
                    sdk = ann.get("sdk_equivalent")
                    entry["text"] = text + (f"\nSDK: {sdk}" if sdk else "")
                else:
                    entry["reason"] = text
                if kind == "known_change" and (ann.get("from_version") or ann.get("to_version")):
                    entry["versions"] = {k: ann[f"{k}_version"] for k in ("from", "to")
                                         if ann.get(f"{k}_version")}
            case _:
                raise ValueError(f"unknown v2 annotation kind {kind!r}")
        out.data["entries"].append({"id": new_id(kind, key), **entry})
    Knowhow.model_validate(out.data)            # the result must be valid v3
    return out
