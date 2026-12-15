"""Stretch S1: an independent oracle for "is this change satisfied right now?".

It deliberately shares NO code with app/: it re-derives everything by scanning
the list of accepted events from the start, every time, in the most literal
way possible. It is slow and simple on purpose; that is what makes it a
useful second opinion.

  * blast radius: naive fixpoint ("keep adding dependents until nothing changes")
  * approvals:    re-read every accepted APPROVE / REVOKE / USER_SET in history
  * assignment:   brute force over every ordering of voters (no matching algorithm)
"""
import hashlib
import json
from itertools import permutations

SLOTS = {"L1": ["MANAGER"], "L2": ["MANAGER", "CAB_MEMBER"], "L3": ["MANAGER", "CAB_MEMBER", "CAB_CHAIR"]}


def oracle_hash(ci_ids, window, runbook_ids):
    text = json.dumps({"ci_ids": sorted(set(ci_ids)), "window": [window["start"], window["end"]],
                       "runbook_ids": sorted(set(runbook_ids))}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def oracle_satisfied(history, change_id, now_tick):
    """history: list of (stream_index, raw_event) for ACCEPTED events only, in order."""
    cis, edges, users = {}, [], {}
    user_at = {}             # stream_index -> copy of users before that event
    deactivated_at = {}      # user -> [stream indexes]
    content, proposer, proposer_team = None, None, None
    approvals = []           # (index, approver, hash, tick, roles, team)

    for index, ev in history:
        p = ev["payload"]
        user_at[index] = dict(users)
        t = ev["type"]
        if t == "CI_UPSERT":
            cis[p["ci_id"]] = p["criticality"]
        elif t == "DEPENDS_ON":
            edges.append((p["ci_id"], p["depends_on_ci_id"]))
        elif t == "USER_SET":
            before = users.get(p["user_id"])
            if before and before["active"] and not p["active"]:
                deactivated_at.setdefault(p["user_id"], []).append(index)
            users[p["user_id"]] = {"roles": set(p["roles"]), "team": p["team"], "active": p["active"]}
        elif t == "CHANGE_PROPOSE" and p["change_id"] == change_id:
            content = {"ci_ids": p["ci_ids"], "window": p["window"], "runbook_ids": p["runbook_ids"]}
            proposer, proposer_team = p["proposer"], users[p["proposer"]]["team"]
        elif t == "CHANGE_AMEND" and p["change_id"] == change_id:
            content = {k: p.get(k, content[k]) for k in content}
        elif t == "APPROVE" and p["change_id"] == change_id:
            who = users[p["approver"]]
            approvals.append((index, p["approver"], p["content_hash"], ev["tick"], set(who["roles"]), who["team"]))
        elif t == "APPROVAL_REVOKE" and p["change_id"] == change_id:
            approvals = [a for a in approvals if a[1] != p["approver"]]

    # Tier, on the graph as it is now.
    radius = set(content["ci_ids"])
    while True:
        grown = radius | {x for x, y in edges if y in radius}
        if grown == radius:
            break
        radius = grown
    top = max(cis[c] for c in radius)
    tier = "L3" if top == 3 or len(radius) >= 8 else "L2" if top == 2 or len(radius) >= 4 else "L1"

    # Which approvals count, one vote per approver (latest wins).
    current = oracle_hash(content["ci_ids"], content["window"], content["runbook_ids"])
    votes = {}
    for index, who, h, tick, roles, team in approvals:
        if h != current or now_tick - tick > 20:
            continue
        if any(d > index for d in deactivated_at.get(who, [])):
            continue
        votes[who] = (roles, team)          # later approvals overwrite earlier ones
    if tier == "L3":
        votes = {w: v for w, v in votes.items() if v[1] != proposer_team}

    # Brute force: try every way of giving distinct voters to the slots.
    slots = SLOTS[tier]
    for chosen in permutations(votes, len(slots)):
        if all(role in votes[w][0] for role, w in zip(slots, chosen)):
            return True
    return False
