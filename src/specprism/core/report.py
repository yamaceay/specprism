"""
report.py  -  Render a verdict for people and machines.

Formats
-------
``text``     unified diff of the two serialized YAML views (v1 behaviour), then
             drift findings and violated expectations, one per line.
``changes``  findings as YAML (change + status, severity, know-how).
``json``     the same as JSON, plus the summary.
``sarif``    SARIF 2.1.0 for code scanning: one result per change, located at
             its node in B (or the nearest ancestor there); explained and
             suppressed changes carry a SARIF suppression with the reason.
``md``       Markdown for a PR comment: summary, then findings grouped by
             namespace and severity (info collapsed), with know-how reasons and
             notes inline.  Repeated findings share one line with a count
             and a few examples, when there are more than the examples: the
             same edit (attr, old and new value) or, for other ops, a node of
             the same name, with the same status and know-how.

Drift findings are labelled ``drift`` (SARIF rule ``drift``); an added or
removed one is a node without a counterpart on the other side.

When ``type`` or ``ref`` appears or disappears (a field becomes a union or a
ref, or stops being one), ``md`` and ``sarif`` add the effective type of both
sides, spelled as drift spells it (:mod:`.typemap`):
``ref: api:schemas/terminal.reader → null (type: terminal.reader →
deleted_terminal.reader | terminal.reader)``.

Suppressed findings are left out unless ``show_suppressed`` is set.
"""

from __future__ import annotations

import difflib
import json
from pathlib import Path
from typing import Any, Literal

from .diff import Change
from .ir import Document, SourceRef
from .policy import SEVERITIES, Finding, Verdict
from .selector import Selector, parse
from .serialize import dump, dump_obj
from .typemap import VARIANTS, TypeMap

Format = Literal["text", "changes", "json", "md", "sarif"]

ICONS = {"unexplained": "❌", "explained": "✅", "suppressed": "🔇"}
EXAMPLES = 3            # md: selectors shown for a group of repeated findings


def render(fmt: Format, verdict: Verdict, a: Document, b: Document, *,
           labels: tuple[str, str] = ("a", "b"), show_suppressed: bool = False) -> str:
    shown = [f for f in verdict.findings if show_suppressed or f.status != "suppressed"]
    match fmt:
        case "text":
            return "".join([*difflib.unified_diff(dump(a, derived=False).splitlines(keepends=True),
                                                  dump(b, derived=False).splitlines(keepends=True), *labels),
                            *(_drift_text(f) for f in shown if f.change.drift),
                            *(f"expectation violated: {v}\n" for v in verdict.violations)])
        case "changes":
            return dump_obj([finding_obj(f) for f in shown])
        case "json":
            return json.dumps({"ok": verdict.ok, "summary": summary(verdict),
                               "violations": verdict.violations,
                               "findings": [finding_obj(f) for f in shown]},
                              indent=2, ensure_ascii=False, default=str) + "\n"
        case "md":
            return markdown(verdict, shown, a, b)
        case "sarif":
            return json.dumps(sarif(verdict, b, shown, a), indent=2, ensure_ascii=False) + "\n"
    raise ValueError(f"unknown format {fmt!r}")


def finding_obj(f: Finding) -> dict[str, Any]:
    out = f.change.model_dump(exclude_none=True, exclude={"source_a", "source_b"})
    out |= {"status": f.status, "severity": f.severity}
    return out | {k: v for k, v in (("knowhow", f.knowhow), ("reasons", f.reasons),
                                    ("notes", f.notes)) if v}


def summary(verdict: Verdict) -> dict[str, dict[str, int]]:
    """``{severity: {status: count}}`` over all findings."""
    out = {s: {"unexplained": 0, "explained": 0, "suppressed": 0} for s in SEVERITIES}
    for f in verdict.findings:
        out[f.severity][f.status] += 1
    return out


def _value(v: Any) -> str:
    text = json.dumps(v, ensure_ascii=False, default=str) if not isinstance(v, str) else v
    text = " ".join(text.split())
    return f"`{text[:77] + '…' if len(text) > 80 else text}`"


def _drift_text(f: Finding) -> str:
    c = f.change
    what = f"{c.attr}: {c.old} -> {c.new}" if c.op == "modified" else "no counterpart"
    return f"drift {c.drift}: {c.selector} {what} ({f.status} {f.severity})\n"


def _label(c: Change) -> str:
    return c.op if c.drift is None else "drift"


_SPELL = TypeMap(profile="strict")
SPELL_MAX = 80


def _types(c: Change, a: Document | None, b: Document | None) -> str:
    """`` (type: X → Y)`` when *c* makes a node a union or a ref or stops it being one, or adds or
    removes a member of a union short enough to spell (``SPELL_MAX``), else ``""``."""
    sel = parse(c.selector)
    member = c.op in ("added", "removed") and len(sel.segments) > 1 and sel.segments[-2] in VARIANTS
    if member:
        sel = Selector(sel.namespace, sel.segments[:-2])
    elif c.op != "modified" or c.attr not in ("type", "ref") or (c.old is not None and c.new is not None):
        return ""
    na, nb = (doc.resolve(sel) if doc else None for doc in (a, b))
    old, new = (str(_SPELL.spelling(n)) if n is not None else "" for n in (na, nb))
    if old == new or (member and max(len(old), len(new)) > SPELL_MAX):
        return ""                                    # a long union says less than the member does
    return f" (type: {old or '?'} → {new or '?'})"


def _line(f: Finding, where: str | None = None, a: Document | None = None,
          b: Document | None = None) -> str:
    c = f.change
    text = f"- {ICONS[f.status]} **{_label(c)}** {where or f'`{c.selector}`'}"
    if c.op == "modified":
        text += f" · {c.attr}: {_value(c.old)} → {_value(c.new)}{_types(c, a, b)}"
    elif c.drift:
        text += " · no counterpart"
    elif c.op in ("added", "removed"):
        text += _types(c, a, b).replace(" (", " · (", 1)
    elif c.op in ("moved", "renamed"):
        text += f" (from {_value(c.old)})"
    for label, items in (("", f.reasons), ("Note: ", f.notes)):
        text += "".join(f"\n  > {label}{' '.join(r.split())}" for r in items)
    tags = [*([f"drift check: {c.drift}"] if c.drift else []),
            *([f"know-how: {', '.join(f.knowhow)}"] if f.knowhow else [])]
    if tags:
        text += f"\n  <sub>{'; '.join(tags)}</sub>"
    return text


def _key(f: Finding) -> tuple[Any, ...]:
    """What repeated findings share: the same edit (attr and values) for ``modified``, else the
    same node name (``removed`` ``igic`` in each country)."""
    c = f.change
    what = (c.attr, _value(c.old), _value(c.new)) if c.op == "modified" else parse(c.selector).segments[-1:]
    return (f.status, c.op, c.drift, tuple(f.knowhow), tuple(f.reasons), tuple(f.notes), *what)


def _common_tail(selectors: list[str]) -> str:
    """``…/<segments every selector ends with>``, or ``""`` if they share none."""
    parsed = [parse(s) for s in selectors]
    n = 0
    while all(len(p.segments) > n and p.segments[-1 - n] == parsed[0].segments[-1 - n] for p in parsed):
        n += 1
    if not n:
        return ""
    first = parsed[0]
    return "…/" + str(type(first)(first.namespace, first.segments[-n:])).partition(":")[2]


def _lines(findings: list[Finding], a: Document | None = None,
           b: Document | None = None) -> list[str]:
    """One line per finding, but one per group of more than ``EXAMPLES`` repeated findings."""
    groups: dict[tuple[Any, ...], list[Finding]] = {}
    for f in findings:
        groups.setdefault(_key(f), []).append(f)
    out: list[str] = []
    for group in groups.values():
        if len(group) <= EXAMPLES:
            out += [_line(f, None, a, b) for f in group]
            continue
        tail = _common_tail([f.change.selector for f in group])
        head, _, notes = _line(group[0], f"×{len(group)}" + (f" `{tail}`" if tail else ""), a, b).partition("\n")
        examples = "".join(f"\n  - `{f.change.selector}`" for f in group[:EXAMPLES])
        out.append(f"{head}{examples}\n  - … and {len(group) - EXAMPLES} more" + (f"\n{notes}" if notes else ""))
    return out


def markdown(verdict: Verdict, shown: list[Finding], a: Document | None = None,
             b: Document | None = None) -> str:
    failing = verdict.failing
    head = ("✅ **specprism: no unexplained blocking changes**" if verdict.ok else
            f"❌ **specprism: {len(failing)} unexplained {'/'.join(verdict.fail_on)} "
            f"change{'s' * (len(failing) != 1)}**"
            + (f", {len(verdict.violations)} expectation(s) violated" if verdict.violations else ""))
    counts = summary(verdict)
    out = [head, "", "| severity | unexplained | explained | suppressed |", "|---|---:|---:|---:|"]
    out += [f"| {s} | {c['unexplained']} | {c['explained']} | {c['suppressed']} |"
            for s, c in counts.items()]
    if verdict.violations:
        out += ["", "**Expectations violated**", *(f"- ❌ {v}" for v in verdict.violations)]
    for ns in sorted({f.namespace for f in shown}):
        out += ["", f"### `{ns}`"]
        for sev in SEVERITIES:
            group = [f for f in shown if f.namespace == ns and f.severity == sev]
            if group and sev == "info":
                out += ["", f"<details><summary><b>info</b> ({len(group)})</summary>", "",
                        *_lines(group, a, b), "", "</details>"]
            elif group:
                out += ["", f"**{sev}**", "", *_lines(group, a, b)]
    if not shown:
        out += ["", "_No changes._"]
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------------------
# SARIF
# ---------------------------------------------------------------------------

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
LEVELS = {"breaking": "error", "warning": "warning", "info": "note"}
RULES = {
    "added": "Something was added.",
    "removed": "Something was removed.",
    "modified": "An attribute changed.",
    "moved": "A positional item changed position.",
    "renamed": "Something was renamed.",
    "drift": "Two linked nodes disagree within one revision.",
    "expect": "A know-how expectation does not hold.",
}


def _relative(path: str) -> str:
    """*path* relative to the working directory when it lies inside it: SARIF wants repository-relative
    URIs, and a report should not reveal where it was run."""
    p = Path(path)
    return p.relative_to(Path.cwd()).as_posix() if p.is_absolute() and p.is_relative_to(Path.cwd()) else path


def _location(b: Document, selector: str | None) -> dict[str, Any]:
    """Physical location of *selector*'s node (or nearest ancestor) in *b*, else B's first input."""
    source: SourceRef | None = None
    for anc in parse(selector).ancestors() if selector else ():
        if (node := b.get(anc)) is not None and node.source is not None:
            source = node.source
            break
    uri = _relative(source.file if source else (b.inputs[0] if b.inputs else ""))
    physical: dict[str, Any] = {"artifactLocation": {"uri": uri}}
    if source:
        physical["region"] = {"startLine": source.line}
    out: dict[str, Any] = {"physicalLocation": physical} if uri else {}
    if selector:
        out["logicalLocations"] = [{"fullyQualifiedName": selector}]
    return out


def _message(f: Finding, a: Document | None = None, b: Document | None = None) -> str:
    c = f.change
    text = f"{_label(c)} {c.selector}"
    if c.op == "modified":
        text += f": {c.attr} {_value(c.old)} → {_value(c.new)}".replace("`", "") + _types(c, a, b)
    elif c.drift:
        text += ": no counterpart"
    elif c.op in ("added", "removed"):
        text += _types(c, a, b)
    elif c.op in ("moved", "renamed"):
        text += f" (from {c.old})"
    return text + "".join(f" — {n}" for n in f.notes)


def sarif(verdict: Verdict, b: Document, shown: list[Finding], a: Document | None = None) -> dict[str, Any]:
    results = []
    for f in shown:
        result: dict[str, Any] = {
            "ruleId": _label(f.change), "level": LEVELS[f.severity],
            "message": {"text": _message(f, a, b)},
            "locations": [_location(b, f.change.selector)],
            "properties": {"severity": f.severity, "status": f.status, "knowhow": f.knowhow},
        }
        if f.status != "unexplained":
            result["suppressions"] = [{"kind": "external", "status": "accepted",
                                       "justification": " ".join(f.reasons) or f.status}]
        results.append(result)
    results += [{"ruleId": "expect", "level": "error", "message": {"text": v},
                 "locations": [_location(b, None)]} for v in verdict.violations]
    return {
        "$schema": SARIF_SCHEMA, "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {
                "name": "specprism", "informationUri": "https://github.com/yamaceay/specprism",
                "rules": [{"id": k, "shortDescription": {"text": v}} for k, v in RULES.items()],
            }},
            "results": results,
        }],
    }
