import pytest

from podium import best


def test_best():
    assert best([3, 9, 4]) == 9
    assert best([-5, -2]) == -2


def test_empty():
    with pytest.raises(ValueError):
        best([])
