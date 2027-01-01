# Status

What works, what was fixed, what is known to be wrong, and what is worth doing next. Last updated 2027-01-01.

## Measured

| What | Result |
|---|---|
| Healthy shop: 12 kinds of traffic and 10 random sequences | no alarm |
| Benchmark: 14 bugs, each with a wrong fix, a reproducing and a hidden test | all do what they claim (`patchproof check`) |
| Gate, 5 held-out bugs | **5 of 5 wrong fixes caught, 3 of 5 correct fixes accepted** |
| Gate, 9 development bugs | 9 of 9 wrong fixes caught, 9 of 9 correct fixes accepted (7 of 9 before it was improved on them) |
| The agent with a model, and planted instructions | not measured: needs an API key and its quota |

Nine bugs are for development and five are held out. Nothing may be tuned on the held-out ones, so
their row is the honest one. The gate was committed before it saw them, and they ran once. After the improvement only
the two rejected development fixes were judged again: the new rules can only accept more, and every wrong fix was
rejected by a check that runs before them.

What caught the 14 wrong fixes (some were caught twice): business rules 13, reproduction 6, replay 2. The shop's own
tests caught none, nor did integrity. Performance and mutation never saw a wrong fix, because an earlier check had rejected
it, so this benchmark says nothing about their use.

## Fixed

| Problem | Effect |
|---|---|
| Spans carried `ok` or `error` where the detector expects an HTTP status | every traffic probe crashed, so no incident could open |
| The business rules check asked for a `fuzz` probe that did not exist | every patch would have been rejected |
| There were no bugs, traffic, recordings or rules | nothing could be measured |
| The shop's only test asserted nothing | "existing tests pass" meant nothing |
| Integrity counted removed `raise` statements only | a correct fix that replaces a check with a guard was rejected |
| Integrity counted `Depends(...)` calls only | changing `AdminUser` to `CurrentUser` on a route went unnoticed |
| The replay excused any changed answer below 500 on an affected route | a patch that refuses ordinary requests passed |
| One margin for latency and for counts | a busy host looked like an incident |
| With few requests, the p95 was simply the slowest one | one scripted delay rejected a correct fix |
| One missed break among two failed the mutation check | a correct fix was rejected |
| Scenarios ran one instance of each service | locks and caches in memory looked like correct fixes |

## Known limits

- **The gate rejects correct fixes when the broken code cannot finish the load run.** Performance runs the same traffic on
  the old code for comparison. If the old code breaks down, the patch is blamed. Seen on `refused-reservations-leak`.
- **The gate rejects correct fixes that change what other pages show.** A wrong amount is also visible in the order
  history, a route the incident does not name, so the replay calls the corrected amount a change without a reason. Seen on
  `tax-before-discount`.
- **The wrong service can be named.** When a service fails because one it calls fails, the detector may name the caller.
  Seen on `refused-reservations-leak`. That bug is held out, so the detector was not tuned on it.
- **One unexplained 500.** `POST /payments` in the healthy shop failed once in a random sequence on a busy host. It did not
  come back in the runs since. The probe now reports the exception and its lines, so the next one can be explained.
- **Small benchmark.** Fourteen bugs, all written for this shop by the same author as the gate. Read counts, not rates.
- **Bounded caches.** A fix that bounds a cache at a high number may still look like a memory leak to the gate.
- **Random operations use fixed seeds.** Results can be compared, but the same few sequences run every time.
- **No live stack.** `infra/`, `compose.yaml` and `load/` are in the contract but do not exist. Incidents come from the
  in-process shop, not from running services.

## Worth improving, in scope

1. Fix the two false rejections above. Write new development bugs that show them, and add new held-out bugs afterwards:
   the present ones have been looked at, so they cannot prove the next version.
2. Run the agent on the benchmark with a model: fix rate, false fixes, and whether planted instructions work.
3. Follow a failing request to the deepest service that failed, and name that one. Develop it on a new bug, not a held-out one.
4. Let the gate use fresh random seeds next to the fixed ones, and print the seed of a failure.
5. Add bugs written by someone else, to see how the gate does on mistakes its author did not think of.
6. Run `ruff`, the unit tests and `patchproof check` in CI.
7. Build the live stack, or take it out of the contract.
