"""One job in one fresh process: run a test suite, or search for a killing input.

    python -m coldcase.worker JOB.json RESULT.json

A fresh process per mutant keeps module state, caches and crashes from leaking from
one mutant to the next.
"""

from __future__ import annotations

import contextlib
import importlib.machinery
import io
import json
import os
import random
import sys

from .mutate import build_plan, instrument
from .runtime import Runtime, Tracer
from .scenario import Api, Recorder


class _Loader(importlib.machinery.SourceFileLoader):
    def __init__(self, name, path, hook):
        super().__init__(name, path)
        self.hook = hook

    def get_code(self, fullname):
        return instrument(self.hook.source, self.path, self.hook.mutant)

    def exec_module(self, module):
        self.hook.runtime.install(module.__dict__)
        super().exec_module(module)
        self.hook.loaded(module)


class ImportHook:
    """Serves the instrumented source whenever the target file is imported."""

    def __init__(self, target, source, mutant, runtime):
        self.target, self.source = os.path.realpath(target), source
        self.mutant, self.runtime = mutant, runtime
        self.module = self.import_hits = None

    def find_spec(self, name, path=None, _target=None):
        spec = importlib.machinery.PathFinder.find_spec(name, path)
        if spec and spec.origin and os.path.realpath(spec.origin) == self.target:
            spec.loader = _Loader(name, spec.origin, self)
            return spec
        return None

    def loaded(self, module):
        self.module = module
        self.import_hits = dict(self.runtime.hits)


def _strings(hits):
    return {str(k): v for k, v in (hits or {}).items()}


class Plugin:
    """The pytest side: selects tests and records what each one does."""

    def __init__(self, hook, only=None, trace=False, record=False):
        self.hook, self.only, self.trace, self.record = hook, only, trace, record
        self.runtime = hook.runtime
        self.failed, self.tests, self.passed, self.max_ticks = [], {}, 0, 0

    def pytest_collection_modifyitems(self, items):
        if self.only is not None:
            items[:] = [i for i in items if i.nodeid in self.only]

    def pytest_runtest_logreport(self, report):
        if report.failed:
            self.failed.append(report.nodeid)
        elif report.when == "call" and report.passed:
            self.passed += 1

    def pytest_runtest_setup(self, item):
        random.seed(0)

    def around(self, item):
        self.runtime.start()
        if not self.trace:
            yield
            self.max_ticks = max(self.max_ticks, self.runtime.ticks)
            return
        recorder = Recorder(Api(self.hook.module)) if self.record and self.hook.module else None
        tracer = Tracer(self.runtime, recorder and recorder.enter, recorder and recorder.leave)
        tracer.run_with(True)
        try:
            yield
        finally:
            tracer.run_with(False)
        self.max_ticks = max(self.max_ticks, self.runtime.ticks)
        self.tests[item.nodeid] = {
            "hits": _strings(self.runtime.hits), "calls": tracer.calls,
            "truncated": tracer.truncated,
            "scenario": {"steps": recorder.steps} if recorder else None}


def run_suite(job, trace=False, record=False):
    import pytest

    class Hooked(Plugin):
        @pytest.hookimpl(hookwrapper=True, tryfirst=True)
        def pytest_runtest_protocol(self, item):
            yield from self.around(item)

    runtime = Runtime(job.get("tick_limit") or 5_000_000)
    hook = ImportHook(job["target"], job["source"], job.get("mutant"), runtime)
    sys.meta_path.insert(0, hook)
    only = set(job["only"]) if job.get("only") is not None else None
    plugin = Hooked(hook, only, trace, record)
    args = ["-q", "--no-header", "-p", "no:cacheprovider", "--tb=short", *job["tests"]]
    if not trace:
        args.insert(0, "-x")
    code = int(pytest.main(args, plugins=[plugin]))
    return {"exit": code, "failed": plugin.failed, "passed": plugin.passed,
            "max_ticks": plugin.max_ticks, "tests": plugin.tests,
            "module": hook.module.__name__ if hook.module else None,
            "import_hits": _strings(hook.import_hits)}


def job_diagnose(job):
    from .diagnose import diagnose
    result = run_suite(job, trace=True)
    if result["exit"] != 0:
        return {"error": "the suite failed on the second run, so it is not deterministic"}
    with open(job["baseline"], encoding="utf-8") as fh:
        baseline = json.load(fh)
    result = json.loads(json.dumps(result))
    mutant = build_plan(job["source"]).mutants[job["mutant"] - 1]
    return diagnose(baseline, result, mutant)


def job_search(job):
    from .search import Search
    mutant = build_plan(job["source"]).mutants[job["mutant"] - 1]
    with contextlib.redirect_stdout(io.StringIO()):
        return Search(job["source"], job["target"], job["module"], mutant, job["seeds"],
                      job["budget"], job["seed"], job.get("guided", True)).run()


def job_cross(job):
    """Which found tests kill which mutants? Lets a few tests close many cases."""
    from .scenario import compare, replay
    from .search import REPLAY_TICKS, load, raised_names
    allowed = raised_names(job["source"])
    rt = Runtime(REPLAY_TICKS)
    kills = {}
    with contextlib.redirect_stdout(io.StringIO()):
        orig = load(job["source"], job["target"], job["module"], None, rt)
        expected = {}
        for key, w in job["witnesses"].items():
            rt.start()
            expected[key] = replay(orig, w["scenario"])
        for mid in job["mutants"]:
            mut = load(job["source"], job["target"], job["module"], mid, rt)
            for key, w in job["witnesses"].items():
                rt.start()
                got = compare(orig, expected[key], replay(mut, w["scenario"]), allowed)
                # Another mutant counts only if this same assertion would catch it.
                if isinstance(got, dict) and (got.get("at") is None or
                                              got.get("at") == w["check"].get("at")):
                    kills.setdefault(key, []).append(mid)
    return kills


JOBS = {"baseline": lambda j: run_suite(j, trace=True, record=True), "test": run_suite,
        "diagnose": job_diagnose, "search": job_search, "cross": job_cross}


def main():
    with open(sys.argv[1], encoding="utf-8") as fh:
        job = json.load(fh)
    sys.path[:0] = job["paths"]
    result = JOBS[job["job"]](job)
    with open(sys.argv[2], "w", encoding="utf-8") as fh:
        json.dump(result, fh)


if __name__ == "__main__":
    main()
