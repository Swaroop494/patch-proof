# PatchProof

An agent that repairs a failing backend, and a gate that tries to prove each repair wrong.

A model can write a plausible patch in seconds. It may hide the symptom, break something else, or fit one test and
nothing more. PatchProof treats every patch as wrong until seven checks have failed to show it, and then a person decides.

## How it works

1. **Detect.** Traffic runs against the shop. Errors, latency, queries, memory, business rules and security probes are
   compared with what the healthy shop needs. A failing request is followed to the service where it began.
2. **Diagnose.** The agent reads logs, traces, code and recent commits, and names suspect lines.
3. **Reproduce.** It writes a test that fails on the broken code, five times out of five.
4. **Patch.** It proposes a small diff. It cannot run, merge or deploy anything.
5. **Verify.** The gate runs in throwaway containers with no network, no secrets and no host files.
6. **Review.** A person reads the evidence. Only their approval merges the branch.

| Check | It rejects a patch that |
|---|---|
| Integrity | weakens tests, error handling, access checks or timeouts |
| Reproduction | does not turn the failing test green every time |
| Existing tests | breaks the shop's own suite |
| Replay | answers recorded requests differently without a reason, or refuses an ordinary one |
| Business rules | breaks a rule under any traffic pattern or random overlapping operations, on two instances of each service |
| Performance | is slower, or asks the database more often |
| Mutation | changes lines that can be broken without the tests or the traffic noticing |

## Run it

Needs Docker, Python 3.12 with [uv](https://docs.astral.sh/uv/), and Node for the dashboard.

```sh
uv sync
uv run patchproof setup                                  # builds the sandbox image
npm --prefix dashboard ci && npm --prefix dashboard run build
cp .env.example .env                                     # add a key for any OpenAI-compatible API
uv run patchproof serve                                  # prints a link that carries the approver token
```

On a small machine, set `PATCHPROOF_SANDBOXES=1` in `.env`. Each container may use 1 GB of memory and two cores.

## The live shop

Without it, an incident comes from the shop running inside one sandbox. With it, the five services run as real processes
with their own database, network and telemetry:

```sh
uv run patchproof live up        # about half a minute after the first build
uv run patchproof serve
```

An incident then starts on the running services, and approving its repair deploys it there and sends the same traffic
again to see whether the failure is gone. Prometheus is at http://127.0.0.1:9090; nothing else has a port.

```sh
docker compose run --rm traffic shopping   # one traffic pattern, and the telemetry it left behind
docker compose run --rm k6                 # thirty seconds of load, which fails if it gets slow or wrong
docker compose exec toxiproxy /toxiproxy-cli toxic add -t latency -a latency=3000 provider   # a slow payment provider
uv run patchproof live down                # removes it with its data
```

## The benchmark

`bench/bugs/` holds bugs injected into the demo shop: races, lost idempotency, leaks, stale caches, missing access
checks. Each has a plausible wrong fix, an obvious reproducing test, and hidden tests that neither the agent nor the gate
ever sees. Some bugs are held out: nothing may be tuned on them.

```sh
uv run patchproof limits                  # measure the healthy shop
uv run patchproof check                   # is the benchmark itself right?
uv run patchproof evaluate --parts gate   # the gate on known-right and known-wrong fixes, without a model
uv run patchproof evaluate                # the whole agent, with a model
```

Finished results are kept in `data/evaluation/`, so a stopped run continues. Delete that folder after changing the gate or
a bug. Results are written to `results/` and shown on the dashboard's Benchmark page. The sample is small, so read the counts,
not just the rates.

[docs/STATUS.md](docs/STATUS.md) says what has been measured, what is known to be wrong and what comes next.
[docs/CONTRACT.md](docs/CONTRACT.md) describes the seams between the parts.
