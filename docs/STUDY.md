# Study: where do bugs escape, and can the escape route help catch them?

## Questions

- **RQ1.** Where do surviving mutants stop: reach, infect, propagate or reveal?
- **RQ2.** Does that gate say anything about how hard a mutant is to catch?
- **RQ3.** Does a search that climbs the four gates find more killing inputs than a random
  search with the same budget?

## Method

**Subjects.** Three pure-Python standard library modules: `colorsys`, `graphlib` and
`textwrap` (Python 3.14.7). Each has a short test suite written for this study, covering
the documented uses.

**Searches.** Every surviving mutant was searched 5 times with each strategy, using
different random seeds and at most 600 inputs per search. That is 1,340 searches. None
crashed or timed out.

- *Ladder* keeps inputs that get through more gates or bring a comparison closer to its
  boundary, and favours calls to the mutated function.
- *Random* uses the same starting inputs and the same edits, but always varies a starting
  input and ignores feedback.

## Results

### RQ1: most survivors ran, and the tests still missed them

| Module | Mutants | Caught | Unreached | Uninfected | Masked | Unrevealed |
|---|---:|---:|---:|---:|---:|---:|
| `colorsys` | 205 | 77.6% | 17 | 15 | 11 | 3 |
| `graphlib` | 78 | 74.4% | 10 | 0 | 3 | 7 |
| `textwrap` | 171 | 60.2% | 22 | 9 | 30 | 7 |
| **Total** | **454** | | **49** | **24** | **44** | **17** |

Of 134 survivors, 85 (63%) were executed by at least one test. Knowing that code ran would
not have pointed to them.

### RQ2: masked mutants were the hardest to catch

Share of searches that found a killing input:

| Gate | Mutants | Ladder | Random | Never caught by either |
|---|---:|---:|---:|---:|
| Unreached | 49 | 63% | 50% | 12 |
| Uninfected | 24 | 66% | 59% | 7 |
| Masked | 44 | 45% | 38% | 18 |
| Unrevealed | 17 | 78% | 71% | 2 |
| **All** | **134** | **59%** | **50%** | **39** |

Unrevealed mutants were the easiest, as expected: a test already produces the wrong
result, so only the assertion is missing.

### RQ3: the ladder helps, but not everywhere

Per mutant, the ladder succeeded more often on 30, random on 3, and they tied on 101
(two-sided sign test on the 33 that differ, p < 0.001).

| Module | Ladder | Random |
|---|---:|---:|
| `colorsys` | 76% | 76% |
| `graphlib` | 48% | 26% |
| `textwrap` | 51% | 40% |

There was no gain on `colorsys`, whose functions take three numbers and keep no state.
The gain appeared in the modules that need sequences of calls or structured input. With
three modules, that explanation is a hypothesis, not a finding.

## Threats to validity

- **Few subjects.** Three small modules and suites by one author. The proportions in RQ1
  depend heavily on those suites and should not be generalised.
- **Equivalent mutants.** Some of the 39 mutants never caught cannot be caught by any test.
  They were not sorted by hand, so the hardest gate in RQ2 may partly reflect equivalence.
- **Two changes at once.** The ladder uses gate feedback and also favours the mutated
  function. This study does not separate the two effects.
- **Operators.** Results depend on the seven mutation operators used.

## Next steps

1. Separate the ladder's two ingredients and measure each alone.
2. Label the uncaught mutants by hand and test whether the gate predicts equivalence.
3. Repeat with open-source projects and the test suites their authors wrote.

## Reproduce it

```bash
python3 study/run.py            # about 15 minutes on 8 cores
```

Raw results are in `study/results/`. Another Python version may ship different module
source, which would change the numbers.
