"""
knowhow.py  -  Draft know-how entries for unexplained changes (``specprism ai draft-knowhow``).

1. The caller passes the unexplained findings and the people's texts (PR
   body, ADRs, release notes).
2. The model is given the change records, the texts, the ids and selectors
   of the existing entries, and :data:`SCHEMA`; it proposes ``known_change``,
   ``note`` and ``equivalence`` entries, each with a ``quote`` from a text.
3. Each proposal is kept only if it validates as a know-how entry, explains
   (or annotates) at least one of the given changes, quotes its text
   verbatim and passes ``knowhow lint``.  Kept entries get a fresh id if
   theirs is taken, ``scope: new``, and ``provenance: {source: ai-draft,
   model, quote}``; a person reviews them and sets ``reviewed_by``.

Nothing else is sent: no spec or source files.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import TypeAdapter, ValidationError

from ..core.diff import Change
from ..core.ir import Document
from ..core.knowhow import Entry, Equivalence, Expect, Knowhow, Note, explain, lint
from . import Provider, ask, strict

KINDS = ("known_change", "note", "equivalence")
OPS = ("added", "removed", "modified", "moved", "renamed")

SCHEMA = strict({"entries": {"type": "array", "items": strict({
    "kind": {"type": "string", "enum": list(KINDS)},
    "id": {"type": "string", "description": "short kebab-case id"},
    "selector": {"type": "string", "description": "match pattern; for equivalence the selector in A"},
    "other": {"type": ["string", "null"], "description": "equivalence only: the selector in B"},
    "ops": {"type": "array", "items": {"type": "string", "enum": list(OPS)},
            "description": "known_change only: ops it explains; empty for all"},
    "text": {"type": "string", "description": "the reason (known_change, equivalence) or the note text"},
    "quote": {"type": "string", "description": "the sentence of a text that justifies the entry, verbatim"},
    "source": {"type": "string", "description": "the name of the text the quote is from"},
})}})

SYSTEM = """\
You draft know-how entries for specprism, a tool that diffs API specs and code
as a tree of nodes addressed by selectors (`namespace:seg/seg`).  You are
given changes nobody has explained yet, texts written by people about the
change (pull request description, design records, release notes), and the
ids of existing entries.

Propose entries only where a text clearly says why a change was made:
- `known_change`: the text explains an intended change. `selector` is a
  pattern: a change's selector or an ancestor of it; `*` matches within one
  segment, `**` any depth.
- `note`: the text gives context a reviewer needs but does not justify it.
- `equivalence`: the text says something was renamed or moved: `selector` is
  the removed node (in A), `other` the added node (in B).

Rules:
- Cite only selectors from the given changes (or patterns that match them).
  Prefer the most specific selector that covers the changes a text explains.
- `quote` must be copied verbatim from the text named in `source`.
- One entry per distinct explanation; do not repeat existing entries.
- Write `text` as one or two plain sentences for a reviewer.
- If no text explains a change, propose nothing for it.  An empty list is a
  good answer.
"""


@dataclass
class Draft:
    entries: list[dict[str, Any]] = field(default_factory=list)      # kept, as YAML-ready dicts
    dropped: list[str] = field(default_factory=list)                 # "id: why"


def change_record(c: Change) -> dict[str, Any]:
    """What the model is told about a change: no source locations."""
    return c.model_dump(exclude_none=True, exclude={"source_a", "source_b"})


def prompt(changes: Iterable[Change], texts: Mapping[str, str], existing: Knowhow) -> str:
    known = [{"id": e.id, "kind": e.kind, **({"a": e.a, "b": e.b} if isinstance(e, Equivalence)
                                             else {"selector": e.selector} if isinstance(e, Expect)
                                             else {"match": e.match})}
             for e in existing.entries]
    parts = [f"<changes>\n{json.dumps([change_record(c) for c in changes], indent=1, default=str)}\n</changes>",
             *(f'<text name="{name}">\n{body.strip()}\n</text>' for name, body in texts.items()),
             f"<existing_entries>\n{json.dumps(known, indent=1)}\n</existing_entries>"]
    return "\n\n".join(parts)


def _squash(text: str) -> str:
    return " ".join(text.split())


def _entry(raw: Mapping[str, Any], model: str, sources: list[str]) -> dict[str, Any]:
    kind, sel, text = raw.get("kind"), raw.get("selector"), str(raw.get("text") or "").strip()
    body: dict[str, Any] = {"id": str(raw.get("id") or kind), "kind": kind}
    match kind:
        case "known_change":
            body |= {"match": sel, **({"ops": raw["ops"]} if raw.get("ops") else {}), "reason": text}
        case "note":
            body |= {"match": sel, "text": text}
        case "equivalence":
            body |= {"a": sel, "b": raw.get("other"), "reason": text}
        case _:
            raise ValueError(f"kind {kind!r} cannot be drafted")
    return body | {"refs": sources, "scope": "new",
                   "provenance": {"source": "ai-draft", "model": model, "quote": _squash(raw.get("quote") or "")}}


def draft(provider: Provider, changes: list[Change], texts: Mapping[str, str], existing: Knowhow,
          a: Document, b: Document, *, kinds: Iterable[str] = KINDS) -> Draft:
    """Ask *provider* for entries explaining *changes*; keep the ones that survive the checks."""
    kinds = set(kinds)
    out = Draft()
    if not changes or not texts:
        return out
    answer = ask(provider, SYSTEM, prompt(changes, texts, existing), SCHEMA)
    taken = {e.id for e in existing.entries}
    adapter: TypeAdapter[Any] = TypeAdapter(Entry)
    squashed = {name: _squash(body) for name, body in texts.items()}
    for raw in answer.get("entries") or []:
        name = str(raw.get("id") if isinstance(raw, dict) else raw)
        try:
            if not isinstance(raw, dict) or raw.get("kind") not in kinds:
                raise ValueError(f"kind {raw.get('kind') if isinstance(raw, dict) else None!r} not asked for")
            quote = _squash(str(raw.get("quote") or ""))
            sources = [n for n, t in squashed.items() if quote and quote in t]
            if not sources:
                raise ValueError("its quote is not in the given texts")
            body = _entry(raw, provider.model, [raw["source"]] if raw.get("source") in sources else sources[:1])
            base = re.sub(r"[^a-z0-9]+", "-", body["id"].lower()).strip("-") or str(body["kind"])
            body["id"], n = base, 1
            while body["id"] in taken:
                n += 1
                body["id"] = f"{base}-{n}"
            entry = adapter.validate_python(body)
            if not any(_used(entry, c, a, b) for c in changes):
                raise ValueError("it matches none of the given changes")
            if errors := [i for i in lint(Knowhow(entries=[entry]), [a, b]) if i.level == "error"]:
                raise ValueError("; ".join(i.message for i in errors))
        except (ValueError, ValidationError) as e:
            out.dropped.append(f"{name}: {' '.join(str(e).split())}")
            continue
        taken.add(entry.id)
        out.entries.append(body)
    return out


def _used(entry: Any, change: Change, a: Document, b: Document) -> bool:
    found = explain(change, Knowhow(entries=[entry]), a, b)
    return entry in (found.notes if isinstance(entry, Note) else found.by)


def markdown(found: Draft, model: str) -> str:
    """Drafted notes as a PR comment, clearly labelled as unreviewed."""
    head = f"🤖 **Draft explanations** (written by {model}, not reviewed; not used by the check)"
    lines = [f"- `{e['match']}`: {e['text']}\n  > {e['provenance']['quote']}" for e in found.entries]
    return "\n\n".join([head, "\n".join(lines) or "_No change is explained by the given texts._"]) + "\n"
