import pytest

from knight import is_knight_move

LEGAL = {(1, 2), (2, 1), (-1, 2), (-2, 1), (1, -2), (2, -1), (-1, -2), (-2, -1)}


@pytest.mark.parametrize("across", range(-3, 4))
@pytest.mark.parametrize("up", range(-3, 4))
def test_every_nearby_square(across, up):
    assert is_knight_move(across, up) is ((across, up) in LEGAL)
