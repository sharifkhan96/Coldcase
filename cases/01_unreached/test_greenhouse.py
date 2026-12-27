import pytest

from greenhouse import litres


def test_cool_day():
    assert litres(1) == 4


def test_seedlings_need_more():
    assert litres(5, seedlings=True) == 12


@pytest.mark.parametrize("temperature", [0, -1])
def test_no_watering_in_frost(temperature):
    with pytest.raises(ValueError):
        litres(temperature)
