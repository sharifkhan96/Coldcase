"""Daily watering for a greenhouse bed. The tests never try a hot day."""


def litres(temperature, seedlings=False):
    if temperature <= 0:
        raise ValueError("too cold to water")
    amount = 4
    if temperature > 20:
        amount += (temperature - 20) * 2
    if seedlings:
        amount = amount * 3
    return amount
