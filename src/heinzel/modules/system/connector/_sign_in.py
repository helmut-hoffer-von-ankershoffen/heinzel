"""Sign-ins hz runs for the person through a connector's own provider, without a terminal (ADR 0136).

The provider drives the vendor's tool; this service only decides which grants to ask for, runs one sign-in per
connector in a thread of the serving process, keeps its progress for the web app to poll, stops it on cancel or at
`TIMEOUT`, and opens the vendor's consent page on this machine when asked. It never sees, keeps or logs a secret: a
provider reports a consent page and plain words, nothing else, and nothing here writes a log.
"""

__lazy_modules__ = [
    "heinzel.modules.system.connector._models",
]

import secrets
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import override

from heinzel import Credentials, HeinzelError, Kernel, Prompter
from heinzel.kernel import (
    CAPABILITIES,
    FLOW_ENDED,
    CapabilityView,
    CredentialLet,
    GrantStatus,
    ProviderLet,
    SignInLet,
    SignInOutcome,
    SignInProgress,
    SignInProvider,
    SignInStatus,
)
from heinzel.modules.system.connector._models import Access, SignInFlow
from heinzel.services.core._computer import computer_name
from heinzel.services.core._sign_in_grants import SignInGrants
from heinzel.services.session._tool_places import GONE, PLACE, McpPlaces, SignInsNow

TIMEOUT = 900.0
"""Seconds a sign-in may wait for the person's consent before its tool is stopped."""
KEPT = 20
"""Ended sign-ins kept for polling; older ones are forgotten."""
_STOP_GRACE = 10.0
"""Seconds a waiting caller gives a stopped provider to return."""


def _now() -> datetime:
    return datetime.now(UTC)


def _open(url: str) -> None:
    """Open `url` in this machine's default browser: macOS `open`, elsewhere `xdg-open`; an argument list."""
    command = ["/usr/bin/open", url] if sys.platform == "darwin" else ["xdg-open", url]
    subprocess.run(command, check=True, capture_output=True, timeout=15)  # noqa: S603 - fixed program, https URL


def _tell(prompter: Prompter, update: SignInProgress) -> None:
    """Say in the terminal where to sign in, and what to know before."""
    if update.asks:
        prompter.say(update.asks)
    prompter.say(f"Sign in on this page: {update.url}")
    if update.code:
        prompter.say(f"Enter this code there: {update.code}")
    if update.asks:
        prompter.say("hz didn't open it. Open it yourself if that is where you want to sign in.")


def wanted(statuses: list[GrantStatus], allow: frozenset[str]) -> frozenset[str]:
    """The complete set to ask for: what holds or is needed now, defaults nothing confirms either way, and `allow`.

    A vendor that replaces its scopes on every sign-in must be given all it should keep, so a grant already
    `granted` stays; a `missing` default stays out unless needed, since the person removed it.
    """
    keep = {
        s.grant.id for s in statuses if s.state == "granted" or s.needed or (s.grant.default and s.state == "unknown")
    }
    return frozenset(keep | allow)


@dataclass(slots=True)
class _Running:
    flow: SignInFlow
    stop: threading.Event = field(default_factory=threading.Event)
    done: threading.Event = field(default_factory=threading.Event)
    timer: threading.Timer | None = None
    timed_out: bool = False
    cancelled: bool = False


class SignIns(SignInsNow):
    """Runs and tracks connector sign-ins in this process; the web app polls them, the CLI waits for one.

    A place of the person's Heinzels signs in the same way: an MCP server, by the name of its row (ADR 0216).
    """

    def __init__(self, kernel: Kernel) -> None:
        """Work on the kernel, injected."""
        self._kernel = kernel
        self._lock = threading.Lock()
        self._flows: dict[str, _Running] = {}
        self.clock: Callable[[], datetime] = _now
        self.opener: Callable[[str], None] = _open
        self.timeout = TIMEOUT
        self._grants = SignInGrants(kernel.settings.state_dir)

    def _let(self, name: str) -> SignInLet:
        lets = {record.qualname: let for record, let in self._kernel.lets(SignInLet)}
        if name not in lets and (place := self._place(name)) is not None:
            return place[1]
        if name.startswith(PLACE):
            raise HeinzelError(GONE)
        if name not in lets:
            known = ", ".join(sorted(lets)) or "none is installed"
            msg = (
                f"{name!r} has no sign-in hz can run; the connectors that have one are: {known}. "
                "`hz system connector list` shows how to sign the others in."
            )
            raise HeinzelError(msg)
        return lets[name]

    def _place(self, name: str) -> tuple[str, SignInLet] | None:
        """The place of this name with its sign-in, if hz can sign in there."""
        return self._kernel.resolve(McpPlaces).sign_in(name) if self._kernel.provides(McpPlaces) else None

    def title(self, name: str) -> str | None:
        """What people call the place of this name; None if it is none."""
        place = self._place(name)
        return place[0] if place is not None else None

    @override
    def running(self, name: str) -> str | None:
        """The sign-in of `name` that waits for the person now, by its id."""
        flow = self._latest(name)
        return flow.id if flow is not None and flow.state not in FLOW_ENDED else None

    def _provider(self, let: SignInLet) -> SignInProvider:
        return self._kernel.call(let.factory)

    def supported(self) -> frozenset[str]:
        """The connectors with a sign-in hz can run, by qualified name."""
        return frozenset(record.qualname for record, _ in self._kernel.lets(SignInLet))

    def _status(self, let: SignInLet, *, live: bool) -> SignInStatus:
        """The provider's status with every declared grant listed; a failing provider is an unknown status."""
        try:
            status = self._provider(let).status(live=live)
        except HeinzelError as exc:
            status = SignInStatus(signed_in=None, problem=str(exc), live=live)
        except Exception as exc:  # noqa: BLE001 - isolate plugins; their messages may carry what a page shouldn't show
            status = SignInStatus(
                signed_in=None, problem=f"the sign-in status failed ({type(exc).__name__})", live=live
            )
        known = {s.grant.id for s in status.grants}
        missing = [GrantStatus(grant=g, state="unknown", needed=False) for g in let.grants if g.id not in known]
        declared = {g.id for g in let.grants}
        return status.model_copy(update={"grants": [s for s in status.grants if s.grant.id in declared] + missing})

    def store(self, name: str, secret: str, value: str, credentials: Credentials) -> None:
        """Keep a secret the person pasted for `name`'s sign-in in the credential store.

        Only a secret the provider asks for can be written, and only a credential its own distribution declares.

        Raises:
            HeinzelError: If the sign-in asks for no such secret, the value is blank or begins as no such value does,
                or the store refuses it. The message never holds the value.
        """
        let = self._let(name)
        asked = {s.name: s for s in self._status(let, live=False).secrets}
        owner = next(r.origin.distribution for r, found in self._kernel.lets(SignInLet) if found is let)
        declared = [
            credential
            for record, credential in self._kernel.lets(CredentialLet)
            if credential.name == secret and record.origin.distribution == owner
        ]
        if secret not in asked or not declared:
            msg = f"{name}'s sign-in asks for no secret named {secret!r}."
            raise HeinzelError(msg)
        if not (value := value.strip()):
            msg = "Nothing was entered."
            raise HeinzelError(msg)
        if not value.startswith(begins := asked[secret].begins):
            msg = f"This is another value: the one asked for here begins with {begins}"
            raise HeinzelError(msg)
        credentials.set(declared[0], value)

    def access(self, name: str, title: str, *, live: bool = False) -> Access:
        """`name`'s sign-in status, what one press would ask for, and its latest sign-in run here.

        Raises:
            HeinzelError: If the connector has no sign-in hz can run.
        """
        let = self._let(name)
        status = self._status(let, live=live)
        asks = self._asks(name, let, status)
        return Access(
            name=name,
            title=title,
            status=status,
            asks=[grant.id for grant in let.grants if grant.id in asks],
            remembered=self._grants.of(name) is not None,
            computer=computer_name(),
            flow=self._latest(name),
        )

    def _asks(
        self, name: str, let: SignInLet, status: SignInStatus, allow: frozenset[str] = frozenset()
    ) -> frozenset[str]:
        """What a sign-in asks for: what holds or is needed, and `allow`; without it, what was allowed last time.

        Of last time, only what the vendor does not say the person took back there, and nothing for a capability the
        person has since given to another connector or to none. With nothing of all that, a first sign-in's defaults.
        """
        if not allow:
            removed = {s.grant.id for s in status.grants if s.state == "missing"} if status.signed_in else set[str]()
            before = (self._grants.of(name) or frozenset()) - removed
            allow = frozenset(
                grant.id for grant in let.grants if grant.id in before and not self._declined(name, grant.capability)
            )
        return wanted(status.grants, allow) or frozenset(g.id for g in let.grants if g.default)

    def _declined(self, name: str, capability: str | None) -> bool:
        """Whether the person chose something other than connector `name` for `capability`, `none` included."""
        if capability is None or capability not in CAPABILITIES:
            return False
        serving, how = self._kernel.resolve(CapabilityView).bindings(capability)
        own = {
            provider.adapter
            for record, provider in self._kernel.lets(ProviderLet)
            if record.qualname == name and provider.capability == capability
        }
        return how in {"configured", "off"} and own.isdisjoint(serving)

    def _latest(self, name: str) -> SignInFlow | None:
        with self._lock:
            mine = [r.flow for r in self._flows.values() if r.flow.connector == name]
        return mine[-1].model_copy(deep=True) if mine else None

    def connect(
        self, name: str, allow: frozenset[str], *, wait: bool, prompter: Prompter, show: bool = False
    ) -> SignInFlow:
        """Start `name`'s sign-in asking for what it holds or needs plus `allow`; wait for it when `wait`.

        With nothing in `allow` it adds what the person allowed last time, so that one press never asks for more.

        A sign-in of the same connector still running is stopped first: the person asked again. With `show` the
        consent page opens in this computer's browser as soon as the tool names it, so one press is enough; one that
        finishes anywhere is left to the browser at hand, unless the caller waits here.

        Raises:
            HeinzelError: If there is no such sign-in, a grant in `allow` is unknown, or its tool can't run.
            KeyboardInterrupt: If the person stops a waiting sign-in; its tool is stopped first.
        """
        let = self._let(name)
        declared = {g.id for g in let.grants}
        if unknown := sorted(allow - declared):
            msg = f"{name} has no grant {', '.join(unknown)}; its grants are: {', '.join(sorted(declared))}."
            raise HeinzelError(msg)
        status = self._status(let, live=True)
        if status.tool != "ready":
            fix = f" Install it: {status.install}" if status.install else ""
            msg = f"{name}'s sign-in can't run: {status.problem or 'its tool is ' + status.tool}.{fix}"
            raise HeinzelError(msg)
        grants = self._asks(name, let, status, allow)
        provider = self._provider(let)
        running = _Running(
            SignInFlow(
                id=secrets.token_urlsafe(9),
                connector=name,
                state="starting",
                grants=sorted(grants),
                started_at=self.clock(),
            )
        )
        with self._lock:
            others = [r for r in self._flows.values() if r.flow.connector == name and r.flow.state not in FLOW_ENDED]
            for other in others:
                other.cancelled = True
                other.stop.set()
            self._flows[running.flow.id] = running
            self._forget()
        for other in others:  # its tool may hold the vendor's loopback callback port the new one needs
            other.done.wait(_STOP_GRACE)
        progress = self._reporter(running, prompter if wait else None, show=show or wait)
        thread = threading.Thread(target=self._run, args=(running, let, provider, grants, progress), daemon=True)
        running.timer = threading.Timer(self.timeout, self._expire, args=(running,))
        running.timer.daemon = True
        thread.start()
        running.timer.start()
        if wait:
            try:
                running.done.wait()
            except KeyboardInterrupt:  # Ctrl-C in the terminal: stop the vendor's tool rather than orphan it
                running.cancelled = True
                running.stop.set()
                running.done.wait(_STOP_GRACE)
                raise
        return self.flow(running.flow.id)

    def _reporter(
        self, running: _Running, prompter: Prompter | None, *, show: bool
    ) -> Callable[[SignInProgress], None]:
        """What the provider calls with the consent page: opened here once with `show`; a waiting caller is told.

        A page that finishes anywhere opens here only for a caller who waits here: the web app offers it in the
        browser at hand.
        """
        shown = threading.Event()

        def progress(update: SignInProgress) -> None:
            with self._lock:
                if running.flow.state in FLOW_ENDED or running.stop.is_set():
                    return
                running.flow = running.flow.model_copy(update={"state": "waiting", "progress": update})
            if not show or shown.is_set() or (prompter is None and update.finish_on != "host"):
                return
            shown.set()
            if prompter is not None:
                _tell(prompter, update)
            if update.asks:  # the page is of another house than the place: the person decides whether it opens
                return
            if self._show(running, update.url) and prompter is not None:
                prompter.say("No browser opened here: open the page yourself, on this machine.")

        return progress

    def _show(self, running: _Running, url: str) -> str | None:
        """Open the consent page here and note on the sign-in whether a browser took it.

        What went wrong, else empty; None when the sign-in was told to stop, after which nothing opens any more.
        """
        if running.stop.is_set():
            return None
        problem = ""
        try:
            self.opener(url)
        except (OSError, subprocess.SubprocessError) as exc:
            problem = type(exc).__name__
        with self._lock:
            running.flow = running.flow.model_copy(update={"opened": not problem})
        return problem

    def _run(
        self,
        running: _Running,
        let: SignInLet,
        provider: SignInProvider,
        grants: frozenset[str],
        progress: Callable[[SignInProgress], None],
    ) -> None:
        # Ends the flow whatever escapes the provider, `SystemExit` included, so no caller waits on it forever.
        outcome = SignInOutcome(state="failed", message="The sign-in stopped unexpectedly.")
        try:
            outcome = provider.sign_in(grants, progress, running.stop)
            if outcome.state == "succeeded":
                self._grants.keep(running.flow.connector, grants)
                if not outcome.account:  # the person must see whose account it is: a strange one is noticed only so
                    outcome = outcome.model_copy(update={"account": self._status(let, live=True).account})
        except HeinzelError as exc:
            outcome = SignInOutcome(state="failed", message=str(exc))
        except Exception as exc:  # noqa: BLE001 - isolate plugins; their messages may carry what a page shouldn't show
            outcome = SignInOutcome(state="failed", message=f"The sign-in failed ({type(exc).__name__}).")
        finally:
            self._end(running, outcome)

    def _end(self, running: _Running, outcome: SignInOutcome) -> None:
        """Record how the sign-in ended, then release whoever waits for it, even if recording fails."""
        state = outcome.state
        message = outcome.message
        if running.timed_out and state != "succeeded":
            state, message = "timed-out", f"No consent arrived within {self.timeout / 60:g} minutes; try again."
        elif running.cancelled and state != "succeeded":
            state, message = "cancelled", "The sign-in was cancelled; nothing changed."
        try:
            with self._lock:
                running.flow = running.flow.model_copy(
                    update={"state": state, "message": message, "account": outcome.account, "ended_at": self.clock()}
                )
        finally:
            if running.timer is not None:
                running.timer.cancel()
            running.done.set()

    def _expire(self, running: _Running) -> None:
        if not running.done.is_set():
            running.timed_out = True
            running.stop.set()

    def _forget(self) -> None:
        """Drop the oldest ended sign-ins beyond `KEPT`; called with the lock held."""
        ended = [key for key, r in self._flows.items() if r.flow.state in FLOW_ENDED]
        for key in ended[: max(0, len(self._flows) - KEPT)]:
            del self._flows[key]

    def _running(self, flow: str) -> _Running:
        with self._lock:
            found = self._flows.get(flow)
        if found is None:
            msg = (
                f"No sign-in {flow!r} is known here; it ended long ago or hz restarted. "
                "Start one: hz system connector connect <name>."
            )
            raise HeinzelError(msg)
        return found

    def flow(self, flow: str) -> SignInFlow:
        """The sign-in `flow` as it stands.

        Raises:
            HeinzelError: If no sign-in of that id is known in this process.
        """
        running = self._running(flow)
        with self._lock:
            return running.flow.model_copy(deep=True)

    def cancel(self, flow: str) -> SignInFlow:
        """Stop the sign-in `flow` and its tool; nothing changes in the vendor's account.

        Raises:
            HeinzelError: If no sign-in of that id is known in this process.
        """
        running = self._running(flow)
        if not running.done.is_set():
            running.cancelled = True
            running.stop.set()
            running.done.wait(_STOP_GRACE)
        return self.flow(flow)

    def open(self, flow: str) -> SignInFlow:
        """Open the sign-in's consent page in the default browser of the machine hz runs on.

        Raises:
            HeinzelError: If the sign-in is unknown, has no consent page (yet), ended or stops, or no browser opens.
        """
        running = self._running(flow)
        current = self.flow(flow)
        if current.state in FLOW_ENDED:
            msg = f"The sign-in already ended ({current.state}); start a new one."
            raise HeinzelError(msg)
        if current.progress is None:
            msg = "The sign-in has no consent page yet; try again in a moment."
            raise HeinzelError(msg)
        problem = self._show(running, current.progress.url)
        if problem is None:
            msg = "The sign-in is being stopped; start a new one."
            raise HeinzelError(msg)
        if problem:
            msg = f"No browser opened on this machine ({problem}); open the page there yourself."
            raise HeinzelError(msg)
        return self.flow(flow)

    def disconnect(self, name: str, title: str) -> Access:
        """Sign `name`'s tool out through its own command, then say how it stands.

        Raises:
            HeinzelError: If there is no such sign-in, or its tool can't sign out.
        """
        let = self._let(name)
        message = self._provider(let).sign_out()
        self._grants.forget(name)
        access = self.access(name, title)
        return access.model_copy(update={"message": message})
