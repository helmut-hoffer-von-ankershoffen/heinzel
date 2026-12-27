"""The sign-ins hz has at remote MCP servers: where, with which tokens, and the press that signs in (ADR 0216).

The tokens of one server lie in this computer's keychain, one entry for each address, and go to that address alone; what
is no secret stands in the notes beside them (`_sign_in_notes`). A token is renewed when it ends or when the server
refuses it, by one process at a time, since a maker may take each renewal once.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.claude._answer_page",
    "heinzel.modules.system.claude._catalogue",
    "heinzel.modules.system.claude._http_client",
    "heinzel.modules.system.claude._oauth",
]

import contextlib
import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from concurrent.futures import wait as wait_for
from dataclasses import replace
from pathlib import Path

from heinzel import HeinzelError
from heinzel.kernel import (
    Credentials,
    Grant,
    GrantStatus,
    SignInLet,
    SignInOutcome,
    SignInProgress,
    SignInStatus,
)
from heinzel.kernel._logging import log_event
from heinzel.modules.system.claude._answer_page import AnswerPage
from heinzel.modules.system.claude._catalogue import canonical, of_one_house, offer_at
from heinzel.modules.system.claude._http_client import is_here
from heinzel.modules.system.claude._oauth import (
    SPARE,
    App,
    Maker,
    SignedIn,
    SignInError,
    SignInOverError,
    TakenBackError,
    find_maker,
    is_from,
    origin,
    page,
    proof,
    register,
    renew,
    revoke,
    trade,
)
from heinzel.modules.system.claude._oauth_http import Ask, NotReachedError
from heinzel.modules.system.claude._sign_in_notes import Entry, SignInNotes, place_of
from heinzel.spec._basic_lets import CredentialLet

logger = logging.getLogger("heinzel.claude")

SERVICE = "heinzel.system.claude.sign-in"
"""Under which name the keychain keeps them; the entry itself is named after its place."""
WAIT = 300.0
"""Seconds the maker's page may stay open before the press is over."""
USE = "use"
OVER = "The sign-in there has ended; press Connect to sign in again"


class SignInBook(SignInNotes):
    """The sign-ins of one person; `folder` holds the notes, `credentials` leads to the keychain."""

    def __init__(
        self,
        folder: Path | None,
        credentials: Credentials,
        *,
        ask: Callable[[str], Ask] = Ask,
        now: Callable[[], float] = time.time,
    ) -> None:
        """Without a folder nobody is signed in anywhere."""
        super().__init__(folder)
        self._credentials = credentials
        self.ask = ask
        self.now = now
        self._held: dict[str, tuple[str, SignedIn]] = {}

    # --- the keychain

    def _in(self, address: str) -> tuple[Credentials, CredentialLet]:
        let = CredentialLet(name=place_of(address), purpose="Your sign-in at an MCP server", service=SERVICE)
        return Credentials(self._credentials.backend, [("heinzel.system.claude", let)]), let

    def _read(self, address: str, *, anew: bool = False) -> SignedIn | None:
        """The sign-in at `address`, from memory while the file says that it is the same.

        Raises:
            SignInError: If what the keychain holds is damaged.
        """
        entry = self.entry(address)
        if not entry.since:
            self._held.pop(address, None)
            return None
        held = self._held.get(address)
        if held is not None and held[0] == entry.stamp and not anew:
            return held[1]
        credentials, let = self._in(address)
        text = credentials.get(let)
        if text is None:
            return None
        signed = SignedIn.read(text)
        if canonical(signed.address) != canonical(address):
            msg = "The sign-in hz keeps for this place is for another one; sign in again"
            raise SignInError(msg)
        self._held[address] = (entry.stamp, signed)
        return signed

    def keep(self, signed: SignedIn, since: str) -> SignedIn | None:
        """Put a sign-in into the keychain; the one it takes the place of, if there was one.

        Raises:
            HeinzelError: If the keychain does not take it.
        """
        with self._alone(signed.address):
            before = None
            with contextlib.suppress(SignInError):
                before = self._read(signed.address, anew=True)
            self._store(signed, Entry(since=since, account=signed.tokens.account, wants=True))
            return before

    def _store(self, signed: SignedIn, entry: Entry) -> None:
        credentials, let = self._in(signed.address)
        credentials.set(let, signed.text())
        self._note(signed.address, lambda _: entry)
        self._held[signed.address] = (self.entry(signed.address).stamp, signed)

    # --- using it

    def bearer(self, address: str, refused: str = "") -> str | None:
        """The token for `address`, renewed when it ends or when the server refused `refused`; None without a sign-in.

        Raises:
            SignInOverError: If the maker no longer takes the sign-in.
            HeinzelError: If the keychain or the maker does not answer.
        """
        signed = self._read(address)
        if signed is None:
            return None
        if self.entry(address).over:
            raise SignInOverError(OVER)
        if signed.tokens.access != refused and not self._ends(signed):
            return signed.tokens.access
        with self._alone(address):
            signed = self._read(address, anew=True)
            if signed is None:
                return None
            if signed.tokens.access != refused and not self._ends(signed):
                return signed.tokens.access  # another process renewed it while this one waited
            return self._renewed(signed, refused)

    def _ends(self, signed: SignedIn) -> bool:
        return bool(signed.tokens.until) and self.now() > signed.tokens.until - SPARE

    def _renewed(self, signed: SignedIn, refused: str) -> str:
        """A new token in place of the one `signed` has; the caller is `_alone` there.

        Raises:
            SignInOverError: If the maker no longer takes the sign-in.
            HeinzelError: If it does not answer, and the token has ended.
        """
        entry = self.entry(signed.address)
        try:
            tokens = renew(self.ask(signed.address), signed, self.now())
        except SignInOverError:
            self._note(signed.address, lambda before: replace(before, over=True))
            log_event(logger, "claude.sign_in.over", level=logging.WARNING)
            raise SignInOverError(OVER) from None
        except HeinzelError:
            if signed.tokens.access != refused and self.now() < signed.tokens.until:
                return signed.tokens.access  # it still holds for a moment
            raise
        self._store(replace(signed, tokens=tokens), replace(entry, account=tokens.account or entry.account))
        return tokens.access

    def forget(self, address: str) -> bool:
        """Sign out: take it out of the keychain, then tell the maker; whether that one heard it.

        Raises:
            HeinzelError: If the keychain does not let it go.
        """
        with self._alone(address):
            signed = None
            with contextlib.suppress(SignInError):
                signed = self._read(address, anew=True)
            credentials, let = self._in(address)
            credentials.delete(let)
            self._held.pop(address, None)
            self._note(address, lambda entry: Entry(wants=entry.wants))
        return signed is not None and revoke(self.ask(address), signed)


def _unless_taken_back[T](stop: threading.Event, work: Callable[[], T]) -> T:
    """What `work` finds out, but no later than the person takes the press back.

    It asks strangers, each of whom may take long; what it still hears after that is used by nobody.

    Raises:
        TakenBackError: If the press was taken back.
    """
    found = Future[T]()

    def works() -> None:
        try:
            found.set_result(work())
        except Exception as exc:  # noqa: BLE001 - the one who waits gets it
            found.set_exception(exc)

    threading.Thread(target=works, daemon=True).start()
    while not wait_for([found], 0.1).done:
        if stop.is_set():
            raise TakenBackError
    return found.result()


class RemoteSignIn:
    """The sign-in at one remote server, run by the sign-in of hz's connectors (ADR 0136)."""

    def __init__(self, book: SignInBook, name: str, address: str, *, done: Callable[[], None] = lambda: None) -> None:
        """Sign in at `address`, which people call `name`; `done` is called when that changed."""
        self._book, self._name, self._address, self._done = book, name, address, done

    def let(self, place: str) -> SignInLet:
        """What the connectors' sign-in runs, by the name of its place."""
        return SignInLet(name=place, factory=lambda: self, grants=(self._grant(),))

    def _grant(self) -> Grant:
        return Grant(id=USE, title=f"Use {self._name}", explanation=f"What {self._name} asks you for.", default=True)

    def status(self, *, live: bool) -> SignInStatus:
        """Whether somebody is signed in, from what hz keeps; the maker is not asked."""
        entry = self._book.entry(self._address)
        granted = GrantStatus(grant=self._grant(), state="granted" if entry.since else "missing", needed=True)
        return SignInStatus(
            signed_in=bool(entry.since),
            account=entry.account,
            grants=[granted],
            problem="The sign-in has ended" if entry.over else "",
            live=live,
        )

    def sign_in(
        self, grants: frozenset[str], progress: Callable[[SignInProgress], None], stop: threading.Event
    ) -> SignInOutcome:
        """Register hz at the maker, show its page, and keep what it gives after the person's yes."""
        del grants
        try:
            return self._signed_in(progress, stop)
        except TakenBackError:
            return SignInOutcome(state="cancelled", message="Nothing was changed.")
        except NotReachedError as exc:
            return self._ended(f"{exc}. Nothing was changed; try again.")
        except SignInError as exc:
            return self._ended(f"{exc}.")
        except OSError as exc:
            return self._ended(f"hz could not wait for the answer on this computer ({type(exc).__name__}). Try again.")

    @staticmethod
    def _ended(message: str) -> SignInOutcome:
        log_event(logger, "claude.sign_in.failed", level=logging.WARNING)
        return SignInOutcome(state="failed", message=message)

    def _signed_in(self, progress: Callable[[SignInProgress], None], stop: threading.Event) -> SignInOutcome:
        """The steps of one press.

        Raises:
            SignInError: If the maker does not take part, or the press was taken back.
        """
        scheme, host, _ = origin(self._address)
        if scheme != "https" and not is_here(host):
            msg = "The server is not reached over https, so hz does not sign in there"
            raise SignInError(msg)
        ask, offer = self._book.ask(self._address), offer_at(self._address)
        unsaid, bare = (offer.unsaid, offer.bare) if offer is not None else (False, False)
        maker = _unless_taken_back(stop, lambda: find_maker(ask, self._address, unsaid=unsaid, bare=bare))
        answers = AnswerPage()
        try:
            outcome = self._pressed(maker, answers, progress, stop)
            answers.signed_in = outcome.state == "succeeded"
            return outcome
        finally:
            answers.close()

    def _pressed(
        self, maker: Maker, answers: AnswerPage, progress: Callable[[SignInProgress], None], stop: threading.Event
    ) -> SignInOutcome:
        """From the maker's page to the sign-in in the keychain.

        Raises:
            SignInError: If the maker does not take part.
            TakenBackError: If the press was taken back.
            HeinzelError: If the keychain does not take the sign-in, which is over then.
        """
        ask = self._book.ask(self._address)
        app, redirect = _unless_taken_back(stop, lambda: self._registered(ask, maker, answers))
        verifier, challenge = proof()
        if stop.is_set():
            raise TakenBackError
        address = page(maker, app, redirect, answers.state, challenge)
        progress(SignInProgress(url=address, finish_on="host", asks=self._asks(maker)))
        said = answers.wait(stop, WAIT)
        if said is None:
            if stop.is_set():
                raise TakenBackError
            minutes = round(WAIT / 60)
            return SignInOutcome(state="timed-out", message=f"No yes came within {minutes} minutes. Try again.")
        if not said.code:
            return SignInOutcome(state="failed", message=f"{self._name} was told no, so nothing was changed.")
        if not is_from(maker, said.issuer):
            msg = "The answer came from another maker, so hz did not use it"
            raise SignInError(msg)
        form = {"code": said.code, "redirect_uri": redirect, "code_verifier": verifier}
        now = self._book.now()
        tokens = trade(ask, maker, app, form, now)
        signed = SignedIn(self._address, maker, app, tokens, now)
        if stop.is_set():  # the person took it back while hz still asked
            revoke(ask, signed)
            raise TakenBackError
        try:
            before = self._book.keep(signed, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)))
        except HeinzelError:
            revoke(ask, signed)
            raise
        if before is not None:  # nobody uses it any more; the person does not wait for that
            threading.Thread(target=revoke, args=(ask, before)).start()
        log_event(logger, "claude.sign_in.done")
        self._done()
        return SignInOutcome(state="succeeded", message=f"{self._name} is connected.", account=tokens.account)

    def _asks(self, maker: Maker) -> str:
        """Who sends the person to whose page, where that is not one house; empty where it is.

        A server may name the page of another maker. A yes there would hand that maker's sign-in to the server.
        """
        here, there = origin(self._address)[1], origin(maker.authorize)[1]
        if of_one_house(here, there, known=offer_at(self._address) is not None):
            return ""
        return f"{here} asks you to sign in at {there}, and gets what you allow there."

    def _registered(self, ask: Ask, maker: Maker, answers: AnswerPage) -> tuple[App, str]:
        """Hz as an app of this maker, and the address it sends the answer to.

        Raises:
            SignInError: If the maker does not let an app register itself, or takes no address on this computer.
        """
        for host in ("127.0.0.1", "localhost"):
            redirect = answers.redirect(host)
            try:
                app = register(ask, maker, redirect)
            except SignInError as exc:
                if not maker.register:
                    self._book.closed(self._address, str(exc))
                raise
            if app is not None:
                return app, redirect
        msg = "The maker sends nobody back to an app on this computer, so hz can't sign in there"
        self._book.closed(self._address, msg)
        raise SignInError(msg)

    def sign_out(self) -> str:
        """Forget the sign-in here, and tell the maker."""
        told = self._book.forget(self._address)
        self._done()
        log_event(logger, "claude.sign_in.out", told=told)
        if told:
            return f"{self._name} is no longer connected, and it was told so."
        return f"{self._name} is no longer connected. Its own page may still list hz among its apps."


__all__ = ["RemoteSignIn", "SignInBook"]
