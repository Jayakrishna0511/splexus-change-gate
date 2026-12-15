"""2.5 recording approvals and 2.6 which approvals count at EXECUTE."""
import unittest

from helpers import basic_world, content_hash

from app.approvals import Approval, slots_can_be_filled


class RecordApprovalTests(unittest.TestCase):
    def setUp(self):
        self.s = basic_world()
        self.s.propose("C1", ["a"])

    def test_check_order(self):
        s = self.s
        self.assertEqual(s.approve("nope", "mgr", "x"), "UNKNOWN_CHANGE")
        self.assertEqual(s.approve("C1", "eng", "x"), "NOT_APPROVER")          # engineer only
        self.assertEqual(s.approve("C1", "ghost", "x"), "NOT_APPROVER")
        s.user("eng", "ENGINEER", "MANAGER")
        self.assertEqual(s.approve("C1", "eng", "x"), "SELF_APPROVAL")
        self.assertEqual(s.approve("C1", "mgr", "deadbeefdeadbeef"), "STALE_HASH")
        self.assertEqual(s.approve("C1", "mgr"), "OK")
        self.assertEqual(s.approve("C1", "mgr"), "DUPLICATE_APPROVAL")

    def test_inactive_approver_is_not_approver(self):
        self.s.user("mgr", "MANAGER", team="gov", active=False)
        self.assertEqual(self.s.approve("C1", "mgr"), "NOT_APPROVER")

    def test_hash_matches_contract_definition(self):
        expected = content_hash(["a"], {"start": 100, "end": 200}, ["rb-vm"])
        self.assertEqual(self.s.gate.changes["C1"].content_hash, expected)
        # Sets: order and duplicates do not change the hash.
        self.assertEqual(content_hash(["b", "a", "a"], {"start": 1, "end": 2}, ["r"]),
                         content_hash(["a", "b"], {"start": 1, "end": 2}, ["r", "r"]))

    def test_revoke(self):
        s = self.s
        self.assertEqual(s.send("APPROVAL_REVOKE", change_id="C1", approver="mgr"), "NOT_FOUND")
        s.approve("C1", "mgr")
        self.assertEqual(s.send("APPROVAL_REVOKE", change_id="C1", approver="mgr"), "OK")
        self.assertEqual(s.execute("C1"), "NEEDS_APPROVAL")
        self.assertEqual(s.approve("C1", "mgr"), "OK")                       # may approve again
        self.assertEqual(s.execute("C1"), "OK")
        self.assertEqual(s.send("APPROVAL_REVOKE", change_id="C1", approver="mgr"), "BAD_STATE")


class ValidityAtExecuteTests(unittest.TestCase):
    """The four conditions of 2.6, each judged at EXECUTE time."""

    def setUp(self):
        self.s = basic_world()
        self.s.propose("C1", ["a"])
        self.s.approve("C1", "mgr")

    def test_1_content_change_voids_approval(self):
        self.s.send("CHANGE_AMEND", change_id="C1", actor="eng", ci_ids=["a", "b"])
        self.assertEqual(self.s.execute("C1"), "NEEDS_APPROVAL")

    def test_1_amend_without_content_change_keeps_approval(self):
        self.s.send("CHANGE_AMEND", change_id="C1", actor="eng", ci_ids=["a", "a"], runbook_ids=["rb-vm"])
        self.assertEqual(self.s.execute("C1"), "OK")

    def test_1_amend_away_and_back_revives_approval(self):
        self.s.send("CHANGE_AMEND", change_id="C1", actor="eng", ci_ids=["b"])
        self.s.send("CHANGE_AMEND", change_id="C1", actor="eng", ci_ids=["a"])
        self.assertEqual(self.s.execute("C1"), "OK")

    def test_2_older_than_20_ticks_expires(self):
        self.assertEqual(self.s.at(121).execute("C1"), "NEEDS_APPROVAL")

    def test_2_exactly_20_ticks_still_counts(self):
        self.assertEqual(self.s.at(120).execute("C1"), "OK")

    def test_3_deactivation_after_approval_voids_it_even_if_reactivated(self):
        self.s.user("mgr", "MANAGER", team="gov", active=False)
        self.s.user("mgr", "MANAGER", team="gov", active=True)
        self.assertEqual(self.s.execute("C1"), "NEEDS_APPROVAL")
        self.assertEqual(self.s.approve("C1", "mgr"), "DUPLICATE_APPROVAL")  # same hash already recorded

    def test_3_deactivation_before_approval_does_not_matter(self):
        s = basic_world()
        s.user("mgr", "MANAGER", team="gov", active=False)
        s.user("mgr", "MANAGER", team="gov", active=True)
        s.propose("C1", ["a"])
        s.approve("C1", "mgr")
        self.assertEqual(s.execute("C1"), "OK")

    def test_3_setting_inactive_user_inactive_again_is_not_a_deactivation(self):
        s = basic_world()
        s.propose("C1", ["a"])
        s.user("late", "MANAGER", team="gov", active=True)
        s.approve("C1", "late")
        s.user("other", "MANAGER", active=False)      # a different, never-active user
        self.assertEqual(s.execute("C1"), "OK")

    def test_4_revoked_approval_does_not_count(self):
        self.s.send("APPROVAL_REVOKE", change_id="C1", approver="mgr")
        self.assertEqual(self.s.execute("C1"), "NEEDS_APPROVAL")

    def test_roles_are_those_recorded_at_approval_time(self):
        self.s.user("mgr", "CAB_MEMBER", team="gov")       # lost MANAGER, still active
        self.assertEqual(self.s.execute("C1"), "OK")

    def test_read_model_valid_approvers(self):
        s = self.s
        self.assertEqual(s.gate.view("C1")["valid_approvers"], ["mgr"])
        s.at(121).send("FREEZE", from_tick=1, to_tick=1)    # moves "now" past the TTL
        self.assertEqual(s.gate.view("C1")["valid_approvers"], [])


class SlotAssignmentTests(unittest.TestCase):
    def vote(self, who, *roles, team="gov"):
        return Approval(who, "h", 0, 0, frozenset(roles), team)

    def test_optimal_regardless_of_arrival_order(self):
        # Greedy would give the MANAGER slot to "both" and then fail.
        votes = {"both": self.vote("both", "MANAGER", "CAB_MEMBER"),
                 "mgr": self.vote("mgr", "MANAGER")}
        self.assertTrue(slots_can_be_filled(("MANAGER", "CAB_MEMBER"), votes))

    def test_one_approver_fills_at_most_one_slot(self):
        votes = {"all": self.vote("all", "MANAGER", "CAB_MEMBER", "CAB_CHAIR")}
        self.assertFalse(slots_can_be_filled(("MANAGER", "CAB_MEMBER"), votes))

    def test_l3_needs_three_people(self):
        votes = {"a": self.vote("a", "MANAGER", "CAB_CHAIR"),
                 "b": self.vote("b", "MANAGER", "CAB_MEMBER"),
                 "c": self.vote("c", "MANAGER")}
        self.assertTrue(slots_can_be_filled(("MANAGER", "CAB_MEMBER", "CAB_CHAIR"), votes))
        del votes["c"]
        self.assertFalse(slots_can_be_filled(("MANAGER", "CAB_MEMBER", "CAB_CHAIR"), votes))


class TeamRuleTests(unittest.TestCase):
    def test_l3_discards_votes_from_proposers_team(self):
        s = basic_world()
        s.ci("core", criticality=3)
        s.user("ops-chair", "CAB_CHAIR", team="ops")           # same team as proposer "eng"
        s.propose("C1", ["core"])
        for who in ("mgr", "cab", "ops-chair"):
            s.approve("C1", who)
        self.assertEqual(s.execute("C1"), "NEEDS_APPROVAL")
        self.assertIn("ops-chair", s.gate.view("C1")["valid_approvers"])   # valid, just discarded
        s.approve("C1", "chair")                                # team "board"
        self.assertEqual(s.execute("C1"), "OK")

    def test_recorded_team_is_used_not_current_team(self):
        s = basic_world()
        s.ci("core", criticality=3)
        s.user("x", "CAB_CHAIR", team="ops")
        s.propose("C1", ["core"])
        for who in ("mgr", "cab", "x"):
            s.approve("C1", who)
        s.user("x", "CAB_CHAIR", team="board")                  # moving team later does not help
        self.assertEqual(s.execute("C1"), "NEEDS_APPROVAL")

    def test_team_rule_only_applies_to_l3(self):
        s = basic_world()
        s.user("ops-mgr", "MANAGER", team="ops")
        s.propose("C1", ["a"])
        s.approve("C1", "ops-mgr")
        self.assertEqual(s.execute("C1"), "OK")


if __name__ == "__main__":
    unittest.main()
