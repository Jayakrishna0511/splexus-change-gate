"""Small builder that keeps tests short and readable.

    s = Stream()
    s.at(100).send("CI_UPSERT", ci_id="a", type="vm", criticality=1, team="ops")
    assert s.last == "OK"
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.approvals import content_hash  # noqa: E402
from app.gate import Gate  # noqa: E402


class Stream:
    def __init__(self, gate=None):
        self.gate = gate or Gate()
        self.tick = 100
        self.count = 0
        self.last = None

    def at(self, tick):
        self.tick = tick
        return self

    def event(self, event_type, **payload):
        """Build a raw event with a fresh event_id (without applying it)."""
        self.count += 1
        return {"event_id": f"e{self.count}", "type": event_type, "tick": self.tick, "payload": payload}

    def send(self, event_type, **payload):
        """Apply one event and return its result code."""
        self.last = self.gate.apply(self.event(event_type, **payload))["code"]
        return self.last

    # ---- common setup shortcuts ------------------------------------------

    def ci(self, ci_id, type="vm", criticality=1, team="ops"):
        return self.send("CI_UPSERT", ci_id=ci_id, type=type, criticality=criticality, team=team)

    def depends(self, ci_id, on):
        return self.send("DEPENDS_ON", ci_id=ci_id, depends_on_ci_id=on)

    def runbook(self, runbook_id, ci_type="vm", status="ACTIVE"):
        return self.send("RUNBOOK_PUBLISH", runbook_id=runbook_id, ci_type=ci_type, status=status)

    def user(self, user_id, *roles, team="ops", active=True):
        return self.send("USER_SET", user_id=user_id, roles=list(roles), team=team, active=active)

    def propose(self, change_id, ci_ids, runbook_ids=("rb-vm",), start=100, end=200, proposer="eng", **extra):
        return self.send("CHANGE_PROPOSE", change_id=change_id, proposer=proposer, ci_ids=list(ci_ids),
                         window={"start": start, "end": end}, runbook_ids=list(runbook_ids), **extra)

    def approve(self, change_id, approver, hash_=None):
        hash_ = hash_ or self.gate.changes[change_id].content_hash
        return self.send("APPROVE", change_id=change_id, approver=approver, content_hash=hash_)

    def execute(self, change_id, requester="eng"):
        return self.send("EXECUTE", change_id=change_id, requester=requester)


def basic_world(stream=None):
    """CIs a, b (vm, crit 1), runbook rb-vm, an engineer and approvers of each role."""
    s = stream or Stream()
    s.ci("a")
    s.ci("b")
    s.runbook("rb-vm")
    s.user("eng", "ENGINEER", team="ops")
    s.user("mgr", "MANAGER", team="gov")
    s.user("cab", "CAB_MEMBER", team="gov")
    s.user("chair", "CAB_CHAIR", team="board")
    return s


__all__ = ["Stream", "basic_world", "content_hash"]
