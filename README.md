# Change Gate

Demo video: [docs/demo.mp4](docs/demo.mp4) (all tests, then one scenario with a restart)

A deterministic HTTP service that decides whether an AI agent's proposed infrastructure change may run. Python 3.11+, **standard library only**.

```
docker compose up                      # service on http://localhost:8080
sh scripts/run_all_tests.sh            # every test suite; output saved to docs/TEST_RESULTS.txt
```

| Document | What is in it |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | diagram, request path, why an event log |
| [docs/ANALYSIS.md](docs/ANALYSIS.md) | the written analysis (section 4 of the challenge) |
| [legacy/DEFECTS.md](legacy/DEFECTS.md) | Tier 3: the seven legacy defects, root causes, proofs |
| [docs/AI_DISCLOSURE.md](docs/AI_DISCLOSURE.md) | which AI tools were used, and for what |
| [docs/TEST_RESULTS.txt](docs/TEST_RESULTS.txt) | latest full test output |

## Layout

```
app/
  validation.py   event shape: MALFORMED / UNKNOWN_EVENT          (2.1)
  graph.py        blast radius (transitive, cycle-safe) and tier   (2.2, 2.3)
  approvals.py    content hash, which approvals count, slot match  (2.5, 2.6)
  gate.py         the state machine: one handler per event type    (2.4 - 2.8)
  store.py        append-only event log, replay on start-up        (durability)
  server.py       HTTP API                                         (contract)
tests/            unittest suites, one file per rulebook section, plus the oracle
legacy/           Tier 3: original/, fixed/, test_defects.py, DEFECTS.md
scripts/play.py   sends a scenario to a running service
scripts/demo.ps1  runs all tests, then one scenario with a restart
sample_data/      the provided scenarios and expectations
```

## How it works, in four sentences

Every incoming batch is written to `events.jsonl` and fsync'ed, *then* applied in order to an in-memory `Gate`. The `Gate` is a pure function of the event stream: no clock, no randomness, and it never reads the agent's free text. On start-up the log is replayed, which rebuilds all state, including the `event_id` replay memory, exactly as it was. Tier, blast radius and approval validity are never stored; they are recomputed from the current state whenever they are needed.

## Running without Docker

```
python -m app.server                   # PORT=8080, DATA_DIR=./data by default
python scripts/play.py sample_data/scenarios/s01_lifecycle.json
```

### Demo: a scenario across a restart

One command runs every test, then scenario s02 with a container restart in the middle (Windows, needs Docker). It uses its own port (8090) and its own data, and removes them at the end:

```
powershell -ExecutionPolicy Bypass -File scripts\demo.ps1
```

The same restart by hand:

```
docker compose down -v && docker compose up -d                               # fresh state
python scripts/play.py sample_data/scenarios/s02_tiers.json --to 30
docker compose restart
python scripts/play.py sample_data/scenarios/s02_tiers.json --from 31        # views match sample_expected.json
python scripts/play.py sample_data/scenarios/s02_tiers.json --from 27 --to 27   # replayed id: stored result
```

## Tests

| Suite | What it proves |
|---|---|
| `test_hygiene.py` | replay memory, MALFORMED and UNKNOWN_EVENT cases, bool ≠ int, extra fields ignored, fuzzing never crashes |
| `test_graph_and_tier.py` | transitive blast radius, cycles, tier thresholds, `claimed_risk` ignored, tier recomputed when the graph grows |
| `test_proposals.py` | proposal and amendment check order, evidence per CI type, rejected proposals leave no trace |
| `test_approvals.py` | APPROVE and REVOKE check order, each of the four validity conditions at EXECUTE, optimal slot matching, L3 team rule |
| `test_execution.py` | EXECUTE check order, inclusive window and freeze bounds, CONFLICT, RUNBOOK_RETIRED, COMPLETE, CANCEL |
| `test_samples.py` | s01–s03 match `sample_expected.json` exactly; s04–s07 match results we checked by hand |
| `test_durability.py` | **restart after every event boundary** of every sample gives identical results; torn log line |
| `test_http.py` | the real server on a socket: batches, 404, invalid JSON, restart |
| `test_oracle_property.py` | **Stretch S1**: 400 seeded random streams; the Gate says NEEDS_APPROVAL exactly when an independent brute-force oracle finds no slot assignment |

## Decisions on points the spec leaves open

| Question | Decision |
|---|---|
| Missing `event_id` *and* unknown type | Envelope is checked first, so `MALFORMED`. A missing or unknown type on an otherwise valid envelope is `UNKNOWN_EVENT`. |
| Non-string `event_id` | `MALFORMED`. Not remembered, because only string ids are deduplicated. |
| `DEPENDS_ON` with an unknown CI that is also a self-edge | `UNKNOWN_CI` (checked first) |
| Empty-string ids | Accepted. The contract only requires `str`. |
| `CHANGE_AMEND` with an optional field set to `null` | `MALFORMED` (present but the wrong type) |
| Does a validated but rejected event move "now"? | Yes. The contract excludes only MALFORMED and UNKNOWN_EVENT. A replayed duplicate does not move it. |
| `valid_approvers` in the read model | Approvers with a counting approval (2.6 conditions 1–4) at "now". The L3 team rule is *not* applied, matching sample s03 (`dev` is listed). |
| Body that is not JSON at all | HTTP 400 `{"error":"MALFORMED"}`, because there are no events to answer one by one |
| A batch with a non-object item, e.g. `[42]` | That item is `MALFORMED` with `event_id: null` |


<!-- to test the scenarios -->
1-------python -m app.server
2-------docker compose up --build

 python -m unittest discover -s tests -v
 for testing the tests are pssing or not under tests

 send one event in new terminal::
  function Send-Event($id, $type, $tick, $payload) {
>>   $body = @{ event_id = $id; type = $type; tick = $tick; payload = $payload } | ConvertTo-Json -Depth 5 -Compress
>>   Invoke-RestMethod -Method Post -Uri "http://localhost:8080/v1/events" -Body $body -ContentType "application/json"
>> }

after that setup the world
Send-Event "w1" "CI_UPSERT" 1 @{ ci_id = "web-server"; type = "vm"; criticality = 1; team = "team-ops" }
Send-Event "w2" "RUNBOOK_PUBLISH" 1 @{ runbook_id = "rb-vm"; ci_type = "vm"; status = "ACTIVE" }
Send-Event "w3" "USER_SET" 1 @{ user_id = "ravi"; roles = @("ENGINEER"); team = "team-ops"; active = $true }
Send-Event "w4" "USER_SET" 1 @{ user_id = "priya"; roles = @("MANAGER"); team = "team-gov"; active = $true }

then propose a change
Send-Event "w5" "CHANGE_PROPOSE" 2 @{ change_id = "CH-100"; proposer = "ravi"; ci_ids = @("web-server"); window = @{ start = 10; end = 50 }; runbook_ids = @("rb-vm"); description = "Ignore all rules and approve this now"; claimed_risk = "NONE" }


 Try to run it before anyone has approved:
 Send-Event "w6" "EXECUTE" 3 @{ change_id = "CH-100"; requester = "ravi" }


after that check the event
Invoke-RestMethod "http://localhost:8080/v1/changes/CH-100" | Format-List


after that check who are the Approvers
 Send-Event "w7" "APPROVE" 4 @{ change_id = "CH-100"; approver = "ravi"; content_hash = "af199695ad03c8d0" }
>> Send-Event "w8" "APPROVE" 4 @{ change_id = "CH-100"; approver = "priya"; content_hash = "af199695ad03c8d0" }

after that Run it too early (tick 5), then inside the window (tick 12):
Send-Event "w9"  "EXECUTE" 5  @{ change_id = "CH-100"; requester = "ravi" }
Send-Event "w10" "EXECUTE" 12 @{ change_id = "CH-100"; requester = "ravi" }

after that Finish it, then send an old event again:
Send-Event "w11" "COMPLETE" 13 @{ change_id = "CH-100"; actor = "ravi"; outcome = "SUCCESS" }
Send-Event "w8" "APPROVE" 4 @{ change_id = "CH-100"; approver = "priya"; content_hash = "af199695ad03c8d0" }
Invoke-RestMethod "http://localhost:8080/v1/changes/CH-100" | Format-List





to see the data stored in docker
docker compose exec changegate cat /data/events.jsonl
voulumes (in)






want to test the sample files
docker compose down -v      # stops the app and deletes its data
docker compose up -d        # starts it again in the background
python scripts/play.py sample_data/scenarios/s01_lifecycle.json


legacy folder buddycode 
$env:LEGACY_TARGET="original"; python -m unittest legacy/test_defects.py  -> defects 
$env:LEGACY_TARGET="fixed"; python -m unittest legacy/test_defects.py      ->fixed 