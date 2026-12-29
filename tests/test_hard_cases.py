"""
test_hard_cases.py  -  Changes other diff tools got wrong, judged by specprism's defaults.

Each folder under ``tests/hard_cases/`` holds ``a.yaml`` and ``b.yaml``, a
minimal reproduction of a false alarm or a missed break reported against
another tool (docs/case-studies/hard-cases.md links each report).  The test
pins specprism's verdict with no know-how and the built-in policy, so the
page stays true.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from specprism import service

CASES = Path(__file__).parent / "hard_cases"

# case -> the changes that must fail CI (empty: the check passes)
EXPECTED: dict[str, set[str]] = {
    "description-only": set(),
    "allof-split": set(),
    "ref-wrapped-in-allof": set(),
    "enum-moved-into-allof": set(),
    "enum-to-const": set(),
    "required-next-to-allof": {"modified api:schemas/Req requires"},
}


def test_every_case_has_an_expectation() -> None:
    assert {p.name for p in CASES.iterdir() if p.is_dir()} == EXPECTED.keys()


@pytest.mark.parametrize("case", sorted(EXPECTED))
def test_verdict(case: str) -> None:
    verdict = service.evaluate([CASES / case / "a.yaml", CASES / case / "b.yaml"]).verdict
    failing = {f"{f.change.op} {f.change.selector} {f.change.attr or ''}".strip() for f in verdict.failing}
    assert failing == EXPECTED[case]
    assert verdict.ok == (not EXPECTED[case])
