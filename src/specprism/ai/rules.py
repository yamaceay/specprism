"""
rules.py  -  Draft a pyrules rule from an example (``specprism ai draft-rules``).

The model is given what the index knows about the example (kind, module,
qualified name, bases as written and resolved, decorators, and the names of
class attributes and methods: no bodies, values or other files), the
person's description, and the rule language reference; it answers with
:data:`SCHEMA`.  The rule is validated, then run statically on the corpus so
the person sees what it matches before accepting it.  An answer that does
not validate is sent back once with the error.
"""

from __future__ import annotations

import ast
import json
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from ..extractors.pyrules import Hit, hits
from ..extractors.pyrules import model as rule_model
from ..extractors.pyrules.index import Corpus, Item, callee
from ..extractors.pyrules.model import COLLECTORS, RuleFile
from . import Provider, ask, strict

_TEXT = {"type": ["string", "null"]}
_NAMES = {"type": "array", "items": {"type": "string"}, "description": "empty when unused"}

SCHEMA = strict({
    "rule": strict({
        "id": {"type": "string"},
        "group": {"type": "string"},
        "node": {"type": "string", "enum": ["class", "function", "call", "assign"]},
        "name_regex": _TEXT, "in_module_glob": _TEXT, "has_class_attr": _TEXT,
        "bases_any": _NAMES, "decorated_with_any": _NAMES, "callee_any": _NAMES,
        "name": {**_TEXT, "description": "name template; null for the default {qualname}"},
        "attrs": {"type": "array", "items": strict({"key": {"type": "string"}, "template": {"type": "string"}})},
        "collect": {"type": "array", "items": strict({
            "group": {"type": "string"},
            "collector": {"type": "string", "enum": list(COLLECTORS)},
            "names": _NAMES})},
    }),
    "explanation": {"type": "string", "description": "one sentence: what the rule matches and why"},
})

SYSTEM = f"""\
You write one rule for specprism's `pyrules` extractor, which reads Python
files statically (no imports) and turns matching definitions into a tree.
You are given an example definition, as the indexer sees it, and a
description of what the person wants.  Write the most general rule that
matches the example and the things the description means, and nothing else:
prefer structural predicates (bases, decorators, callees) to name regexes.

The rule language:
{rule_model.__doc__}"""


@dataclass
class RuleDraft:
    rule: dict[str, Any]           # one rule, as in a rule file
    explanation: str
    matches: list[Hit]
    example_matched: bool


def find(corpus: Corpus, ref: str) -> Item:
    """The item ``path.py:Qual.Name`` names."""
    path, sep, name = ref.rpartition(":")
    if not sep:
        raise ValueError(f"--example {ref!r}: expected path.py:Name")
    found = [i for i in corpus.items if i.module.path == path and i.kind in ("class", "function")
             and ".".join([*i.scope, i.name]) == name]
    if not found:
        raise ValueError(f"--example {ref!r}: no class or function {name!r} in {path} (is it included?)")
    return found[0]


def facts(item: Item) -> dict[str, Any]:
    """What the model is told about the example: names and structure, no bodies or values."""
    module, node = item.module, item.node
    body = getattr(node, "body", [])
    out: dict[str, Any] = {"kind": item.kind, "name": item.name, "qualname": item.qualname,
                           "module": module.name, "path": module.path,
                           "decorators": [module.resolved(callee(d)) for d in item.decorators()]}
    if isinstance(node, ast.ClassDef):
        out["bases"] = [{"written": ast.unparse(b), "resolved": module.resolved(b)} for b in node.bases]
        out["class_attributes"] = sorted(
            {t.id for s in body if isinstance(s, ast.Assign | ast.AnnAssign)
             for t in (s.targets if isinstance(s, ast.Assign) else [s.target]) if isinstance(t, ast.Name)})
        out["methods"] = [s.name for s in body if isinstance(s, ast.FunctionDef | ast.AsyncFunctionDef)]
    else:
        out["parameters"] = [a.arg for a in ast.walk(node.args) if isinstance(a, ast.arg)]  # type: ignore[attr-defined]
    return out


def to_rule(raw: dict[str, Any]) -> dict[str, Any]:
    """The answer's flat rule as rule-file YAML: unused keys left out."""
    match = {"node": raw.get("node"), **{k: raw[k] for k in (
        "name_regex", "in_module_glob", "has_class_attr", "bases_any", "decorated_with_any", "callee_any")
        if raw.get(k)}}
    rule: dict[str, Any] = {"id": raw.get("id"), "group": raw.get("group"), "match": match}
    if raw.get("name"):
        rule["name"] = raw["name"]
    if raw.get("attrs"):
        rule["attrs"] = {a["key"]: a["template"] for a in raw["attrs"]}
    if raw.get("collect"):
        rule["collect"] = {c["group"]: {c["collector"]: c["names"]} if c.get("names") else c["collector"]
                           for c in raw["collect"]}
    return rule


def draft(provider: Provider, corpus: Corpus, example: str, describe: str) -> RuleDraft:
    item = find(corpus, example)
    user = (f"<example>\n{json.dumps(facts(item), indent=1)}\n</example>\n\n"
            f"<description>\n{describe.strip()}\n</description>")
    retry = ""
    for attempt in range(2):
        answer = ask(provider, SYSTEM, user + retry, SCHEMA)
        rule = to_rule(answer.get("rule") or {})
        try:
            rules = RuleFile.model_validate({"rules": [rule]})
        except ValidationError as e:
            if attempt:
                raise ValueError(f"the model's rule is still invalid: {e}") from None
            retry = f"\n\nYour previous rule was invalid; fix it:\n{json.dumps(rule)}\n{e}"
            continue
        matched = list(hits(rules, corpus))
        return RuleDraft(rule, str(answer.get("explanation") or ""), matched,
                         any(h.item is item for h in matched))
    raise AssertionError("unreachable")
