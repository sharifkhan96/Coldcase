"""Command-line interface.

    coldcase investigate mymodule.py --tests tests --html report.html
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__
from .diagnose import STAGE_INFO, STAGES
from .engine import ColdCaseError, Options, investigate
from .report import render_html

_COLOR = {"unreached": "\033[90m", "uninfected": "\033[94m", "masked": "\033[93m",
          "unrevealed": "\033[91m", "ok": "\033[92m", "bold": "\033[1m"}


def _paint(text, name):
    return f"{_COLOR[name]}{text}\033[0m" if sys.stdout.isatty() else text


def _print(inv, show_tests):
    print(f"\n{_paint(inv.module, 'bold')}: {len(inv.cases)} mutants, {inv.killed} caught by "
          f"{inv.tests} tests, {len(inv.survivors)} survived")
    for stage in STAGES:
        cases = [c for c in inv.survivors if c.stage == stage]
        if not cases:
            continue
        info = STAGE_INFO[stage]
        print(f"\n  {_paint(info['title'], stage)} ({len(cases)}): {info['what']}")
        for c in cases:
            m = c.mutant
            after = "(deleted)" if m["op"] == "SDL" else " ".join(m["after"].split())
            print(f"    #{m['id']} line {m['line']}  {' '.join(m['before'].split())}  ->  {after}")
            if stage != "unreached":
                print(f"        {c.diagnosis['summary']}")
            if c.solved:
                print(f"        {_paint('solved', 'ok')} by an input found in "
                      f"{c.witness['evals']} tries")
            elif c.suspect:
                print(f"        no killing input in {c.witness['evals']} tries; "
                      "possibly equivalent")
            elif c.witness:
                print("        search failed: " + (c.witness.get("error")
                                                   or "the test did not pass verification"))
    broken = [c for c in inv.cases if c.status == "error"]
    if broken:
        print(f"\n  {len(broken)} mutant(s) could not be judged and are left out of the score")
    print(f"\n  Mutation score {inv.score:.0f}%", end="")
    if inv.suite:
        print(f", {inv.score_after:.0f}% with {len(inv.suite)} new test(s)", end="")
    print()
    if show_tests and inv.test_file:
        print("\n" + inv.test_file)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="coldcase", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"coldcase {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("investigate", help="mutate a module and explain every survivor")
    s.add_argument("targets", nargs="+", help="Python source files to mutate")
    s.add_argument("--tests", nargs="+", required=True, help="test files or folders")
    s.add_argument("--html", metavar="FILE", help="write the interactive report")
    s.add_argument("--json", metavar="FILE", help="write all results as JSON")
    s.add_argument("--write-tests", metavar="DIR", help="write the new tests as pytest files")
    s.add_argument("--budget", type=int, default=1500, help="inputs to try per survivor")
    s.add_argument("--seed", type=int, default=0)
    s.add_argument("--jobs", type=int, default=0, help="parallel processes (default: up to 8)")
    s.add_argument("--no-search", action="store_true",
                   help="only diagnose; never run the code with invented inputs")
    s.add_argument("--fail-under", type=float, metavar="SCORE",
                   help="exit 2 if any mutation score is lower")
    s.add_argument("--title", default="ColdCase report")
    a = p.parse_args(argv)

    options = Options(budget=a.budget, seed=a.seed, jobs=a.jobs, search=not a.no_search)
    results = []
    for target in a.targets:
        try:
            results.append(investigate(target, a.tests, options,
                                       lambda msg: print(msg, file=sys.stderr)))
        except (ColdCaseError, OSError, SyntaxError) as exc:
            print(f"{target}: {exc}", file=sys.stderr)
            return 1
    for inv in results:
        _print(inv, show_tests=not a.html and not a.write_tests)

    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"tool": "coldcase", "version": __version__,
                       "modules": [i.to_dict() for i in results]}, fh, indent=2)
        print(f"Wrote {a.json}")
    if a.write_tests:
        os.makedirs(a.write_tests, exist_ok=True)
        for inv in results:
            if inv.test_file:
                path = os.path.join(a.write_tests,
                                    f"test_coldcase_{inv.module.replace('.', '_')}.py")
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(inv.test_file)
                print(f"Wrote {path}")
    if a.html:
        with open(a.html, "w", encoding="utf-8") as fh:
            fh.write(render_html(results, a.title))
        print(f"Wrote {a.html}")
    if a.fail_under is not None and any(i.score < a.fail_under for i in results):
        return 2
    return 0
