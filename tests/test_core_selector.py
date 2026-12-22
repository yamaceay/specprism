"""test_core_selector.py  -  Selector parse/format/match and Document.get."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from specprism.core.ir import Document, Node
from specprism.core.selector import (
    Selector,
    SelectorError,
    format,
    match,
    parse,
    parse_pattern,
    specificity,
)

# Names deliberately include '/', '~', '.', spaces, '*', ':', unicode and the empty name ('~e').
_tricky = st.text(
    alphabet=st.one_of(st.sampled_from("/~.: *-_[]{}01e"), st.characters(codec="utf-8")),
    max_size=12,
)
_namespaces = st.from_regex(r"[A-Za-z_][A-Za-z0-9_.\-]{0,8}", fullmatch=True)


@given(_namespaces, st.lists(_tricky, max_size=6))
def test_parse_format_round_trip(ns: str, segs: list[str]) -> None:
    sel = Selector(ns, tuple(segs))
    assert parse(format(sel)) == sel


@given(_namespaces, st.lists(_tricky, min_size=1, max_size=6))
def test_formatted_selector_matches_itself_as_pattern_when_no_star(ns: str, segs: list[str]) -> None:
    sel = Selector(ns, tuple(segs))
    text = format(sel).replace("*", "~2")   # literal '*' must be escaped in patterns
    assert match(text, sel)


@pytest.mark.parametrize("text, expected", [
    ("api", Selector("api")),
    ("api:schemas/Payment", Selector("api", ("schemas", "Payment"))),
    ("api:endpoints/POST ~1payments/request", Selector("api", ("endpoints", "POST /payments", "request"))),
    ("api:endpoints/GET ~1v1.0~1payments", Selector("api", ("endpoints", "GET /v1.0/payments"))),
    ("api:x/a~0b", Selector("api", ("x", "a~b"))),
    ("code:models/app.billing.Payment/fields/amount",
     Selector("code", ("models", "app.billing.Payment", "fields", "amount"))),
    ("api:time/12:30", Selector("api", ("time", "12:30"))),
    ("api:p/~e/x", Selector("api", ("p", "", "x"))),
    ("api:p/~0e", Selector("api", ("p", "~e"))),
])
def test_parse_examples(text: str, expected: Selector) -> None:
    assert parse(text) == expected
    assert format(expected) == text


@pytest.mark.parametrize("bad", ["", "1api:x", "api:", "api:a//b", "api:a/", "api:a~2", "api:a~", "a b:x", "api:a~e"])
def test_parse_rejects(bad: str) -> None:
    with pytest.raises(SelectorError):
        parse(bad)


@pytest.mark.parametrize("pattern, selector, expected", [
    ("**", "api", True),
    ("api:p/~e", "api:p/~e", True),
    ("api:p/*", "api:p/~e", True),
    ("api:p/~e", "api:p/e", False),
    ("**", "code:a/b/c", True),
    ("api", "api", True),
    ("api", "api:x", False),
    ("*", "db", True),
    ("api:schemas/*", "api:schemas/Payment", True),
    ("api:schemas/*", "api:schemas/Payment/properties", False),
    ("api:schemas/Payment/**", "api:schemas/Payment", True),
    ("api:schemas/Payment/**", "api:schemas/Payment/variants/Card", True),
    ("api:schemas/Payment/**", "api:schemas/PaymentMethod", False),
    ("api:schemas/PaymentMethod/**", "api:schemas/PaymentMethod/variants/CardPayment", True),
    ("api:**/amount", "api:schemas/Payment/properties/amount", True),
    ("api:**/amount", "api:amount", True),
    ("api:**/amount", "api:schemas/amount_cents", False),
    ("code:models/*/fields/internal_*", "code:models/app.X/fields/internal_id", True),
    ("code:models/*/fields/internal_*", "code:models/app.X/fields/id", False),
    ("code:models/*/fields/_*", "code:models/app.X/fields/_secret", True),
    ("*:models/**", "code:models/a", True),
    ("*:models/**", "code:other/a", False),
    ("api:endpoints/POST ~1payments/**", "api:endpoints/POST ~1payments/request", True),
    ("api:endpoints/*~1payments", "api:endpoints/POST ~1payments", True),
    ("api:endpoints/* ~1v1.0~1*", "api:endpoints/GET ~1v1.0~1users", True),
    ("api:x/a~2b", "api:x/a*b", True),
    ("api:x/a~2b", "api:x/aXb", False),
    ("api:x/variant[0]", "api:x/variant[0]", True),
    ("api:x/variant[0]", "api:x/variant0", False),
    ("api:**/**/c", "api:c", True),
    ("api:a/**/b/**/c", "api:a/x/b/y/z/c", True),
    ("api:a/**/b/**/c", "api:a/x/y/z/c", False),
])
def test_match(pattern: str, selector: str, expected: bool) -> None:
    assert match(pattern, selector) is expected


@pytest.mark.parametrize("bad", ["", "api:", "api:a//b", "1x:a", "api:a~3", "api:~e*"])
def test_parse_pattern_rejects(bad: str) -> None:
    with pytest.raises(SelectorError):
        parse_pattern(bad)


def test_specificity_orders_by_literal_prefix() -> None:
    pats = ["**", "api:**", "api:schemas/**", "api:schemas/Payment/**", "*:schemas/Payment"]
    ranked = sorted(pats, key=specificity, reverse=True)
    assert ranked[0] == "api:schemas/Payment/**"
    assert ranked[-2:] == ["**", "*:schemas/Payment"] or ranked[-2:] == ["*:schemas/Payment", "**"]


def test_ancestors() -> None:
    assert [format(s) for s in parse("api:a/b").ancestors()] == ["api:a/b", "api:a", "api"]


def test_document_get_and_walk() -> None:
    ep = Node(kind="openapi.endpoint", name="POST /payments")
    doc = Document.new(
        Node(kind="ns", name="api", children={
            "endpoints": Node(kind="group", name="endpoints", children={ep.name: ep}),
        })
    )
    assert doc.get("api:endpoints/POST ~1payments") == ep
    assert doc.get(Selector("api", ("endpoints", "POST /payments"))) == ep
    assert doc.get("api:endpoints/missing") is None
    assert doc.get("nope") is None
    assert [format(s) for s, _ in doc.walk()] == [
        "api", "api:endpoints", "api:endpoints/POST ~1payments",
    ]


def test_node_rejects_mismatched_or_duplicate_children() -> None:
    with pytest.raises(ValueError):
        Node(kind="k", name="p", children={"a": Node(kind="k", name="b")})
    parent = Node(kind="k", name="p")
    parent.add(Node(kind="k", name="a"))
    with pytest.raises(ValueError):
        parent.add(Node(kind="k", name="a"))
