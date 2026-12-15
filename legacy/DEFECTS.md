# Tier 3: defects in `changegate-legacy`

| Folder | Contents |
|---|---|
| `original/` | the legacy code, copied byte for byte |
| `fixed/` | the same code with the minimal fixes, each marked `# FIX Dn` |
| `test_defects.py` | one test per defect: **fails on `original`, passes on `fixed`** |
| `test_original_suite.py` | the legacy team's own tests, run against `fixed` (still green) |

```
LEGACY_TARGET=original python -m unittest legacy/test_defects.py   # 7 failures
LEGACY_TARGET=fixed    python -m unittest legacy/test_defects.py   # OK
```

The legacy tests passed because each of them covers only the happy path of a single rule. None of them uses a dependency chain longer than one hop, an amendment, a replayed `event_id`, an approver with two roles, or a tick exactly on a boundary.

## The defects

The ops report mentions four symptoms. The **Symptom** column shows which one each defect explains.

| # | Symptom | Where | Root cause | Fix |
|---|---|---|---|---|
| D1 | replayed event gave a different answer | `Gate.apply` | Results are written to `self.seen`, but `self.seen` is **never read**. A replay is processed again: a second APPROVE returns `DUPLICATE_APPROVAL` and a second EXECUTE returns `BAD_STATE`, and a replay also increments the stream counter `n`. | Look up `event_id` in `seen` first and return the stored result untouched. |
| D2 | allowed when it should be blocked | `Gate.blast` | The blast radius adds only **direct** dependents (one loop over `ci_ids`, no traversal). A criticality-3 CI two hops away is missed, so the tier comes out too low and fewer approvers are required. `CONFLICT` misses transitive overlaps for the same reason. | Graph traversal with a `seen` set, which also handles cycles. |
| D3 | approval "survived" an edit | `Gate.valid_approvals` | The function computes the current hash `h` and **never compares it** to each approval's hash. An approval of the old content still counts after `CHANGE_AMEND`, both at EXECUTE and in `valid_approvers`. | Skip approvals whose `hash != h`. |
| D4 | allowed when it should be blocked | `Gate.satisfied` | When the agent's `claimed_risk` is `LOW`/`NONE`/`TRIVIAL`/`MINOR`, the tier is forced to `L1`. This breaks the core rule that the agent's own opinion never decides anything: one manager can approve a criticality-3 change. | Delete the override. The tier comes only from the graph. |
| D5 | blocked when it should run | `Gate.satisfied` | Slots are filled **greedily in arrival order**. An augmenting-path matcher (`aug`) is defined but never called. With `{MANAGER, CAB_MEMBER}` arriving first and `{MANAGER}` second, the first approver takes the MANAGER slot and the CAB slot stays empty, although a valid assignment exists. Sample s03 event 013 hits this. | Call `aug` for each approver (Kuhn's algorithm). |
| D6 | blocked when it should run | `Gate._execute` | The window check uses `tick < end`, but the rulebook says `window.start <= tick <= window.end`. | `<=` |
| D7 | allowed when it should be blocked | `Gate._execute` | The freeze check uses `from <= tick < to`, but freezes include both bounds. An EXECUTE on the last frozen tick goes through. | `<=` |

## What I checked and judged *not* to be defects

- **TTL**: `tick - a.tick > 20` is correct (an approval exactly 20 ticks old still counts).
- **Deactivation**: it is compared by stream position, not tick, which is correct because several events can share a tick. A user created inactive is correctly not counted as "deactivated".
- **One vote per approver**: the latest counting approval wins, and the L3 team filter runs afterwards on recorded teams. Both are correct.
- **Check orders** of APPROVE, EXECUTE, AMEND, COMPLETE and CANCEL match the rulebook.
- Borderline: the legacy schema rejects empty strings for some ids (`ci_id: ""` gives `MALFORMED`). The contract only says `str`, so the new implementation accepts them. I did not change this in `fixed/` because the spec doesn't clearly say it's wrong.

## Cross-check

On all seven sample scenarios, `fixed/` and the new implementation in `app/` produce identical results and read models. This is a consistency check, not independent proof: the same author fixed one and wrote the other, with the same reading of the rulebook.
