"""The experiment behind docs/STUDY.md.

    python3 study/run.py [--seeds 5] [--budget 600]

Subjects are three pure-Python modules copied from the running interpreter's own
standard library, each with a short hand-written suite in study/suites.

RQ1  Where do surviving mutants stop?
RQ2  Does the gate predict how hard a mutant is to catch?
RQ3  Does climbing the RIPR ladder beat random search with the same budget?
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from coldcase.diagnose import STAGES                          # noqa: E402
from coldcase.engine import Investigator, Options             # noqa: E402

SUBJECTS = ["colorsys", "graphlib", "textwrap"]


def study(name, seeds, budget, jobs):
    source = __import__(name).__file__
    with tempfile.TemporaryDirectory(prefix="coldcase-study-") as tmp:
        target = os.path.join(tmp, f"subject_{name}.py")
        with open(source, encoding="utf-8") as src, open(target, "w", encoding="utf-8") as dst:
            dst.write(src.read())
        suite = os.path.join(HERE, "suites", f"test_subject_{name}.py")
        det = Investigator(target, [suite], Options(search=False, jobs=jobs))
        inv = det.run()
        base, _ = det.call("baseline")
        starts = det.seeds(base)

        def hunt(task):
            case, seed, guided = task
            r, how = det.call("search", mutant=case.mutant["id"], seeds=starts, budget=budget,
                              seed=seed, guided=guided)
            return {"subject": name, "mutant": case.mutant["id"], "stage": case.stage,
                    "op": case.mutant["op"], "seed": seed, "guided": guided,
                    "found": bool(r and r["found"]), "evals": r["evals"] if r else None,
                    "error": None if r else how}

        runs = det.each(hunt, [(c, s, g) for c in inv.survivors for s in range(seeds)
                               for g in (True, False)])
    return {"subject": name, "mutants": len(inv.cases), "killed": inv.killed,
            "errors": inv.count(lambda c: c.status == "error"), "score": round(inv.score, 1),
            "stages": inv.stages(), "runs": runs}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--subjects", nargs="+", default=SUBJECTS, choices=SUBJECTS)
    p.add_argument("--seeds", type=int, default=5)
    p.add_argument("--budget", type=int, default=600)
    p.add_argument("--jobs", type=int, default=0)
    p.add_argument("--out", default=os.path.join(HERE, "results"))
    a = p.parse_args()
    os.makedirs(a.out, exist_ok=True)
    for name in a.subjects:
        result = study(name, a.seeds, a.budget, a.jobs)
        result.update(python=platform.python_version(), seeds=a.seeds, budget=a.budget)
        with open(os.path.join(a.out, f"{name}.json"), "w", encoding="utf-8") as fh:
            json.dump(result, fh, indent=1)
        print(f"{name}: {result['mutants']} mutants, score {result['score']}%, "
              f"survivors {result['stages']}")
    summarise(a.out)


def summarise(folder):
    data = []
    for name in SUBJECTS:
        path = os.path.join(folder, f"{name}.json")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                data.append(json.load(fh))
    runs = [r for d in data for r in d["runs"]]
    print("\nRQ2 and RQ3: share of searches that found a killing input")
    print(f"{'gate':<12}{'mutants':>8}{'ladder':>9}{'random':>9}{'median tries (ladder)':>24}")
    for stage in [*STAGES, "all"]:
        rows = [r for r in runs if stage in (r["stage"], "all")]
        if not rows:
            continue
        rate = {g: 100 * statistics.mean(r["found"] for r in rows if r["guided"] is g)
                for g in (True, False)}
        tries = [r["evals"] for r in rows if r["guided"] and r["found"]]
        print(f"{stage:<12}{len({(r['subject'], r['mutant']) for r in rows}):>8}"
              f"{rate[True]:>8.0f}%{rate[False]:>8.0f}%"
              f"{statistics.median(tries) if tries else '-':>24}")
    wins = losses = ties = 0
    for key in {(r["subject"], r["mutant"]) for r in runs}:
        mine = [r for r in runs if (r["subject"], r["mutant"]) == key]
        g, n = (sum(r["found"] for r in mine if r["guided"] is x) for x in (True, False))
        wins, losses, ties = wins + (g > n), losses + (g < n), ties + (g == n)
    print(f"\nPer mutant: ladder found it more often {wins}, random more often {losses}, tied {ties}")
    failed = [r for r in runs if r["error"]]
    if failed:
        print(f"{len(failed)} searches crashed or timed out and count as not found")


if __name__ == "__main__":
    main()
