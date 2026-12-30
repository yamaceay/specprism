"""
policy.py  -  Severity per change, and the verdict that drives the exit code.

.. code-block:: yaml

    version: 1
    defaults: true              # start from the built-in policies (specprism/policies/*.yaml)
    rules:
      - match: "api:endpoints/*/request/**"    # selector pattern, default "**"
        when:                                   # every given condition must hold
          op: added                             # one op or a list
          kind: "openapi.*"                     # glob(s) on the node kind
          attr: [type, format]                  # for "modified": which attr
          attr_old: {required: true}            # attrs of the node in A
          attr_new: {required: true}            # attrs of the node in B (for a group:
                                                #   of any member it holds)
          context: {"@used_in": [output]}       # attrs of the node or its nearest ancestor
                                                #   that has them, in A and B together
          delta: [added, decreased]             # for "modified": which way the value moved
          drift: false                          # true: the rule is for drift findings
        severity: breaking                      # info | warning | breaking
    fail_on: [breaking]
    drift_severity: breaking

Rules are applied in order on top of the built-in ones and the **last**
matching rule wins, as in :mod:`.compare`; a change no rule matches is
``info``.  Drift findings (:func:`.knowhow.drift`) start at
``drift_severity`` instead, and only rules with ``drift: true`` apply to
them; for them ``attr_old`` and ``attr_new`` both read B, where both sides
live.

``context`` describes where a change happens rather than the changed node:
for each key, the value is read from the nearest node, starting at the
changed one, that has the key, in A and in B, and the values of both sides
are merged (lists as sets).  The condition holds when the merged value equals
the given one, so ``context: {"@used_in": [output]}`` matches a change inside a
component that only output data refers to in both revisions.

``delta`` says which way a ``modified`` value moved; the condition holds when
any of the given directions does.  For lists (``enum``, ``type``), ``added``
means B has a value A lacks and ``removed`` the reverse, so one change can do
both.  For single values, ``added`` and ``removed`` mean the attr appeared or
disappeared, and ``increased`` and ``decreased`` compare numbers.  Rules use it
to tell a tightened constraint (``maxLength`` decreased, an ``enum`` value
removed) from a loosened one.  Built-in rules
only name their own kinds (``openapi.*``), so they
are namespace-independent and can always be loaded.

Verdict: a change fails the check when its know-how status is
``unexplained`` and its severity is in ``fail_on``; a violated ``expect``
entry always fails it.

Copies: under an ``equivalence`` with ``mirrors: a``, a change on the ``b``
side gets ``same_as`` when it exactly repeats another finding: the same op,
attr, old and new value, at the node that the entry links, maps or pairs
with it (or below one, by the same path) on the ``a`` side, or a drift
finding of a mirroring entry at its own node.  A copy of an ``a`` change
takes that change's status, know-how, reasons and notes, so one
``known_change`` explains both; a copy of a drift finding keeps its own.
Either way it stays a finding of its own, and counts for the exit code.
"""

from __future__ import annotations

import json
from fnmatch import fnmatchcase
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, BeforeValidator, ConfigDict

from .compare import COMPARATORS, Compare
from .diff import Change, Op
from .ir import AttrValue, Document, Node
from .knowhow import Equivalence, Knowhow, PatternText, Status, explain, violations
from .knowhow.drift import links
from .selector import Selector, SelectorError, parse, parse_pattern

Severity = Literal["info", "warning", "breaking"]
SEVERITIES: tuple[Severity, ...] = ("breaking", "warning", "info")


def _listify(v: object) -> object:
    return [v] if isinstance(v, str) else v


Many = Annotated[list[str], BeforeValidator(_listify, json_schema_input_type=str | list[str])]
ManyOps = Annotated[list[Op], BeforeValidator(_listify, json_schema_input_type=Op | list[Op])]
Delta = Literal["added", "removed", "increased", "decreased"]
ManyDeltas = Annotated[list[Delta], BeforeValidator(_listify, json_schema_input_type=Delta | list[Delta])]


class When(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: ManyOps | None = None
    kind: Many | None = None
    attr: Many | None = None
    attr_old: dict[str, AttrValue] = {}
    attr_new: dict[str, AttrValue] = {}
    context: dict[str, AttrValue] = {}
    delta: ManyDeltas | None = None
    drift: bool = False


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    match: PatternText = "**"
    when: When = When()
    severity: Severity


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = 1
    defaults: bool = True
    rules: list[Rule] = []
    fail_on: list[Severity] = ["breaking"]
    drift_severity: Severity = "breaking"

    @classmethod
    def load(cls, path: str | Path | None = None) -> Policy:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) if path else None
        return cls.model_validate(data or {})

    def effective_rules(self) -> list[Rule]:
        return [*builtin_rules(), *self.rules] if self.defaults else self.rules

    def severity(self, change: Change, a: Document, b: Document) -> Severity:
        drift = change.drift is not None
        found: Severity = self.drift_severity if drift else "info"
        for rule in self.effective_rules():
            if rule.when.drift == drift and _applies(rule, change, b if drift else a, b):
                found = rule.severity
        return found


@cache
def builtin_rules() -> tuple[Rule, ...]:
    return tuple(
        rule
        for f in sorted(files("specprism.policies").iterdir(), key=lambda f: f.name)
        if f.name.endswith(".yaml")
        for rule in Policy.model_validate(yaml.safe_load(f.read_text(encoding="utf-8"))).rules
    )


def _members(node: Node | None) -> list[Node]:
    """*node*, or for a grouping node the members it holds (through nested groups)."""
    if node is None:
        return []
    if not _is_group(node):
        return [node]
    return [m for c in node.children.values() for m in _members(c)]


def _is_group(node: Node) -> bool:
    return node.kind == "group" or node.kind.endswith(".group")


def _has(doc: Document, node: Node | None, wanted: dict[str, AttrValue]) -> bool:
    """True if *node* (or, for a group, any member) has all *wanted* attrs, reading a use site
    through its ``ref`` (:func:`_attrs`)."""
    same = COMPARATORS[Compare.NUMERIC]
    return any(all(k in attrs and same(attrs[k], v) for k, v in wanted.items())
               for attrs in (_attrs(doc, n) for n in _members(node)))


def _attrs(doc: Document, node: Node) -> dict[str, AttrValue]:
    """*node*'s attrs over those of the node its ``ref`` points to (and so on): a use site of a
    component carries little more than the ref, but a required parameter is required where used."""
    out, seen = dict(node.attrs), set()
    while isinstance(ref := node.attrs.get("ref"), str) and ref not in seen:
        seen.add(ref)
        try:
            target = doc.get(ref)
        except SelectorError:
            target = None
        if target is None:
            break
        out, node = {**target.lent(), **out}, target
    return out


def _applies(rule: Rule, change: Change, a: Document, b: Document) -> bool:
    w = rule.when
    if w.op is not None and change.op not in w.op:
        return False
    if w.kind is not None and not any(fnmatchcase(change.kind, k) for k in w.kind):
        return False
    if w.attr is not None and change.attr not in w.attr:
        return False
    if w.delta is not None and (change.op != "modified"
                                or not _deltas(change.old, change.new) & set(w.delta)):
        return False
    if not parse_pattern(rule.match).matches(parse(change.selector)):
        return False
    old = change.old if change.op == "renamed" else change.selector
    if w.attr_old and not _has(a, a.resolve(old), w.attr_old):
        return False
    if w.attr_new and (change.op == "removed" or not _has(b, b.resolve(change.selector), w.attr_new)):
        return False
    return all(_context(key, a, old, b, change.selector) == _as_set(v) for key, v in w.context.items())


def _deltas(old: AttrValue, new: AttrValue) -> set[Delta]:
    """Which way a modified value moved (see the module docstring)."""
    same = COMPARATORS[Compare.NUMERIC]
    if isinstance(old, list) or isinstance(new, list):
        xs, ys = _values(old), _values(new)
        out: set[Delta] = set()
        if any(not any(same(x, y) for x in xs) for y in ys):
            out.add("added")
        if any(not any(same(x, y) for y in ys) for x in xs):
            out.add("removed")
        return out
    if old is None or new is None:
        return set() if old is new else {"added" if old is None else "removed"}
    if _is_num(old) and _is_num(new) and old != new:
        return {"increased" if new > old else "decreased"}
    return set()


def _values(v: AttrValue) -> list[AttrValue]:
    return v if isinstance(v, list) else [] if v is None else [v]


def _is_num(v: AttrValue) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _context(key: str, a: Document, sel_a: str, b: Document, sel_b: str) -> set[AttrValue] | None:
    """*key* from the nearest node (or ancestor) that has it, in A and B merged; None if neither has it."""
    found = [v for doc, sel in ((a, sel_a), (b, sel_b)) if (v := _nearest(doc, sel, key)) is not None]
    return set().union(*map(_as_set, found)) if found else None


def _nearest(doc: Document, sel: str, key: str) -> AttrValue:
    for anc in parse(sel).ancestors():
        node = doc.get(anc)
        if node is not None and key in node.attrs:
            return node.attrs[key]
    return None


def _as_set(v: AttrValue) -> set[AttrValue]:
    return set(v) if isinstance(v, list) else {v}


# ---------------------------------------------------------------------------
# Verdict
# ---------------------------------------------------------------------------

class SameAs(BaseModel):
    """The finding a copy repeats: a change at *selector*, or the drift finding of *drift* there."""
    selector: str
    drift: str | None = None


class Finding(BaseModel):
    change: Change
    status: Status
    severity: Severity
    knowhow: list[str] = []          # ids of the explaining / suppressing entries
    reasons: list[str] = []
    notes: list[str] = []
    same_as: SameAs | None = None    # this repeats that finding (see "Copies" above)

    @property
    def namespace(self) -> str:
        return parse(self.change.selector).namespace


class Verdict(BaseModel):
    findings: list[Finding]
    violations: list[str] = []
    fail_on: list[Severity] = ["breaking"]

    @property
    def failing(self) -> list[Finding]:
        return [f for f in self.findings if f.status == "unexplained" and f.severity in self.fail_on]

    @property
    def ok(self) -> bool:
        return not self.failing and not self.violations


def judge(changes: list[Change], a: Document, b: Document,
          knowhow: Knowhow | None = None, policy: Policy | None = None) -> Verdict:
    knowhow, policy = knowhow or Knowhow(), policy or Policy()
    findings = []
    for c in changes:
        ex = explain(c, knowhow, a, b)
        findings.append(Finding(
            change=c, status=ex.status, severity=policy.severity(c, a, b),
            knowhow=[e.id for e in ex.by],
            reasons=[r.strip() for e in ex.by if (r := e.reason)],
            notes=[n.text.strip() for n in ex.notes],
        ))
    return Verdict(findings=_copies(findings, knowhow, a, b), violations=violations(knowhow, b),
                   fail_on=policy.fail_on)


def _copies(findings: list[Finding], knowhow: Knowhow, a: Document, b: Document) -> list[Finding]:
    """*findings*, with ``same_as`` set on the copies (see "Copies" above)."""
    mirroring = {e.id for e in knowhow.entries if isinstance(e, Equivalence) and e.mirrors == "a"}
    if not mirroring:
        return findings
    head, base = links(knowhow, b), links(knowhow, a)        # a removed node is found in A
    changes: dict[tuple[str, ...], Finding] = {}
    drifts: dict[tuple[str, ...], Finding] = {}
    for f in findings:
        if f.change.drift is None or f.change.drift in mirroring:
            (changes if f.change.drift is None else drifts).setdefault(_edit(f.change, f.change.selector), f)
    out = []
    for f in findings:
        c = f.change
        there = _counterpart(c.selector, base if c.op == "removed" else head) if c.drift is None else None
        if there and (orig := changes.get(_edit(c, there))) and orig is not f:
            f = f.model_copy(update={"status": orig.status, "knowhow": orig.knowhow, "reasons": orig.reasons,
                                     "notes": orig.notes, "same_as": SameAs(selector=there)})
        elif c.drift is None and (orig := drifts.get(_edit(c, c.selector))):
            f = f.model_copy(update={"same_as": SameAs(selector=c.selector, drift=orig.change.drift)})
        out.append(f)
    return out


def _edit(c: Change, selector: str) -> tuple[str, ...]:
    """What makes two changes the same: where, op, attr, old and new value."""
    return (selector, c.op, str(c.attr), *(json.dumps(v, sort_keys=True, default=str) for v in (c.old, c.new)))


def _counterpart(selector: str, pairs: dict[Selector, Selector]) -> str | None:
    """*selector* on the ``a`` side: the nearest linked ancestor's counterpart, with the rest of the path."""
    sel = parse(selector)
    for anc in sel.ancestors():
        if (other := pairs.get(anc)) is not None:
            return str(Selector(other.namespace, (*other.segments, *sel.segments[len(anc.segments):])))
    return None
