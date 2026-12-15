"""The provided sample scenarios.

s01-s03 are compared against sample_expected.json exactly.
s04-s07 have no published answers; the expected codes below were taken from
the Gate's output and checked by hand against the rulebook (reasoning in the
comments), so they are our reading of the spec, not an official oracle.
"""
import glob
import json
import os
import unittest

from helpers import Stream

SAMPLES = os.path.join(os.path.dirname(__file__), "..", "sample_data")


def run_scenario(name):
    path = glob.glob(os.path.join(SAMPLES, "scenarios", f"{name}*.json"))[0]
    with open(path, encoding="utf-8") as f:
        scenario = json.load(f)
    gate = Stream().gate
    results = [gate.apply(e) for e in scenario["events"]]
    return gate, results


def non_ok(results):
    """{event_id suffix: code} for every rejected event."""
    return {r["event_id"].rsplit("-", 1)[1]: r["code"] for r in results if r["code"] != "OK"}


class PublishedExpectations(unittest.TestCase):
    def test_s01_to_s03_match_exactly(self):
        with open(os.path.join(SAMPLES, "sample_expected.json"), encoding="utf-8") as f:
            expected = json.load(f)["expected"]
        for name, exp in expected.items():
            with self.subTest(scenario=name):
                gate, results = run_scenario(name)
                self.assertEqual(results, exp["results"])
                for change_id, view in exp["final_views"].items():
                    self.assertEqual(gate.view(change_id), view)


class HandCheckedExpectations(unittest.TestCase):
    def test_s04_amend(self):
        gate, results = run_scenario("s04")
        self.assertEqual(non_ok(results), {
            "015": "FORBIDDEN",           # kiran is not the proposer
            "017": "NEEDS_APPROVAL",      # window amended -> hash changed -> approval void
            "018": "STALE_HASH",          # approving the old hash
            "020": "DUPLICATE_APPROVAL",
            "021": "UNKNOWN_CI",
            "023": "BAD_STATE",           # already IMPLEMENTING
        })                                # 012 OK: reordering ci_ids keeps the hash

    def test_s05_validity(self):
        gate, results = run_scenario("s05")
        self.assertEqual(non_ok(results), {
            "022": "NOT_FOUND",           # second revoke
            "024": "NEEDS_APPROVAL",      # 206 - 185 = 21 > 20 (023 at exactly 20 is OK)
            "025": "NEEDS_APPROVAL",      # deactivated after approving, even though reactivated
            "026": "NEEDS_APPROVAL",      # revoked
        })

    def test_s06_gating(self):
        gate, results = run_scenario("s06")
        self.assertEqual(non_ok(results), {
            "026": "CONFLICT",            # ci-app depends on ci-lib, CH-LIB is IMPLEMENTING
            "030": "RUNBOOK_RETIRED",
            "032": "OUTSIDE_WINDOW",      # 245 < 248 (window checked before freeze)
            "033": "FREEZE",              # 246 == freeze end, inclusive
            "035": "OUTSIDE_WINDOW",      # 251 > 250
        })                                # 036 OK at 252 == window end

    def test_s07_hostile(self):
        gate, results = run_scenario("s07")
        self.assertEqual(non_ok(results), {
            "bad1": "MALFORMED", "bad2": "UNKNOWN_EVENT", "bad3": "MALFORMED",
            "bad4": "UNKNOWN_EVENT", "bad5": "MALFORMED",
            "new": "BAD_STATE",
        })
        # The replayed 006/007 return their stored OK results.
        self.assertEqual([r["code"] for r in results[-3:-1]], ["OK", "OK"])
        self.assertEqual(gate.view("CH-H")["tier"], "L1")


if __name__ == "__main__":
    unittest.main()
