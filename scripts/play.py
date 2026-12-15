"""Send a scenario's events to a running Change Gate and print what comes back.

Examples
  python scripts/play.py sample_data/scenarios/s01_lifecycle.json
  python scripts/play.py s01.json --to 8          # only events 1..8
  python scripts/play.py s01.json --from 9        # events 9..end (e.g. after a restart)

If the scenario has published expectations (s01-s03), the results of the events
sent are checked against sample_expected.json. The final views are checked too
when the last event is included.
Expectations assume a fresh service (docker compose down -v; docker compose up).
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request

EXPECTED = os.path.join(os.path.dirname(__file__), "..", "sample_data", "sample_expected.json")


def call(method, url, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return json.loads(err.read())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("scenario")
    parser.add_argument("--url", default="http://localhost:8080")
    parser.add_argument("--from", dest="start", type=int, default=1, help="first event number (1-based)")
    parser.add_argument("--to", dest="end", type=int, default=None, help="last event number (inclusive)")
    parser.add_argument("--brief", action="store_true", help="one line per change instead of the full JSON")
    args = parser.parse_args()

    with open(args.scenario, encoding="utf-8") as f:
        scenario = json.load(f)
    events = scenario["events"]
    chosen = events[args.start - 1: args.end]

    results = call("POST", f"{args.url}/v1/events", chosen)
    for number, (event, result) in enumerate(zip(chosen, results), start=args.start):
        kind = event.get("type") if isinstance(event, dict) else "?"
        print(f"{number:3d}  {str(kind):16s} {result['code']}")

    change_ids = sorted({e["payload"]["change_id"] for e in events
                         if isinstance(e, dict) and isinstance(e.get("payload"), dict)
                         and isinstance(e["payload"].get("change_id"), str)})
    views = {cid: call("GET", f"{args.url}/v1/changes/{cid}") for cid in change_ids}
    if args.brief:
        for cid, view in views.items():
            print(f"     {cid}: {view.get('state', 'NOT_FOUND')}, tier {view.get('tier')}, "
                  f"approvers {view.get('valid_approvers')}")
    else:
        print(json.dumps(views, indent=2))

    with open(EXPECTED, encoding="utf-8") as f:
        expected = json.load(f)["expected"].get(scenario["name"])
    if expected:
        ok = results == expected["results"][args.start - 1: args.end]
        if args.end is None:
            ok = ok and all(views[c] == v for c, v in expected["final_views"].items())
        print("MATCHES sample_expected.json" if ok else "DIFFERS from sample_expected.json")
        sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
