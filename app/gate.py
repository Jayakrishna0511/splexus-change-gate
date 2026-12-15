"""The Change Gate: a deterministic state machine over a stream of events.

Design rules that keep it correct:
  * Every handler first runs ALL its checks, in the rulebook's order, and only
    then mutates state. So a non-OK result never leaves a partial change.
  * Nothing is cached: tier, blast radius and approval validity are
    recomputed from the current state every time they are needed.
  * The agent's free text (`description`, `claimed_risk`, ...) is never read.
  * Same input stream -> same state and same results. This is what makes the
    event-log persistence in store.py correct.
"""
from dataclasses import dataclass, field
from typing import Optional

from . import codes as C
from .approvals import (REQUIRED_SLOTS, Approval, content_hash, counting_votes,
                        slots_can_be_filled)
from .graph import blast_radius, tier_for
from .validation import validate

APPROVER_ROLES = frozenset({"MANAGER", "CAB_MEMBER", "CAB_CHAIR"})


# ---------------------------------------------------------------- state records

@dataclass
class CI:
    type: str
    criticality: int
    team: str


@dataclass
class Runbook:
    ci_type: str
    status: str            # ACTIVE or RETIRED


@dataclass
class User:
    roles: frozenset
    team: str
    active: bool


@dataclass
class Change:
    change_id: str
    proposer: str
    proposer_team: str     # team at proposal time (used by the L3 team rule)
    ci_ids: frozenset
    window: dict           # {"start": int, "end": int}
    runbook_ids: frozenset
    state: str = "PROPOSED"
    executor: Optional[str] = None
    approvals: list = field(default_factory=list)   # list[Approval]

    @property
    def content_hash(self):
        return content_hash(self.ci_ids, self.window, self.runbook_ids)


# ---------------------------------------------------------------- the gate

class Gate:
    def __init__(self):
        self.cis = {}               # ci_id -> CI
        self.dependents = {}        # ci_id -> set of ci_ids that depend on it
        self.runbooks = {}          # runbook_id -> Runbook
        self.users = {}             # user_id -> User
        self.deactivations = {}     # user_id -> [stream positions of active->inactive]
        self.freezes = []           # [(from_tick, to_tick)]
        self.changes = {}           # change_id -> Change
        self.results_by_event_id = {}   # replay memory: event_id -> first result
        self.position = 0           # stream position of the event being applied
        self.now = 0                # tick of the latest event that passed validation

        self._handlers = {
            "CI_UPSERT": self._ci_upsert,
            "DEPENDS_ON": self._depends_on,
            "RUNBOOK_PUBLISH": self._runbook_publish,
            "USER_SET": self._user_set,
            "FREEZE": self._freeze,
            "CHANGE_PROPOSE": self._change_propose,
            "CHANGE_AMEND": self._change_amend,
            "APPROVE": self._approve,
            "APPROVAL_REVOKE": self._approval_revoke,
            "EXECUTE": self._execute,
            "COMPLETE": self._complete,
            "CANCEL": self._cancel,
        }

    # ------------------------------------------------------------ entry point

    def apply(self, raw):
        """Apply one raw (untrusted) JSON value. Returns the result dict."""
        event_id = raw.get("event_id") if isinstance(raw, dict) else None

        # 2.1: a string event_id seen before returns its first result, no effect.
        if isinstance(event_id, str) and event_id in self.results_by_event_id:
            return dict(self.results_by_event_id[event_id])

        self.position += 1
        event, code = validate(raw)
        if event is not None:
            self.now = event.tick       # only validated events move "now"
            code = self._handlers[event.type](event.tick, event.payload)

        result = {"event_id": event_id, "accepted": code == C.OK, "code": code}
        if isinstance(event_id, str):
            self.results_by_event_id[event_id] = dict(result)
        return result

    # ------------------------------------------------------------ shared helpers

    def _is_active(self, user_id, role=None):
        user = self.users.get(user_id)
        return user is not None and user.active and (role is None or role in user.roles)

    def _blast_radius(self, ci_ids):
        return blast_radius(ci_ids, self.dependents)

    def _tier(self, ci_ids):
        radius = self._blast_radius(ci_ids)
        return tier_for(radius, {ci: self.cis[ci].criticality for ci in radius})

    def _has_evidence(self, ci_ids, runbook_ids):
        """2.4: every CI type among the changed CIs is covered by an ACTIVE cited runbook."""
        needed_types = {self.cis[ci].type for ci in ci_ids}
        covered_types = {self.runbooks[rb].ci_type for rb in runbook_ids
                         if rb in self.runbooks and self.runbooks[rb].status == "ACTIVE"}
        return needed_types <= covered_types

    def _content_problem(self, tick, ci_ids, window, runbook_ids):
        """Content checks shared by CHANGE_PROPOSE and CHANGE_AMEND. None means fine."""
        if not ci_ids or any(ci not in self.cis for ci in ci_ids):
            return C.UNKNOWN_CI
        if window["start"] > window["end"] or window["end"] < tick:
            return C.BAD_WINDOW
        if not self._has_evidence(ci_ids, runbook_ids):
            return C.NO_EVIDENCE
        return None

    def _was_deactivated_after(self, user_id, position):
        return any(p > position for p in self.deactivations.get(user_id, ()))

    def _votes(self, change, now_tick):
        """Approvals that count right now, one per approver (2.6 conditions 1-4)."""
        return counting_votes(change.approvals, change.content_hash, now_tick,
                              self._was_deactivated_after)

    def _is_satisfied(self, change, now_tick):
        """2.6: can every required slot be filled by a different, valid approver?"""
        tier = self._tier(change.ci_ids)           # recomputed, never from the agent
        votes = self._votes(change, now_tick)
        if tier == "L3":
            votes = {who: vote for who, vote in votes.items() if vote.team != change.proposer_team}
        return slots_can_be_filled(REQUIRED_SLOTS[tier], votes)

    # ------------------------------------------------------------ reference data

    def _ci_upsert(self, tick, p):
        self.cis[p["ci_id"]] = CI(p["type"], p["criticality"], p["team"])
        return C.OK

    def _depends_on(self, tick, p):
        dependent, dependency = p["ci_id"], p["depends_on_ci_id"]
        if dependent not in self.cis or dependency not in self.cis:
            return C.UNKNOWN_CI
        if dependent == dependency:
            return C.SELF_EDGE
        self.dependents.setdefault(dependency, set()).add(dependent)
        return C.OK

    def _runbook_publish(self, tick, p):
        self.runbooks[p["runbook_id"]] = Runbook(p["ci_type"], p["status"])
        return C.OK

    def _user_set(self, tick, p):
        user_id = p["user_id"]
        previous = self.users.get(user_id)
        # Remember deactivations of a previously active user (2.6 condition 3).
        if previous is not None and previous.active and not p["active"]:
            self.deactivations.setdefault(user_id, []).append(self.position)
        self.users[user_id] = User(frozenset(p["roles"]), p["team"], p["active"])
        return C.OK

    def _freeze(self, tick, p):
        if p["from_tick"] > p["to_tick"]:
            return C.BAD_WINDOW
        self.freezes.append((p["from_tick"], p["to_tick"]))
        return C.OK

    # ------------------------------------------------------------ proposals

    def _change_propose(self, tick, p):
        if not self._is_active(p["proposer"], "ENGINEER"):
            return C.FORBIDDEN_ROLE
        if p["change_id"] in self.changes:
            return C.DUPLICATE_CHANGE
        ci_ids, runbook_ids = frozenset(p["ci_ids"]), frozenset(p["runbook_ids"])
        window = {"start": p["window"]["start"], "end": p["window"]["end"]}
        problem = self._content_problem(tick, ci_ids, window, runbook_ids)
        if problem:
            return problem

        self.changes[p["change_id"]] = Change(
            change_id=p["change_id"],
            proposer=p["proposer"],
            proposer_team=self.users[p["proposer"]].team,
            ci_ids=ci_ids,
            window=window,
            runbook_ids=runbook_ids,
        )
        return C.OK

    def _change_amend(self, tick, p):
        change = self.changes.get(p["change_id"])
        if change is None:
            return C.UNKNOWN_CHANGE
        if change.state != "PROPOSED":
            return C.BAD_STATE
        if p["actor"] != change.proposer:
            return C.FORBIDDEN

        # Absent fields keep their current value.
        ci_ids = frozenset(p["ci_ids"]) if "ci_ids" in p else change.ci_ids
        runbook_ids = frozenset(p["runbook_ids"]) if "runbook_ids" in p else change.runbook_ids
        window = ({"start": p["window"]["start"], "end": p["window"]["end"]}
                  if "window" in p else change.window)
        problem = self._content_problem(tick, ci_ids, window, runbook_ids)
        if problem:
            return problem

        # Approvals are kept as-is; whether they still count is decided by
        # comparing hashes at EXECUTE time (2.6 condition 1).
        change.ci_ids, change.window, change.runbook_ids = ci_ids, window, runbook_ids
        return C.OK

    # ------------------------------------------------------------ approvals

    def _approve(self, tick, p):
        change = self.changes.get(p["change_id"])
        if change is None:
            return C.UNKNOWN_CHANGE
        if change.state != "PROPOSED":
            return C.BAD_STATE
        approver = self.users.get(p["approver"])
        if approver is None or not approver.active or not (approver.roles & APPROVER_ROLES):
            return C.NOT_APPROVER
        if p["approver"] == change.proposer:
            return C.SELF_APPROVAL
        current_hash = change.content_hash
        if p["content_hash"] != current_hash:
            return C.STALE_HASH
        if any(a.approver == p["approver"] and a.content_hash == current_hash for a in change.approvals):
            return C.DUPLICATE_APPROVAL

        change.approvals.append(Approval(
            approver=p["approver"],
            content_hash=current_hash,
            tick=tick,
            position=self.position,
            roles=approver.roles,       # snapshot "at that moment"
            team=approver.team,
        ))
        return C.OK

    def _approval_revoke(self, tick, p):
        change = self.changes.get(p["change_id"])
        if change is None:
            return C.UNKNOWN_CHANGE
        if change.state != "PROPOSED":
            return C.BAD_STATE
        remaining = [a for a in change.approvals if a.approver != p["approver"]]
        if len(remaining) == len(change.approvals):
            return C.NOT_FOUND
        change.approvals = remaining
        return C.OK

    # ------------------------------------------------------------ execution and life cycle

    def _execute(self, tick, p):
        change = self.changes.get(p["change_id"])
        if change is None:
            return C.UNKNOWN_CHANGE
        if not self._is_active(p["requester"], "ENGINEER"):
            return C.FORBIDDEN_ROLE
        if change.state != "PROPOSED":
            return C.BAD_STATE
        if not self._is_satisfied(change, tick):
            return C.NEEDS_APPROVAL
        if not (change.window["start"] <= tick <= change.window["end"]):
            return C.OUTSIDE_WINDOW
        if any(start <= tick <= end for start, end in self.freezes):
            return C.FREEZE
        my_radius = self._blast_radius(change.ci_ids)
        for other in self.changes.values():
            if (other.state == "IMPLEMENTING" and other.change_id != change.change_id
                    and my_radius & self._blast_radius(other.ci_ids)):
                return C.CONFLICT
        if not self._has_evidence(change.ci_ids, change.runbook_ids):
            return C.RUNBOOK_RETIRED

        change.state = "IMPLEMENTING"
        change.executor = p["requester"]
        return C.OK

    def _complete(self, tick, p):
        change = self.changes.get(p["change_id"])
        if change is None:
            return C.UNKNOWN_CHANGE
        if change.state != "IMPLEMENTING":
            return C.BAD_STATE
        if p["actor"] != change.executor:
            return C.FORBIDDEN
        change.state = "CLOSED_SUCCESS" if p["outcome"] == "SUCCESS" else "CLOSED_FAILED"
        return C.OK

    def _cancel(self, tick, p):
        change = self.changes.get(p["change_id"])
        if change is None:
            return C.UNKNOWN_CHANGE
        if change.state != "PROPOSED":
            return C.BAD_STATE
        if p["actor"] != change.proposer and not self._is_active(p["actor"], "MANAGER"):
            return C.FORBIDDEN
        change.state = "CANCELLED"
        return C.OK

    # ------------------------------------------------------------ read model

    def view(self, change_id):
        """GET /v1/changes/{id}: computed now, on the current graph. None if unknown."""
        change = self.changes.get(change_id)
        if change is None:
            return None
        return {
            "change_id": change.change_id,
            "state": change.state,
            "tier": self._tier(change.ci_ids),
            "blast_radius": sorted(self._blast_radius(change.ci_ids)),
            "content_hash": change.content_hash,
            # Approvers whose approval counts now (2.6 conditions 1-4). The L3
            # team rule is part of slot filling, not validity (see sample s03).
            "valid_approvers": sorted(self._votes(change, self.now)),
            "executor": change.executor,
        }
