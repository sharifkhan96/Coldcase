"""Decide how far a surviving mutant got before its trail went cold.

The four gates are the RIPR model (Ammann & Offutt, ch. 2): a test notices a fault
only if it Reaches it, the state is Infected, the infection Propagates out of the
unit, and an assertion Reveals it.
"""

from __future__ import annotations

from difflib import SequenceMatcher

UNREACHED, UNINFECTED, MASKED, UNREVEALED = "unreached", "uninfected", "masked", "unrevealed"
STAGES = [UNREACHED, UNINFECTED, MASKED, UNREVEALED]

STAGE_INFO = {
    UNREACHED: {
        "gate": "Reach", "title": "Nobody was there",
        "what": "No test executes the mutated code.",
        "advice": "Add a test whose input takes this path."},
    UNINFECTED: {
        "gate": "Infect", "title": "Nothing looked wrong",
        "what": "Tests run the mutated code, but both versions compute the same thing every time.",
        "advice": "Choose an input where the two versions disagree, usually the exact boundary."},
    MASKED: {
        "gate": "Propagate", "title": "The trail went cold",
        "what": "The mutant corrupts the program state, but later code wipes out the difference.",
        "advice": "Choose an input that avoids the masking line, or test the inner step directly."},
    UNREVEALED: {
        "gate": "Reveal", "title": "Seen but not reported",
        "what": "The wrong result reaches the test, and no assertion checks it.",
        "advice": "The input is already good enough. Strengthen the assertion."},
}

MAX_ROWS = 80


def _differs(b, m) -> bool:
    return b["outcome"] != m["outcome"] or b["after"] != m["after"]


def _first_difference(bs, ms):
    for i, (a, b) in enumerate(zip(bs, ms)):
        if a != b:
            return i
    return min(len(bs), len(ms)) if len(bs) != len(ms) else None


def _cold_line(bs, ms):
    """Line that erased the last difference, or None if state never differed."""
    if _first_difference(bs, ms) is None:
        return None
    k = 0
    while k < min(len(bs), len(ms)) and bs[-1 - k] == ms[-1 - k]:
        k += 1
    last = ms[len(ms) - k - 1] if len(ms) > k else bs[len(bs) - k - 1]
    return last[1]


def _align(bs, ms):
    keys_b = [(s[0], s[1], s[4]) for s in bs]
    keys_m = [(s[0], s[1], s[4]) for s in ms]
    rows = []
    for tag, a0, a1, b0, b1 in SequenceMatcher(None, keys_b, keys_m, autojunk=False).get_opcodes():
        if tag == "equal":
            rows += list(zip(bs[a0:a1], ms[b0:b1]))
        else:
            rows += [(s, None) for s in bs[a0:a1]] + [(None, s) for s in ms[b0:b1]]
    return rows


def _timeline(bcall, mcall, site_line):
    """Both runs side by side, one row per step, trimmed around the interesting part."""
    rows = []
    for b, m in _align(bcall["steps"][:1500], mcall["steps"][:1500]):
        bv, mv = (b[3] if b else {}), (m[3] if m else {})
        some = b or m
        names = list(dict.fromkeys([*bv, *mv]))
        rows.append({
            "fn": some[0], "line": some[1], "depth": some[2], "exit": some[4],
            "in": "both" if b and m else "original" if b else "mutant",
            "vars": [[n, bv.get(n), mv.get(n), bool(b and m and bv.get(n) != mv.get(n))]
                     for n in names]})
    if len(rows) <= MAX_ROWS:
        return rows, False
    focus = next((i for i, r in enumerate(rows)
                  if r["in"] != "both" or any(v[3] for v in r["vars"])), None)
    if focus is None:
        focus = next((i for i, r in enumerate(rows) if r["line"] == site_line), 0)
    start = max(0, min(focus - 15, len(rows) - MAX_ROWS))
    return rows[start:start + MAX_ROWS], True


def _judge(base, mut, sid, kind):
    """(stage, index of the call that shows it) for one test."""
    bh, mh = base["hits"].get(sid), mut["hits"].get(sid)
    bc, mc = base["calls"], mut["calls"]
    if not (bh or mh):
        return UNREACHED, 0
    for i, (b, m) in enumerate(zip(bc, mc)):
        if _differs(b, m):
            return UNREVEALED, i
    if len(bc) != len(mc):
        return UNREVEALED, max(0, min(len(bc), len(mc)) - 1)
    for i, (b, m) in enumerate(zip(bc, mc)):
        if _first_difference(b["steps"], m["steps"]) is not None:
            return MASKED, i
    at = 0
    if kind == "expr" and (bh or [0])[0] != (mh or [0])[0]:
        for x, y in zip(bh[2] if bh else [], mh[2] if mh else []):
            if x[2] != y[2]:
                at = x[0]
                break
        return MASKED, at
    first = (bh or mh)[2]
    return UNINFECTED, first[0][0] if first else 0


def _values(base, mut, sid, call, want_difference):
    """The pair of values computed at the site: (original, mutant)."""
    pairs = zip((base["hits"].get(sid) or [0, 0, []])[2], (mut["hits"].get(sid) or [0, 0, []])[2])
    pairs = [(x[2], y[2]) for x, y in pairs if x[0] == call or call < 0]
    if want_difference:
        pairs = [p for p in pairs if p[0] != p[1]] or pairs
    return list(pairs[0]) if pairs else None


def diagnose(baseline: dict, mutated: dict, mutant) -> dict:
    """Compare every test and report the one that came closest to catching the mutant."""
    sid = str(mutant.site)
    imported = baseline["import_hits"].get(sid)
    best = None
    for test, base in baseline["tests"].items():
        mut = mutated["tests"].get(test)
        if mut is None:
            continue
        if imported:                    # ran at import time, so it can affect every test
            base = {**base, "hits": {sid: imported}}
            mut = {**mut, "hits": {sid: mutated["import_hits"].get(sid, imported)}}
        stage, call = _judge(base, mut, sid, mutant.kind)
        size = sum(len(c["steps"]) for c in base["calls"])
        rank = (STAGES.index(stage), -size)
        if best is None or rank > best[0]:
            best = (rank, stage, call, test, base, mut)
    if best is None or best[1] == UNREACHED:
        return {"stage": UNREACHED, "test": None, "summary": STAGE_INFO[UNREACHED]["what"]}

    _, stage, call, test, base, mut = best
    out = {"stage": stage, "test": test, "values": None, "cold_line": None, "timeline": []}
    if mutant.kind == "expr":
        out["values"] = _values(base, mut, sid, -1 if imported else call, stage != UNINFECTED)
    if call < len(base["calls"]) and call < len(mut["calls"]):
        b, m = base["calls"][call], mut["calls"][call]
        out["timeline"], out["trimmed"] = _timeline(b, m, mutant.line)
        out["call"] = b["func"]
        out["outcomes"] = [b["outcome"], m["outcome"]]
        if stage == MASKED:
            out["cold_line"] = _cold_line(b["steps"], m["steps"]) or mutant.line
        if stage == UNREVEALED:
            out["escaped_by"] = "outcome" if b["outcome"] != m["outcome"] else "state"
    out["summary"] = _explain(out, mutant)
    return out


def _explain(d, mutant) -> str:
    v = d["values"]
    if d["stage"] == UNINFECTED:
        if v:
            return f"Line {mutant.line} ran, and both versions computed {v[0]}."
        return f"Line {mutant.line} ran, and the program state was the same with or without it."
    if d["stage"] == MASKED:
        got = f"Line {mutant.line} computed {v[1]} instead of {v[0]}" if v and v[0] != v[1] \
            else f"Line {mutant.line} corrupted the state"
        if d["cold_line"] == mutant.line:
            return f"{got}, but the rest of that same line hid the difference."
        return f"{got}, but line {d['cold_line']} erased the difference."
    if d.get("escaped_by") == "outcome":
        b, m = d["outcomes"]
        verb = {"return": "returned", "raise": "raised"}
        return (f"{d['call']}() {verb[m[0]]} {m[1]} instead of "
                f"{b[1] if b[0] == m[0] else verb[b[0]] + ' ' + b[1]}, and the test still passed.")
    return "The object was left in a different state, and the test never looked at it."
