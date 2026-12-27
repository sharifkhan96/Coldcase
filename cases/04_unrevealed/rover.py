"""Packing a Mars rover. The tests run everything and check almost nothing."""

from dataclasses import dataclass


@dataclass
class Sample:
    label: str
    grams: int
    tubes: int = 1


class Rover:
    def __init__(self):
        self.samples = []
        self.tube_count = 0

    def store(self, sample: Sample):
        self.samples.append(sample)
        self.tube_count += sample.tubes

    def payload(self):
        grams = 0
        for sample in self.samples:
            grams += sample.grams * sample.tubes
        if grams >= 50:
            grams += 5      # a heavy load needs an extra strap
        return grams
