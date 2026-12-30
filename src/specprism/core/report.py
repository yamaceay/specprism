"""
report.py  -  Render a verdict for people and machines.

Formats
-------
``text``     unified diff of the two serialized YAML views (v1 behaviour), then
             drift findings and violated expectations, one per line.  Past
             100,000 lines the line diff is anchored on lines unique to both
             sides, as patience diff does: canonical YAML repeats lines such
             as ``kind: openapi.schema`` so often that difflib alone takes
             minutes there (Microsoft Graph, 1.4 million lines: 511 s, anchored
             under a second).
``changes``  findings as YAML (change + status, severity, know-how).
``json``     the same as JSON, plus the summary.
``sarif``    SARIF 2.1.0 for code scanning: one result per change, located at
             its node in B (or the nearest ancestor there); explained and
             suppressed changes carry a SARIF suppression with the reason.
``md``       Markdown for a PR comment: summary, then findings grouped by
             namespace and severity (info collapsed), with know-how reasons and
             notes inline.  A finding's marker says what it does to the check:
             ❌ unexplained and failing, ⚠️ / ℹ️ unexplained at a severity
             that does not fail, ✅ explained, 🔇 suppressed.  Repeated findings share one line with a count
             and a few examples, when there are more than the examples: the
             same edit (attr, old and new value) or, for other ops, a node of
             the same name, with the same status and know-how.

``plain``    the same as ``md`` for a terminal: no Markdown, aligned counts, and
             single-width markers (``✗`` ``!`` ``·`` ``✓`` ``-``).  ``check``
             writes it when stdout is a terminal and no format or file is given.

Drift findings are labelled ``drift`` (SARIF rule ``drift``); an added or
removed one is a node without a counterpart on the other side.

A copy (a finding with ``same_as``, see policy.py) is a record of its own in
``changes``, ``json`` and ``sarif``, which name what it repeats.  ``md``
shows it on the line of the finding it repeats, when that is shown: ``also
in `impl``` for a copy from another namespace, ``modified · drift`` for one
of a drift finding.  The line takes the status and severity of its worst
finding (failing first), and ``md`` counts lines, so a line fails when one
of its findings does, as the exit code does.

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
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from .diff import Change
from .ir import Document, SourceRef
from .policy import SEVERITIES, Finding, Severity, Verdict
from .selector import Selector, parse
from .serialize import dump_obj, to_dict
from .typemap import VARIANTS, TypeMap

Format = Literal["text", "changes", "json", "md", "plain", "sarif"]

EXAMPLES = 3            # md: selectors shown for a group of repeated findings
LARGE = 100_000         # text: lines on a side past which the line diff is anchored


def render(fmt: Format, verdict: Verdict, a: Document, b: Document, *,
           labels: tuple[str, str] = ("a", "b"), show_suppressed: bool = False) -> str:
    shown = [f for f in verdict.findings if show_suppressed or f.status != "suppressed"]
    match fmt:
        case "text":
            da, db = to_dict(a, derived=False), to_dict(b, derived=False)
            lines = unified(dump_obj(da).splitlines(keepends=True), dump_obj(db).splitlines(keepends=True),
                            labels) if da != db else []
            return "".join([*lines, *(_drift_text(f) for f in shown if f.change.drift),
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
        case "plain":
            return markdown(verdict, shown, a, b, style=PLAIN)
        case "sarif":
            return json.dumps(sarif(verdict, b, shown, a), indent=2, ensure_ascii=False) + "\n"
    raise ValueError(f"unknown format {fmt!r}")


class _Anchored(difflib.SequenceMatcher):  # type: ignore[type-arg]
    """difflib's matcher run only between anchors: lines unique to both sides, in the same
    order on both (the longest such sequence).  Each gap between anchors is small.  Lines
    difflib would call popular in all of *b* stay out of every gap's index too (they only
    extend matches), so the result reads as difflib's does."""

    def set_seq2(self, b: Any) -> None:            # no index of b: the gaps get their own
        self.b, self.matching_blocks, self.opcodes = b, None, None

    def get_matching_blocks(self) -> list[difflib.Match]:
        if self.matching_blocks is None:
            a, b = self.a, self.b
            na, nb = Counter(a), Counter(b)
            in_b = {line: j for j, line in enumerate(b) if nb[line] == 1}
            pairs = [(i, in_b[line]) for i, line in enumerate(a) if na[line] == 1 and line in in_b]
            popular = {line for line, n in nb.items() if n > len(b) // 100 + 1} if len(b) >= 200 else set()
            blocks: list[tuple[int, int, int]] = []
            i0 = j0 = 0
            for i, j in [*_increasing(pairs), (len(a), len(b))]:
                gap = difflib.SequenceMatcher(None, a[i0:i], b[j0:j], autojunk=False)
                for line in popular & gap.b2j.keys():
                    del gap.b2j[line]
                blocks += [(x + i0, y + j0, n) for x, y, n in gap.get_matching_blocks()[:-1]]
                blocks.append((i, j, 1))
                i0, j0 = i + 1, j + 1
            merged: list[tuple[int, int, int]] = []
            for x, y, n in blocks[:-1]:
                if merged and merged[-1][0] + merged[-1][2] == x and merged[-1][1] + merged[-1][2] == y:
                    merged[-1] = (merged[-1][0], merged[-1][1], merged[-1][2] + n)
                else:
                    merged.append((x, y, n))
            self.matching_blocks = [difflib.Match(*m) for m in [*merged, (len(a), len(b), 0)]]
        return self.matching_blocks


def _increasing(pairs: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """The longest subsequence of *pairs* (sorted by the first item) increasing in the second."""
    tails: list[int] = []                          # tails[k]: second item ending the best run of k + 1
    ends: list[int] = []                           # ends[k]: index in pairs of that pair
    back = [-1] * len(pairs)
    for n, (_, j) in enumerate(pairs):
        k = bisect_left(tails, j)
        back[n] = ends[k - 1] if k else -1
        tails[k:k + 1], ends[k:k + 1] = [j], [n]
    out, n = [], ends[-1] if ends else -1
    while n >= 0:
        out.append(pairs[n])
        n = back[n]
    return out[::-1]


def unified(a: list[str], b: list[str], labels: tuple[str, str], context: int = 3) -> list[str]:
    """*a* and *b* as a unified diff, the format of :func:`difflib.unified_diff`."""
    def span(start: int, stop: int) -> str:
        return str(start + 1) if stop - start == 1 else f"{start + (stop > start)},{stop - start}"

    out: list[str] = []
    matcher = _Anchored if max(len(a), len(b)) > LARGE else difflib.SequenceMatcher
    for group in matcher(None, a, b).get_grouped_opcodes(context):
        out += [] if out else [f"--- {labels[0]}\n", f"+++ {labels[1]}\n"]
        out.append(f"@@ -{span(group[0][1], group[-1][2])} +{span(group[0][3], group[-1][4])} @@\n")
        for tag, i1, i2, j1, j2 in group:
            out += [" " + line for line in a[i1:i2]] if tag == "equal" else \
                   ["-" + line for line in a[i1:i2]] + ["+" + line for line in b[j1:j2]]
    return out


def finding_obj(f: Finding) -> dict[str, Any]:
    out = f.change.model_dump(exclude_none=True, exclude={"source_a", "source_b"})
    out |= {"status": f.status, "severity": f.severity}
    out |= {k: v for k, v in (("knowhow", f.knowhow), ("reasons", f.reasons), ("notes", f.notes)) if v}
    return out | ({"same_as": f.same_as.model_dump(exclude_none=True)} if f.same_as else {})


def summary(verdict: Verdict, findings: list[Finding] | None = None) -> dict[str, dict[str, int]]:
    """``{severity: {status: count}}`` over *findings* (default: all of the verdict's)."""
    out = {s: {"unexplained": 0, "explained": 0, "suppressed": 0} for s in SEVERITIES}
    for f in verdict.findings if findings is None else findings:
        out[f.severity][f.status] += 1
    return out


Line = tuple[Finding, list[Finding]]       # md: what a line shows, and the copies on it


def _once(findings: list[Finding], fail_on: list[Severity]) -> list[Line]:
    """One line per finding, with each copy on the line of the finding it repeats if that is here.

    A line shows the status and severity of its worst finding: failing first, then by severity."""
    def edit(c: Change, selector: str, drift: str | None) -> tuple[Any, ...]:
        return selector, drift, c.op, c.attr, *(json.dumps(v, sort_keys=True, default=str) for v in (c.old, c.new))

    originals = {edit(f.change, f.change.selector, f.change.drift): f for f in findings if not f.same_as}
    copies: dict[int, list[Finding]] = {}
    for f in findings:
        if f.same_as and (o := originals.get(edit(f.change, f.same_as.selector, f.same_as.drift))):
            copies.setdefault(id(o), []).append(f)
    placed = {id(c) for group in copies.values() for c in group}
    out: list[Line] = []
    for f in findings:
        if id(f) in placed:
            continue
        group = copies.get(id(f), [])
        worst = min([f, *group], key=lambda m: (not (m.status == "unexplained" and m.severity in fail_on),
                                               SEVERITIES.index(m.severity), m.status != "unexplained"))
        out.append((f.model_copy(update={"status": worst.status, "severity": worst.severity}), group))
    return out


def _value(v: Any) -> str:
    text = json.dumps(v, ensure_ascii=False, default=str) if not isinstance(v, str) else v
    text = " ".join(text.split())
    return text[:77] + "…" if len(text) > 80 else text


@dataclass(frozen=True)
class Style:
    """How ``md`` and ``plain`` spell the same report."""
    md: bool
    icons: tuple[str, str, str, str, str]       # failing, warning, info (unexplained), explained, suppressed
    item: str                                   # a finding's line starts with this
    more: str                                   # and its further lines with this

    def code(self, text: str) -> str:
        return f"`{text}`" if self.md else text

    def bold(self, text: str) -> str:
        return f"**{text}**" if self.md else text

    def icon(self, f: Finding, fail_on: list[Severity]) -> str:
        failing, warning, info, explained, suppressed = self.icons
        if f.status != "unexplained":
            return explained if f.status == "explained" else suppressed
        return failing if f.severity in fail_on else warning if f.severity == "warning" else info


MD = Style(True, ("❌", "⚠️", "ℹ️", "✅", "🔇"), "- ", "  ")
PLAIN = Style(False, ("✗", "!", "·", "✓", "-"), "    ", "        ")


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


def _labels(f: Finding, copies: list[Finding]) -> str:
    """``modified``, or ``modified · drift`` for a drift finding shown with the change it repeats."""
    return " · ".join(dict.fromkeys(_label(m.change) for m in sorted([f, *copies], key=lambda m: bool(m.change.drift))))


def _also(f: Finding, copies: list[Finding]) -> list[str]:
    """The other namespaces the copies on *f*'s line are in."""
    return list(dict.fromkeys(c.namespace for c in copies if c.namespace != f.namespace))


def _line(f: Finding, fail_on: list[Severity], where: str | None = None, a: Document | None = None,
          b: Document | None = None, copies: list[Finding] | None = None, style: Style = MD) -> str:
    c, copies, s = f.change, copies or [], style
    text = f"{s.item}{s.icon(f, fail_on)} {s.bold(_labels(f, copies))} {where or s.code(c.selector)}"
    if c.op == "modified":
        text += f" · {c.attr}: {s.code(_value(c.old))} → {s.code(_value(c.new))}{_types(c, a, b)}"
    elif c.drift and not copies:
        text += " · no counterpart"
    elif c.op in ("added", "removed"):
        text += _types(c, a, b).replace(" (", " · (", 1)
    elif c.op in ("moved", "renamed"):
        text += f" (from {s.code(_value(c.old))})"
    for label, items in (("", f.reasons), ("Note: ", f.notes)):
        text += "".join(f"\n{s.more}> {label}{' '.join(r.split())}" for r in items)
    tags = [*([f"also in {', '.join(map(s.code, also))}"] if (also := _also(f, copies)) else []),
            *([f"drift check: {c.drift}"] if c.drift else []),
            *([f"know-how: {', '.join(f.knowhow)}"] if f.knowhow else [])]
    if tags:
        text += f"\n{s.more}<sub>{'; '.join(tags)}</sub>" if s.md else f"\n{s.more}({'; '.join(tags)})"
    return text


def _key(line: Line) -> tuple[Any, ...]:
    """What repeated findings share: the same edit (attr and values) for ``modified``, else the
    same node name (``removed`` ``igic`` in each country), with copies of the same kind."""
    f, copies = line
    c = f.change
    what = (c.attr, _value(c.old), _value(c.new)) if c.op == "modified" else parse(c.selector).segments[-1:]
    return (f.status, c.op, c.drift, tuple(f.knowhow), tuple(f.reasons), tuple(f.notes),
            _labels(f, copies), tuple(_also(f, copies)), *what)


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


def _lines(lines: list[Line], fail_on: list[Severity], a: Document | None = None,
           b: Document | None = None, style: Style = MD) -> list[str]:
    """One line per finding, but one per group of more than ``EXAMPLES`` repeated findings."""
    groups: dict[tuple[Any, ...], list[Line]] = {}
    for line in lines:
        groups.setdefault(_key(line), []).append(line)
    out: list[str] = []
    for group in groups.values():
        if len(group) <= EXAMPLES:
            out += [_line(f, fail_on, None, a, b, copies, style) for f, copies in group]
            continue
        tail = _common_tail([f.change.selector for f, _ in group])
        first, copies = group[0]
        where = f"×{len(group)}" + (f" {style.code(tail)}" if tail else "")
        head, _, notes = _line(first, fail_on, where, a, b, copies, style).partition("\n")
        examples = "".join(f"\n{style.more}- {style.code(f.change.selector)}" for f, _ in group[:EXAMPLES])
        out.append(f"{head}{examples}\n{style.more}- … and {len(group) - EXAMPLES} more"
                   + (f"\n{notes}" if notes else ""))
    return out


def markdown(verdict: Verdict, shown: list[Finding], a: Document | None = None,
             b: Document | None = None, *, style: Style = MD) -> str:
    """The ``md`` report, or with ``style=PLAIN`` the ``plain`` one."""
    s, fail_on = style, verdict.fail_on
    every = [f for f, _ in _once(verdict.findings, fail_on)]       # counted by line
    failing = [f for f in every if f.status == "unexplained" and f.severity in fail_on]
    head = (f"{s.icons[3]} {s.bold('specprism: no unexplained blocking changes')}" if verdict.ok else
            f"{s.icons[0]} " + s.bold(f"specprism: {len(failing)} unexplained {'/'.join(fail_on)} "
                                      f"change{'s' * (len(failing) != 1)}")
            + (f", {len(verdict.violations)} expectation(s) violated" if verdict.violations else ""))
    counts = summary(verdict, every)
    lines = _once(shown, fail_on)
    statuses = ("unexplained", "explained", "suppressed")
    if s.md:
        out = [head, "", "| severity | unexplained | explained | suppressed |", "|---|---:|---:|---:|"]
        out += [f"| {sev} | {' | '.join(str(c[k]) for k in statuses)} |" for sev, c in counts.items()]
    else:
        out = [head, "", f"{'':10}" + "".join(f"{k:>13}" for k in statuses)]
        out += [f"  {sev:8}" + "".join(f"{c[k]:>13}" for k in statuses) for sev, c in counts.items()]
    if verdict.violations:
        out += ["", s.bold("Expectations violated"), *(f"{s.item}{s.icons[0]} {v}" for v in verdict.violations)]
    for ns in sorted({f.namespace for f, _ in lines}):
        out += ["", f"### `{ns}`" if s.md else ns]
        for sev in SEVERITIES:
            group = [line for line in lines if line[0].namespace == ns and line[0].severity == sev]
            if not group:
                continue
            body = _lines(group, fail_on, a, b, s)
            if not s.md:
                out += [f"  {sev}" + (f" ({len(group)})" if sev == "info" else ""), *body]
            elif sev == "info":
                out += ["", f"<details><summary><b>info</b> ({len(group)})</summary>", "", *body, "", "</details>"]
            else:
                out += ["", f"**{sev}**", "", *body]
    if not shown:
        out += ["", "_No changes._" if s.md else "No changes."]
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
        text += f": {c.attr} {_value(c.old)} → {_value(c.new)}" + _types(c, a, b)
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
            "properties": {"severity": f.severity, "status": f.status, "knowhow": f.knowhow,
                           **({"same_as": f.same_as.model_dump(exclude_none=True)} if f.same_as else {})},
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
