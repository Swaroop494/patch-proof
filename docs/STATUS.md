# Status

What works, what was fixed, what is known to be wrong, and what is worth doing next. Last updated 2027-01-02.

## Measured

`results/benchmark.json`, and so the Benchmark page, still shows the gate as it was on 2027-01-01:

| What | Result on 2027-01-01 |
|---|---|
| Gate, 5 held-out bugs | 5 of 5 wrong fixes caught, 3 of 5 correct fixes accepted |
| Gate, 9 development bugs | 9 of 9 wrong fixes caught, 9 of 9 correct fixes accepted (7 of 9 before it was improved on them) |

The gate, the detector and the traffic have changed since. What has been run with the new ones:

| What | Result on 2027-01-02 |
|---|---|
| Healthy shop: 12 kinds of traffic, 14 random sequences, its own tests | no alarm |
| Benchmark: 17 bugs, each with a wrong fix, a reproducing and a hidden test | all do what they claim (`patchproof check`) |
| Gate, final version, **stopped after 11 of 34 verdicts** | 6 of 6 wrong fixes caught, 5 of 5 correct fixes accepted |
| The two correct fixes it used to reject | `tax-before-discount` accepted in a full run just before the last two changes to the gate. `refused-reservations-leak` then failed performance only, and passes that check now. Neither has had a full run with the final gate |
| Service named by the detector | right for 12 of the 12 bugs looked at |
| Live shop, healthy | no alarm in 12 kinds of traffic; 30 s of load without a failure, p95 60 ms |
| Live shop, each of the 17 bugs deployed | 15 seen, all with the right service. Not seen: `listings-kept-forever` (memory) and `oversold-stock` (a race that did not happen). The sandbox takes over for those |
| The agent with a model | one run, stopped early: it found the lines, wrote a test that fails 5 times out of 5, and its first patch, a plausible wrong one, was rejected by the business rules. No rates, no planted instructions |
| Approval that deploys to the live shop | deploying and observing ran for real, the approval that starts them only in unit tests |

Two bugs moved from held out to development, because the gate was now improved on them. The other three were not tuned
on, but they have been looked at. **So no number here is proof for the new gate: that needs new held-out bugs.**

What caught the 14 wrong fixes on 2027-01-01 (some were caught twice): business rules 13, reproduction 6, replay 2. The
shop's own tests caught none, nor did integrity. Performance and mutation never saw a wrong fix, because an earlier check
had rejected it, so this benchmark says nothing about their use.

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
| Performance compared with the old code even where that crashed or broke off | a correct fix was blamed for what the broken code could not do |
| A corrected amount also changed the order history and the account's sum | the replay called that a change without a reason |
| The mutation check asked only the tests, and counted an undone docstring | correct fixes were rejected although the traffic notices the break |
| The detector named the service whose route failed most | the caller was blamed for the service it waits for |
| A service without a free database connection answered 500 | a busy host looked like a defect. Very likely the one unexplained 500 on `POST /payments`, which takes three connections per request; it never came back in over 130 random sequences, so this is not proven |
| The live stack was in the contract but did not exist | `patchproof live up` |

## Known limits

- **Small benchmark.** Seventeen bugs, all written for this shop by the same author as the gate. Read counts, not rates.
- **Bounded caches.** A fix that bounds a cache at a high number may still look like a memory leak to the gate.
- **Memory is only measured in the sandbox.** Which lines keep it cannot be seen from outside a process.
- **Equivalent breaks.** The mutation check may count a break that changes nothing. It allows for a few.
- **Time.** One verdict takes four to ten minutes of container time, so the whole gate measurement takes hours on two
  sandboxes.
- **CI has not run yet.** The workflow starts with a pull request or a push to `build/patchproof`.

## Worth doing next

1. Write new held-out bugs, best by someone else, then run `patchproof evaluate --parts gate` once. Delete
   `data/evaluation/` first, and use a machine that may be busy for a few hours.
2. Run the agent on the benchmark with a model: fix rate, false fixes, and whether planted instructions work.
3. Approve a repair while the live shop runs, and watch it go live.
