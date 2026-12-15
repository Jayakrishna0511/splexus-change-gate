"""Durable storage: an append-only event log, replayed on start-up.

Why a log and not a database of state?
  The Gate is deterministic, so  state = replay(all events ever received).
  Storing the raw input is enough to rebuild *everything* after a restart:
  the changes, the users, the "now" tick and the event_id replay memory.
  There is a single source of truth and no second copy to keep in sync.

Write-ahead: a batch is written and fsync'ed *before* it is applied, so a
response is never sent for events that are not on disk.

File format: one JSON value per line (JSON Lines), UTF-8.
"""
import json
import os
import threading

from .gate import Gate


class EventLog:
    def __init__(self, path):
        self.path = path
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._drop_torn_tail()

    def _drop_torn_tail(self):
        """If the process died mid-write, the last line may be incomplete.

        That batch was never acknowledged, so it is safe to cut it off.
        Truncating keeps the next append from being glued onto garbage.
        """
        if not os.path.exists(self.path):
            return
        with open(self.path, "rb+") as f:
            data = f.read()
            if data and not data.endswith(b"\n"):
                f.truncate(data.rfind(b"\n") + 1)

    def read_all(self):
        if not os.path.exists(self.path):
            return []
        with open(self.path, "r", encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    def append(self, raw_events):
        lines = "".join(json.dumps(e, separators=(",", ":")) + "\n" for e in raw_events)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(lines)
            f.flush()
            os.fsync(f.fileno())


class GateService:
    """A Gate plus its log, safe to call from several HTTP threads."""

    def __init__(self, data_dir):
        self.log = EventLog(os.path.join(data_dir, "events.jsonl"))
        self.gate = Gate()
        self._lock = threading.Lock()
        for raw in self.log.read_all():       # rebuild state after a restart
            self.gate.apply(raw)

    def submit(self, raw_events):
        """Persist, then apply, a batch strictly in order. Returns one result per event."""
        with self._lock:
            self.log.append(raw_events)
            return [self.gate.apply(raw) for raw in raw_events]

    def view(self, change_id):
        with self._lock:
            return self.gate.view(change_id)
