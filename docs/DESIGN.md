# ColdCase design

For readers who know Python and the basics of software testing.

## The question

Mutation testing plants a small bug (a *mutant*) and reruns the tests. If they still
pass, the mutant *survived*. Existing tools stop there and leave you to work out why.

ColdCase answers the "why" with the RIPR model from Ammann and Offutt, *Introduction to
Software Testing*, chapter 2. A test notices a bug only if four things happen:

| Gate | Meaning | If it fails, ColdCase says |
|---|---|---|
| Reach | the changed code runs | Nobody was there |
| Infect | the program state becomes wrong | Nothing looked wrong |
| Propagate | the wrong state gets out of the unit | The trail went cold |
| Reveal | an assertion checks it | Seen but not reported |

## Pipeline

```
source ─▶ plant mutants ─▶ run the tests on each ─▶ survivors
                                                       │
                       compare original and mutant step by step
                                                       │
                         gate + the line that hid the bug
                                                       │
          search for a killing input ─▶ shrink it ─▶ check it with pytest
                                                       │
                                          HTML / JSON / test files
```

### Planting mutants (`mutate.py`)

Seven operators work on the syntax tree: relational, arithmetic and logical operators,
constants, `not`, `min`/`max`, and statement deletion. Line numbers never change, so two
runs can be compared line by line. The mutant shown in the report is accepted only if it
parses to exactly the tree that runs.

A changed constant is judged at the operation that uses it. `age < 12` and `age < 13`
hold different constants, but the state is only infected when the comparison disagrees.

### Watching a run (`runtime.py`)

- A *probe* around each mutated expression records its value.
- A tracer records the local variables before every line of the module under test.
- Snapshots read attributes directly. They never call `__repr__` or a property, because
  running user code would change the thing being watched.

### Naming the gate (`diagnose.py`)

Both runs of the same test are compared:

1. The mutated site never ran: **unreached**.
2. It ran and nothing ever differed: **uninfected**.
3. Something differed inside, but the result handed back to the test was the same:
   **masked**. The last step that differs gives the line that erased the evidence.
4. The result or the object's state differed and the test passed: **unrevealed**.

If several tests ran the mutant, the one that got furthest is reported.

### Finding the missing test (`scenario.py`, `search.py`)

Calls made by the existing tests are recorded as data. The search varies them: change a
value, add a call, drop a call. It keeps candidates that climb further up the four gates
and, at a comparison, those whose two sides are closer together. That second signal is
what finds exact boundaries.

A killing sequence is then shrunk with delta debugging: remove calls while it still
kills, then simplify each value. The result is written as a pytest function and run
twice in fresh processes. It must pass on the original and fail on the mutant.

A greedy set cover then picks a small group of tests that still catches every solved case.

## Decisions worth knowing

- **One process per mutant.** Slower than sharing one, but no state can leak.
- **Endless loops** are stopped by counting iterations against the original run.
- **Exceptions.** An input that crashes the original is rejected unless the module raises
  that exception on purpose.
- **"Possibly equivalent" is a guess.** Deciding equivalence is undecidable in general.
  Failing to find an input is evidence, not proof.

## Limits

- **The oracle problem.** Expected values come from the current code. If that code is
  already wrong, the new test locks the bug in. Check each value against the specification.
- **It runs your code with invented inputs.** Do not use the search on code that deletes
  files, sends messages or spends money. `--no-search` turns it off.
- Calls that receive mocks or other objects it cannot rebuild are left out of the search.
- Only the first 4,000 steps of a test are compared step by step.
- Threads and `async` code are not traced properly.
