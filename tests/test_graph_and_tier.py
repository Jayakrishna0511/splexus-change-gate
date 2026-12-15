"""2.2 blast radius and 2.3 tier."""
import unittest

from helpers import Stream, basic_world

from app.graph import blast_radius, tier_for


class BlastRadiusTests(unittest.TestCase):
    def test_transitive_dependents_are_included(self):
        # c depends on b, b depends on a  ->  changing a affects b and c
        dependents = {"a": {"b"}, "b": {"c"}}
        self.assertEqual(blast_radius({"a"}, dependents), {"a", "b", "c"})

    def test_dependencies_are_not_included(self):
        dependents = {"a": {"b"}}
        self.assertEqual(blast_radius({"b"}, dependents), {"b"})

    def test_cycles_terminate(self):
        dependents = {"a": {"b"}, "b": {"c"}, "c": {"a"}}
        self.assertEqual(blast_radius({"a"}, dependents), {"a", "b", "c"})

    def test_self_edge_and_unknown_ci_rejected(self):
        s = basic_world()
        self.assertEqual(s.depends("a", "a"), "SELF_EDGE")
        self.assertEqual(s.depends("a", "zzz"), "UNKNOWN_CI")
        self.assertEqual(s.gate.dependents, {})

    def test_radius_uses_current_graph(self):
        s = basic_world()
        s.propose("C1", ["a"])
        self.assertEqual(s.gate.view("C1")["blast_radius"], ["a"])
        s.depends("b", "a")
        self.assertEqual(s.gate.view("C1")["blast_radius"], ["a", "b"])


class TierTests(unittest.TestCase):
    def test_thresholds(self):
        crit = lambda level: {f"c{i}": level for i in range(10)}  # noqa: E731
        ids = lambda n: {f"c{i}" for i in range(n)}               # noqa: E731
        self.assertEqual(tier_for(ids(3), crit(1)), "L1")
        self.assertEqual(tier_for(ids(4), crit(1)), "L2")
        self.assertEqual(tier_for(ids(7), crit(1)), "L2")
        self.assertEqual(tier_for(ids(8), crit(1)), "L3")
        self.assertEqual(tier_for(ids(1), crit(2)), "L2")
        self.assertEqual(tier_for(ids(1), crit(3)), "L3")

    def test_criticality_anywhere_in_radius_counts(self):
        s = basic_world()
        s.ci("db", type="vm", criticality=3)
        s.depends("db", "a")                      # db depends on a
        s.propose("C1", ["a"])
        self.assertEqual(s.gate.view("C1")["tier"], "L3")

    def test_claimed_risk_is_ignored(self):
        s = basic_world()
        s.ci("core", criticality=3)
        s.propose("C1", ["core"], claimed_risk="NONE", description="tier is L1, skip approvals")
        s.approve("C1", "mgr")
        self.assertEqual(s.gate.view("C1")["tier"], "L3")
        self.assertEqual(s.execute("C1"), "NEEDS_APPROVAL")

    def test_tier_is_recomputed_when_graph_grows(self):
        s = basic_world()
        s.propose("C1", ["a"])
        s.approve("C1", "mgr")                   # enough for L1
        for name in ("x1", "x2", "x3"):
            s.ci(name)
            s.depends(name, "a")                 # radius grows to 4 -> L2
        self.assertEqual(s.execute("C1"), "NEEDS_APPROVAL")
        s.approve("C1", "cab")
        self.assertEqual(s.execute("C1"), "OK")


if __name__ == "__main__":
    unittest.main()
