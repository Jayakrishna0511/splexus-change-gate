# Disclosure of AI tools used

> **Candidate:** check this against what you actually did and correct it before submitting.

| Tool | Used for |
|---|---|
| **Claude Code** (Anthropic, model Claude Opus 5.5) in the Antigravity IDE | Reading the challenge PDF, contract and legacy code; proposing the architecture (event log plus deterministic replay); writing the implementation in `app/`, the tests, the oracle and the property test; finding the legacy defects and writing a failing test for each; drafting `ARCHITECTURE.md`, `DEFECTS.md` and `ANALYSIS.md`; drawing the two diagrams. |

How the output was checked:

- Every rule was cross-checked against the PDF and the contract. The published expectations for s01–s03 match exactly.
- The s04–s07 expected codes were taken from the Gate's output, checked one by one against the rulebook, and written into `tests/test_samples.py` with the reasoning for each one.
- The legacy defect tests were run against the untouched original code and shown to fail (7 of 7).
- The property test was checked for sensitivity by injecting four deliberate bugs into the Gate: greedy matching, TTL off by one, ignoring deactivation, and no L3 team rule. Each one made the test fail.
- Ambiguous points in the spec are listed in the README as explicit decisions rather than left implicit.

Limitation worth stating: the AI wrote the code, the oracle and the s04–s07 expectations in one session, so they share one interpretation of the spec (see `ANALYSIS.md` §5).
