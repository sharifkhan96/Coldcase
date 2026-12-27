import pytest
from subject_colorsys import hls_to_rgb, hsv_to_rgb, rgb_to_hls, rgb_to_hsv, rgb_to_yiq, yiq_to_rgb

COLOURS = [(0.0, 0.0, 0.0), (1.0, 1.0, 1.0), (1.0, 0.0, 0.0), (0.2, 0.8, 0.4), (0.1, 0.3, 0.9)]


@pytest.mark.parametrize("rgb", COLOURS)
def test_hsv_round_trip(rgb):
    assert hsv_to_rgb(*rgb_to_hsv(*rgb)) == pytest.approx(rgb)


@pytest.mark.parametrize("rgb", COLOURS)
def test_hls_round_trip(rgb):
    assert hls_to_rgb(*rgb_to_hls(*rgb)) == pytest.approx(rgb)


@pytest.mark.parametrize("rgb", COLOURS)
def test_yiq_round_trip(rgb):
    assert yiq_to_rgb(*rgb_to_yiq(*rgb)) == pytest.approx(rgb, abs=0.01)


def test_red():
    assert rgb_to_hsv(1.0, 0.0, 0.0) == (0.0, 1.0, 1.0)
