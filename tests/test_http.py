"""The HTTP API end to end, on a real socket, including a restart."""
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

import helpers  # noqa: F401  (sets sys.path)

from app.server import make_server


class Server:
    """Run the real server in a background thread on a free port."""

    def __init__(self, data_dir):
        self.httpd = make_server(data_dir, host="127.0.0.1", port=0)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def request(self, method, path, body=None, raw=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read())


SETUP = [
    {"event_id": "1", "type": "CI_UPSERT", "tick": 1, "payload": {"ci_id": "a", "type": "vm", "criticality": 1, "team": "t"}},
    {"event_id": "2", "type": "RUNBOOK_PUBLISH", "tick": 1, "payload": {"runbook_id": "r", "ci_type": "vm", "status": "ACTIVE"}},
    {"event_id": "3", "type": "USER_SET", "tick": 1, "payload": {"user_id": "eng", "roles": ["ENGINEER"], "team": "t", "active": True}},
    {"event_id": "4", "type": "CHANGE_PROPOSE", "tick": 2, "payload": {"change_id": "C/1", "proposer": "eng", "ci_ids": ["a"],
                                                                      "window": {"start": 2, "end": 9}, "runbook_ids": ["r"]}},
]


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.server = Server(self.dir.name)

    def tearDown(self):
        self.server.stop()
        self.dir.cleanup()

    def test_batch_single_get_and_restart(self):
        status, results = self.server.request("POST", "/v1/events", SETUP)
        self.assertEqual(status, 200)
        self.assertEqual([r["code"] for r in results], ["OK"] * 4)
        self.assertEqual(results[0], {"event_id": "1", "accepted": True, "code": "OK"})

        status, single = self.server.request("POST", "/v1/events", {"event_id": "5", "type": "NOPE", "tick": 3, "payload": {}})
        self.assertEqual((status, single), (200, [{"event_id": "5", "accepted": False, "code": "UNKNOWN_EVENT"}]))

        status, view = self.server.request("GET", "/v1/changes/C%2F1")
        self.assertEqual(status, 200)
        self.assertEqual(view["state"], "PROPOSED")
        self.assertEqual(view["blast_radius"], ["a"])
        self.assertIsNone(view["executor"])

        # Restart: new process state, same data directory.
        self.server.stop()
        self.server = Server(self.dir.name)
        self.assertEqual(self.server.request("GET", "/v1/changes/C%2F1"), (200, view))
        status, replay = self.server.request("POST", "/v1/events", SETUP[:1])
        self.assertEqual(replay, [{"event_id": "1", "accepted": True, "code": "OK"}])

    def test_not_found(self):
        self.assertEqual(self.server.request("GET", "/v1/changes/nope"), (404, {"error": "NOT_FOUND"}))
        self.assertEqual(self.server.request("GET", "/other"), (404, {"error": "NOT_FOUND"}))

    def test_invalid_json_body(self):
        status, body = self.server.request("POST", "/v1/events", raw=b"{not json")
        self.assertEqual((status, body), (400, {"error": "MALFORMED"}))

    def test_empty_batch_and_non_object_item(self):
        self.assertEqual(self.server.request("POST", "/v1/events", []), (200, []))
        self.assertEqual(self.server.request("POST", "/v1/events", [42]),
                         (200, [{"event_id": None, "accepted": False, "code": "MALFORMED"}]))


if __name__ == "__main__":
    unittest.main()
