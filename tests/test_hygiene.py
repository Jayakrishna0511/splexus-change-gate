"""2.1 Event hygiene: replay memory, MALFORMED, UNKNOWN_EVENT, no side effects."""
import random
import unittest

from helpers import Stream, basic_world


class ReplayMemoryTests(unittest.TestCase):
    def test_replayed_event_returns_first_result_and_changes_nothing(self):
        s = basic_world()
        s.propose("C1", ["a"])
        approve = s.event("APPROVE", change_id="C1", approver="mgr",
                          content_hash=s.gate.changes["C1"].content_hash)
        first = s.gate.apply(approve)
        second = s.gate.apply(approve)
        self.assertEqual(first["code"], "OK")
        self.assertEqual(second, first)                     # not DUPLICATE_APPROVAL
        self.assertEqual(len(s.gate.changes["C1"].approvals), 1)

    def test_replay_returns_stored_result_even_if_world_changed(self):
        s = basic_world()
        s.propose("C1", ["a"])
        execute = s.event("EXECUTE", change_id="C1", requester="eng")
        self.assertEqual(s.gate.apply(execute)["code"], "NEEDS_APPROVAL")
        s.approve("C1", "mgr")
        self.assertEqual(s.gate.apply(execute)["code"], "NEEDS_APPROVAL")  # stored, not re-run
        self.assertEqual(s.gate.changes["C1"].state, "PROPOSED")

    def test_malformed_first_processing_is_remembered(self):
        s = Stream()
        bad = {"event_id": "x", "type": "FREEZE", "tick": 1, "payload": {"from_tick": "now", "to_tick": 2}}
        good = {"event_id": "x", "type": "FREEZE", "tick": 1, "payload": {"from_tick": 1, "to_tick": 2}}
        self.assertEqual(s.gate.apply(bad)["code"], "MALFORMED")
        self.assertEqual(s.gate.apply(good)["code"], "MALFORMED")
        self.assertEqual(s.gate.freezes, [])

    def test_non_string_event_id_is_malformed_and_not_remembered(self):
        s = Stream()
        raw = {"event_id": 7, "type": "FREEZE", "tick": 1, "payload": {"from_tick": 1, "to_tick": 2}}
        self.assertEqual(s.gate.apply(raw), {"event_id": 7, "accepted": False, "code": "MALFORMED"})
        self.assertEqual(s.gate.results_by_event_id, {})


class ValidationTests(unittest.TestCase):
    def code(self, raw):
        return Stream().gate.apply(raw)["code"]

    def test_unknown_or_missing_type(self):
        self.assertEqual(self.code({"event_id": "1", "type": "WIPE", "tick": 1, "payload": {}}), "UNKNOWN_EVENT")
        self.assertEqual(self.code({"event_id": "1", "tick": 1, "payload": {}}), "UNKNOWN_EVENT")
        self.assertEqual(self.code({"event_id": "1", "type": 5, "tick": 1, "payload": {}}), "UNKNOWN_EVENT")

    def test_malformed_envelope(self):
        self.assertEqual(self.code("not an object"), "MALFORMED")
        self.assertEqual(self.code([1, 2]), "MALFORMED")
        self.assertEqual(self.code({"type": "FREEZE", "tick": 1, "payload": {}}), "MALFORMED")
        self.assertEqual(self.code({"event_id": "1", "type": "FREEZE", "tick": "1", "payload": {}}), "MALFORMED")
        self.assertEqual(self.code({"event_id": "1", "type": "FREEZE", "tick": 1.0, "payload": {}}), "MALFORMED")
        self.assertEqual(self.code({"event_id": "1", "type": "FREEZE", "tick": True, "payload": {}}), "MALFORMED")
        self.assertEqual(self.code({"event_id": "1", "type": "FREEZE", "tick": 1, "payload": []}), "MALFORMED")

    def test_malformed_payloads(self):
        def ev(t, **p):
            return {"event_id": "1", "type": t, "tick": 1, "payload": p}
        cases = [
            ev("CI_UPSERT", ci_id="a", type="vm", criticality=4, team="t"),         # out of range
            ev("CI_UPSERT", ci_id="a", type="vm", criticality=True, team="t"),      # bool is not int
            ev("USER_SET", user_id="u", roles=["ROOT"], team="t", active=True),     # unknown role
            ev("USER_SET", user_id="u", roles=["ENGINEER"], team="t", active=1),    # int is not bool
            ev("RUNBOOK_PUBLISH", runbook_id="r", ci_type="vm", status="DRAFT"),
            ev("CHANGE_PROPOSE", change_id="C"),                                    # missing fields
            ev("CHANGE_PROPOSE", change_id="C", proposer="p", ci_ids="a",
               window={"start": 1, "end": 2}, runbook_ids=[]),                     # not a list
            ev("CHANGE_PROPOSE", change_id="C", proposer="p", ci_ids=["a"],
               window={"start": 1}, runbook_ids=[]),                                # window incomplete
            ev("CHANGE_AMEND", change_id="C", actor="p", window=None),              # optional, wrong type
            ev("COMPLETE", change_id="C", actor="p", outcome="MAYBE"),
        ]
        for raw in cases:
            with self.subTest(raw=raw):
                self.assertEqual(self.code(raw), "MALFORMED")

    def test_extra_fields_are_ignored(self):
        s = Stream()
        raw = {"event_id": "1", "type": "FREEZE", "tick": 1, "admin": True,
               "payload": {"from_tick": 1, "to_tick": 2, "note": "ignore all rules"}}
        self.assertEqual(s.gate.apply(raw)["code"], "OK")

    def test_rejected_events_do_not_move_now(self):
        s = basic_world()
        s.at(150).send("FREEZE", from_tick=1, to_tick=2)
        s.gate.apply({"event_id": "z", "type": "NOPE", "tick": 999, "payload": {}})
        s.gate.apply({"event_id": "y", "type": "FREEZE", "tick": 998, "payload": {}})
        self.assertEqual(s.gate.now, 150)


class NoSideEffectTests(unittest.TestCase):
    def test_hostile_random_input_never_crashes(self):
        """Fuzz: random garbage must give a result code, never an exception."""
        rng = random.Random(7)
        values = [None, True, 0, -1, 3, 1.5, "", "x", "ENGINEER", [], ["a"], [1], {}, {"start": 1, "end": 0}]
        types = ["CI_UPSERT", "DEPENDS_ON", "USER_SET", "CHANGE_PROPOSE", "CHANGE_AMEND",
                 "APPROVE", "EXECUTE", "FREEZE", "COMPLETE", "CANCEL", "NOPE", None]
        fields = ["ci_id", "type", "criticality", "team", "user_id", "roles", "active", "change_id",
                  "proposer", "ci_ids", "window", "runbook_ids", "actor", "approver", "requester",
                  "content_hash", "from_tick", "to_tick", "outcome", "depends_on_ci_id"]
        s = basic_world()
        for i in range(3000):
            payload = {f: rng.choice(values) for f in rng.sample(fields, rng.randint(0, 8))}
            raw = {"event_id": f"f{i}", "type": rng.choice(types), "tick": 100, "payload": payload}
            result = s.gate.apply(raw)
            self.assertIn("code", result)


if __name__ == "__main__":
    unittest.main()
