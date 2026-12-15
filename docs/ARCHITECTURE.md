# Architecture

![Architecture: events are saved to the log, then applied to the rulebook](architecture.svg)

The numbers 1 to 5 show the path of one request. The dashed line runs only at start-up.

## How a change is decided

![Life of a change and the eight EXECUTE checks in order](execute-decision.svg)

## The one idea that holds it together

The Gate is a **pure function of the event stream**. It has no clock, no randomness and no I/O, and it never reads the agent's free text.
That gives three properties for free:

1. **Durability.** Persisting the raw input is enough. On start-up the log is replayed into a fresh `Gate`, which rebuilds every change, user and approval, the `now` tick and the `event_id` replay memory exactly as they were. There is no second copy of the state to drift out of sync.
2. **Idempotency across restarts.** Replay memory is part of the state, so it survives a restart too.
3. **Testability.** Every rule can be tested in memory with no HTTP, and `test_durability.py` proves that a restart after *any* event boundary gives the same results as no restart.

## Request path

1. `server.py` parses the JSON body. A single object is wrapped into a one-element batch.
2. `GateService.submit` takes the lock, **writes the batch to the log and fsyncs** (write-ahead), then applies the events strictly in array order.
3. `Gate.apply` for each event:
   1. A string `event_id` seen before returns the stored result, with no side effects.
   2. `validate()` returns `MALFORMED` or `UNKNOWN_EVENT`. Only a valid event moves `now`.
   3. The handler runs every check in the rulebook's order and returns the first failing code. **It changes state only after all checks pass**, so any non-OK result leaves the state untouched.
4. The response is sent only after the log write succeeded.

A crash in the middle of a write leaves at most one torn last line. That batch was never acknowledged, so the next start-up cuts it off.

## Modules

| File | Responsibility | Rulebook |
|---|---|---|
| `app/validation.py` | shape of envelopes and payloads | 2.1, contract |
| `app/graph.py` | blast radius (BFS, cycle-safe), tier | 2.2, 2.3 |
| `app/approvals.py` | content hash, which approvals count, optimal slot assignment | 2.5, 2.6 |
| `app/gate.py` | state, handlers, check order, read model | 2.4, 2.5, 2.7, 2.8 |
| `app/store.py` | event log, replay on start-up, locking | durability |
| `app/server.py` | HTTP | contract |

## What is recomputed vs. stored

| Stored (only facts that happened) | Recomputed on every use (never cached) |
|---|---|
| CIs, edges, runbooks, users, freezes | blast radius, tier |
| change content, state, executor, proposer's team at proposal time | content hash |
| each approval with a snapshot of the approver's roles and team, its tick and its stream position | whether an approval counts (hash, TTL, deactivation) and the slot assignment |
| stream positions of every active → inactive transition | |

Approvals are judged at the moment of EXECUTE, from stored facts, so an amendment, an expiry or a deactivation can never be "missed".

## Known limits of this design

- Start-up time grows linearly with the length of history. There are no snapshots or compaction, because correctness came first. Snapshotting is the stretch option S2, which I did not choose.
- A single process with a single lock, so throughput is bounded by one core and one fsync per batch.
- `EXECUTE` recomputes the blast radius of every `IMPLEMENTING` change. That is fine at this scale but grows as O(changes × graph size).
