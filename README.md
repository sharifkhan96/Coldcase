# ColdCase

[![CI](https://github.com/sharifkhan96/Coldcase/actions/workflows/ci.yml/badge.svg)](https://github.com/sharifkhan96/Coldcase/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/)

**Find out why your tests missed a bug, and get the test that catches it.**

Mutation testing plants small bugs in your code and checks whether your tests notice.
Most tools tell you which bugs got away. ColdCase treats each one as an unsolved case. It
runs the original and the buggy version side by side, finds the line where the evidence
disappeared, and writes a short test that closes the case.

```
#4 line 9  if score > top:  ->  if score >= top:
    Line 9 computed True instead of False, but line 10 erased the difference.

#2 line 5  earned = spend * 2  ->  earned = spend * 3
    Line 5 computed 3000 instead of 2000, but line 8 erased the difference.
    solved by an input found in 4 tries
```

## Motivation

ColdCase was motivated by the **Software Measurement & Testing** module of my MSc in
Computer Science at **King's College London**. I built it to explore a question behind the
subject in practice: when a test suite misses a bug, why does it miss it, and what test
would have caught it?

## The four ways a bug escapes

| Verdict | What happened | What to do |
|---|---|---|
| **Nobody was there** | No test runs the code | Add an input that gets there |
| **Nothing looked wrong** | It ran, and both versions computed the same thing | Test the exact boundary |
| **The trail went cold** | The state went wrong, then later code hid it | Avoid the line that hides it |
| **Seen but not reported** | The wrong result reached the test, which passed anyway | Strengthen the assertion |

These are the gates of the RIPR model (reach, infect, propagate, reveal) from Ammann and
Offutt's *Introduction to Software Testing*.

## Try it

```bash
pip install -e .
./demo.sh            # then open report.html
```

On your own code:

```bash
coldcase investigate mymodule.py --tests tests/ --html report.html --write-tests new_tests/
```

The report is one offline HTML file. For each bug that escaped, you can step through both
runs and watch the variables split apart and, sometimes, come back together.

Useful options:

| Option | Effect |
|---|---|
| `--json FILE` | all results as data |
| `--no-search` | explain only; never run your code with invented inputs |
| `--budget N` | inputs to try per bug (default 1500) |
| `--fail-under 80` | exit with an error if the score is lower, for CI |

> **Before you use the search:** it runs your code with invented inputs. Do not point it at
> code that deletes files, sends messages or spends money.

## Does it work?

**Teaching cases.** Eight small modules in `cases/` have answers worked out by hand.
ColdCase gives the expected verdicts and catches every mutant except two, which are the
two known to be uncatchable.

**Library code.** On three Python standard library modules (454 mutants, 134 survivors):

- 63% of the bugs that escaped were in code the tests *did* run.
- Bugs hidden by later code were the hardest to catch.
- Using the four gates to guide the search found a catching input in 59% of searches,
  against 50% for random search with the same budget. One of the three modules showed no
  gain.

The method, full tables and weaknesses are in [docs/STUDY.md](docs/STUDY.md).

## What it cannot do

- **It does not know what your code *should* do.** Expected values in new tests come from
  what the code does today. Check them against the specification.
- **"Possibly equivalent" is a guess.** It means no input was found, not that none exists.
- Mocks, threads and `async` code are not supported by the search.
- It is a research and teaching prototype. For large codebases, use a mature tool such as
  mutmut or Cosmic Ray.

## Layout

```
coldcase/   mutate.py    plant the bugs
            runtime.py   watch a run without disturbing it
            diagnose.py  name the gate and the line that hid the bug
            scenario.py  record, replay and write out call sequences
            search.py    find a catching input and shrink it
            engine.py    run it all;  report.py, cli.py show it
cases/      eight teaching cases with hand-made answers
study/      the experiment, its test suites and raw results
docs/       DESIGN.md, STUDY.md
```

Run the tests with `pytest`.

The teaching cases and test suites are original work, written for this project. The study
copies its subject modules from your own Python installation when it runs, so no
third-party code is included here.

## License

MIT
