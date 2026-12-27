"""Finding the best score. One mutant here can never be caught by any test."""


def best(scores):
    if not scores:
        raise ValueError("no scores")
    top = scores[0]
    for score in scores:
        if score > top:
            top = score
    return top
