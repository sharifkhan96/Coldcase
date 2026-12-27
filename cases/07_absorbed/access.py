"""Door access. An `or` can hide a wrong answer on the very line that computed it."""


def may_enter(level, is_owner, hour):
    allowed = is_owner or level > 3
    open_now = 8 <= hour < 18
    return allowed and (open_now or is_owner)
