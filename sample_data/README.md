# Sample scenarios

Each file in `scenarios/` is `{"name", "events": [...]}`. Send the events, in order, to `POST /v1/events` (fresh service state per scenario) and compare. `sample_expected.json` gives the expected per-event result codes and the final read model for s01 to s03. s04 to s07 have no expected values here. The evaluation harness uses different scenarios, more of them, and restarts your service between batches.
