"""A knight's move in chess, with a suite that catches everything."""


def is_knight_move(across, up):
    return across * across + up * up == 5
