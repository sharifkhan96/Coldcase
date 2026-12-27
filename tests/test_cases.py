"""The tool's verdicts against the hand-made answers in cases/MANIFEST.json."""

import pytest
from conftest import MANIFEST

each_case = pytest.mark.parametrize("entry", MANIFEST, ids=lambda e: e["dir"])


def flat(text):
    return " ".join(text.split())


@each_case
def test_expected_verdicts(entry, solve):
    inv = solve(entry)
    for want in entry["expect"]:
        case = next(c for c in inv.survivors if flat(c.mutant["before"]) == want["before"]
                    and flat(c.mutant["after"]) == want["after"])
        assert case.stage == want["stage"]
        if "cold_line" in want:
            assert case.diagnosis["cold_line"] == want["cold_line"]


@each_case
def test_only_equivalent_mutants_stay_unsolved(entry, solve):
    inv = solve(entry)
    assert not [c for c in inv.cases if c.status == "error"]
    unsolved = {flat(c.mutant["after"]) for c in inv.survivors if not c.solved}
    assert unsolved == set(entry["equivalent"])


@each_case
def test_new_suite_closes_every_solved_case(entry, solve):
    inv = solve(entry)
    solved = {c.mutant["id"] for c in inv.cases if c.solved}
    assert {i for t in inv.suite for i in t["catches"]} == solved


def test_airtight_suite_has_no_survivors(solve):
    inv = solve(next(e for e in MANIFEST if e["dir"] == "08_airtight"))
    assert inv.score == 100 and inv.survivors == [] and inv.suite == []
