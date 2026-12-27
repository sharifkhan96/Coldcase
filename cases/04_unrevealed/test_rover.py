from rover import Rover, Sample


def test_payload_works():
    rover = Rover()
    rover.store(Sample("dust", 4, 2))
    rover.store(Sample("basalt", 60))
    assert rover.payload() is not None


def test_payload_is_positive():
    rover = Rover()
    rover.store(Sample("ice", 9))
    assert rover.payload() > 0
