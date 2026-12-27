import pytest
from subject_graphlib import CycleError, TopologicalSorter


def test_order():
    ts = TopologicalSorter()
    ts.add("D", "B", "C")
    ts.add("C", "A")
    ts.add("B", "A")
    order = list(ts.static_order())
    assert order[0] == "A" and order[-1] == "D"


def test_from_dict():
    assert list(TopologicalSorter({2: [1], 3: [2]}).static_order()) == [1, 2, 3]


def test_cycle():
    ts = TopologicalSorter()
    ts.add(1, 2)
    ts.add(2, 1)
    with pytest.raises(CycleError):
        ts.prepare()


def test_step_by_step():
    ts = TopologicalSorter()
    ts.add("b", "a")
    ts.prepare()
    assert ts.is_active()
    assert ts.get_ready() == ("a",)
    ts.done("a")
    assert ts.get_ready() == ("b",)
    ts.done("b")
    assert not ts.is_active()


def test_misuse():
    ts = TopologicalSorter()
    ts.add("b", "a")
    with pytest.raises(ValueError):
        ts.get_ready()
    ts.prepare()
    with pytest.raises(ValueError):
        ts.add("c")
    with pytest.raises(ValueError):
        ts.done("zzz")
