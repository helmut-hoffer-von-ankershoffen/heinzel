"""Stands in for hz's side of the places a person named, to try the app in a simulator (apple/README.md).

`python3 apple/tests/places_stand_in.py PORT [FILE]`. It names places in Lisbon and Porto. `POST /here/lisbon` is the
person saying “I'm here”, `POST /forget/lisbon` that they want it gone; `POST /watch/off` lets no line be watched;
`GET /` shows what the app told. With a FILE it knows all that again after it was stopped, as hz does.
"""

import json
import sys
import uuid
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

MIDDLES = {"lisbon": (38.72, -9.14), "belem": (38.70, -9.21), "porto": (41.15, -8.61)}
state: dict[str, Any] = {"revision": 1, "watch": True, "places": {}, "told": [], "taken": [], "last": None}
kept = Path(sys.argv[2]) if len(sys.argv) > 2 else None


def answer(said: dict[str, Any]) -> dict[str, Any]:
    """What hz says to one body of the app: its lists, and that it has every crossing."""
    new = [each for each in said["crossings"] if each["id"] not in state["taken"]]
    state["told"] += [{**each, "heard": datetime.now(UTC).isoformat()} for each in new]
    state["taken"] += [each["id"] for each in new]
    state["last"] = said
    places = list(state["places"].values())
    return {
        "v": 1,
        "revision": state["revision"],
        "watch": state["watch"],
        "taken": [each["id"] for each in said["crossings"]],
        "places": places,
        "circles": [
            {"id": f"{place['id']}-{metres}", "place": place["id"], "radius": metres}
            for place in places
            for metres in (1000, 900)
        ]
        if state["watch"]
        else [],
    }


class StandIn(BaseHTTPRequestHandler):
    """The door for the app, and one for whoever tries it."""

    def _say(self, content: object) -> None:
        if kept:
            kept.write_text(json.dumps(state))
        body = json.dumps(content, indent=1).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        """What the app told so far."""
        self._say(state)

    def do_POST(self) -> None:
        """A body of the app, or what the person does."""
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        way = self.path.strip("/").split("/")
        if self.path == "/api/_web/device-action/place":
            self._say(answer(json.loads(body)))
            return
        if way[0] == "here" and way[-1] in MIDDLES:
            latitude, longitude = MIDDLES[way[-1]]
            state["places"][way[-1]] = {
                "id": way[-1],
                "point": str(uuid.uuid4()),
                "latitude": latitude,
                "longitude": longitude,
                "asked": datetime.now(UTC).isoformat(),
            }
        elif way[0] == "forget":
            state["places"].pop(way[-1], None)
        elif way[0] == "watch":
            state["watch"] = way[-1] == "on"
        state["revision"] += 1
        self._say({"revision": state["revision"]})

    def log_message(self, *_: object) -> None:
        """Nothing: `GET /` shows it."""


if __name__ == "__main__":
    if kept and kept.exists():
        state.update(json.loads(kept.read_text()))
    HTTPServer(("127.0.0.1", int(sys.argv[1])), StandIn).serve_forever()
