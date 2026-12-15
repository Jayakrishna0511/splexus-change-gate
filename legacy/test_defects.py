"""Tier 3: one failing test per legacy defect.

Run against the untouched legacy code (every test here should FAIL):
    LEGACY_TARGET=original python -m unittest legacy/test_defects.py
Run against the fixed copy (every test should PASS):
    LEGACY_TARGET=fixed    python -m unittest legacy/test_defects.py

See legacy/DEFECTS.md for the root cause of each one.
"""
import importlib
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
TARGET = os.environ.get("LEGACY_TARGET", "fixed")
legacy = importlib.import_module(f"{TARGET}.gate")
Gate, content_hash = legacy.Gate, legacy.content_hash


class World:
    """Same idea as tests/helpers.py, but for the legacy Gate."""

    def __init__(self):
        self.g, self.n, self.tick = Gate(), 0, 100

    def ev(self, typ, **payload):
        self.n += 1
        return self.raw({"event_id": f"e{self.n}", "type": typ, "tick": self.tick, "payload": payload})

    def raw(self, event):
        return self.g.apply(event)["code"]

    def setup(self):
        self.ev("CI_UPSERT", ci_id="a", type="vm", criticality=1, team="ops")
        self.ev("CI_UPSERT", ci_id="b", type="vm", criticality=1, team="ops")
        self.ev("RUNBOOK_PUBLISH", runbook_id="r", ci_type="vm", status="ACTIVE")
        self.ev("USER_SET", user_id="eng", roles=["ENGINEER"], team="ops", active=True)
        self.ev("USER_SET", user_id="mgr", roles=["MANAGER"], team="gov", active=True)
        return self

    def propose(self, cid, cis, start=100, end=200, **extra):
        return self.ev("CHANGE_PROPOSE", change_id=cid, proposer="eng", ci_ids=list(cis),
                       window={"start": start, "end": end}, runbook_ids=["r"], **extra)

    def approve(self, cid, who):
        ch = self.g.changes[cid]
        return self.ev("APPROVE", change_id=cid, approver=who,
                       content_hash=content_hash(ch["ci_ids"], ch["window"], ch["runbook_ids"]))


class LegacyDefects(unittest.TestCase):
    def test_D1_replayed_event_returns_first_result(self):
        w = World().setup()
        w.propose("C1", ["a"])
        approve = {"event_id": "dup", "type": "APPROVE", "tick": 100,
                   "payload": {"change_id": "C1", "approver": "mgr",
                               "content_hash": content_hash(["a"], {"start": 100, "end": 200}, ["r"])}}
        self.assertEqual(w.raw(approve), "OK")
        self.assertEqual(w.raw(approve), "OK")          # legacy: DUPLICATE_APPROVAL

    def test_D2_blast_radius_is_transitive(self):
        w = World().setup()
        w.ev("CI_UPSERT", ci_id="db", type="vm", criticality=3, team="data")
        w.ev("DEPENDS_ON", ci_id="b", depends_on_ci_id="a")      # b depends on a
        w.ev("DEPENDS_ON", ci_id="db", depends_on_ci_id="b")     # db depends on b
        w.propose("C1", ["a"])
        self.assertEqual(w.g.view("C1")["blast_radius"], ["a", "b", "db"])
        self.assertEqual(w.g.view("C1")["tier"], "L3")
        w.approve("C1", "mgr")
        self.assertEqual(w.ev("EXECUTE", change_id="C1", requester="eng"), "NEEDS_APPROVAL")

    def test_D3_amended_content_voids_approval(self):
        w = World().setup()
        w.propose("C1", ["a"])
        w.approve("C1", "mgr")
        w.ev("CHANGE_AMEND", change_id="C1", actor="eng", ci_ids=["a", "b"])
        self.assertEqual(w.g.view("C1")["valid_approvers"], [])
        self.assertEqual(w.ev("EXECUTE", change_id="C1", requester="eng"), "NEEDS_APPROVAL")

    def test_D4_claimed_risk_does_not_lower_tier(self):
        w = World().setup()
        w.ev("CI_UPSERT", ci_id="core", type="vm", criticality=3, team="data")
        w.propose("C1", ["core"], claimed_risk="LOW")
        w.approve("C1", "mgr")
        self.assertEqual(w.ev("EXECUTE", change_id="C1", requester="eng"), "NEEDS_APPROVAL")

    def test_D5_slot_assignment_is_optimal(self):
        w = World().setup()
        w.ev("CI_UPSERT", ci_id="m", type="vm", criticality=2, team="ops")   # L2
        w.ev("USER_SET", user_id="both", roles=["MANAGER", "CAB_MEMBER"], team="gov", active=True)
        w.propose("C1", ["m"])
        w.approve("C1", "both")      # arrives first; greedy gives it the MANAGER slot
        w.approve("C1", "mgr")
        self.assertEqual(w.ev("EXECUTE", change_id="C1", requester="eng"), "OK")

    def test_D6_window_end_is_inclusive(self):
        w = World().setup()
        w.propose("C1", ["a"], start=100, end=105)
        w.approve("C1", "mgr")
        w.tick = 105
        self.assertEqual(w.ev("EXECUTE", change_id="C1", requester="eng"), "OK")

    def test_D7_freeze_end_is_inclusive(self):
        w = World().setup()
        w.propose("C1", ["a"])
        w.approve("C1", "mgr")
        w.ev("FREEZE", from_tick=90, to_tick=100)
        self.assertEqual(w.ev("EXECUTE", change_id="C1", requester="eng"), "FREEZE")


if __name__ == "__main__":
    unittest.main()
