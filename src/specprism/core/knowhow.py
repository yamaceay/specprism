"""
knowhow.py  -  Know-how v3: what people know about changes, matched by selector.

.. code-block:: yaml

    version: 3
    entries:
      - id: pm-oneof
        kind: known_change
        match: "api:schemas/PaymentMethod"      # selector pattern
        ops: [added, removed, modified]         # optional
        versions: {from: "1.0.0", to: "2.0.0"}  # optional; info.version of A / B
        reason: Merged-fields object replaced by oneOf.
        refs: ["ADR-012"]
        provenance: {source: human, author: jane}   # ai-draft: model, quote, reviewed_by
        scope: new                              # optional; see "Scope"

Kinds
-----
``note``          text shown next to matching changes.
``known_change``  explains matching changes (``ops`` / ``versions`` filters).
``suppress``      removes matching changes from the gate (still reportable).
``equivalence``   ``a`` (in A) and ``b`` (in B) are the same thing: explains
                  ``removed`` under ``a``, ``added`` under ``b`` and ``renamed``
                  from ``a`` to ``b``.  With ``map`` / ``compare`` it is
                  instead a drift check (below).
``expect``        ``selector`` must (``exists: true``) or must not exist in B.

Matching
--------
A pattern matches a change when it matches the change's selector or one of
its ancestors (for ``renamed``, the old selector too).  For each change: any
``suppress`` -> *suppressed*; else any passing ``known_change`` or
``equivalence`` -> *explained*; else *unexplained*.  Matching entries are
listed most specific first.  Drift checks (below) and drift findings take
no part in ``equivalence`` matching: a link within one revision explains no
change between two.

Scope
-----
Any entry may set ``scope: new``: it then applies only while it is new,
i.e. while the base revision's know-how has no entry with its ``id``.  An
entry that explained a change in one pull request or release so stops
explaining later changes at the same selectors once it is merged or
released.  ``scope: always`` (the default) applies whenever it matches.

Drift
-----
An ``equivalence`` with ``map`` or ``compare`` links nodes that must agree
*within one revision*, typically across sources:

.. code-block:: yaml

    - id: payment-model
      kind: equivalence
      a: "api:schemas/Payment"
      b: "code:models/app.billing.Payment"
      map: {fields: properties}     # child path under b: child path under a
      pair_by: [alias]              # optional; member attrs tried before the name
      compare: [type, required]
      type_map: type_map.yaml       # or inline; see typemap.py

``a`` and ``b`` are selectors without ``*``; ``{name}`` captures part of a
segment (``{{`` / ``}}`` are literal braces).  Both sides must capture the
same names, and nodes whose captures agree are linked, so one entry can
cover many pairs::

      a: "api:schemas/{model}"
      b: "code:models/app.models.{model}"

A node without a counterpart is a drift ``removed`` (only under ``a``) or
``added`` (only under ``b``) if its side is listed in ``require`` (default:
both sides without captures, neither with them).

Without ``map``, each linked pair is compared itself.  With it, the members
of each mapped pair of groups are paired by the first ``pair_by`` attr they
have (a string), else by name: a member on one side only is a drift
``removed`` or ``added``, and each pair is compared.  ``type`` is compared through the type
map, other attrs with the project's diff comparators; an absent attr and
``false`` read the same, as extractors drop false flags.  Findings are
:class:`~.diff.Change` records with ``drift`` set to the entry id, located
at the ``b`` side (``modified``: ``old`` is the value under ``a``, ``new``
the value under ``b``).  A type map path is relative to the know-how file.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, ValidationInfo, model_validator

from .compare import DEFAULT, DiffOptions
from .diff import Change, Op
from .ir import AttrValue, Document, Node
from .selector import Selector, parse, parse_pattern, specificity, unescape
from .typemap import TypeMap

Status = Literal["explained", "suppressed", "unexplained"]


def _pattern(text: str) -> str:
    parse_pattern(text)
    return text


def _selector(text: str) -> str:
    parse(text)
    return text


def _relative(text: str) -> tuple[str, ...]:
    """Segments of a child path such as ``fields`` or ``allOf/object/properties``."""
    return parse(f"_:{text}").segments


def _below(sel: Selector, path: str) -> Selector:
    return Selector(sel.namespace, (*sel.segments, *_relative(path)))


def _type_map(value: object, info: ValidationInfo) -> object:
    if not isinstance(value, str):
        return value
    path = Path((info.context or {}).get("base", ".")) / value
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


PatternText = Annotated[str, AfterValidator(_pattern)]
SelectorText = Annotated[str, AfterValidator(_selector)]


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class Provenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["human", "ai-draft"] = "human"
    author: str | None = None
    reviewed_by: str | None = None
    model: str | None = None
    quote: str | None = None              # the sentence an AI draft is based on


class _Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    id: str = Field(min_length=1)
    refs: list[str] = []
    provenance: Provenance = Provenance()
    scope: Literal["always", "new"] = "always"


class Note(_Entry):
    kind: Literal["note"]
    match: PatternText
    text: str


class Versions(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    from_: str | None = Field(None, alias="from")
    to: str | None = None


class KnownChange(_Entry):
    kind: Literal["known_change"]
    match: PatternText
    ops: list[Op] | None = None
    versions: Versions | None = None
    reason: str


class Suppress(_Entry):
    kind: Literal["suppress"]
    match: PatternText
    reason: str


class Equivalence(_Entry):
    kind: Literal["equivalence"]
    a: PatternText
    b: PatternText
    map: dict[str, str] = {}                # child path under b: child path under a
    pair_by: list[str] = []
    compare: list[str] = []
    type_map: Annotated[TypeMap, BeforeValidator(_type_map)] = TypeMap()
    require: list[Literal["a", "b"]] | None = None
    reason: str = ""

    @property
    def checked(self) -> bool:
        """True if the entry is a drift check."""
        return bool(self.map or self.compare)

    @property
    def required(self) -> list[str]:
        """Sides whose nodes need a counterpart."""
        return self.require if self.require is not None else [] if _link(self.a).captures else ["a", "b"]

    @model_validator(mode="after")
    def _check(self) -> Equivalence:
        if self.checked:
            if "*" in self.a + self.b:
                raise ValueError(f"{self.id}: map and compare take no '*' in a and b (use {{name}})")
            if (ca := _link(self.a).captures) != (cb := _link(self.b).captures):
                raise ValueError(f"{self.id}: a captures {sorted(ca)}, b captures {sorted(cb)}"
                                 " (write {{ and }} for literal braces)")
            for path in (*self.map, *self.map.values()):
                _relative(path)
        elif self.pair_by or self.require is not None:
            raise ValueError(f"{self.id}: pair_by and require need map or compare")
        return self


class Expect(_Entry):
    kind: Literal["expect"]
    selector: SelectorText
    exists: bool = True
    reason: str = ""


Entry = Annotated[Note | KnownChange | Suppress | Equivalence | Expect, Field(discriminator="kind")]


class Knowhow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[3] = 3
    entries: list[Entry] = []

    @classmethod
    def load(cls, *paths: str | Path) -> Knowhow:
        """Merge know-how files; a directory contributes its ``*.knowhow.yaml``."""
        files = [f for p in map(Path, paths)
                 for f in (sorted(p.rglob("*.knowhow.yaml")) if p.is_dir() else [p])]
        entries: list[Any] = []
        for f in files:
            data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
            try:
                entries += cls.model_validate(data, context={"base": f.parent}).entries
            except ValueError as e:
                raise ValueError(f"{f}: {e}") from e
        return cls(entries=entries)

    def active(self, old: Iterable[str]) -> Knowhow:
        """Without the ``scope: new`` entries whose id is in *old* (the base revision's ids)."""
        old = set(old)
        return Knowhow(entries=[e for e in self.entries if e.scope == "always" or e.id not in old])


def entry_ids(text: str) -> set[str]:
    """The entry ids of a know-how file, read leniently (it may be old or invalid)."""
    data = yaml.safe_load(text)
    entries = data.get("entries") if isinstance(data, dict) else None
    return {str(e["id"]) for e in entries or () if isinstance(e, dict) and "id" in e}


# ---------------------------------------------------------------------------
# Links: selectors with {captures}
# ---------------------------------------------------------------------------

_CAPTURE = re.compile(r"\{\{|\}\}|\{([A-Za-z_]\w*)\}")

Captures = tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Link:
    namespace: str
    segments: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...]    # regex, its capture names

    @property
    def captures(self) -> frozenset[str]:
        return frozenset(n for _, names in self.segments for n in names)

    def find(self, doc: Document) -> dict[Captures, tuple[Selector, Node]]:
        """Every node the link names in *doc*, keyed by its captures."""
        out: dict[Captures, tuple[Selector, Node]] = {}

        def walk(sel: Selector, node: Node, i: int, got: dict[str, str]) -> None:
            if i == len(self.segments):
                out[tuple(sorted(got.items()))] = sel, node
                return
            regex, names = self.segments[i]
            for name, child in node.children.items():
                if m := regex.fullmatch(name):
                    new = dict(zip(names, m.groups(), strict=True))
                    if all(got.get(k, v) == v for k, v in new.items()):
                        walk(sel.child(name), child, i + 1, got | new)

        if (ns := doc.root.children.get(self.namespace)) is not None:
            walk(Selector(self.namespace), ns, 0, {})
        return out


@lru_cache(maxsize=256)
def _link(text: str) -> Link:
    ns, _, rest = text.partition(":")
    Selector(ns)                                 # validates the namespace
    segments = []
    for raw in rest.split("/") if rest else []:
        regex, names, at = [], [], 0
        for m in _CAPTURE.finditer(raw):
            regex.append(re.escape(unescape(raw[at:m.start()])))
            if m.group(1):
                regex.append("(.+?)")
                names.append(m.group(1))
            else:
                regex.append(re.escape(m.group()[0]))
            at = m.end()
        regex.append(re.escape(unescape(raw[at:])))
        segments.append((re.compile("".join(regex), re.DOTALL), tuple(names)))
    return Link(ns, tuple(segments))


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Explanation:
    status: Status
    by: tuple[KnownChange | Suppress | Equivalence, ...] = ()
    notes: tuple[Note, ...] = ()


def _selectors(change: Change) -> list[Selector]:
    sels = [change.selector] + ([change.old] if change.op == "renamed" else [])
    return [parse(s) for s in sels]


def _hits(pattern: str, sels: Iterable[Selector]) -> bool:
    pat = parse_pattern(pattern)
    return any(pat.matches(anc) for s in sels for anc in s.ancestors())


def version(doc: Document, namespace: str) -> str | None:
    """The namespace's ``info.version`` (OpenAPI), for ``known_change.versions``."""
    ns = doc.root.children.get(namespace)
    v = ns.attrs.get("info.version") if ns else None
    return None if v is None else str(v)


def explain(change: Change, knowhow: Knowhow, a: Document, b: Document) -> Explanation:
    sels = _selectors(change)
    ns = sels[0].namespace

    def passes(e: KnownChange) -> bool:
        v = e.versions
        return ((e.ops is None or change.op in e.ops)
                and (v is None or ((v.from_ in (None, version(a, ns)))
                                   and v.to in (None, version(b, ns)))))

    def equivalent(e: Equivalence) -> bool:
        match change.op:
            case "removed":
                return _hits(e.a, sels)
            case "added":
                return _hits(e.b, sels)
            case "renamed":
                return _hits(e.a, sels[1:]) and _hits(e.b, sels[:1])
        return False

    by: list[Any] = []
    notes: list[Note] = []
    suppressed = False
    for e in knowhow.entries:
        match e:
            case Suppress() if _hits(e.match, sels):
                suppressed = True
                by.append(e)
            case KnownChange() if _hits(e.match, sels) and passes(e):
                by.append(e)
            case Equivalence() if not (e.checked or change.drift) and equivalent(e):
                by.append(e)
            case Note() if _hits(e.match, sels):
                notes.append(e)
    if suppressed:
        by = [e for e in by if isinstance(e, Suppress)]
    by.sort(key=lambda e: specificity(e.a if isinstance(e, Equivalence) else e.match), reverse=True)
    notes.sort(key=lambda e: specificity(e.match), reverse=True)
    status: Status = "suppressed" if suppressed else "explained" if by else "unexplained"
    return Explanation(status, tuple(by), tuple(notes))


def violations(knowhow: Knowhow, b: Document) -> list[str]:
    """Messages for ``expect`` entries that do not hold in *b*."""
    return [
        f"{e.id}: expected {e.selector} {'to exist' if e.exists else 'not to exist'}"
        + (f" ({e.reason.strip()})" if e.reason else "")
        for e in knowhow.entries
        if isinstance(e, Expect) and (b.get(e.selector) is not None) != e.exists
    ]


def drift(knowhow: Knowhow, doc: Document, options: DiffOptions = DEFAULT) -> list[Change]:
    """Where the two sides of checked ``equivalence`` entries disagree within *doc*."""
    return [c for e in knowhow.entries if isinstance(e, Equivalence) and e.checked
            for c in _drift(e, doc, options)]


def _flag(v: AttrValue) -> AttrValue:
    return None if v is False else v


def _drift(e: Equivalence, doc: Document, opts: DiffOptions) -> Iterator[Change]:
    def only(op: Op, sel: Selector, node: Node) -> Change:
        source = {"source_a" if op == "removed" else "source_b": node.source}
        return Change(op=op, selector=str(sel), kind=node.kind, drift=e.id, **source)

    def compare(na: Node, sel: Selector, nb: Node) -> Iterator[Change]:
        for attr in e.compare:
            if attr == "type":
                tm = e.type_map
                same, old, new = tm.same(na, nb), str(tm.spelling(na)) or None, str(tm.spelling(nb)) or None
            else:
                old, new = na.attrs.get(attr), nb.attrs.get(attr)
                same = opts.same(sel, attr, _flag(old), _flag(new))
            if not same:
                yield Change(op="modified", selector=str(sel), kind=nb.kind, attr=attr, old=old, new=new,
                             source_a=na.source, source_b=nb.source, drift=e.id)

    def members(group: Selector) -> dict[str, str]:
        """Pairing key -> member name."""
        out: dict[str, str] = {}
        for name, node in (g.children.items() if (g := doc.get(group)) else ()):
            key = next((v for k in e.pair_by if isinstance(v := node.attrs.get(k), str)), name)
            if key in out:
                raise ValueError(f"{e.id}: {out[key]!r} and {name!r} under {group} both pair as {key!r}")
            out[key] = name
        return out

    def pair(sa: Selector, na: Node, sb: Selector, nb: Node) -> Iterator[Change]:
        if not e.map:
            yield from compare(na, sb, nb)
        for b_path, a_path in e.map.items():
            ga, gb = _below(sa, a_path), _below(sb, b_path)
            ma, mb = members(ga), members(gb)
            for key in sorted(ma.keys() | mb.keys()):
                ca, cb = ga.child(ma[key]) if key in ma else None, gb.child(mb[key]) if key in mb else None
                if cb is None:
                    yield only("removed", ca, doc.get(ca))  # type: ignore[arg-type]
                elif ca is None:
                    yield only("added", cb, doc.get(cb))  # type: ignore[arg-type]
                else:
                    yield from compare(doc.get(ca), cb, doc.get(cb))  # type: ignore[arg-type]

    found_a, found_b = _link(e.a).find(doc), _link(e.b).find(doc)
    for key in sorted(found_a.keys() | found_b.keys()):
        if key not in found_b:
            if "a" in e.required:
                yield only("removed", *found_a[key])
        elif key not in found_a:
            if "b" in e.required:
                yield only("added", *found_b[key])
        else:
            yield from pair(*found_a[key], *found_b[key])


def stale(knowhow: Knowhow, changes: list[Change], a: Document, b: Document) -> list[KnownChange]:
    """``known_change`` entries that explain none of *changes*."""
    used = {id(e) for c in changes for e in explain(c, knowhow, a, b).by}
    return [e for e in knowhow.entries if isinstance(e, KnownChange) and id(e) not in used]


# ---------------------------------------------------------------------------
# Lint
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Issue:
    level: Literal["error", "warning"]
    entry: str
    message: str

    def __str__(self) -> str:
        return f"{self.level}: {self.entry}: {self.message}"


def lint(knowhow: Knowhow, docs: Iterable[Document] = (), *, ci: bool = False) -> list[Issue]:
    """Static checks: unique ids, literal selectors that resolve, reviewed AI drafts."""
    docs = list(docs)
    issues: list[Issue] = []
    seen: set[str] = set()
    for e in knowhow.entries:
        if e.id in seen:
            issues.append(Issue("error", e.id, "duplicate id"))
        seen.add(e.id)
        if e.provenance.source == "ai-draft" and not e.provenance.reviewed_by:
            issues.append(Issue("error" if ci else "warning", e.id, "AI draft without reviewed_by"))
        if docs and not isinstance(e, Expect):
            issues += [Issue("warning", e.id, f"{text} matches no node") for text in _unresolved(e, docs)]
    return issues


def _unresolved(e: Note | KnownChange | Suppress | Equivalence, docs: list[Document]) -> list[str]:
    """Selectors of *e* that name no node in any of *docs*."""
    if not (isinstance(e, Equivalence) and e.checked):
        texts = [e.a, e.b] if isinstance(e, Equivalence) else [e.match]
        return [t for t in texts if "*" not in t and all(d.get(t) is None for d in docs)]
    out = []
    for text, paths in ((e.a, e.map.values()), (e.b, e.map.keys())):
        link = _link(text)
        found = {sel for d in docs for sel, _ in link.find(d).values()}
        if not found:
            out.append(text)
        elif not link.captures:
            out += [str(g) for sel in found for p in paths
                    if all(d.get(g := _below(sel, p)) is None for d in docs)]
    return out


# ---------------------------------------------------------------------------
# Migration from v2 (dotted paths)
# ---------------------------------------------------------------------------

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
