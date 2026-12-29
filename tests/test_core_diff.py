"""
test_core_diff.py  -  Structural diff: golden cases + properties.

Golden cases live in tests/golden/diff/<case>/{a.yaml, b.yaml, expected.changes.yaml}
plus an optional options.yaml (a DiffConfig; default profile otherwise).
Regenerate with ``pytest --update-golden`` and review the git diff.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from specprism.core.compare import STRICT, DiffConfig, DiffRule, RenameSettings
from specprism.core.diff import Change, diff
from specprism.core.ir import Document, Node, SourceRef, is_derived
from specprism.core.serialize import dump, dump_obj, load

GOLDEN = Path(__file__).parent / "golden" / "diff"
CASES = sorted(p.name for p in GOLDEN.iterdir() if p.is_dir())


def _changes_to_obj(changes: list[Change]) -> list[dict]:
    return [c.model_dump(exclude_none=True, exclude={"source_a", "source_b"}) for c in changes]


@pytest.mark.parametrize("case", CASES)
def test_golden_diff(case: str, update_golden: bool) -> None:
    d = GOLDEN / case
    a = load((d / "a.yaml").read_text(encoding="utf-8"))
    b = load((d / "b.yaml").read_text(encoding="utf-8"))
    opts_path = d / "options.yaml"
    config = DiffConfig.model_validate(
        yaml.safe_load(opts_path.read_text(encoding="utf-8")) if opts_path.exists() else {}
    )
    actual = dump_obj(_changes_to_obj(diff(a, b, config)))
    expected_path = d / "expected.changes.yaml"
    if update_golden or not expected_path.exists():
        expected_path.write_text(actual, encoding="utf-8")
        if not update_golden:
            pytest.fail(f"wrote missing golden file {expected_path}; review and re-run")
    assert actual == expected_path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Targeted behaviour
# ---------------------------------------------------------------------------

def _doc(**ns: Node) -> Document:
    return Document.new(*(n.model_copy(update={"name": k}) for k, n in ns.items()))


def test_subtree_added_reported_once() -> None:
    a = _doc(api=Node(kind="ns", name="api"))
    big = Node(kind="schema", name="X", children={
        "p": Node(kind="prop", name="p", children={"q": Node(kind="prop", name="q")}),
    })
    b = _doc(api=Node(kind="ns", name="api", children={"X": big}))
    changes = diff(a, b)
    assert [(c.op, c.selector) for c in changes] == [("added", "api:X")]
    assert [(c.op, c.selector) for c in diff(b, a)] == [("removed", "api:X")]


def test_sources_are_reported_but_not_compared() -> None:
    def tree(line: int, t: str) -> Document:
        return _doc(api=Node(kind="ns", name="api", children={
            "x": Node(kind="prop", name="x", attrs={"type": t},
                      source=SourceRef(file="s.yaml", line=line)),
        }))

    assert diff(tree(1, "string"), tree(99, "string")) == []
    (c,) = diff(tree(1, "string"), tree(99, "integer"))
    assert (c.source_a.line, c.source_b.line) == (1, 99)


def test_insert_into_ordered_parent_is_not_a_cascade_of_moves() -> None:
    def fn(*names: str) -> Document:
        return _doc(code=Node(kind="ns", name="code", children={
            "f": Node(kind="fn", name="f", ordered=True,
                      children={n: Node(kind="param", name=n) for n in names}),
        }))

    changes = diff(fn("a", "b", "c", "d"), fn("z", "a", "b", "c", "d"))
    assert [(c.op, c.selector) for c in changes] == [("added", "code:f/z")]


def test_swap_in_ordered_parent_reports_both() -> None:
    def fn(*names: str) -> Document:
        return _doc(code=Node(kind="ns", name="code", children={
            "f": Node(kind="fn", name="f", ordered=True,
                      children={n: Node(kind="param", name=n) for n in names}),
        }))

    changes = diff(fn("a", "b", "c"), fn("b", "a", "c"))
    assert [(c.op, c.selector, c.old, c.new) for c in changes] == [
        ("moved", "code:f/b", 1, 0),
        ("moved", "code:f/a", 0, 1),
    ]


def test_unordered_child_order_is_irrelevant() -> None:
    def tree(order: list[str]) -> Document:
        return _doc(api=Node(kind="ns", name="api",
                             children={n: Node(kind="k", name=n) for n in order}))

    assert diff(tree(["a", "b", "c"]), tree(["c", "a", "b"])) == []


def test_serialize_round_trip_on_goldens() -> None:
    for case in CASES:
        doc = load((GOLDEN / case / "a.yaml").read_text(encoding="utf-8"))
        assert load(dump(doc)) == doc
        assert dump(load(dump(doc))) == dump(doc)


def test_with_source_round_trip() -> None:
    doc = _doc(api=Node(kind="ns", name="api", children={
        "x": Node(kind="k", name="x", source=SourceRef(file="a/b:c.py", line=3, end_line=7)),
    }))
    text = dump(doc, with_source=True)
    assert "source: a/b:c.py:3-7" in text
    assert load(text).get("api:x").source == SourceRef(file="a/b:c.py", line=3, end_line=7)


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------

# Exclude control chars and Unicode line/paragraph separators: PyYAML cannot
# round-trip U+0085/U+2028/U+2029 (documented in serialize.py).
_chars = st.characters(blacklist_categories=("Cc", "Cs", "Zl", "Zp"))
_names = st.text(_chars, min_size=1, max_size=6)
_scalars = st.one_of(st.none(), st.booleans(), st.integers(), st.floats(allow_nan=False),
                     st.text(_chars, max_size=5))
_attrs = st.dictionaries(st.text(_chars, min_size=1, max_size=4),
                         st.one_of(_scalars, st.lists(_scalars, max_size=3)), max_size=3)


def _node(name: str, depth: int) -> st.SearchStrategy[Node]:
    kids = (st.dictionaries(_names, st.just(None), max_size=3) if depth > 0
            else st.just({}))
    return st.builds(
        lambda kind, attrs, ordered, names, data: Node(
            kind=kind, name=name, attrs=attrs, ordered=ordered,
            children={n: data.draw(_node(n, depth - 1)) for n in names},
        ),
        st.sampled_from(["a", "b"]), _attrs, st.booleans(),
        kids, st.data(),
    )


_docs = st.builds(
    lambda names, data: Document.new(*(data.draw(_node(n, 3)) for n in names)),
    st.lists(st.from_regex(r"[a-z][a-z0-9_]{0,4}", fullmatch=True), max_size=3, unique=True),
    st.data(),
)


@settings(max_examples=150, deadline=None)
@given(_docs)
def test_diff_of_doc_with_itself_is_empty(doc: Document) -> None:
    for profile in ("strict", "standard", "lenient"):
        cfg = DiffConfig(profile=profile)
        assert diff(doc, doc, cfg) == []
        assert diff(doc, doc.model_copy(deep=True), cfg) == []


@settings(max_examples=150, deadline=None)
@given(_docs)
def test_serialize_round_trip(doc: Document) -> None:
    assert load(dump(doc)) == doc


@settings(max_examples=100, deadline=None)
@given(_docs, _docs)
def test_strict_diff_is_empty_iff_equal(a: Document, b: Document) -> None:
    # Derived attrs (@used_in, ...) are not diffed: compare the trees without them.
    def underived(node: Node) -> Node:
        return node.model_copy(update={
            "attrs": {k: v for k, v in node.attrs.items() if not is_derived(k)},
            "children": {n: underived(c) for n, c in node.children.items()},
        })

    assert (diff(a, b, STRICT) == []) == (underived(a.root) == underived(b.root))


@settings(max_examples=100, deadline=None)
@given(_docs, _docs)
def test_looser_profiles_never_report_more_modifications(a: Document, b: Document) -> None:
    def mods(profile: str) -> set[tuple[str, str]]:
        return {(c.selector, c.attr) for c in diff(a, b, DiffConfig(profile=profile))
                if c.op == "modified"}
    assert mods("standard") <= mods("strict")


@settings(max_examples=100, deadline=None)
@given(_docs, _docs)
def test_every_change_selector_resolves(a: Document, b: Document) -> None:
    for c in diff(a, b, DiffConfig(profile="lenient")):
        side = a if c.op == "removed" else b
        assert side.get(c.selector) is not None, c
        if c.op == "renamed":
            assert a.get(c.old) is not None and b.get(c.new) is not None


def test_change_list_is_yaml_dumpable() -> None:
    a = load((GOLDEN / "basic" / "a.yaml").read_text(encoding="utf-8"))
    b = load((GOLDEN / "basic" / "b.yaml").read_text(encoding="utf-8"))
    assert yaml.safe_load(dump_obj(_changes_to_obj(diff(a, b))))


# ---------------------------------------------------------------------------
# Comparators and config
# ---------------------------------------------------------------------------

from specprism.core.compare import COMPARATORS, Compare  # noqa: E402
from specprism.core.selector import SelectorError, parse  # noqa: E402


@pytest.mark.parametrize("mode, a, b, expected", [
    (Compare.EXACT, 1, 1.0, False),
    (Compare.EXACT, True, 1, False),
    (Compare.EXACT, [1, 2], [1, 2], True),
    (Compare.NUMERIC, 1, 1.0, True),
    (Compare.NUMERIC, True, 1, False),
    (Compare.NUMERIC, [1, 2.0], [1.0, 2], True),
    (Compare.NUMERIC, "1", 1, False),
    (Compare.SET, ["a", "b"], ["b", "a"], True),
    (Compare.SET, ["a", "a", "b"], ["b", "a"], True),
    (Compare.SET, ["a"], ["a", "b"], False),
    (Compare.SET, [1], [1.0], True),
    (Compare.SET, "x", "x", True),
    (Compare.CASEFOLD, "Date-Time", "date-time", True),
    (Compare.CASEFOLD, ["A", "b"], ["a", "B"], True),
    (Compare.CASEFOLD, "a", "b", False),
    (Compare.IGNORE, 1, "anything", True),
])
def test_comparators(mode: Compare, a, b, expected: bool) -> None:
    assert COMPARATORS[mode](a, b) is expected


def test_last_matching_rule_wins() -> None:
    opts = DiffConfig(profile="strict", rules=[
        DiffRule(match="**", attrs=["doc"], compare="ignore"),
        DiffRule(match="code:**", attrs=["doc"], compare="exact"),
    ]).resolve()
    assert opts.compare_mode(parse("api:x"), "doc") is Compare.IGNORE
    assert opts.compare_mode(parse("code:x"), "doc") is Compare.EXACT
    assert opts.compare_mode(parse("code:x"), "type") is Compare.EXACT


def test_rule_without_attrs_applies_to_all_attrs() -> None:
    opts = DiffConfig(rules=[DiffRule(match="api:legacy/**", compare="ignore")]).resolve()
    assert opts.compare_mode(parse("api:legacy/x"), "anything") is Compare.IGNORE
    assert opts.compare_mode(parse("api:other"), "anything") is Compare.NUMERIC


def test_ignored_attr_added_or_removed_is_not_reported() -> None:
    def tree(attrs: dict) -> Document:
        return _doc(api=Node(kind="ns", name="api", children={"x": Node(kind="k", name="x", attrs=attrs)}))

    assert diff(tree({}), tree({"doc": "hi"}), DiffConfig().ignoring("doc")) == []
    assert len(diff(tree({}), tree({"doc": "hi"}))) == 1


@pytest.mark.parametrize("bad", [
    {"profile": "nope"},
    {"rules": [{"match": "**"}]},                                   # no effect
    {"rules": [{"match": "**", "attrs": ["doc"], "renames": {}}]},  # attrs without compare
    {"rules": [{"match": "**", "compare": "fuzzy"}]},
    {"rules": [{"match": "**", "renames": {"threshold": 1.5}}]},
    {"rules": [{"match": "**", "compare": "exact", "extra": 1}]},
])
def test_invalid_config_rejected(bad: dict) -> None:
    with pytest.raises(ValueError):
        DiffConfig.model_validate(bad)


def test_invalid_pattern_in_rule_rejected() -> None:
    with pytest.raises((SelectorError, ValueError)):
        DiffRule(match="api:", compare="ignore")


def test_rename_requires_same_kind_and_evidence() -> None:
    def tree(name: str, kind: str, attrs: dict) -> Document:
        return _doc(api=Node(kind="ns", name="api", children={
            name: Node(kind=kind, name=name, attrs=attrs)}))

    lenient = DiffConfig(profile="lenient")
    ops = lambda a, b: sorted(c.op for c in diff(a, b, lenient))  # noqa: E731
    assert ops(tree("a", "k", {"t": 1}), tree("b", "k", {"t": 1})) == ["renamed"]
    assert ops(tree("a", "k", {"t": 1}), tree("b", "other", {"t": 1})) == ["added", "removed"]
    assert ops(tree("a", "k", {}), tree("b", "k", {})) == ["added", "removed"]
    assert ops(tree("a", "k", {"t": 1}), tree("b", "k", {"t": 2})) == ["added", "removed"]


def test_rename_pairs_each_child_once_best_first() -> None:
    a = _doc(api=Node(kind="ns", name="api", children={
        "old": Node(kind="k", name="old", attrs={"p": 1, "q": 2, "r": 3}),
    }))
    b = _doc(api=Node(kind="ns", name="api", children={
        "close": Node(kind="k", name="close", attrs={"p": 1, "q": 2, "r": 3}),
        "far": Node(kind="k", name="far", attrs={"p": 1, "q": 2, "r": 4}),
    }))
    changes = diff(a, b, DiffConfig(rules=[DiffRule(match="api", renames={"threshold": 0.5})]))
    assert [(c.op, c.selector) for c in changes] == [("renamed", "api:close"), ("added", "api:far")]


def test_removed_below_a_rename_resolves_in_a() -> None:
    same = {"w": 1, "x": 2, "y": 3, "z": 4}                              # similarity 4/5
    kid = Node(kind="prop", name="gone")
    a = _doc(api=Node(kind="ns", name="api", children={"Old": Node(kind="schema", name="Old", attrs=same,
                                                                    children={"gone": kid})}))
    b = _doc(api=Node(kind="ns", name="api", children={"New": Node(kind="schema", name="New", attrs=same)}))
    changes = [(c.op, c.selector) for c in diff(a, b, DiffConfig(profile="lenient"))]
    assert changes == [("renamed", "api:New"), ("removed", "api:Old/gone")]


# ---------------------------------------------------------------------------
# Derived attrs (@name): computed by extractors, not diffed unless asked
# ---------------------------------------------------------------------------

def _derived(value: Any) -> Document:
    ns = Node(kind="t.ns", name="t")
    ns.add(Node(kind="t.item", name="x", attrs={"type": "string", **({} if value is None else {"@used_in": value})}))
    return Document.new(ns)


@pytest.mark.parametrize("profile", ["strict", "standard", "lenient"])
def test_derived_attrs_are_not_diffed_by_default(profile: str) -> None:
    config = DiffConfig(profile=profile)
    assert diff(_derived(["output"]), _derived(["input", "output"]), config) == []
    assert diff(_derived(None), _derived(["output"]), config) == []


def test_a_rule_naming_a_derived_attr_diffs_it_again() -> None:
    config = DiffConfig(rules=[DiffRule(match="**", attrs=["@used_in"], compare=Compare.SET)])
    [change] = diff(_derived(["output"]), _derived(["input", "output"]), config)
    assert (change.attr, change.old, change.new) == ("@used_in", ["output"], ["input", "output"])
    every = DiffConfig(rules=[DiffRule(match="**", compare=Compare.EXACT)])   # "all attrs" still skips them
    assert diff(_derived(["output"]), _derived(["input"]), every) == []


def test_kind_and_ordered_are_reserved_attr_names() -> None:
    with pytest.raises(ValueError, match="reserved"):
        Node(kind="t.item", name="x", attrs={"@kind": "y"})


# ---------------------------------------------------------------------------
# Refs compared by target
# ---------------------------------------------------------------------------

def _refs(use: str, **schemas: Node) -> Document:
    """A document whose ``api:use`` refers to ``api:<use>``, plus *schemas*."""
    return _doc(api=Node(kind="ns", name="api", children={
        "use": Node(kind="prop", name="use", attrs={"ref": f"api:{use}"}),
        **{k: v.model_copy(update={"name": k}) for k, v in schemas.items()},
    }))


def _obj(*fields: str, **attrs: object) -> Node:
    return Node(kind="schema", name="x", attrs=attrs, children={
        f: Node(kind="prop", name=f, attrs={"type": "string"}) for f in fields})


def test_a_ref_re_pointed_to_an_identical_copy_is_not_a_change() -> None:
    a = _refs("S", S=_obj("a", title="S", doc="old"))
    b = _refs("T", S=_obj("a", title="S", doc="old"), T=_obj("a", title="T", doc="new"))
    assert [(c.op, c.selector) for c in diff(a, b)] == [("added", "api:T")]
    assert ("modified", "api:use", "ref") in {(c.op, c.selector, c.attr) for c in diff(a, b, STRICT)}
    assert ("modified", "api:use", "title") in {                                    # title counts now
        (c.op, c.selector, c.attr) for c in diff(a, b, DiffConfig(prose=["doc"]))}


def test_a_ref_re_pointed_to_a_different_schema_reports_the_differences_where_it_is_used() -> None:
    a, b = _refs("S", S=_obj("a", title="S")), _refs("T", T=_obj("a", "b", title="T"))
    assert [(c.op, c.selector) for c in diff(a, b)] == [
        ("removed", "api:S"), ("added", "api:T"), ("added", "api:use/b")]
    assert b.resolve("api:use/b") is b.get("api:T/b") and b.get("api:use/b") is None
    gone = _refs("T", S=_obj("a"))                                                  # dangling: the ref itself
    assert ("modified", "api:use", "ref") in {(c.op, c.selector, c.attr) for c in diff(a, gone)}


def test_differences_below_recursive_re_pointed_refs_end() -> None:
    def tree(name: str, *fields: str) -> Document:
        node = _obj(*fields)
        node.children["self"] = Node(kind="prop", name="self", attrs={"ref": f"api:{name}"})
        return _refs(name, **{name: node})

    changes = diff(tree("S", "a"), tree("T", "a", "b"))
    assert ("added", "api:use/b") in {(c.op, c.selector) for c in changes}
    assert ("modified", "api:use/self", "ref") in {(c.op, c.selector, c.attr) for c in changes}


def test_refs_inside_targets_are_followed_and_cycles_end() -> None:
    def tree(name: str, inner: str) -> dict[str, Node]:
        node = _obj("a", title=name)
        node.children["next"] = Node(kind="prop", name="next", attrs={"ref": f"api:{inner}"})
        node.children["self"] = Node(kind="prop", name="self", attrs={"ref": f"api:{name}"})
        return {name: node, inner: _obj("x", title=inner)}

    a, b = _refs("S", **tree("S", "I")), _refs("T", **tree("T", "J"))
    assert {c.op for c in diff(a, b)} == {"added", "removed"}                     # T, J / S, I
    b2 = _refs("T", **tree("T", "J"))
    b2.get("api:J").children["y"] = Node(kind="prop", name="y")
    assert any(c.attr == "ref" for c in diff(a, b2))


def test_ignore_identical_renames_report_only_pairs_that_differ() -> None:
    def tree(**members: Node) -> Document:
        return _doc(api=Node(kind="ns", name="api", children={
            "u": Node(kind="group", name="u", children={k: v.model_copy(update={"name": k})
                                                         for k, v in members.items()})}))

    quiet = DiffConfig(profile="strict", rules=[
        DiffRule(match="api:u", renames=RenameSettings(threshold=0.5, ignore_identical=True))])
    a = tree(old=_obj("a", "b", title="old"))
    assert diff(a, tree(new=_obj("a", "b", title="new")), quiet) == []           # only the made-up name
    changes = diff(a, tree(new=_obj("a", "b", "c", title="new")), quiet)
    assert [(c.op, c.selector) for c in changes] == [
        ("renamed", "api:u/new"), ("modified", "api:u/new"), ("added", "api:u/new/c")]
    loud = DiffConfig(profile="strict", rules=[DiffRule(match="api:u", renames=RenameSettings(threshold=0.5))])
    assert [c.op for c in diff(a, tree(new=_obj("a", "b", title="new")), loud)] == ["renamed", "modified"]
