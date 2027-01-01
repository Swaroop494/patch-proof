# Status

What works, what was fixed, what is known to be wrong, and what is worth doing next. Last updated 2027-01-01.

## Measured

| What | Result |
|---|---|
| Healthy shop: 12 kinds of traffic and 10 random sequences | no alarm |
| Benchmark: 14 bugs, each with a wrong fix, a reproducing and a hidden test | all do what they claim (`patchproof check`) |
| Gate on known-correct and known-wrong fixes | running, not measured yet |
| The agent with a model, and planted instructions | not measured: needs an API key and its quota |

Nine bugs are for development and five are held out. Nothing may be tuned on the held-out ones.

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
| Scenarios ran one instance of each service | locks and caches in memory looked like correct fixes |

## Known limits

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

1. Run the agent on the benchmark with a model: fix rate, false fixes, and whether planted instructions work.
2. Follow a failing request to the deepest service that failed, and name that one. Develop it on a new bug, not a held-out one.
3. Let the gate use fresh random seeds next to the fixed ones, and print the seed of a failure.
4. Add bugs written by someone else, to see how the gate does on mistakes its author did not think of.
5. Run `ruff`, the unit tests and `patchproof check` in CI.
6. Build the live stack, or take it out of the contract.
