"""Dependency graph, blast radius and tier (rulebook 2.2 and 2.3).

Edges are stored "reversed": for DEPENDS_ON {ci_id: X, depends_on_ci_id: Y}
we record X under dependents[Y], because the question we ask is always
"if Y changes, who is affected?".
"""
from collections import deque


def blast_radius(changed_ci_ids, dependents):
    """Changed CIs plus every CI that depends on them, directly or transitively.

    `dependents` maps a CI id to the set of CI ids that depend on it.
    Breadth-first search with a `seen` set, so cycles terminate.
    """
    seen = set(changed_ci_ids)
    queue = deque(seen)
    while queue:
        ci = queue.popleft()
        for dependent in dependents.get(ci, ()):
            if dependent not in seen:
                seen.add(dependent)
                queue.append(dependent)
    return seen


def tier_for(radius, criticality_of):
    """L3 if max criticality is 3 or size >= 8; L2 if 2 or size >= 4; else L1.

    `criticality_of` maps a CI id to its current criticality (1..3).
    """
    highest = max(criticality_of[ci] for ci in radius)
    size = len(radius)
    if highest == 3 or size >= 8:
        return "L3"
    if highest == 2 or size >= 4:
        return "L2"
    return "L1"
