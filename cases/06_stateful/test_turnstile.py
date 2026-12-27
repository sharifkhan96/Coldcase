from turnstile import Turnstile


def test_valid_ticket_opens():
    assert Turnstile().scan(True) == "open"


def test_bad_ticket_is_denied():
    gate = Turnstile()
    assert gate.scan(False) == "denied"
    gate.reset()
    assert gate.scan(True) == "open"
