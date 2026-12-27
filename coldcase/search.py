"""Find an input that exposes a mutant, then shrink it.

The search is mutation-based fuzzing over call sequences recorded from the existing
tests. It climbs the RIPR ladder: an input that infects the state beats one that only
reaches the mutant, and at a comparison, operands that are closer together win.
``guided=False`` turns the ladder off, which gives the random baseline for the study.
"""

from __future__ import annotations

import ast
import copy
import itertools
import random
import sys
import types

from .mutate import instrument
from .runtime import Runtime
from .scenario import Api, compare, refs_in, replay, step_refs

POOL = 40
REPLAY_TICKS = 20_000


def load(source, path, name, mutant_id=None, runtime=None):
    """Import an instrumented copy of the module without touching the original file."""
    module = types.ModuleType(name)
    module.__file__ = path
    module.__package__ = name.rpartition(".")[0]
    (runtime or Runtime()).install(module.__dict__)
    previous = sys.modules.get(name)
    sys.modules[name] = module          # dataclasses look their module up here
    try:
        exec(instrument(source, path, mutant_id), module.__dict__)
    finally:
        if previous is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = previous
    return module


def raised_names(source) -> set:
    out = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Raise) and node.exc is not None:
            exc = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
            if isinstance(exc, ast.Name):
                out.add(exc.id)
    return out


class Search:
    def __init__(self, source, path, name, mutant, seeds, budget=1500, seed=0, guided=True):
        self.mutant, self.budget, self.guided = mutant, budget, guided
        self.rng = random.Random(f"{seed}:{mutant.id}")
        self.rt_o, self.rt_m = Runtime(REPLAY_TICKS), Runtime(REPLAY_TICKS)
        self.orig = load(source, path, name, None, self.rt_o)
        self.mut = load(source, path, name, mutant.id, self.rt_m)
        self.import_o = self.rt_o.hits.get(mutant.site)
        self.import_m = self.rt_m.hits.get(mutant.site)
        self.allowed = raised_names(source)
        api = Api(self.orig)
        self.api, self.enums = api.describe(), api.enums()
        self.seeds = seeds
        self.ints, self.floats, self.strs = {0, 1, 2, -1}, {0.0, 1.0, 0.5}, {"", "a"}
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Constant):
                if type(node.value) is int and abs(node.value) < 10 ** 9:
                    self.ints |= {node.value - 1, node.value, node.value + 1}
                elif type(node.value) is float:
                    self.floats |= {node.value, node.value + 0.01, node.value - 0.01}
                elif type(node.value) is str and len(node.value) < 30:
                    self.strs.add(node.value)
        self.ints, self.floats, self.strs = map(sorted, (self.ints, self.floats, self.strs))
        self.observed = self.observe(seeds)
        # Callables that contain the mutant. Empty for code that runs at import time.
        self.targets = [a for a in self.api if (mutant.func + ".").startswith(a["qualname"] + ".")
                        and a["do"][0] != "new"
                        or (a["do"][0] == "new" and mutant.func.startswith(a["do"][1] + ".__"))]
        self.evals, self.seen = 0, set()

    def observe(self, seeds) -> dict:
        """Values the real tests pass, so unannotated parameters get sensible types."""
        params = {tuple(a["do"][-2:] if a["do"][0] in ("meth", "static") else a["do"][-1:]):
                  [p["name"] for p in a["params"]] for a in self.api}
        out = {}
        for s in seeds:
            for step in s["steps"]:
                do = step["do"]
                if do[0] == "meth":
                    key = (s["steps"][do[1]]["do"][1], do[2])
                else:
                    key = tuple(do[-2:] if do[0] == "static" else do[-1:])
                names = params.get(key, [])
                for i, (name, term) in enumerate(step["args"]):
                    if refs_in(term) or (name is None and i >= len(names)):
                        continue
                    seen = out.setdefault((key, name or names[i]), [])
                    if term not in seen:
                        seen.append(term)
        return out

    # -- judging an input --------------------------------------------------

    def evaluate(self, scenario):
        """(check that kills the mutant or None, score, coverage)"""
        self.evals += 1
        self.rt_o.start()
        original = replay(self.orig, scenario)
        if original[1] and original[1][1] not in self.allowed:
            return None, None, None
        self.rt_m.start()
        mutated = replay(self.mut, scenario)
        check = compare(self.orig, original, mutated, self.allowed)
        sid = self.mutant.site
        a = self.rt_o.hits.get(sid) or self.import_o
        b = self.rt_m.hits.get(sid) or self.import_m
        stage = 0 if not (a or b) else 1
        if stage and (a or [0])[0] != (b or [0])[0]:
            stage = 2
        gap = self.rt_o.distance.get(sid, float("inf"))
        cover = frozenset((s, h[0] if h[1] == 1 else -1) for s, h in self.rt_o.hits.items()
                          if h[1] != 1 or h[2][0][2] in ("True", "False"))
        return (check if isinstance(check, dict) else None), (stage, -gap), cover

    # -- inventing inputs --------------------------------------------------

    def fresh_term(self, param, steps, depth=0):
        r, hint = self.rng, param["hint"].replace("typing.", "")
        low = hint.lower()
        if param["default"] is not None and r.random() < 0.4:
            return copy.deepcopy(param["default"])
        if low.startswith("optional[") or "| none" in low:
            if r.random() < 0.2:
                return ["v", None]
            hint = hint[9:-1] if low.startswith("optional[") else hint.split("|")[0].strip()
            low = hint.lower()
        if not hint and param.get("seen"):
            term = copy.deepcopy(r.choice(param["seen"]))
            if r.random() < 0.7:
                self.mutate_term(term)
            return term
        if hint in self.enums:
            return ["enum", hint, r.choice(self.enums[hint])]
        owner = next((a for a in self.api if a["do"] == ["new", hint]), None)
        if owner and depth < 3:
            have = [i for i, s in enumerate(steps) if s["do"] == ["new", hint]]
            if have and r.random() < 0.6:
                return ["ref", r.choice(have)]
            steps.append(self.fresh_call(owner, steps, depth + 1))
            return ["ref", len(steps) - 1]
        for kind in ("list", "tuple", "set", "sequence", "iterable"):
            if low.startswith(kind):
                inner = hint[hint.index("[") + 1:-1].split(",")[0] if "[" in hint else "int"
                items = [self.fresh_term({"hint": inner, "default": None}, steps, depth + 1)
                         for _ in range(r.randrange(4))]
                return [kind if kind in ("tuple", "set") else "list", items]
        if low.startswith(("dict", "mapping")):
            inner = hint[hint.index("[") + 1:-1].split(",", 1) if "[" in hint else ["str", "int"]
            return ["dict", [[self.fresh_term({"hint": h.strip(), "default": None}, steps, depth + 1)
                              for h in inner] for _ in range(r.randrange(3))]]
        if low in ("int", "float", "str", "bool"):
            return ["v", self.fresh_value(low)]
        return ["v", self.fresh_value(r.choice(["int", "int", "float", "str", "bool"]))]

    def fresh_value(self, kind):
        r = self.rng
        if kind == "int":
            return r.choice(self.ints) if r.random() < 0.7 else r.randint(-5, 120)
        if kind == "float":
            return r.choice(self.floats) if r.random() < 0.5 else float(r.choice(self.ints))
        return r.random() < 0.5 if kind == "bool" else r.choice(self.strs)

    def fresh_call(self, entry, steps, depth=0):
        args, named = [], False
        do = entry["do"]
        key = tuple(do[-2:] if do[0] in ("meth", "static") else do[-1:])
        for p in entry["params"]:
            if p["optional"] and self.rng.random() < 0.5:
                named = True
                continue
            term = self.fresh_term({**p, "seen": self.observed.get((key, p["name"]))}, steps, depth)
            args.append([p["name"] if named or p["kw"] else None, term])
        return {"do": list(entry["do"]), "args": args}

    def add_call(self, steps, entry):
        """Append a call to ``entry``, creating or reusing the object it needs."""
        if entry["do"][0] in ("meth", "prop"):
            cname = entry["do"][1]
            have = [i for i, s in enumerate(steps) if s["do"] == ["new", cname]]
            if not have:
                maker = next((a for a in self.api if a["do"] == ["new", cname]), None)
                if maker is None:
                    return
                steps.append(self.fresh_call(maker, steps))
                have = [len(steps) - 1]
            call = self.fresh_call(entry, steps)
            call["do"] = [entry["do"][0], self.rng.choice(have), entry["do"][2]]
        else:
            call = self.fresh_call(entry, steps)
        steps.append(call)

    def mutate_value(self, v):
        r = self.rng
        if type(v) is bool:
            return not v
        if type(v) is int:
            return r.choice([v + 1, v - 1, v * 2, v // 2, -v, v + r.randint(-10, 10),
                             r.choice(self.ints), r.choice(self.ints)])
        if type(v) is float:
            return r.choice([v + 1, v - 1, v * 2, v / 2, float(round(v)), round(v + r.uniform(-5, 5), 2),
                             r.choice(self.floats), float(r.choice(self.ints))])
        if type(v) is str:
            i = r.randrange(len(v) + 1)
            return r.choice([v[:i] + v[i + 1:], v[:i] + r.choice("a0 -Z") + v[i:], v + v,
                             r.choice(self.strs), v[::-1], v.upper()])
        return v

    def mutate_term(self, t):
        r, kind = self.rng, t[0]
        if kind == "v":
            t[1] = self.mutate_value(t[1])
        elif kind == "enum":
            t[2] = r.choice(self.enums.get(t[1]) or [t[2]])
        elif kind in ("list", "tuple", "set"):
            items = t[1]
            roll = r.random()
            if items and (roll < 0.5 or kind == "tuple"):
                self.mutate_term(r.choice(items))
            elif items and roll < 0.7:
                items.pop(r.randrange(len(items)))
            elif items:
                items.insert(r.randrange(len(items) + 1), copy.deepcopy(r.choice(items)))
            elif kind != "tuple":
                items.append(["v", r.choice(self.ints)])
        elif kind == "dict" and t[1]:
            pair = r.choice(t[1])
            if r.random() < 0.2:
                t[1].remove(pair)
            else:
                self.mutate_term(pair[r.random() < 0.8])

    def vary(self, scenario):
        r = self.rng
        new = copy.deepcopy(scenario)
        steps = new["steps"]
        for _ in range(r.choice([1, 1, 2, 3])):
            roll = r.random()
            with_args = [s for s in steps if s["args"]]
            if with_args and roll < 0.7:
                self.mutate_term(r.choice(r.choice(with_args)["args"])[1])
            elif steps and roll < 0.78:
                new["steps"] = steps = without(steps, r.randrange(len(steps)))
            elif len(steps) < 12:
                public = [a for a in self.api if not a["private"]]
                pool = [a for a in self.targets if not a["private"]] \
                    if self.guided and roll < 0.92 else public
                if pool or public:
                    self.add_call(steps, r.choice(pool or public))
        return new

    # -- the loop ----------------------------------------------------------

    def run(self):
        pool, covered = [], set()
        start = [s for s in self.seeds if s["steps"]]
        for entry in [a for a in self.targets if not a["private"]] * 3:
            steps = []
            self.add_call(steps, entry)
            start.append({"steps": steps})
        queue = start or [{"steps": []}]
        first_stage = -1
        while self.evals < self.budget:
            if queue:
                candidate = queue.pop(0)
            elif not self.guided:
                candidate = self.vary(self.rng.choice(start or [{"steps": []}]))
            else:
                picks = [self.rng.choice(pool) for _ in range(3)] if pool else []
                parent = max(picks, key=lambda p: p[0])[1] if picks else {"steps": []}
                candidate = self.vary(parent)
            key = repr(candidate)
            if key in self.seen:
                self.evals += 1
                continue
            self.seen.add(key)
            check, score, cover = self.evaluate(candidate)
            if score is None:
                continue
            first_stage = max(first_stage, score[0])
            if check:
                found_after = self.evals
                scenario, check = self.shrink(candidate, check)
                return {"found": True, "scenario": scenario, "check": check,
                        "evals": found_after, "before_steps": len(candidate["steps"]),
                        "best_stage": 3}
            if self.guided and (len(pool) < POOL or not cover <= covered
                                or score > min(p[0] for p in pool)):
                covered |= cover
                pool.append((score, candidate))
                if len(pool) > POOL:
                    pool.remove(min(pool, key=lambda p: p[0]))
        return {"found": False, "evals": self.evals, "best_stage": max(first_stage, 0)}

    # -- shrinking ---------------------------------------------------------

    def shrink(self, scenario, check, limit=800):
        """Delta-debug the call sequence, then simplify each value, while it still kills."""
        best, best_check, tries = scenario, check, 0
        improved = True
        while improved and tries < limit:
            improved = False
            for candidate in itertools.chain(smaller(best), self.shorter_and_adjusted(best)):
                tries += 1
                if tries > limit:
                    break
                if cost(candidate) >= cost(best):
                    continue
                got, score, _ = self.evaluate(candidate)
                if score is not None and got:
                    best, best_check, improved = candidate, got, True
                    break
        return best, best_check


    def shorter_and_adjusted(self, scenario):
        """Drop one step and nudge one number, for cases where neither works alone."""
        steps = scenario["steps"]
        for i in range(len(steps)):
            rest = without(steps, i)
            for a, s in enumerate(rest):
                for b, (k, t) in enumerate(s["args"]):
                    if t[0] != "v" or type(t[1]) is not int:
                        continue
                    for v in (t[1] - 1, t[1] + 1, *self.ints):
                        args = s["args"][:b] + [[k, ["v", v]]] + s["args"][b + 1:]
                        yield {"steps": rest[:a] + [{"do": s["do"], "args": args}] + rest[a + 1:]}


def without(steps, start, count=1):
    """Drop steps, and every later step that depended on them."""
    gone, kept, renumber = set(range(start, start + count)), [], {}
    for i, s in enumerate(steps):
        if i in gone or step_refs(s) & gone:
            gone.add(i)
        else:
            renumber[i] = len(kept)
            kept.append(_renumber(s, renumber))
    return kept


def _renumber(step, table):
    def term(t):
        if t[0] == "ref":
            return ["ref", table[t[1]]]
        if t[0] == "dict":
            return ["dict", [[term(k), term(v)] for k, v in t[1]]]
        if t[0] in ("list", "tuple", "set"):
            return [t[0], [term(x) for x in t[1]]]
        return list(t)
    do = list(step["do"])
    if do[0] in ("meth", "prop"):
        do[1] = table[do[1]]
    return {"do": do, "args": [[k, term(t)] for k, t in step["args"]]}


def _simpler_terms(t):
    kind = t[0]
    if kind == "v":
        v = t[1]
        if type(v) is int:
            options = [0, 1, v // 2 if v > 0 else -(-v // 2), v - 1 if v > 0 else v + 1, abs(v)]
        elif type(v) is float:
            options = [0.0, 1.0, float(int(v)) if abs(v) < 1e15 else 0.0, round(v, 1), v / 2, abs(v)]
        elif type(v) is str and v:
            options = ["", "a", v[:len(v) // 2], v[1:], v[:-1]]
        else:
            options = []
        yield from (["v", o] for o in options if o != v)
    elif kind in ("list", "tuple", "set", "dict"):
        items = t[1]
        if kind != "tuple":
            for size in (len(items) // 2, 1):
                for i in range(0, len(items) if size else 0, size or 1):
                    yield [kind, items[:i] + items[i + size:]]
        for i, item in enumerate(items):
            if kind == "dict":
                for v in _simpler_terms(item[1]):
                    yield [kind, items[:i] + [[item[0], v]] + items[i + 1:]]
            else:
                for v in _simpler_terms(item):
                    yield [kind, items[:i] + [v] + items[i + 1:]]


def smaller(scenario):
    steps = scenario["steps"]
    size = len(steps) // 2
    while size >= 1:
        for i in range(0, len(steps), size):
            yield {"steps": without(steps, i, size)}
        size //= 2
    for i, s in enumerate(steps):
        for j, (k, t) in enumerate(s["args"]):
            for new in _simpler_terms(t):
                args = s["args"][:j] + [[k, new]] + s["args"][j + 1:]
                yield {"steps": steps[:i] + [{"do": s["do"], "args": args}] + steps[i + 1:]}


def cost(scenario):
    nodes, text, size = 0, 0, 0.0
    stack = [t for s in scenario["steps"] for _, t in s["args"]]
    while stack:
        t = stack.pop()
        nodes += 1
        if t[0] == "v":
            text += len(repr(t[1]))
            if type(t[1]) in (int, float):
                size += abs(t[1])
        elif t[0] == "dict":
            stack += [x for pair in t[1] for x in pair]
        elif t[0] in ("list", "tuple", "set"):
            stack += t[1]
    return len(scenario["steps"]), nodes, text, size
