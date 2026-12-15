"""Durable state and replay memory across restarts (store.py)."""
import glob
import json
import os
import tempfile
import unittest

import helpers  # noqa: F401  (sets sys.path)

from app.store import GateService

SCENARIOS = sorted(glob.glob(os.path.join(os.path.dirname(__file__), "..", "sample_data", "scenarios", "*.json")))


def load_events(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)["events"]


def all_views(service):
    return {cid: service.view(cid) for cid in sorted(service.gate.changes)}


class RestartTests(unittest.TestCase):
    def test_restart_at_every_event_boundary_gives_identical_results(self):
        """Uninterrupted run == run with a restart after event k, for every k."""
        for path in SCENARIOS:
            events = load_events(path)
            with tempfile.TemporaryDirectory() as d:
                reference = GateService(d)
                expected_results = reference.submit(events)
                expected_views = all_views(reference)

            for k in range(len(events) + 1):
                with self.subTest(scenario=os.path.basename(path), restart_after=k), \
                        tempfile.TemporaryDirectory() as d:
                    first = GateService(d).submit(events[:k])
                    restarted = GateService(d)                # a fresh process, same disk
                    second = restarted.submit(events[k:])
                    self.assertEqual(first + second, expected_results)
                    self.assertEqual(all_views(restarted), expected_views)

    def test_replay_memory_survives_restart(self):
        with tempfile.TemporaryDirectory() as d:
            freeze = {"event_id": "f1", "type": "FREEZE", "tick": 1, "payload": {"from_tick": 5, "to_tick": 1}}
            self.assertEqual(GateService(d).submit([freeze])[0]["code"], "BAD_WINDOW")
            fixed = dict(freeze, payload={"from_tick": 1, "to_tick": 5})   # same id, new content
            self.assertEqual(GateService(d).submit([fixed])[0]["code"], "BAD_WINDOW")
            self.assertEqual(GateService(d).gate.freezes, [])

    def test_now_survives_restart(self):
        with tempfile.TemporaryDirectory() as d:
            GateService(d).submit([{"event_id": "1", "type": "FREEZE", "tick": 42,
                                    "payload": {"from_tick": 1, "to_tick": 2}}])
            self.assertEqual(GateService(d).gate.now, 42)

    def test_torn_last_line_is_dropped(self):
        """A crash in the middle of a write must not corrupt the log."""
        with tempfile.TemporaryDirectory() as d:
            service = GateService(d)
            service.submit([{"event_id": "1", "type": "FREEZE", "tick": 1,
                             "payload": {"from_tick": 1, "to_tick": 2}}])
            with open(service.log.path, "a", encoding="utf-8") as f:
                f.write('{"event_id": "2", "type": "FRE')        # half-written, never acknowledged
            restarted = GateService(d)
            self.assertEqual(restarted.gate.freezes, [(1, 2)])
            restarted.submit([{"event_id": "3", "type": "FREEZE", "tick": 2,
                               "payload": {"from_tick": 3, "to_tick": 4}}])
            self.assertEqual(GateService(d).gate.freezes, [(1, 2), (3, 4)])


if __name__ == "__main__":
    unittest.main()
