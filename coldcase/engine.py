"""Runs an investigation: baseline, mutants, diagnosis, search, verification."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from .diagnose import STAGE_INFO, STAGES, UNREACHED
from .mutate import build_plan
from .scenario import render_test

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ColdCaseError(Exception):
    pass


@dataclass
class Options:
    budget: int = 1500
    seed: int = 0
    jobs: int = 0
    timeout: float = 60.0
    search: bool = True
    guided: bool = True


@dataclass
class Case:
    """One mutant and everything learned about it."""
    mutant: dict
    status: str = "killed"          # killed | survived | error
    killed_by: str = ""
    diagnosis: dict = field(default_factory=dict)
    witness: dict = field(default_factory=dict)

    @property
    def stage(self):
        return self.diagnosis.get("stage")

    @property
    def solved(self) -> bool:
        return bool(self.witness.get("verified"))

    @property
    def suspect(self) -> bool:
        """No killing input found. It may be equivalent; that is a guess, not a proof."""
        return self.status == "survived" and self.witness.get("found") is False


@dataclass
class Investigation:
    path: str
    module: str
    source: str
    cases: list[Case]
    tests: int
    suite: list[dict] = field(default_factory=list)     # the smallest set of new tests
    test_file: str = ""

    def count(self, pred) -> int:
        return sum(1 for c in self.cases if pred(c))

    @property
    def killed(self):
        return self.count(lambda c: c.status == "killed")

    @property
    def survivors(self):
        return [c for c in self.cases if c.status == "survived"]

    @property
    def score(self) -> float:
        judged = self.count(lambda c: c.status != "error")
        return 100.0 * self.killed / judged if judged else 100.0

    @property
    def score_after(self) -> float:
        judged = self.count(lambda c: c.status != "error")
        return 100.0 * (self.killed + self.count(lambda c: c.solved)) / judged if judged else 100.0

    def stages(self) -> dict:
        return {s: self.count(lambda c: c.status == "survived" and c.stage == s) for s in STAGES}

    def to_dict(self) -> dict:
        return {
            "path": self.path, "module": self.module, "tests": self.tests,
            "score": round(self.score, 1), "score_after": round(self.score_after, 1),
            "stages": self.stages(), "suite": self.suite, "test_file": self.test_file,
            "cases": [{**c.mutant, "status": c.status, "killed_by": c.killed_by,
                       "diagnosis": c.diagnosis, "witness": c.witness, "solved": c.solved,
                       "suspect": c.suspect} for c in self.cases]}


def module_name(path: str) -> tuple[str, str]:
    """(import root, dotted name) for a source file, following __init__.py files."""
    path = os.path.abspath(path)
    root, parts = os.path.dirname(path), [os.path.splitext(os.path.basename(path))[0]]
    while os.path.exists(os.path.join(root, "__init__.py")):
        parts.insert(0, os.path.basename(root))
        root = os.path.dirname(root)
    if parts[-1] == "__init__":
        parts.pop()
    return root, ".".join(parts)


class Investigator:
    def __init__(self, target: str, tests: list[str], options: Options, progress=None):
        self.target = os.path.abspath(target)
        self.tests = [os.path.abspath(t) for t in tests]
        self.opt = options
        self.say = progress or (lambda _msg: None)
        with open(self.target, encoding="utf-8") as fh:
            self.source = fh.read()
        self.root, self.name = module_name(self.target)
        self.jobs = options.jobs or max(1, min(8, (os.cpu_count() or 2) - 1))

    # -- processes ---------------------------------------------------------

    def call(self, job: str, **extra):
        """Run one worker. Returns (result or None, how it ended)."""
        payload = {"job": job, "target": self.target, "source": self.source,
                   "module": self.name, "paths": [self.root], "tests": self.tests, **extra}
        with tempfile.TemporaryDirectory(prefix="coldcase-") as tmp:
            job_file, out = os.path.join(tmp, "job.json"), os.path.join(tmp, "out.json")
            with open(job_file, "w", encoding="utf-8") as fh:
                json.dump(payload, fh)
            env = {**os.environ, "PYTHONHASHSEED": "0", "PYTHONDONTWRITEBYTECODE": "1",
                   "PYTHONPATH": os.pathsep.join(filter(None, [HERE, os.environ.get("PYTHONPATH")]))}
            try:
                p = subprocess.run([sys.executable, "-m", "coldcase.worker", job_file, out],
                                   env=env, stdin=subprocess.DEVNULL, capture_output=True,
                                   text=True, timeout=self.opt.timeout)
            except subprocess.TimeoutExpired:
                return None, "timeout"
            if not os.path.exists(out):
                return None, (p.stdout + p.stderr).strip()[-1500:] or "worker crashed"
            with open(out, encoding="utf-8") as fh:
                result = json.load(fh)
            result_text = p.stdout.strip()[-1500:]
        return result, result_text

    def each(self, fn, items):
        with ThreadPoolExecutor(self.jobs) as pool:
            return list(pool.map(fn, items))

    # -- the investigation -------------------------------------------------

    def run(self) -> Investigation:
        plan = build_plan(self.source)
        self.say(f"{self.name}: running the test suite on the original code")
        base, text = self.call("baseline")
        if base is None or base["exit"] != 0:
            raise ColdCaseError(f"The tests must pass on the original code first.\n{text}")
        if base["module"] is None:
            raise ColdCaseError(f"The tests never import {self.target}.")
        self.name = base["module"]
        reach = {}
        for test, t in base["tests"].items():
            for sid in t["hits"]:
                reach.setdefault(int(sid), set()).add(test)
        at_import = {int(s) for s in base["import_hits"]}
        self.ticks = max(20_000, 50 * base["max_ticks"])

        cases = [Case(m.to_dict()) for m in plan.mutants]
        by_id = {c.mutant["id"]: c for c in cases}
        reached = []
        for m in plan.mutants:
            if m.site in reach or m.site in at_import:
                reached.append((m, None if m.site in at_import else sorted(reach[m.site])))
            else:
                by_id[m.id].status = "survived"
                by_id[m.id].diagnosis = {"stage": UNREACHED, "test": None, "timeline": [],
                                         "summary": STAGE_INFO[UNREACHED]["what"]}
        self.say(f"{self.name}: testing {len(plan.mutants)} mutants")

        def try_mutant(item):
            m, only = item
            case = by_id[m.id]
            result, how = self.call("test", mutant=m.id, only=only, tick_limit=self.ticks)
            if result is None:
                case.status = "killed" if how == "timeout" else "error"
                case.killed_by = how
            elif result["exit"] == 0:
                case.status = "survived"
            else:
                case.killed_by = result["failed"][0] if result["failed"] else "import"

        self.each(try_mutant, reached)

        todo = [(m, only) for m, only in reached if by_id[m.id].status == "survived"]
        self.say(f"{self.name}: comparing runs for {len(todo)} mutants that were reached "
                 "and survived")
        with tempfile.TemporaryDirectory(prefix="coldcase-") as tmp:
            baseline = os.path.join(tmp, "baseline.json")
            with open(baseline, "w", encoding="utf-8") as fh:
                json.dump(base, fh)

            def examine(item):
                m, only = item
                d, how = self.call("diagnose", mutant=m.id, only=only, baseline=baseline,
                                   tick_limit=self.ticks)
                if d is None or "error" in d:
                    by_id[m.id].status = "error"
                    by_id[m.id].killed_by = how if d is None else d["error"]
                else:
                    by_id[m.id].diagnosis = d

            self.each(examine, todo)

        relevant = sum(1 for t in base["tests"].values() if t["calls"] or t["hits"])
        inv = Investigation(self.target, self.name, self.source, cases, relevant)
        if self.opt.search and inv.survivors:
            self.find_witnesses(inv, base)
        return inv

    def seeds(self, base) -> list[dict]:
        unique = {json.dumps(t["scenario"]): t["scenario"] for t in base["tests"].values()
                  if t["scenario"] and t["scenario"]["steps"]}
        return list(unique.values())[:60]

    def find_witnesses(self, inv, base):
        self.say(f"{inv.module}: searching for tests that catch {len(inv.survivors)} survivors")
        seeds = self.seeds(base)

        def hunt(case):
            found, how = self.call("search", mutant=case.mutant["id"], seeds=seeds,
                                   budget=self.opt.budget, seed=self.opt.seed,
                                   guided=self.opt.guided)
            case.witness = found if found is not None else {"error": how}

        self.each(hunt, inv.survivors)
        found = {str(c.mutant["id"]): c for c in inv.survivors if c.witness.get("found")}
        if not found:
            return
        for c in found.values():
            c.witness["test"] = self.write_test(c)
        # Every test is checked by real pytest: pass on the original, fail on the mutant.
        self.verify(list(found.values()))
        verified = {k: c for k, c in found.items() if c.solved}
        inv.suite = self.smallest_suite(verified)
        inv.test_file = test_file(inv.module, inv.suite)

    def write_test(self, case) -> dict:
        m = case.mutant
        func = m["func"].replace(".", "_").strip("_<>").lower()
        note = f"Catches line {m['line']} changed to: {_one_line(m['after'])}" \
            if m["op"] != "SDL" else f"Catches line {m['line']} deleted: {_one_line(m['before'])}"
        return render_test(case.witness["scenario"], case.witness["check"],
                           f"test_case_{m['id']:03d}_{func}", note.replace("\\", "\\\\")
                           .replace('"', "'"))

    def verify(self, cases):
        with tempfile.TemporaryDirectory(prefix="coldcase-") as tmp:
            def check(case):
                mid = case.mutant["id"]
                path = os.path.join(tmp, f"test_cc_{mid}.py")
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(test_file(self.name, [case.witness["test"]]))
                good, _ = self.call("test", tests=[path], tick_limit=self.ticks)
                bad, how = self.call("test", tests=[path], mutant=mid, tick_limit=self.ticks)
                passes = bool(good) and good["exit"] == 0 and good["passed"] == 1
                fails = how == "timeout" if bad is None else bad["exit"] == 1
                case.witness["verified"] = passes and fails

            self.each(check, cases)

    def smallest_suite(self, solved: dict) -> list[dict]:
        """Greedy set cover: few tests, every solved case still caught."""
        if not solved:
            return []
        kills, _ = self.call("cross", mutants=[int(k) for k in solved],
                             witnesses={k: {"scenario": c.witness["scenario"],
                                            "check": c.witness["check"]}
                                        for k, c in solved.items()})
        kills = {k: set((kills or {}).get(k, [])) | {int(k)} for k in solved}
        left, chosen = {int(k) for k in solved}, []
        while left:
            best = max(kills, key=lambda k: (len(kills[k] & left), -int(k)))
            chosen.append({**solved[best].witness["test"], "case": int(best),
                           "catches": sorted(kills[best] & left)})
            left -= kills[best]
        return chosen


def _one_line(text: str) -> str:
    return " ".join(text.split())[:80]


def test_file(module: str, tests: list[dict]) -> str:
    """A complete pytest file for the given rendered tests."""
    import builtins
    if not tests:
        return ""
    names = {n for t in tests for n in t["names"]}
    names = sorted(n for n in names if not hasattr(builtins, n))
    extra = sorted({tuple(i) for t in tests for i in t["imports"]})
    head = ['"""Written by ColdCase. Each expected value is what the code does today,',
            'so check it against the specification before you keep the test."""', ""]
    if any("pytest." in t["code"] for t in tests):
        head += ["import pytest", ""]
    head += [f"from {m} import {n}" for m, n in extra]
    if names:
        head.append(f"from {module} import {', '.join(names)}")
    return "\n".join(head) + "\n\n\n" + "\n\n\n".join(t["code"] for t in tests) + "\n"


test_file.__test__ = False      # not a test, whatever pytest thinks of its name


def investigate(target, tests, options=None, progress=None) -> Investigation:
    return Investigator(target, tests, options or Options(), progress).run()
