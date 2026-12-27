"""Checks on the parts: mutation, snapshots, call sequences, shrinking, CLI."""

import ast
import glob
import json
import os

import pytest
from conftest import CASES

from coldcase import mutate, scenario
from coldcase.cli import main
from coldcase.engine import ColdCaseError, Options, investigate
from coldcase.runtime import Hang, Runtime, snap
from coldcase.search import Search, cost, load, without

TRICKY = '''
def f(a, b, c, *rest, k=1.5):
    x = (a + b) * c - a * b * c
    y = a + b * (
        c  # a comment with + in it
    )
    s = "é" * 0 + "é"; z = a - 1 if not (a < b <= c) else -b
    if a not in rest and b is not None or c == 3:
        x += min(a, max(b, 2)) ** 2
    while x > 100: x //= 2
    return f"{x + 1:>{a}}", [i % 2 for i in rest], y, s, z, k
'''


def sources():
    yield TRICKY
    for path in glob.glob(os.path.join(CASES, "*", "*.py")):
        with open(path, encoding="utf-8") as fh:
            yield fh.read()


def test_displayed_mutant_is_the_mutant_that_runs():
    for source in sources():
        for m in mutate.build_plan(source).mutants:
            text, wanted = mutate.patched_source(source, m.id)
            assert ast.dump(ast.parse(text)) == wanted
            assert m.before != m.after


def test_instrumented_original_behaves_the_same():
    plain = {}
    exec(TRICKY, plain)
    rt = Runtime()
    module = load(TRICKY, "tricky.py", "tricky", None, rt)
    for args in [(1, 2, 3), (5, 5, 5, 5), (40, 9, 3, 1, 2)]:
        assert module.f(*args) == plain["f"](*args)
    assert rt.hits


def test_every_mutant_compiles():
    for source in sources():
        for m in mutate.build_plan(source).mutants:
            mutate.instrument(source, "x.py", m.id)


def test_snap_is_stable_and_runs_no_user_code():
    class Loud:
        def __init__(self):
            self.x = [1, self]

        def __repr__(self):
            raise AssertionError("must not be called")

    assert snap(Loud()) == snap(Loud()) == "Loud(x=[1, <cycle>])"
    assert snap({2, 1}) == "{1, 2}"
    assert snap("a" * 900) != snap("a" * 899 + "b")


def test_endless_loop_is_stopped():
    module = load("def f():\n    while True:\n        pass\n", "x.py", "x", None, Runtime(100))
    with pytest.raises(Hang):
        module.f()


def test_dropping_a_step_drops_what_depends_on_it():
    steps = [{"do": ["new", "A"], "args": []}, {"do": ["new", "B"], "args": []},
             {"do": ["meth", 0, "m"], "args": [[None, ["ref", 1]]]},
             {"do": ["meth", 1, "n"], "args": []}]
    assert without(steps, 0) == [{"do": ["new", "B"], "args": []},
                                 {"do": ["meth", 0, "n"], "args": []}]


def test_equal_numbers_of_different_type_are_not_a_kill():
    assert scenario.agree(9, 9.0) and scenario.agree(0.3, 0.1 + 0.2)
    assert not scenario.agree(True, 1) and not scenario.agree([1], [2])


def test_shrinking_never_grows_and_still_kills():
    source = "def f(xs):\n    return len(xs) > 2\n"
    mutant = next(m for m in mutate.build_plan(source).mutants if ">=" in m.after)
    seed = {"steps": [{"do": ["func", "f"], "args": [[None, ["list", [["v", 90], ["v", 7]]]]]}]}
    s = Search(source, "x.py", "x", mutant, [seed])
    found = s.run()
    assert found["found"] and cost(found["scenario"]) <= cost(seed)
    assert found["scenario"]["steps"][0]["args"][0][1] == ["list", [["v", 0], ["v", 0]]]


def test_same_seed_gives_same_result():
    source = "def f(n):\n    return n * 3 > 41\n"
    runs = [Search(source, "x.py", "x", mutate.build_plan(source).mutants[0], [], seed=5).run()
            for _ in range(2)]
    assert runs[0] == runs[1]


def test_failing_suite_is_refused(tmp_path):
    (tmp_path / "m.py").write_text("def f():\n    return 1\n")
    (tmp_path / "test_m.py").write_text("from m import f\n\ndef test_f():\n    assert f() == 2\n")
    with pytest.raises(ColdCaseError):
        investigate(str(tmp_path / "m.py"), [str(tmp_path)], Options(search=False))


def test_cli_writes_report_json_and_working_tests(tmp_path, capsys):
    folder = os.path.join(CASES, "03_masked")
    html, js, out = tmp_path / "r.html", tmp_path / "r.json", tmp_path / "new"
    code = main(["investigate", os.path.join(folder, "loyalty.py"), "--tests", folder,
                 "--html", str(html), "--json", str(js), "--write-tests", str(out),
                 "--fail-under", "90"])
    assert code == 2                    # the score is 43%, below the threshold
    data = json.loads(js.read_text(encoding="utf-8"))
    assert data["modules"][0]["stages"]["masked"] == 4
    page = html.read_text(encoding="utf-8")
    assert page.startswith("<!DOCTYPE html>") and "__DATA__" not in page
    assert "from loyalty import points" in (out / "test_coldcase_loyalty.py").read_text()
