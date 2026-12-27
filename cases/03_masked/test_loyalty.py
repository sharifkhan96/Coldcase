from loyalty import points


def test_big_spender_hits_the_cap():
    assert points(1000, 5) == 500


def test_long_member_hits_the_cap():
    assert points(400, 60) == 500
