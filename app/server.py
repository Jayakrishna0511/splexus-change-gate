"""HTTP API (contract/README.md), built on the standard library only.

  POST /v1/events              one event or a JSON array of events
  GET  /v1/changes/{change_id} read model, or 404 {"error": "NOT_FOUND"}

Run:  python -m app.server        (env: PORT=8080, DATA_DIR=./data)
"""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

from .store import GateService

CHANGES_PREFIX = "/v1/changes/"


def make_handler(service):
    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, status, body):
            data = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            if urlsplit(self.path).path != "/v1/events":
                return self._send_json(404, {"error": "NOT_FOUND"})
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length) or b"null")
            except (ValueError, UnicodeDecodeError):
                # Not JSON at all: there are no events to answer one by one.
                return self._send_json(400, {"error": "MALFORMED"})
            events = body if isinstance(body, list) else [body]
            self._send_json(200, service.submit(events))

        def do_GET(self):
            path = urlsplit(self.path).path
            if not path.startswith(CHANGES_PREFIX):
                return self._send_json(404, {"error": "NOT_FOUND"})
            view = service.view(unquote(path[len(CHANGES_PREFIX):]))
            if view is None:
                return self._send_json(404, {"error": "NOT_FOUND"})
            self._send_json(200, view)

        def log_message(self, fmt, *args):   # keep test output quiet
            if os.environ.get("ACCESS_LOG"):
                super().log_message(fmt, *args)

    return Handler


def make_server(data_dir, host="0.0.0.0", port=8080):
    return ThreadingHTTPServer((host, port), make_handler(GateService(data_dir)))


def main():
    port = int(os.environ.get("PORT", "8080"))
    data_dir = os.environ.get("DATA_DIR", "./data")
    server = make_server(data_dir, port=port)
    print(f"Change Gate listening on :{port}, data in {data_dir}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
