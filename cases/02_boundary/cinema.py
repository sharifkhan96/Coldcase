"""Cinema tickets. The tests avoid every age where the rule changes."""


def ticket(age):
    if age < 0:
        raise ValueError("age cannot be negative")
    if age < 12:
        return 5
    if age >= 65:
        return 7
    return 10
