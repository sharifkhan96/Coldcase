"""A turnstile that locks after repeated bad tickets. Bugs need a sequence of calls."""


class Turnstile:
    def __init__(self, limit: int = 3):
        self.limit = limit
        self.bad = 0
        self.entries = 0

    def scan(self, valid: bool):
        if self.bad >= self.limit:
            return "locked"
        if valid:
            self.bad = 0
            self.entries += 1
            return "open"
        self.bad += 1
        return "denied"

    def reset(self):
        self.bad = 0
