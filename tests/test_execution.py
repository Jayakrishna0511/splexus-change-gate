"""2.7 EXECUTE and 2.8 COMPLETE / CANCEL / FREEZE."""
import unittest

from helpers import basic_world


def approved_world():
    s = basic_world()
    s.propose("C1", ["a"])
    s.approve("C1", "mgr")
    return s


class ExecuteTests(unittest.TestCase):
    def test_check_order_first_failure_wins(self):
        s = approved_world()
        self.assertEqual(s.execute("nope", requester="mgr"), "UNKNOWN_CHANGE")
        self.assertEqual(s.execute("C1", requester="mgr"), "FORBIDDEN_ROLE")
        s.propose("C2", ["b"], start=150, end=200)
        # Unapproved AND outside window: approval is checked first.
        self.assertEqual(s.execute("C2"), "NEEDS_APPROVAL")
        s.approve("C2", "mgr")
        self.assertEqual(s.execute("C2"), "OUTSIDE_WINDOW")

    def test_window_bounds_are_inclusive(self):
        s = basic_world()
        s.propose("C1", ["a"], start=110, end=115)
        s.approve("C1", "mgr")
        self.assertEqual(s.at(109).execute("C1"), "OUTSIDE_WINDOW")
        self.assertEqual(s.at(115).execute("C1"), "OK")

    def test_window_after_end(self):
        s = basic_world()
        s.propose("C1", ["a"], start=100, end=105)
        s.approve("C1", "mgr")
        self.assertEqual(s.at(106).execute("C1"), "OUTSIDE_WINDOW")

    def test_freeze_bounds_are_inclusive(self):
        s = approved_world()
        s.send("FREEZE", from_tick=90, to_tick=100)
        self.assertEqual(s.execute("C1"), "FREEZE")
        self.assertEqual(s.at(101).execute("C1"), "OK")

    def test_bad_freeze_window(self):
        s = basic_world()
        self.assertEqual(s.send("FREEZE", from_tick=5, to_tick=4), "BAD_WINDOW")
        self.assertEqual(s.gate.freezes, [])

    def test_conflict_with_overlapping_implementing_change(self):
        s = approved_world()
        s.ci("app")
        s.depends("app", "b")                       # app depends on b
        s.propose("C2", ["app"])
        s.approve("C2", "mgr")
        self.assertEqual(s.execute("C2"), "OK")
        s.propose("C3", ["b"])                      # radius {b, app} overlaps C2's {app}
        s.approve("C3", "mgr")
        self.assertEqual(s.execute("C3"), "CONFLICT")
        self.assertEqual(s.execute("C1"), "OK")     # radius {a} does not overlap
        s.send("COMPLETE", change_id="C2", actor="eng", outcome="FAILED")
        self.assertEqual(s.execute("C3"), "OK")     # no longer IMPLEMENTING

    def test_runbook_retired_after_proposal(self):
        s = approved_world()
        s.runbook("rb-vm", status="RETIRED")
        self.assertEqual(s.execute("C1"), "RUNBOOK_RETIRED")
        s.runbook("rb-vm", status="ACTIVE")
        self.assertEqual(s.execute("C1"), "OK")

    def test_success_records_executor_and_state(self):
        s = approved_world()
        s.user("eng2", "ENGINEER")
        self.assertEqual(s.execute("C1", requester="eng2"), "OK")
        view = s.gate.view("C1")
        self.assertEqual((view["state"], view["executor"]), ("IMPLEMENTING", "eng2"))
        self.assertEqual(s.execute("C1"), "BAD_STATE")


class LifecycleTests(unittest.TestCase):
    def test_complete(self):
        s = approved_world()
        complete = lambda actor, outcome="SUCCESS": s.send(  # noqa: E731
            "COMPLETE", change_id="C1", actor=actor, outcome=outcome)
        self.assertEqual(s.send("COMPLETE", change_id="nope", actor="eng", outcome="SUCCESS"), "UNKNOWN_CHANGE")
        self.assertEqual(complete("eng"), "BAD_STATE")                # not IMPLEMENTING yet
        s.execute("C1")
        self.assertEqual(complete("mgr"), "FORBIDDEN")                # not the executor
        self.assertEqual(complete("eng", "FAILED"), "OK")
        self.assertEqual(s.gate.view("C1")["state"], "CLOSED_FAILED")
        self.assertEqual(complete("eng"), "BAD_STATE")

    def test_cancel(self):
        s = basic_world()
        s.user("eng2", "ENGINEER")
        s.propose("C1", ["a"])
        s.propose("C2", ["b"])
        cancel = lambda cid, actor: s.send("CANCEL", change_id=cid, actor=actor)  # noqa: E731
        self.assertEqual(cancel("nope", "eng"), "UNKNOWN_CHANGE")
        self.assertEqual(cancel("C1", "eng2"), "FORBIDDEN")           # not proposer, not manager
        self.assertEqual(cancel("C1", "mgr"), "OK")                   # active manager
        self.assertEqual(cancel("C2", "eng"), "OK")                   # proposer
        self.assertEqual(cancel("C1", "eng"), "BAD_STATE")
        self.assertEqual(s.gate.view("C1")["state"], "CANCELLED")

    def test_inactive_manager_cannot_cancel(self):
        s = basic_world()
        s.propose("C1", ["a"])
        s.user("mgr", "MANAGER", active=False)
        self.assertEqual(s.send("CANCEL", change_id="C1", actor="mgr"), "FORBIDDEN")


if __name__ == "__main__":
    unittest.main()
