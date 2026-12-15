"""2.4 proposals, evidence and amendments."""
import unittest

from helpers import basic_world


class ProposeTests(unittest.TestCase):
    def setUp(self):
        self.s = basic_world()

    def test_happy_path(self):
        self.assertEqual(self.s.propose("C1", ["a", "b", "a"]), "OK")
        self.assertEqual(self.s.gate.changes["C1"].ci_ids, {"a", "b"})   # sets

    def test_check_order(self):
        s = self.s
        # Everything wrong: role is checked first.
        self.assertEqual(s.propose("C1", ["zzz"], runbook_ids=[], proposer="mgr"), "FORBIDDEN_ROLE")
        s.propose("C1", ["a"])
        self.assertEqual(s.propose("C1", ["zzz"]), "DUPLICATE_CHANGE")
        self.assertEqual(s.propose("C2", ["zzz"], start=300, end=200), "UNKNOWN_CI")
        self.assertEqual(s.propose("C2", ["a"], start=300, end=200, runbook_ids=[]), "BAD_WINDOW")
        self.assertEqual(s.propose("C2", ["a"], runbook_ids=[]), "NO_EVIDENCE")

    def test_proposer_must_be_active_engineer(self):
        self.s.user("gone", "ENGINEER", active=False)
        self.assertEqual(self.s.propose("C1", ["a"], proposer="gone"), "FORBIDDEN_ROLE")
        self.assertEqual(self.s.propose("C1", ["a"], proposer="nobody"), "FORBIDDEN_ROLE")

    def test_empty_ci_ids_is_unknown_ci(self):
        self.assertEqual(self.s.propose("C1", []), "UNKNOWN_CI")

    def test_window(self):
        s = self.s.at(150)
        self.assertEqual(s.propose("C1", ["a"], start=100, end=149), "BAD_WINDOW")   # ends in the past
        self.assertEqual(s.propose("C1", ["a"], start=100, end=150), "OK")          # end == tick is fine
        self.assertEqual(s.propose("C2", ["a"], start=160, end=160), "OK")          # start == end is fine

    def test_evidence_needs_active_runbook_per_ci_type(self):
        s = self.s
        s.ci("d", type="db")
        s.runbook("rb-db-old", ci_type="db", status="RETIRED")
        self.assertEqual(s.propose("C1", ["a", "d"], runbook_ids=["rb-vm"]), "NO_EVIDENCE")
        self.assertEqual(s.propose("C1", ["a", "d"], runbook_ids=["rb-vm", "rb-db-old"]), "NO_EVIDENCE")
        self.assertEqual(s.propose("C1", ["a", "d"], runbook_ids=["rb-vm", "missing"]), "NO_EVIDENCE")
        s.runbook("rb-db", ci_type="db")
        self.assertEqual(s.propose("C1", ["a", "d"], runbook_ids=["rb-vm", "rb-db"]), "OK")

    def test_rejected_proposal_leaves_no_trace(self):
        self.assertEqual(self.s.propose("C1", ["a"], runbook_ids=[]), "NO_EVIDENCE")
        self.assertNotIn("C1", self.s.gate.changes)
        self.assertEqual(self.s.propose("C1", ["a"]), "OK")

    def test_proposer_team_is_frozen_at_proposal_time(self):
        self.s.propose("C1", ["a"])
        self.s.user("eng", "ENGINEER", team="elsewhere")
        self.assertEqual(self.s.gate.changes["C1"].proposer_team, "ops")


class AmendTests(unittest.TestCase):
    def setUp(self):
        self.s = basic_world()
        self.s.propose("C1", ["a"])

    def amend(self, actor="eng", change_id="C1", **fields):
        return self.s.send("CHANGE_AMEND", change_id=change_id, actor=actor, **fields)

    def test_check_order(self):
        self.assertEqual(self.amend(change_id="nope", actor="mgr", ci_ids=["zzz"]), "UNKNOWN_CHANGE")
        self.assertEqual(self.amend(actor="mgr", ci_ids=["zzz"]), "FORBIDDEN")
        self.assertEqual(self.amend(ci_ids=["zzz"]), "UNKNOWN_CI")
        self.assertEqual(self.amend(window={"start": 5, "end": 1}), "BAD_WINDOW")
        self.assertEqual(self.amend(runbook_ids=[]), "NO_EVIDENCE")
        self.s.send("CANCEL", change_id="C1", actor="eng")
        self.assertEqual(self.amend(actor="mgr", ci_ids=["zzz"]), "BAD_STATE")

    def test_absent_fields_are_unchanged(self):
        before = self.s.gate.changes["C1"]
        self.assertEqual(self.amend(ci_ids=["b"]), "OK")
        self.assertEqual(before.ci_ids, {"b"})
        self.assertEqual(before.window, {"start": 100, "end": 200})
        self.assertEqual(before.runbook_ids, {"rb-vm"})

    def test_failed_amend_changes_nothing(self):
        old_hash = self.s.gate.changes["C1"].content_hash
        self.assertEqual(self.amend(ci_ids=["b"], runbook_ids=[]), "NO_EVIDENCE")
        self.assertEqual(self.s.gate.changes["C1"].content_hash, old_hash)


if __name__ == "__main__":
    unittest.main()
