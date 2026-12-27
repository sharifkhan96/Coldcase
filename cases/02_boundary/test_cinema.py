import pytest

from cinema import ticket


def test_child():
    assert ticket(6) == 5


def test_adult():
    assert ticket(30) == 10


def test_senior():
    assert ticket(80) == 7


def test_negative_age():
    with pytest.raises(ValueError):
        ticket(-5)
