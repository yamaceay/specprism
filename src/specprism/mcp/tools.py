"""
tools.py  -  The MCP tools: specprism's deterministic operations, read-only.

Every tool reads and never writes: an agent saves what it drafts with its own
file tools, so each change goes through the client's approval flow.  Paths
are relative to the project root (each call runs there) and must resolve
inside it; a revision that names no
path there is a git revision.  Big results are paged (``limit``,
``offset``; ``next_offset`` is null on the last page) and say how many items
there are in all.  Bad input is a tool error with the CLI's message;
warnings are returned with the result.
"""

from __future__ import annotations

import contextlib
import functools
import threading
import warnings
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Annotated, Any, Literal, TypeVar

import yaml
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from .. import service
from ..core.diff import Change
from ..core.ir import Document, Node
from ..core.knowhow import Entry, Equivalence, Expect, Knowhow, Note, explain, lint, violations
from ..core.knowhow.match import Status
from ..core.policy import Severity
from ..core.report import finding_obj, summary
from ..core.selector import parse_pattern
from ..core.serialize import dump_obj, node_to_dict

T = TypeVar("T")

Limit = Annotated[int, Field(ge=1, le=1000, description="Items per page")]
Offset = Annotated[int, Field(ge=0, description="Items to skip: the previous page's next_offset")]
Paths = list[str] | None
Specs = Annotated[Paths, Field(description="One or two spec files, instead of a project and revisions")]
Base = Annotated[str | None, Field(description="A: git revision, directory or baseline file")]
Head = Annotated[str | None, Field(description="B: git revision, directory or baseline file (default: working tree)")]
Rev = Annotated[str | None, Field(description="Git revision, directory or baseline file (default: working tree)")]
Spec = Annotated[str | None, Field(description="A spec file, instead of a project")]
Config = Annotated[str | None, Field(description="Project file (default: specprism.yaml)")]
KnowhowPaths = Annotated[Paths, Field(description="Know-how files or directories (default: the project's)")]
RulesText = Annotated[str, Field(description="Rule file path, preset:<name>, or the YAML text of a rule file")]
Globs = Annotated[list[str] | None, Field(description="Path globs (** spans directories)")]
_LOCK = threading.Lock()
SHOW_ITEMS = 100                                           # validate_knowhow: selectors listed per entry


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------

class Result(BaseModel):
    warnings: list[str] = []


class Page(Result):
    total: int = Field(description="Items in all, on every page")
    next_offset: int | None = Field(description="Offset of the next page; null on the last page")


class CheckResult(Page):
    verdict: Literal["pass", "fail"]
    exit_code: Literal[0, 1] = Field(description="What `specprism check` exits with")
    counts: dict[str, dict[str, int]] = Field(description="Findings by severity and status, before filters")
    violations: list[str] = Field(description="expect entries that do not hold in B")
    findings: list[dict[str, Any]] = Field(description="Change records, as in `specprism check -f json`")


class DiffResult(Page):
    changes: list[dict[str, Any]]


class NodeResult(Result):
    selector: str
    kind: str
    attrs: dict[str, Any]
    children: list[str] = Field(description="Names of the child nodes")
    source: str | None = Field(description="file:line the node was extracted from")
    yaml: str = Field(description="The node as `specprism show` prints it, cut at depth")


class NodeRef(BaseModel):
    selector: str
    kind: str


class NodesResult(Page):
    nodes: list[NodeRef]


class IssueRecord(BaseModel):
    level: Literal["error", "warning"]
    entry: str = Field(description="Entry id, or rule file")
    message: str


class IssuesResult(Result):
    ok: bool = Field(description="No errors")
    issues: list[IssueRecord]


class EntryCheck(BaseModel):
    id: str
    valid: bool = Field(description="Parses, explains something, quote found, no lint error, id free")
    errors: list[str]
    lint: list[str] = Field(description="Every lint issue, warnings included")
    explains: list[str] = Field(description="Selectors of the changes it explains, suppresses or annotates")
    explains_total: int
    quote_found_in: list[str] = Field(description="Names of the texts that contain provenance.quote")


class ValidateResult(Result):
    valid: bool = Field(description="Every entry is valid")
    entries: list[EntryCheck]


class StaleEntry(BaseModel):
    id: str
    match: str


class StaleResult(Result):
    entries: list[StaleEntry]


class Hit(BaseModel):
    rule: str
    group: str
    name: str = Field(description="Node name under the group")
    where: str = Field(description="file:line")


class HitsResult(Page):
    matches: dict[str, int] = Field(description="Matches per rule id")
    hits: list[Hit]


# ---------------------------------------------------------------------------
# Plumbing
# ---------------------------------------------------------------------------

def _tool(fn: Callable[..., T]) -> Callable[..., T]:
    """Run a tool in its root; bad input becomes a tool error with the CLI's message, warnings go into
    the result.  Calls run one at a time: the SDK runs them in threads, and the current directory and
    the recorded warnings are process-wide."""

    @functools.wraps(fn)
    def run(self: Tools, *args: Any, **kwargs: Any) -> T:
        with _LOCK, contextlib.chdir(self.root), warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            try:
                result = fn(self, *args, **kwargs)
            except service.ERRORS as e:
                raise ToolError(service.message(e)) from None
        if isinstance(result, Result):
            result.warnings = [*result.warnings, *(str(w.message) for w in caught)]
        return result

    return run


def _page(items: list[T], limit: int, offset: int) -> tuple[list[T], int | None]:
    end = offset + limit
    return items[offset:end], end if end < len(items) else None


def _squash(text: str) -> str:
    return " ".join(text.split())


def _cut(d: dict[str, Any], depth: int) -> dict[str, Any]:
    """A node dict with children below *depth* levels reduced to their names."""
    if "children" in d:
        d["children"] = ({k: _cut(v, depth - 1) for k, v in d["children"].items()} if depth > 0
                         else list(d["children"]))
    return d


class Tools:
    """The tools, for one project root.  Each public method is a tool; its docstring is the description."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    # -- paths ---------------------------------------------------------------

    def _path(self, path: str) -> Path:
        """*path* as given, once it is known to resolve inside the root (symlinks followed)."""
        if not (self.root / path).resolve().is_relative_to(self.root):
            raise ValueError(f"{path}: outside the project root")
        return Path(path)

    def _paths(self, paths: Iterable[str] | None) -> list[Path] | None:
        return [self._path(p) for p in paths] if paths else None

    def _opt(self, path: str | None) -> Path | None:
        return None if path is None else self._path(path)

    def _rev(self, rev: str | None) -> str | None:
        """A path under the root, or a git revision (anything that names no path)."""
        if rev is not None and (Path(rev).is_absolute() or (self.root / rev).exists()):
            self._path(rev)
        return rev

    def _rules(self, rules: str) -> str:
        """A rule file reference for :meth:`RuleFile.load`: a path, a preset, or YAML text."""
        if "\n" in rules or rules.startswith("preset:"):
            return rules
        if self._path(rules).exists():
            return rules
        try:
            inline = isinstance(yaml.safe_load(rules), dict)
        except yaml.YAMLError:
            inline = False
        if not inline:
            raise ValueError(f"rule file {rules!r} not found")
        return rules + "\n"

    def _judged(self, specs: Paths, base: str | None, head: str | None, config: str | None,
                knowhow: Paths = None, policy: str | None = None) -> service.Judged:
        return service.evaluate(self._paths(specs), self._rev(base), self._rev(head), self._opt(config),
                                self._paths(knowhow), self._opt(policy), check=True)

    def _doc(self, spec: str | None, rev: str | None, config: str | None) -> Document:
        rev = self._rev(rev)
        return service.load(service.single(self._opt(spec), self._opt(config), rev), rev)

    # -- tools ---------------------------------------------------------------

    @_tool
    def check(self, base: Base = None, head: Head = None, specs: Specs = None, config: Config = None,
              knowhow: KnowhowPaths = None, policy: Annotated[str | None, Field(description="Policy file")] = None,
              severity: Annotated[list[Severity] | None, Field(description="Only these severities")] = None,
              status: Annotated[list[Status] | None, Field(
                  description="Only these statuses (default: unexplained)")] = None,
              selector_prefix: Annotated[str | None, Field(description="Only selectors starting so")] = None,
              limit: Limit = 100, offset: Offset = 0) -> CheckResult:
        """Run `specprism check` between base and head (or two spec files): diff, know-how, policy and drift.
        Use it to find the changes nobody has explained yet; the verdict and exit code are those of the CLI."""
        j = self._judged(specs, base, head, config, knowhow, policy)
        found = [finding_obj(f) for f in j.verdict.findings
                 if f.status in (status or ["unexplained"]) and (severity is None or f.severity in severity)
                 and f.change.selector.startswith(selector_prefix or "")]
        page, next_offset = _page(found, limit, offset)
        return CheckResult(verdict="pass" if j.verdict.ok else "fail", exit_code=0 if j.verdict.ok else 1,
                           counts=summary(j.verdict), violations=j.verdict.violations,
                           total=len(found), findings=page, next_offset=next_offset)

    @_tool
    def diff(self, base: Base = None, head: Head = None, specs: Specs = None, config: Config = None,
             selector_prefix: Annotated[str | None, Field(description="Only selectors starting so")] = None,
             limit: Limit = 100, offset: Offset = 0) -> DiffResult:
        """List the structural changes between base and head (or two spec files), without know-how or policy.
        Use check instead to see which changes are explained and how severe they are."""
        changes = [c.model_dump(exclude_none=True, exclude={"source_a", "source_b"})
                   for c in service.diff(self._paths(specs), self._rev(base), self._rev(head), self._opt(config))
                   if c.selector.startswith(selector_prefix or "")]
        page, next_offset = _page(changes, limit, offset)
        return DiffResult(total=len(changes), changes=page, next_offset=next_offset)

    @_tool
    def show(self, selector: Annotated[str, Field(description="e.g. api:schemas/Payment")],
             rev: Rev = None, spec: Spec = None, config: Config = None,
             depth: Annotated[int, Field(ge=0, le=20, description="Child levels shown in full")] = 2,
             ) -> NodeResult:
        """Show one node of the canonical tree: kind, attrs, children and where it comes from.
        Selectors from check or diff work as they are, also those that pass through a $ref."""
        node: Node = service.show(selector, self._opt(spec), self._opt(config), self._rev(rev))
        src = node.source
        return NodeResult(selector=selector, kind=node.kind, attrs=dict(node.attrs), children=list(node.children),
                          source=src and f"{src.file}:{src.line}",
                          yaml=dump_obj({node.name or selector: _cut(node_to_dict(node), depth)}))

    @_tool
    def list_nodes(self, pattern: Annotated[str, Field(description="Selector pattern: * within a segment, "
                                                                   "** any depth, e.g. api:schemas/*")],
                   rev: Rev = None, spec: Spec = None, config: Config = None,
                   limit: Limit = 100, offset: Offset = 0) -> NodesResult:
        """List the selectors (and kinds) of the nodes matching a pattern.
        Use it to explore a tree, or to find the right selector for a know-how entry."""
        pat = parse_pattern(pattern)
        found = [NodeRef(selector=str(sel), kind=n.kind) for sel, n in self._doc(spec, rev, config).walk()
                 if pat.matches(sel)]
        page, next_offset = _page(found, limit, offset)
        return NodesResult(total=len(found), nodes=page, next_offset=next_offset)

    @_tool
    def validate_knowhow(
            self, entries: Annotated[str, Field(description="YAML: one entry, a list of entries, or a know-how file")],
            base: Base = None, head: Head = None, specs: Specs = None, config: Config = None,
            knowhow: KnowhowPaths = None,
            texts: Annotated[dict[str, str] | None, Field(
                description="Texts that justify the entries, {name: path}: PR body, ADRs, notes")] = None,
    ) -> ValidateResult:
        """Check proposed know-how entries before saving them: they must parse, pass lint, explain at least one
        change between base and head, take a free id, and quote a given text verbatim if they have a
        provenance.quote. Call this before writing any entry to a file."""
        j = self._judged(specs, base, head, config, knowhow)
        project = None if specs else service.project(self._opt(config), required=False)
        taken = {e.id for e in service.load_knowhow(self._paths(knowhow), project).entries}
        sources = {name: _squash(self._path(p).read_text(encoding="utf-8")) for name, p in (texts or {}).items()}
        changes = [f.change for f in j.verdict.findings]
        checks = [_check_entry(raw, n, j.a, j.b, changes, taken, sources) for n, raw in enumerate(_raw(entries), 1)]
        seen: set[str] = set()
        for c in checks:
            if c.id in seen:
                c.errors.append("duplicate id among the proposed entries")
                c.valid = False
            seen.add(c.id)
        return ValidateResult(valid=all(c.valid for c in checks), entries=checks)

    @_tool
    def lint_knowhow(self, paths: KnowhowPaths = None, base: Base = None, head: Head = None, specs: Specs = None,
                     config: Config = None,
                     ci: Annotated[bool, Field(description="Unreviewed AI drafts are errors")] = False,
                     ) -> IssuesResult:
        """Lint know-how files: unique ids, provenance, and literal selectors that exist in the specs or in the
        revisions (both base and head when given)."""
        issues = service.lint_knowhow(self._paths(paths), self._paths(specs), self._opt(config),
                                      self._rev(base), self._rev(head), ci=ci)
        return _issues(issues)

    @_tool
    def stale_knowhow(self, base: Base = None, head: Head = None, specs: Specs = None, config: Config = None,
                      paths: KnowhowPaths = None) -> StaleResult:
        """List the known_change entries that explain nothing between base and head: candidates to remove."""
        found = service.stale_knowhow(self._paths(specs), self._rev(base), self._rev(head), self._opt(config),
                                      self._paths(paths))
        return StaleResult(entries=[StaleEntry(id=e.id, match=e.match) for e in found])

    @_tool
    def test_rules(self, rules: RulesText, include: Globs = None, exclude: Globs = None,
                   roots: Annotated[list[str] | None, Field(description="Module roots (default: src)")] = None,
                   limit: Limit = 100, offset: Offset = 0) -> HitsResult:
        """Run pyrules rules on the project's Python files and list what they match, without writing anything.
        Iterate on a rule with this until it matches exactly the intended definitions."""
        found = service.rule_hits([self._rules(rules)], self.root, include, exclude, roots)
        counts: dict[str, int] = {}
        for h in found:
            counts[h.rule.id] = counts.get(h.rule.id, 0) + 1
        page, next_offset = _page([Hit(rule=h.rule.id, group=h.rule.group, name=h.node.name, where=h.item.where)
                                   for h in found], limit, offset)
        return HitsResult(total=len(found), matches=counts, hits=page, next_offset=next_offset)

    @_tool
    def lint_rules(self, rules: RulesText) -> IssuesResult:
        """Check a pyrules rule file: schema, predicates and placeholders per node type, regexes, shared
        groups."""
        return _issues(service.lint_rules([self._rules(rules)], self.root))


TOOLS = ("check", "diff", "show", "list_nodes", "validate_knowhow", "lint_knowhow", "stale_knowhow",
         "test_rules", "lint_rules")


# ---------------------------------------------------------------------------
# validate_knowhow
# ---------------------------------------------------------------------------

_ENTRY: TypeAdapter[Any] = TypeAdapter(Entry)


def _issues(issues: Iterable[Any]) -> IssuesResult:
    records = [IssueRecord(level=i.level, entry=i.entry, message=i.message) for i in issues]
    return IssuesResult(ok=not any(r.level == "error" for r in records), issues=records)


def _raw(text: str) -> list[Any]:
    """The entries of a YAML text: one entry, a list of them, or a know-how file."""
    data = yaml.safe_load(text)
    if isinstance(data, dict) and "entries" in data:
        Knowhow.model_validate({**data, "entries": []})              # version and other keys
        data = data["entries"]
    elif isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        raise ValueError("entries: expected an entry, a list of entries or a know-how file")
    return data


def _check_entry(raw: Any, n: int, a: Document, b: Document, changes: list[Change], taken: set[str],
                 texts: Mapping[str, str]) -> EntryCheck:
    eid = str(raw.get("id") or f"#{n}") if isinstance(raw, dict) else f"#{n}"
    out = EntryCheck(id=eid, valid=False, errors=[], lint=[], explains=[], explains_total=0, quote_found_in=[])
    try:
        entry = _ENTRY.validate_python(raw)
    except ValidationError as e:
        out.errors = [f"{'.'.join(map(str, err['loc']))}: {err['msg']}" if err["loc"] else err["msg"]
                      for err in e.errors()]
        return out
    except ValueError as e:
        out.errors = [service.message(e)]
        return out
    if entry.id in taken:
        out.errors.append("id taken by an existing entry")
    issues = lint(Knowhow(entries=[entry]), [a, b])
    out.lint = [f"{i.level}: {i.message}" for i in issues]
    out.errors += [i.message for i in issues if i.level == "error"]
    if isinstance(entry, Expect):
        out.errors += violations(Knowhow(entries=[entry]), b)
    elif not (isinstance(entry, Equivalence) and entry.checked):         # drift checks: lint only
        used = list(dict.fromkeys(c.selector for c in changes if _used(entry, c, a, b)))
        out.explains, out.explains_total = used[:SHOW_ITEMS], len(used)
        if not used:
            out.errors.append("explains or annotates none of the changes between A and B")
    if quote := entry.provenance.quote:
        out.quote_found_in = [name for name, text in texts.items() if _squash(quote) in text]
        if not out.quote_found_in:
            out.errors.append("provenance.quote is in none of the given texts" if texts
                              else "provenance.quote cannot be checked: pass the texts it is from")
    out.valid = not out.errors
    return out


def _used(entry: Any, change: Change, a: Document, b: Document) -> bool:
    found = explain(change, Knowhow(entries=[entry]), a, b)
    return entry in (found.notes if isinstance(entry, Note) else found.by)
