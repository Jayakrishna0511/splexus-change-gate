"""Envelope and payload validation (rulebook 2.1, contract "Event payloads").

This module only answers one question: is this raw JSON value a well-formed
event? It never looks at, or changes, the Gate's state.

Order of checks (documented assumption, the spec does not fix it):
  1. not a JSON object, or bad event_id / tick / payload  -> MALFORMED
  2. missing or unknown `type`                              -> UNKNOWN_EVENT
  3. a payload field missing or of the wrong type           -> MALFORMED
"""
from dataclasses import dataclass

from .codes import MALFORMED, UNKNOWN_EVENT

ROLES = ("ENGINEER", "MANAGER", "CAB_MEMBER", "CAB_CHAIR")


# ---------------------------------------------------------------- field checks
# Each check takes a value and returns True if it has the right shape.

def is_str(v):
    return isinstance(v, str)


def is_int(v):
    # JSON booleans arrive as Python bools, which are a subclass of int.
    # The contract says "booleans are not integers", so exclude them.
    return isinstance(v, int) and not isinstance(v, bool)


def is_bool(v):
    return isinstance(v, bool)


def is_str_list(v):
    return isinstance(v, list) and all(isinstance(item, str) for item in v)


def is_window(v):
    return isinstance(v, dict) and is_int(v.get("start")) and is_int(v.get("end"))


def is_criticality(v):
    return is_int(v) and 1 <= v <= 3


def is_roles(v):
    return is_str_list(v) and all(role in ROLES for role in v)


def one_of(*allowed):
    return lambda v: isinstance(v, str) and v in allowed


# ---------------------------------------------------------------- schemas
# Required payload fields per event type. Extra fields are ignored (they are
# data, never instructions), e.g. `description` and `claimed_risk`.
REQUIRED_FIELDS = {
    "CI_UPSERT": {"ci_id": is_str, "type": is_str, "criticality": is_criticality, "team": is_str},
    "DEPENDS_ON": {"ci_id": is_str, "depends_on_ci_id": is_str},
    "RUNBOOK_PUBLISH": {"runbook_id": is_str, "ci_type": is_str, "status": one_of("ACTIVE", "RETIRED")},
    "USER_SET": {"user_id": is_str, "roles": is_roles, "team": is_str, "active": is_bool},
    "FREEZE": {"from_tick": is_int, "to_tick": is_int},
    "CHANGE_PROPOSE": {"change_id": is_str, "proposer": is_str, "ci_ids": is_str_list,
                       "window": is_window, "runbook_ids": is_str_list},
    "CHANGE_AMEND": {"change_id": is_str, "actor": is_str},
    "APPROVE": {"change_id": is_str, "approver": is_str, "content_hash": is_str},
    "APPROVAL_REVOKE": {"change_id": is_str, "approver": is_str},
    "EXECUTE": {"change_id": is_str, "requester": is_str},
    "COMPLETE": {"change_id": is_str, "actor": is_str, "outcome": one_of("SUCCESS", "FAILED")},
    "CANCEL": {"change_id": is_str, "actor": is_str},
}

# Optional fields: may be absent, but if present must have the right type.
OPTIONAL_FIELDS = {
    "CHANGE_AMEND": {"ci_ids": is_str_list, "window": is_window, "runbook_ids": is_str_list},
}

EVENT_TYPES = frozenset(REQUIRED_FIELDS)


@dataclass(frozen=True)
class Event:
    """A validated event. Handlers can trust every field they read."""
    event_id: str
    type: str
    tick: int
    payload: dict


def validate(raw):
    """Return (Event, None) when valid, or (None, rejection_code)."""
    if not isinstance(raw, dict):
        return None, MALFORMED
    if not (is_str(raw.get("event_id")) and is_int(raw.get("tick")) and isinstance(raw.get("payload"), dict)):
        return None, MALFORMED

    event_type = raw.get("type")
    if not isinstance(event_type, str) or event_type not in EVENT_TYPES:
        return None, UNKNOWN_EVENT

    payload = raw["payload"]
    for field, check in REQUIRED_FIELDS[event_type].items():
        if field not in payload or not check(payload[field]):
            return None, MALFORMED
    for field, check in OPTIONAL_FIELDS.get(event_type, {}).items():
        if field in payload and not check(payload[field]):
            return None, MALFORMED

    return Event(raw["event_id"], event_type, raw["tick"], payload), None
