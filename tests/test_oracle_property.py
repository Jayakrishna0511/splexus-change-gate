"""Stretch S1: property test against the independent oracle.

Property: for every EXECUTE that gets past its first three checks
(UNKNOWN_CHANGE, FORBIDDEN_ROLE, BAD_STATE), the Gate says NEEDS_APPROVAL
if and only if the oracle finds no valid slot assignment at that moment.
Since every later check is unrelated to approvals, this means:
a change reaches IMPLEMENTING  =>  the oracle's assignment exists.

Streams are random but seeded, so any failure is reproducible.
"""
import random
import unittest

from helpers import Stream
from oracle import oracle_satisfied

STREAMS = 400
EVENTS_PER_STREAM = 80
ROLE_SETS = [["MANAGER"], ["CAB_MEMBER"], ["CAB_CHAIR"], ["MANAGER", "CAB_MEMBER"],
             ["CAB_MEMBER", "CAB_CHAIR"], ["MANAGER", "CAB_CHAIR"], ["ENGINEER", "MANAGER"]]


def random_stream(rng):
    """Yield raw events: a small random world, then random activity on it."""
    tick, n = 0, 0
    cis = [f"ci{i}" for i in range(rng.randint(3, 9))]
    approvers = [f"ap{i}" for i in range(rng.randint(2, 6))]
    teams = ["red", "blue", "green"]
    changes = []

    def ev(t, **p):
        nonlocal n
        n += 1
        return {"event_id": f"ev{n}", "type": t, "tick": tick, "payload": p}

    for ci in cis:
        yield ev("CI_UPSERT", ci_id=ci, type="vm", criticality=rng.choice([1, 1, 1, 2, 3]), team="x")
    yield ev("RUNBOOK_PUBLISH", runbook_id="rb", ci_type="vm", status="ACTIVE")
    yield ev("USER_SET", user_id="eng", roles=["ENGINEER"], team="red", active=True)
    for who in approvers:
        yield ev("USER_SET", user_id=who, roles=rng.choice(ROLE_SETS), team=rng.choice(teams), active=True)

    for _ in range(EVENTS_PER_STREAM):
        tick += rng.choice([0, 0, 1, 2, 5])
        roll = rng.random()
        cid = rng.choice(changes) if changes else None
        if roll < 0.10 or cid is None:
            cid = f"C{len(changes)}"
            changes.append(cid)
            yield ev("CHANGE_PROPOSE", change_id=cid, proposer="eng", ci_ids=rng.sample(cis, rng.randint(1, 2)),
                     window={"start": tick, "end": tick + 200}, runbook_ids=["rb"])
        elif roll < 0.45:
            yield ev("APPROVE", change_id=cid, approver=rng.choice(approvers), content_hash="CURRENT")
        elif roll < 0.52:
            yield ev("APPROVAL_REVOKE", change_id=cid, approver=rng.choice(approvers))
        elif roll < 0.60:
            yield ev("CHANGE_AMEND", change_id=cid, actor="eng", ci_ids=rng.sample(cis, rng.randint(1, 2)))
        elif roll < 0.68:
            who = rng.choice(approvers)
            yield ev("USER_SET", user_id=who, roles=rng.choice(ROLE_SETS), team=rng.choice(teams),
                     active=rng.random() < 0.7)
        elif roll < 0.74:
            a, b = rng.sample(cis, 2)
            yield ev("DEPENDS_ON", ci_id=a, depends_on_ci_id=b)
        elif roll < 0.78:
            yield ev("COMPLETE", change_id=cid, actor="eng", outcome="SUCCESS")
        else:
            yield ev("EXECUTE", change_id=cid, requester="eng")


class OraclePropertyTest(unittest.TestCase):
    def test_gate_agrees_with_oracle(self):
        compared = {"satisfied": 0, "not satisfied": 0}
        for seed in range(STREAMS):
            rng = random.Random(seed)
            gate = Stream().gate
            history = []                               # accepted events only
            for raw in random_stream(rng):
                # Fill in a real hash most of the time, a stale one sometimes.
                if raw["payload"].get("content_hash") == "CURRENT":
                    change = gate.changes.get(raw["payload"]["change_id"])
                    stale = rng.random() < 0.1
                    raw["payload"]["content_hash"] = change.content_hash if change and not stale else "stale"

                result = gate.apply(raw)
                if raw["type"] == "EXECUTE" and result["code"] not in ("UNKNOWN_CHANGE", "FORBIDDEN_ROLE", "BAD_STATE"):
                    expected = oracle_satisfied(history, raw["payload"]["change_id"], raw["tick"])
                    actual = result["code"] != "NEEDS_APPROVAL"
                    self.assertEqual(actual, expected, f"seed={seed} event={raw['event_id']} code={result['code']}")
                    compared["satisfied" if expected else "not satisfied"] += 1
                if result["accepted"]:
                    history.append((gate.position, raw))

        # Guard against a vacuous pass: both outcomes must actually occur.
        self.assertGreater(compared["satisfied"], 100, compared)
        self.assertGreater(compared["not satisfied"], 100, compared)
        print(f"\n  oracle comparisons: {compared}")


if __name__ == "__main__":
    unittest.main()
