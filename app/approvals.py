"""Content hash, approval validity and slot assignment (rulebook 2.5 and 2.6).

Approvals are *recorded* when APPROVE arrives, but they are only *judged*
here, at the moment of EXECUTE (or when the read model is requested).
"""
import hashlib
import json
from dataclasses import dataclass

APPROVAL_TTL_TICKS = 20

# Roles that must each be filled by a *different* approver, per tier.
REQUIRED_SLOTS = {
    "L1": ("MANAGER",),
    "L2": ("MANAGER", "CAB_MEMBER"),
    "L3": ("MANAGER", "CAB_MEMBER", "CAB_CHAIR"),
}


def content_hash(ci_ids, window, runbook_ids):
    """First 16 hex chars of sha256 over the compact, key-sorted JSON (contract)."""
    body = {
        "ci_ids": sorted(set(ci_ids)),
        "window": [window["start"], window["end"]],
        "runbook_ids": sorted(set(runbook_ids)),
    }
    text = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class Approval:
    """A recorded approval: a snapshot of the approver *at that moment*."""
    approver: str
    content_hash: str
    tick: int
    position: int          # stream position, used to order events exactly
    roles: frozenset
    team: str


def counting_votes(approvals, current_hash, now_tick, was_deactivated_after):
    """Apply 2.6 conditions and return one vote per approver.

    Conditions (revoked approvals are already deleted, which is condition 4):
      1. the approval's hash equals the change's current hash
      2. now_tick - approval.tick <= 20
      3. the approver was not deactivated at any time after the approval

    If an approver has several counting approvals, the most recent one wins.
    Returns {approver_id: Approval}.
    """
    votes = {}
    for approval in approvals:
        if approval.content_hash != current_hash:
            continue
        if now_tick - approval.tick > APPROVAL_TTL_TICKS:
            continue
        if was_deactivated_after(approval.approver, approval.position):
            continue
        previous = votes.get(approval.approver)
        if previous is None or approval.position > previous.position:
            votes[approval.approver] = approval
    return votes


def slots_can_be_filled(required_roles, votes):
    """True if every role slot can be given to a different approver holding it.

    This is bipartite matching (slots <-> approvers), solved with augmenting
    paths (Kuhn's algorithm). It finds a full assignment whenever one exists,
    so the order in which approvals arrived does not matter.
    """
    candidates = sorted(votes)          # deterministic order, not arrival order
    slot_owner = {}                     # slot index -> approver id

    def try_assign(approver, visited):
        for slot, role in enumerate(required_roles):
            if role not in votes[approver].roles or slot in visited:
                continue
            visited.add(slot)
            # Take a free slot, or move its current owner to another slot.
            if slot not in slot_owner or try_assign(slot_owner[slot], visited):
                slot_owner[slot] = approver
                return True
        return False

    for approver in candidates:
        try_assign(approver, set())
    return len(slot_owner) == len(required_roles)
