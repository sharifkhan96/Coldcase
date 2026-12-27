"""Loyalty points. A cap at the end hides mistakes made before it."""


def points(spend, member_years):
    earned = spend * 2
    bonus = member_years * 10
    total = earned + bonus
    return min(total, 500)
