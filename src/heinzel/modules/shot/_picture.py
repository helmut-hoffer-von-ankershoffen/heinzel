"""Take the picture: open the page in a browser of its own, wait until it is there, and look once."""

import base64
import json
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Final

from pydantic import JsonValue

from heinzel import HeinzelError
from heinzel.modules.shot._gate import STAND_IN, Gate
from heinzel.modules.shot._models import Look, Taken
from heinzel.modules.shot._pipe import Browser, Params, arguments

SECONDS: Final = 60.0
"""The longest one picture takes; the session it looks with stands a little longer."""
LOADING_SECONDS: Final = 25.0
"""How long the page may take until it is there; then its picture is taken as it is."""
QUIET_SECONDS: Final = 0.7
"""A page that asked for nothing this long, has every answer and shows nothing as loading is there."""
PATIENT_SECONDS: Final = 8.0
"""How long one request without an answer holds up the picture; of a worker's own file the page never hears the end."""
FIRST_HEIGHT: Final = 900
SHARP: Final = 2
LONGEST_PIXELS: Final = 16_000
"""A browser paints no longer picture than this in one piece."""
TOO_LONG: Final = "The page is longer than one picture: its end is missing."
WINDOW_HIGH: Final = (
    "A part of the page is always as high as the window, so not all of the page is in the picture; --height makes the "
    "window higher."
)

BEFORE: Final = """(() => {
  try {
    sessionStorage.setItem("hz.token", "%(token)s");
    localStorage.setItem("hz.theme", "%(theme)s");
  } catch {}
  const none = class { constructor() { throw new Error("This page is only looked at."); } };
  for (const name of ["WebSocket", "WebTransport", "RTCPeerConnection"]) {
    try { Object.defineProperty(globalThis, name, { value: none }); } catch {}
  }
  try { Object.defineProperty(Navigator.prototype, "serviceWorker", { get: () => undefined }); } catch {}
})();"""
"""Runs in the page, its frames and its workers before their own code: the stand-in for the token, light or dark, and no
line to a server but the requests that pass the gate."""
EVERY_PROCESS: Final[Params] = {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}
"""A sandboxed frame and a worker have a process or thread of their own: each waits until it has `BEFORE` too."""
PANE: Final = """(name) => {
  const pane = name && [...document.querySelectorAll(".workspace-panel")].find((node) => node.dataset.active === name);
  const below = pane && pane.dataset.placement === "below";
"""
"""Begins every script below: the footer pane that was asked for, and whether it lies below the page or beside it."""
READY: Final = """
  const splash = document.getElementById("splash");
  const page = document.getElementById("content") ?? document.body;
  return document.readyState === "complete" && document.fonts.status === "loaded" &&
    (!splash || splash.hidden || getComputedStyle(splash).display === "none") &&
    (!name || Boolean(pane)) && ![page, pane].some((part) => part?.querySelector('[aria-busy="true"]')) &&
    [...document.images].every((image) => image.complete || image.loading === "lazy");
}"""
MISSING: Final = """
  const page = document.getElementById("content") ?? document.body;
  const scrolls = (node) => /auto|scroll/.test(getComputedStyle(node).overflowY);
  const rest = (node) => node.scrollHeight - node.clientHeight;
  const inside = (part) => [...part.querySelectorAll("*")].filter((node) =>
    node.clientWidth >= part.clientWidth * 0.6 && node.clientHeight >= innerHeight * 0.5 && scrolls(node)).map(rest);
  if (below) return Math.max(0, pane.offsetHeight - pane.closest(".workspace-scroll").clientHeight, ...inside(pane));
  const around = [document.scrollingElement];
  for (let node = page; node; node = node.parentElement) if (scrolls(node)) around.push(node);
  return Math.max(0, ...around.map(rest), ...inside(page), ...(pane ? inside(pane) : []));
}"""
"""How much of the page doesn't fit: the page scrolls inside the app, not as a whole document. Of a pane below the page
only the pane counts: the picture shows it, as after a press on its button."""
SHOW: Final = """
  if (below) pane.scrollIntoView({ block: "start", behavior: "instant" });
}"""


def take_picture(program: Path, port: int, token: str, path: str, look: Look) -> Taken:
    """A picture of hz's page `path`, looked at with the session of `token`."""
    with (
        tempfile.TemporaryDirectory(prefix="hz-shot-", ignore_cleanup_errors=True) as folder,
        Browser(arguments(program, Path(folder), port)) as browser,
    ):
        return _Page(browser, Gate(port, token), look).take(path)


class _Page:
    """The one page of a browser."""

    def __init__(self, browser: Browser, gate: Gate, look: Look, clock: Callable[[], float] = time.monotonic) -> None:
        self._browser, self._gate, self._look, self._clock = browser, gate, look, clock
        self._until = clock() + SECONDS
        self._session: str | None = None
        self._open: dict[str, float] = {}
        self._moved = clock()
        self._status = 0
        self._before = ""

    def take(self, path: str) -> Taken:
        """Open the page, wait for it and take its picture.

        Raises:
            HeinzelError: If the page doesn't open or the browser fails.
        """
        address = f"http://127.0.0.1:{self._gate.port}{path}"
        self._prepare()
        gone = self._call("Page.navigate", {"url": address}).get("errorText")
        if gone:
            msg = f"The page {path} did not open ({gone})."
            raise HeinzelError(msg)
        there = self._wait(LOADING_SECONDS)
        if self._status >= 400:  # noqa: PLR2004 - HTTP's first refusal
            msg = f"The page {path} did not open (hz answered {self._status})."
            raise HeinzelError(msg)
        height, scale, missing = self._grow()
        if self._look.pane is not None:
            self._value(SHOW)
            self._wait(5.0)
        shown = self._call("Page.captureScreenshot", {"format": "png"}).get("data")
        if not isinstance(shown, str):
            msg = "The browser gave no picture. Try again."
            raise HeinzelError(msg)
        return Taken(base64.b64decode(shown), height, scale, self._notes(there=there, missing=missing))

    def _prepare(self) -> None:
        """Every request through the gate first of all, then a page as wide, dark and in the language asked for."""
        look = self._look
        self._root("Fetch.enable", {"patterns": [{"urlPattern": "*", "requestStage": "Request"}]})
        context = self._root("Target.createBrowserContext")["browserContextId"]
        target = self._root("Target.createTarget", {"url": "about:blank", "browserContextId": context})["targetId"]
        session = self._root("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
        self._session = str(session)
        self._call("Network.enable")
        self._call("Page.enable")
        self._root("Browser.setDownloadBehavior", {"behavior": "deny", "browserContextId": context})
        agent = str(self._root("Browser.getVersion").get("userAgent", "")).replace("Headless", "")
        self._call("Emulation.setUserAgentOverride", {"userAgent": agent, "acceptLanguage": look.language})
        self._call("Emulation.setLocaleOverride", {"locale": look.language.replace("-", "_")})
        self._call("Emulation.setTouchEmulationEnabled", {"enabled": look.phone})
        theme = "dark" if look.dark else "light"
        features: list[JsonValue] = [
            {"name": "prefers-color-scheme", "value": theme},
            {"name": "prefers-reduced-motion", "value": "reduce"},
        ]
        self._call("Emulation.setEmulatedMedia", {"features": features})
        self._size(look.height or FIRST_HEIGHT, SHARP)
        self._before = BEFORE % {"token": STAND_IN, "theme": theme}
        self._call("Page.addScriptToEvaluateOnNewDocument", {"source": self._before})
        self._call("Target.setAutoAttach", EVERY_PROCESS)

    def _size(self, height: int, scale: int) -> None:
        self._call(
            "Emulation.setDeviceMetricsOverride",
            {"width": self._look.width, "height": height, "deviceScaleFactor": scale, "mobile": self._look.phone},
        )

    def _grow(self) -> tuple[int, int, str | None]:
        """Make the window as high as the page, unless a height was asked for: height, sharpness, what is missing."""
        if self._look.height is not None:
            return self._look.height, SHARP, None
        height, scale, before, last = FIRST_HEIGHT, SHARP, float("inf"), FIRST_HEIGHT
        for _again in range(6):  # a higher window may show more of the page
            missing = self._value(MISSING)
            if not isinstance(missing, int | float) or missing < 1:
                return height, scale, None
            if missing >= before:  # a higher window shows no more: a part has a height of its own, or the window's
                self._size(last, SHARP)
                self._wait(5.0)
                return last, SHARP, WINDOW_HIGH if missing > before else None
            if height >= LONGEST_PIXELS:
                break
            before, last = missing, height
            height = min(height + int(missing) + 1, LONGEST_PIXELS)
            scale = SHARP if height * SHARP <= LONGEST_PIXELS else 1
            self._size(height, scale)
            self._wait(5.0)
        return height, scale, TOO_LONG

    def _wait(self, seconds: float) -> bool:
        """Whether the page was there within `seconds`."""
        self._moved = self._clock()
        end = min(self._moved + seconds, self._until)
        while (now := self._clock()) < end:
            waiting = any(now - since < PATIENT_SECONDS for since in self._open.values())
            if not waiting and now - self._moved >= QUIET_SECONDS and self._value(READY) is True:
                return True
            self._browser.hear(min(end, now + 0.1), self._event)
        return False

    def _notes(self, *, there: bool, missing: str | None) -> tuple[str, ...]:
        notes: list[str] = []
        if not there:
            notes.append("The page was still loading when the picture was taken.")
        if missing:
            notes.append(missing)
        if self._gate.refused:
            notes.append(f"Refused, because a picture only looks: {', '.join(self._gate.refused)}.")
        if self._gate.foreign:
            notes.append(f"Not loaded, because it is not hz: {', '.join(self._gate.foreign)}.")
        return tuple(notes)

    def _value(self, script: str) -> JsonValue:
        expression = f"({PANE}{script})({json.dumps(self._look.pane)})"
        result = self._call("Runtime.evaluate", {"expression": expression, "returnByValue": True}).get("result")
        return result.get("value") if isinstance(result, dict) else None

    def _root(self, method: str, params: Params | None = None) -> Params:
        return self._browser.call(method, params, until=self._until, event=self._event)

    def _call(self, method: str, params: Params | None = None) -> Params:
        return self._browser.call(method, params, self._session, until=self._until, event=self._event)

    def _event(self, message: Params) -> None:
        """Answer the browser's question about a request; note what the page waits for."""
        params, method = message.get("params"), message.get("method")
        if not isinstance(params, dict):
            return
        number = str(params.get("requestId"))
        if method == "Fetch.requestPaused":
            self._moved = self._clock()  # also one of a frame or a worker, whose answers this page does not hear of
            session = message.get("sessionId")
            self._decide(number, params.get("request"), session if isinstance(session, str) else None)
        elif method == "Target.attachedToTarget" and self._before:
            self._guard(str(params.get("sessionId")), params.get("targetInfo"))
        elif method == "Network.requestWillBeSent":
            self._open[number] = self._moved = self._clock()
        elif method in {"Network.responseReceived", "Network.loadingFailed"}:  # an answer that goes on is no waiting
            self._open.pop(number, None)
            self._moved = self._clock()
            response = params.get("response")
            if params.get("type") == "Document" and not self._status and isinstance(response, dict):
                status = response.get("status")
                self._status = status if isinstance(status, int) else 0

    def _guard(self, session: str, target: JsonValue) -> None:
        """Give a frame or worker that has just begun what the page has, and what it begins too; then let it go on."""
        if isinstance(target, dict) and target.get("type") in {"iframe", "page"}:
            self._browser.send("Page.enable", session=session)
            self._browser.send("Page.addScriptToEvaluateOnNewDocument", {"source": self._before}, session)
        self._browser.send("Runtime.evaluate", {"expression": self._before}, session)  # its first document has begun
        self._browser.send("Target.setAutoAttach", EVERY_PROCESS, session)
        self._browser.send("Runtime.runIfWaitingForDebugger", session=session)

    def _decide(self, number: str, request: JsonValue, session: str | None) -> None:
        headers = None
        if isinstance(request, dict) and isinstance(given := request.get("headers"), dict):
            said = {name: str(value) for name, value in given.items()}
            headers = self._gate.headers(str(request.get("method")), str(request.get("url")), said)
        if headers is None:
            self._browser.send("Fetch.failRequest", {"requestId": number, "errorReason": "BlockedByClient"}, session)
            return
        changed: list[JsonValue] = [{"name": name, "value": value} for name, value in headers.items()]
        self._browser.send("Fetch.continueRequest", {"requestId": number, "headers": changed}, session)
