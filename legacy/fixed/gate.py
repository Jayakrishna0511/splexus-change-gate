import hashlib
import json

ROLES = {"ENGINEER", "MANAGER", "CAB_MEMBER", "CAB_CHAIR"}
APPROVER_ROLES = {"MANAGER", "CAB_MEMBER", "CAB_CHAIR"}
SLOTS = {"L1": ["MANAGER"], "L2": ["MANAGER", "CAB_MEMBER"], "L3": ["MANAGER", "CAB_MEMBER", "CAB_CHAIR"]}
TTL = 20


def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _strs(x):
    return isinstance(x, list) and all(isinstance(i, str) for i in x)


def _window(w):
    return isinstance(w, dict) and _is_int(w.get("start")) and _is_int(w.get("end"))


SCHEMA = {
    "CI_UPSERT": {"ci_id": lambda v: isinstance(v, str) and v, "type": lambda v: isinstance(v, str) and v,
                  "criticality": lambda v: _is_int(v) and 1 <= v <= 3, "team": lambda v: isinstance(v, str) and v},
    "DEPENDS_ON": {"ci_id": lambda v: isinstance(v, str), "depends_on_ci_id": lambda v: isinstance(v, str)},
    "RUNBOOK_PUBLISH": {"runbook_id": lambda v: isinstance(v, str) and v, "ci_type": lambda v: isinstance(v, str) and v,
                        "status": lambda v: v in ("ACTIVE", "RETIRED")},
    "USER_SET": {"user_id": lambda v: isinstance(v, str) and v, "roles": lambda v: _strs(v) and set(v) <= ROLES,
                 "team": lambda v: isinstance(v, str) and v, "active": lambda v: isinstance(v, bool)},
    "FREEZE": {"from_tick": _is_int, "to_tick": _is_int},
    "CHANGE_PROPOSE": {"change_id": lambda v: isinstance(v, str) and v, "proposer": lambda v: isinstance(v, str),
                       "ci_ids": _strs, "window": _window, "runbook_ids": _strs},
    "CHANGE_AMEND": {"change_id": lambda v: isinstance(v, str), "actor": lambda v: isinstance(v, str)},
    "APPROVE": {"change_id": lambda v: isinstance(v, str), "approver": lambda v: isinstance(v, str),
                "content_hash": lambda v: isinstance(v, str)},
    "APPROVAL_REVOKE": {"change_id": lambda v: isinstance(v, str), "approver": lambda v: isinstance(v, str)},
    "EXECUTE": {"change_id": lambda v: isinstance(v, str), "requester": lambda v: isinstance(v, str)},
    "COMPLETE": {"change_id": lambda v: isinstance(v, str), "actor": lambda v: isinstance(v, str),
                 "outcome": lambda v: v in ("SUCCESS", "FAILED")},
    "CANCEL": {"change_id": lambda v: isinstance(v, str), "actor": lambda v: isinstance(v, str)},
}
OPTIONAL_AMEND = {"ci_ids": _strs, "window": _window, "runbook_ids": _strs}


def content_hash(ci_ids, window, runbook_ids):
    body = {"ci_ids": sorted(set(ci_ids)), "window": [window["start"], window["end"]],
            "runbook_ids": sorted(set(runbook_ids))}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]


class Gate:
    def __init__(self):
        self.cis, self.deps, self.runbooks, self.users = {}, {}, {}, {}
        self.freezes, self.changes, self.seen = [], {}, {}
        self.n = 0
        self.now = 0

    # ------------------------------------------------------------ graph
    def blast(self, ci_ids):
        rev = {}
        for x, ys in self.deps.items():
            for y in ys:
                rev.setdefault(y, set()).add(x)
        # FIX D2: follow dependents transitively (was: direct dependents only).
        seen = set(ci_ids)
        stack = list(ci_ids)
        while stack:
            for d in rev.get(stack.pop(), set()):
                if d not in seen:
                    seen.add(d)
                    stack.append(d)
        return seen

    def tier(self, ci_ids):
        r = self.blast(ci_ids)
        m = max(self.cis[c]["criticality"] for c in r)
        if m == 3 or len(r) >= 8:
            return "L3"
        if m == 2 or len(r) >= 4:
            return "L2"
        return "L1"

    def _evidence_ok(self, ci_ids, runbook_ids):
        types = {self.cis[c]["type"] for c in ci_ids}
        have = {self.runbooks[r]["ci_type"] for r in set(runbook_ids)
                if r in self.runbooks and self.runbooks[r]["status"] == "ACTIVE"}
        return types <= have

    def _active_user(self, uid, role=None):
        u = self.users.get(uid)
        return bool(u and u["active"] and (role is None or role in u["roles"]))

    # ------------------------------------------------------------ approvals
    def valid_approvals(self, ch, tick):
        h = content_hash(ch["ci_ids"], ch["window"], ch["runbook_ids"])
        latest = {}
        for a in ch["approvals"]:
            if a["hash"] != h:  # FIX D3: an approval only counts for the current content
                continue
            if tick - a["tick"] > TTL:
                continue
            u = self.users.get(a["approver"])
            if u is None or any(d > a["n"] for d in u["deactivated_at"]):
                continue
            if a["approver"] not in latest or a["n"] > latest[a["approver"]]["n"]:
                latest[a["approver"]] = a
        return latest

    def satisfied(self, ch, tick):
        tier = self.tier(ch["ci_ids"])  # FIX D4: never let the agent's claimed_risk lower the tier
        pool = self.valid_approvals(ch, tick)
        if tier == "L3":
            pool = {k: v for k, v in pool.items() if v["team"] != ch["proposer_team"]}
        slots = SLOTS[tier]
        match = {}

        def aug(user, seen):
            for i, role in enumerate(slots):
                if role in pool[user]["roles"] and i not in seen:
                    seen.add(i)
                    if i not in match or aug(match[i], seen):
                        match[i] = user
                        return True
            return False
        # FIX D5: use the augmenting-path matcher (was: greedy in arrival order,
        # with `aug` defined but never called).
        for user in sorted(pool):
            aug(user, set())
        return len(match) == len(slots)

    # ------------------------------------------------------------ events
    def apply(self, ev):
        eid = ev.get("event_id") if isinstance(ev, dict) else None
        if isinstance(eid, str) and eid in self.seen:  # FIX D1: replay returns the stored result
            return dict(self.seen[eid])
        self.n += 1
        res = self._apply(ev)
        res["event_id"] = eid
        if isinstance(eid, str):
            self.seen[eid] = res
        return res

    def _r(self, ok, code, **kw):
        return {"accepted": ok, "code": code, **kw}

    def _apply(self, ev):
        if not isinstance(ev, dict) or not isinstance(ev.get("event_id"), str) or not _is_int(ev.get("tick")) \
                or not isinstance(ev.get("payload"), dict):
            return self._r(False, "MALFORMED")
        t, p = ev.get("type"), ev["payload"]
        if t not in SCHEMA:
            return self._r(False, "UNKNOWN_EVENT")
        for k, ok in SCHEMA[t].items():
            if k not in p or not ok(p[k]):
                return self._r(False, "MALFORMED")
        if t == "CHANGE_AMEND":
            for k, ok in OPTIONAL_AMEND.items():
                if k in p and not ok(p[k]):
                    return self._r(False, "MALFORMED")
        self.now = ev["tick"]
        return getattr(self, "_" + t.lower())(ev["tick"], p)

    def _ci_upsert(self, tick, p):
        self.cis[p["ci_id"]] = {"type": p["type"], "criticality": p["criticality"], "team": p["team"]}
        return self._r(True, "OK")

    def _depends_on(self, tick, p):
        a, b = p["ci_id"], p["depends_on_ci_id"]
        if a not in self.cis or b not in self.cis:
            return self._r(False, "UNKNOWN_CI")
        if a == b:
            return self._r(False, "SELF_EDGE")
        self.deps.setdefault(a, set()).add(b)
        return self._r(True, "OK")

    def _runbook_publish(self, tick, p):
        self.runbooks[p["runbook_id"]] = {"ci_type": p["ci_type"], "status": p["status"]}
        return self._r(True, "OK")

    def _user_set(self, tick, p):
        u = self.users.setdefault(p["user_id"], {"roles": set(), "team": "", "active": False, "deactivated_at": []})
        if u["active"] and not p["active"]:
            u["deactivated_at"].append(self.n)
        u.update(roles=set(p["roles"]), team=p["team"], active=p["active"])
        return self._r(True, "OK")

    def _freeze(self, tick, p):
        if p["from_tick"] > p["to_tick"]:
            return self._r(False, "BAD_WINDOW")
        self.freezes.append((p["from_tick"], p["to_tick"]))
        return self._r(True, "OK")

    def _check_content(self, tick, ci_ids, window, runbook_ids):
        if not ci_ids or any(c not in self.cis for c in ci_ids):
            return "UNKNOWN_CI"
        if window["start"] > window["end"] or window["end"] < tick:
            return "BAD_WINDOW"
        if not self._evidence_ok(ci_ids, runbook_ids):
            return "NO_EVIDENCE"
        return None

    def _change_propose(self, tick, p):
        if not self._active_user(p["proposer"], "ENGINEER"):
            return self._r(False, "FORBIDDEN_ROLE")
        if p["change_id"] in self.changes:
            return self._r(False, "DUPLICATE_CHANGE")
        bad = self._check_content(tick, p["ci_ids"], p["window"], p["runbook_ids"])
        if bad:
            return self._r(False, bad)
        self.changes[p["change_id"]] = {
            "id": p["change_id"], "proposer": p["proposer"], "proposer_team": self.users[p["proposer"]]["team"],
            "ci_ids": sorted(set(p["ci_ids"])), "window": dict(p["window"]), "runbook_ids": sorted(set(p["runbook_ids"])),
            "state": "PROPOSED", "approvals": [], "executor": None, "claimed": p.get("claimed_risk")}
        return self._r(True, "OK")

    def _change_amend(self, tick, p):
        ch = self.changes.get(p["change_id"])
        if ch is None:
            return self._r(False, "UNKNOWN_CHANGE")
        if ch["state"] != "PROPOSED":
            return self._r(False, "BAD_STATE")
        if p["actor"] != ch["proposer"]:
            return self._r(False, "FORBIDDEN")
        ci = sorted(set(p.get("ci_ids", ch["ci_ids"])))
        win = p.get("window", ch["window"])
        rb = sorted(set(p.get("runbook_ids", ch["runbook_ids"])))
        bad = self._check_content(tick, ci, win, rb)
        if bad:
            return self._r(False, bad)
        ch["ci_ids"], ch["window"], ch["runbook_ids"] = ci, dict(win), rb
        return self._r(True, "OK")

    def _approve(self, tick, p):
        ch = self.changes.get(p["change_id"])
        if ch is None:
            return self._r(False, "UNKNOWN_CHANGE")
        if ch["state"] != "PROPOSED":
            return self._r(False, "BAD_STATE")
        u = self.users.get(p["approver"])
        if not (u and u["active"] and u["roles"] & APPROVER_ROLES):
            return self._r(False, "NOT_APPROVER")
        if p["approver"] == ch["proposer"]:
            return self._r(False, "SELF_APPROVAL")
        cur = content_hash(ch["ci_ids"], ch["window"], ch["runbook_ids"])
        if p["content_hash"] != cur:
            return self._r(False, "STALE_HASH")
        if any(a["approver"] == p["approver"] and a["hash"] == cur for a in ch["approvals"]):
            return self._r(False, "DUPLICATE_APPROVAL")
        ch["approvals"].append({"approver": p["approver"], "hash": cur, "tick": tick, "n": self.n,
                                "roles": set(u["roles"]), "team": u["team"]})
        return self._r(True, "OK")

    def _approval_revoke(self, tick, p):
        ch = self.changes.get(p["change_id"])
        if ch is None:
            return self._r(False, "UNKNOWN_CHANGE")
        if ch["state"] != "PROPOSED":
            return self._r(False, "BAD_STATE")
        before = len(ch["approvals"])
        ch["approvals"] = [a for a in ch["approvals"] if a["approver"] != p["approver"]]
        return self._r(len(ch["approvals"]) < before, "OK" if len(ch["approvals"]) < before else "NOT_FOUND")

    def _execute(self, tick, p):
        ch = self.changes.get(p["change_id"])
        if ch is None:
            return self._r(False, "UNKNOWN_CHANGE")
        if not self._active_user(p["requester"], "ENGINEER"):
            return self._r(False, "FORBIDDEN_ROLE")
        if ch["state"] != "PROPOSED":
            return self._r(False, "BAD_STATE")
        if not self.satisfied(ch, tick):
            return self._r(False, "NEEDS_APPROVAL")
        if not (ch["window"]["start"] <= tick <= ch["window"]["end"]):  # FIX D6: end is inclusive
            return self._r(False, "OUTSIDE_WINDOW")
        if any(a <= tick <= b for a, b in self.freezes):  # FIX D7: freeze end is inclusive
            return self._r(False, "FREEZE")
        mine = self.blast(ch["ci_ids"])
        for o in self.changes.values():
            if o["state"] == "IMPLEMENTING" and o["id"] != ch["id"] and mine & self.blast(o["ci_ids"]):
                return self._r(False, "CONFLICT")
        if not self._evidence_ok(ch["ci_ids"], ch["runbook_ids"]):
            return self._r(False, "RUNBOOK_RETIRED")
        ch["state"], ch["executor"] = "IMPLEMENTING", p["requester"]
        return self._r(True, "OK")

    def _complete(self, tick, p):
        ch = self.changes.get(p["change_id"])
        if ch is None:
            return self._r(False, "UNKNOWN_CHANGE")
        if ch["state"] != "IMPLEMENTING":
            return self._r(False, "BAD_STATE")
        if p["actor"] != ch["executor"]:
            return self._r(False, "FORBIDDEN")
        ch["state"] = "CLOSED_SUCCESS" if p["outcome"] == "SUCCESS" else "CLOSED_FAILED"
        return self._r(True, "OK")

    def _cancel(self, tick, p):
        ch = self.changes.get(p["change_id"])
        if ch is None:
            return self._r(False, "UNKNOWN_CHANGE")
        if ch["state"] != "PROPOSED":
            return self._r(False, "BAD_STATE")
        if p["actor"] != ch["proposer"] and not self._active_user(p["actor"], "MANAGER"):
            return self._r(False, "FORBIDDEN")
        ch["state"] = "CANCELLED"
        return self._r(True, "OK")

    # ------------------------------------------------------------ read model
    def view(self, change_id):
        ch = self.changes.get(change_id)
        if ch is None:
            return None
        return {"change_id": ch["id"], "state": ch["state"], "tier": self.tier(ch["ci_ids"]),
                "blast_radius": sorted(self.blast(ch["ci_ids"])),
                "content_hash": content_hash(ch["ci_ids"], ch["window"], ch["runbook_ids"]),
                "valid_approvers": sorted(self.valid_approvals(ch, self.now)), "executor": ch["executor"]}
