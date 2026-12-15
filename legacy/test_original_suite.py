import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # the legacy/ folder

from fixed.gate import Gate, content_hash  # noqa: E402  (the legacy team's own suite, run on the fixed copy)


class T:
    def __init__(self):
        self.g, self.n, self.tick = Gate(), 0, 100

    def ev(self, typ, **payload):
        self.n += 1
        return self.g.apply({"event_id": f"e{self.n}", "type": typ, "tick": self.tick, "payload": payload})["code"]


def base():
    t = T()
    t.ev("CI_UPSERT", ci_id="a", type="vm", criticality=1, team="ops")
    t.ev("CI_UPSERT", ci_id="b", type="vm", criticality=1, team="ops")
    t.ev("RUNBOOK_PUBLISH", runbook_id="r", ci_type="vm", status="ACTIVE")
    t.ev("USER_SET", user_id="eng", roles=["ENGINEER"], team="ops", active=True)
    t.ev("USER_SET", user_id="mgr", roles=["MANAGER"], team="gov", active=True)
    return t


class GateTests(unittest.TestCase):
    def propose(self, t, cid="C1", cis=("a",)):
        return t.ev("CHANGE_PROPOSE", change_id=cid, proposer="eng", ci_ids=list(cis), window={"start": 100, "end": 200}, runbook_ids=["r"])

    def h(self, cis=("a",)):
        return content_hash(list(cis), {"start": 100, "end": 200}, ["r"])

    def test_happy_path(self):
        t = base()
        self.assertEqual(self.propose(t), "OK")
        self.assertEqual(t.ev("APPROVE", change_id="C1", approver="mgr", content_hash=self.h()), "OK")
        self.assertEqual(t.ev("EXECUTE", change_id="C1", requester="eng"), "OK")
        self.assertEqual(t.ev("COMPLETE", change_id="C1", actor="eng", outcome="SUCCESS"), "OK")
        self.assertEqual(t.g.view("C1")["state"], "CLOSED_SUCCESS")

    def test_needs_approval(self):
        t = base()
        self.propose(t)
        self.assertEqual(t.ev("EXECUTE", change_id="C1", requester="eng"), "NEEDS_APPROVAL")

    def test_no_evidence(self):
        t = base()
        self.assertEqual(t.ev("CHANGE_PROPOSE", change_id="C1", proposer="eng", ci_ids=["a"],
                              window={"start": 100, "end": 200}, runbook_ids=[]), "NO_EVIDENCE")

    def test_unknown_ci(self):
        t = base()
        self.assertEqual(self.propose(t, cis=("zzz",)), "UNKNOWN_CI")

    def test_freeze_blocks(self):
        t = base()
        self.propose(t)
        t.ev("APPROVE", change_id="C1", approver="mgr", content_hash=self.h())
        t.ev("FREEZE", from_tick=90, to_tick=150)
        self.assertEqual(t.ev("EXECUTE", change_id="C1", requester="eng"), "FREEZE")

    def test_malformed(self):
        t = base()
        self.assertEqual(t.ev("FREEZE", from_tick="x", to_tick=3), "MALFORMED")

    def test_unknown_type(self):
        t = base()
        self.assertEqual(t.ev("NOPE"), "UNKNOWN_EVENT")

    def test_self_approval(self):
        t = base()
        t.ev("USER_SET", user_id="eng", roles=["ENGINEER", "MANAGER"], team="ops", active=True)
        self.propose(t)
        self.assertEqual(t.ev("APPROVE", change_id="C1", approver="eng", content_hash=self.h()), "SELF_APPROVAL")


if __name__ == "__main__":
    unittest.main()
