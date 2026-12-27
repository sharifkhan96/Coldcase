from access import may_enter


def test_owner_can_always_enter():
    assert may_enter(3, True, 8) is True
    assert may_enter(9, True, 23) is True


def test_stranger_cannot_enter():
    assert may_enter(1, False, 12) is False


def test_staff_during_the_day():
    assert may_enter(5, False, 12) is True
