"""Reply and decide from a push notice without opening the app: one-use grants and the `direct` rule (ADR 0176, 0181).

A device whose action key has the scope gets, in its own sealed copy of a notice, a random one-use **grant**: bound
here to that device, the notice, the actions it allows, the digest of the terms it showed, and 12 hours. The grant is
useless without the device's key, and the device's key does nothing without a grant.

- `reply` (a notice in a Heinzel chat): `{grant, text, id}` goes into that chat as the composer sends it (at most
  4,000 characters, `id` the request id: a retry with the same id and text is the same message).
- `decide` (a notice whose source can show exact terms): `{grant, decision, digest}`. The payload carries the terms,
  their `digest` and `direct`: true only when the complete terms fit (`MAX_TERMS` bytes, whole, never cut). Approve
  needs a `direct` grant; Reject is always allowed. Before acting, the terms are read again: a digest other than the
  one shown answers `refused`, and nothing is decided. The decision goes through the source's own human approval
  path, with the actor "paired device NAME, from a notification".

A grant is spent by its first use, and every other grant of the same notice with it. On success the notice is cleared
from the other devices it went to. Grants are kept hashed in a private file beside the push devices, read strictly.
"""

import contextlib
import fcntl
import hashlib
import json
import logging
import os
import re
import secrets
import threading
from collections.abc import Callable, Generator
from dataclasses import dataclass
from datetime import datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Literal, Protocol

from pydantic import ConfigDict, Field, TypeAdapter, ValidationError

from heinzel import CurrentUser, HeinzelError, Kernel, Notice, OperationLet
from heinzel.kernel import PRIVATE_WRITE, CallIdentity
from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.system.notify._device_action import Answer, DeviceAction
from heinzel.modules.system.notify._push import PushDevice
from heinzel.modules.system.notify._push_payload import CHAT_ROUTE, GrantOffer, actions
from heinzel.spec._model import BaseModel

_EVENTS = get_logger("system.notify")

GRANT_FOR = timedelta(hours=12)
"""How long a grant lives: as long as APNs keeps the push."""
MAX_TERMS = 1400
"""Bytes of terms a notification shows whole; longer terms are never `direct`."""
MAX_REPLY = 4000
"""The composer's limit (ADR 0170); a longer reply is refused, never cut."""
MAX_GRANTS = 500
"""Grants kept at once; when full, the ones closest to expiry go first, so an old grant fails closed."""
MAX_STORE_BYTES = 256 * 1024
GRANT = r"^[A-Za-z0-9_-]{32}$"
DIGEST = r"^[0-9a-f]{64}$"
REQUEST = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$"
SESSION = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
AUDIENCE = "hz-device-action"

SPENT = "This notification can't do that any more. Open Heinzel."
CHANGED = "This changed. Open Heinzel to review."
UNAVAILABLE = "Not sent. Open Heinzel to send your answer."
NOT_DECIDED = "Not decided. Open Heinzel to review."

Decision = Literal["approve", "reject"]
GrantAction = Literal["reply", "approve", "reject"]


class StaleTermsError(Exception):
    """The terms changed since the notice showed them: nothing was decided."""


@dataclass(frozen=True, slots=True)
class DecisionTerms:
    """The exact terms a decision shows the person, and the digest of what it would do (the captured write's)."""

    text: str
    digest: str


class NoticeDecider(Protocol):
    """A notice source that can show its exact terms and decide through its own human approval path (ADR 0068)."""

    def terms(self, notice: Notice) -> DecisionTerms | None:
        """The current exact terms behind `notice`, read afresh; None when there is nothing to decide."""
        ...

    def decide(self, notice: Notice, decision: Decision, digest: str, actor: str) -> None:
        """Approve or reject exactly the terms with `digest`, as `actor`.

        Raises:
            StaleTermsError: If the terms no longer have `digest`; then nothing was decided.
        """
        ...


class Replier(Protocol):
    """Puts a reply into a Heinzel chat as the composer does."""

    def __call__(self, device: PushDevice, session: str, request: str, text: str) -> Answer:
        """Send `text` with request id `request` into chat `session` for `device`; the status and answer."""
        ...


class Grant(BaseModel):
    """One grant as kept: never its id, only the id's hash is the key."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    device: str
    notice: str
    actions: list[GrantAction] = Field(min_length=1, max_length=3)
    digest: str | None = Field(default=None, pattern=DIGEST)
    expires: int
    used: str | None = None
    """The hash of what spent it, for a reply's retry with the same id and text; None: unused."""


_GRANTS = TypeAdapter(dict[str, Grant])


class GrantRefusedError(Exception):
    """The grant can't be used for this: unknown, spent, expired, another device's, or not for this action."""


class GrantStoreError(Exception):
    """The grant store can't be read safely: nothing is accepted and nothing is written until it can."""


def _key(grant: str) -> str:
    return hashlib.sha256(grant.encode()).hexdigest()


class GrantStore:
    """The live grants, in `directory`/action-grants.json (0600), one writer at a time."""

    def __init__(self, directory: Path) -> None:
        """Keep the grants beside the push devices; nothing is written until a grant is issued."""
        self.directory = directory
        self.path = directory / "action-grants.json"

    @contextlib.contextmanager
    def _locked(self) -> Generator[dict[str, Grant]]:
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(self.directory / "action-grants.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                grants = self._read()
                before = dict(grants)
                yield grants
                if grants != before:
                    self._write(grants)
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def _read(self) -> dict[str, Grant]:
        try:
            descriptor = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            return {}
        with os.fdopen(descriptor, "rb") as handle:
            data = handle.read(MAX_STORE_BYTES + 1)
        msg = "The device action grant store is damaged"
        if len(data) > MAX_STORE_BYTES:
            raise GrantStoreError(msg)
        try:
            return _GRANTS.validate_json(data, strict=True)
        except ValueError:
            raise GrantStoreError(msg) from None

    def _write(self, grants: dict[str, Grant]) -> None:
        partial = self.directory / f".action-grants.{os.getpid()}.{secrets.token_hex(6)}"
        descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump({k: v.model_dump() for k, v in grants.items()}, handle, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            partial.replace(self.path)
        finally:
            partial.unlink(missing_ok=True)

    def issue(self, grant: str, kept: Grant, now: datetime) -> None:
        """Keep `grant`; lapsed grants go, and when full the ones closest to expiry.

        Raises:
            GrantStoreError: If the store can't be read safely.
            OSError: If it can't be read or written.
        """
        current = int(now.timestamp())
        with self._locked() as grants:
            for key in [k for k, g in grants.items() if g.expires < current]:
                del grants[key]
            for key in sorted(grants, key=lambda k: grants[k].expires)[: max(0, len(grants) - MAX_GRANTS + 1)]:
                del grants[key]
            grants[_key(grant)] = kept

    def take(self, grant: str, device: str, action: GrantAction, now: datetime, replay: str | None = None) -> Grant:
        """Spend `grant` for `action` by `device`, and every other grant of its notice; the grant as issued.

        A grant spent with the same `replay` (a reply's id and text) is given again, so a retry is the same message.

        Raises:
            GrantRefusedError: If it is unknown, spent, expired, another device's, or not for `action`.
            GrantStoreError: If the store can't be read safely.
            OSError: If it can't be read or written.
        """
        current = int(now.timestamp())
        with self._locked() as grants:
            kept = grants.get(_key(grant))
            if kept is None or kept.device != device or kept.expires < current or action not in kept.actions:
                raise GrantRefusedError
            if kept.used is not None:
                if replay is None or not secrets.compare_digest(kept.used, replay):
                    raise GrantRefusedError
                return kept
            for key in [k for k, g in grants.items() if g.notice == kept.notice]:
                del grants[key]
            grants[_key(grant)] = kept.model_copy(update={"used": replay or "spent"})
            return kept


class _Reply(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    grant: str = Field(pattern=GRANT)
    text: str = Field(min_length=1, max_length=MAX_REPLY)
    id: str = Field(pattern=REQUEST)


class _Decide(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    grant: str = Field(pattern=GRANT)
    decision: Decision
    digest: str = Field(pattern=DIGEST)


def chat_session(notice: Notice) -> str | None:
    """The Heinzel chat a notice is in, from its route `/heinzel?chat=<session>`; None for any other notice."""
    if not notice.route.startswith(CHAT_ROUTE):
        return None
    session = notice.route.removeprefix(CHAT_ROUTE).split("&", 1)[0]
    return session if SESSION.fullmatch(session) else None


def _answer(status: HTTPStatus, state: str, message: str) -> Answer:
    return status, {"status": state, "error": message}


class NoticeActions:
    """The `reply` and `decide` background actions, and the grants a pushed notice carries for them."""

    def __init__(
        self,
        directory: Path,
        notices: Callable[[], list[Notice]],
        clock: Callable[[], datetime],
        acted: Callable[[str, str], None],
    ) -> None:
        """Keep grants in `directory`; `notices` reads the recorded notices, `acted(notice, device)` clears the rest."""
        self.grants = GrantStore(directory)
        self.notices = notices
        self.clock = clock
        self.acted = acted
        self.replier: Replier | None = None
        """How a reply reaches the chat; set by `for_user`. None: no grant for a reply is issued."""
        self.deciders: dict[str, NoticeDecider] = {}
        """Notice sources that can decide, by the prefix of their notices' key."""

    def actions(self) -> dict[str, DeviceAction]:
        """The two device actions, each with the one scope it needs (ADR 0181)."""
        return {"reply": DeviceAction("notice.reply", self.reply), "decide": DeviceAction("notice.decide", self.decide)}

    def decider(self, notice: Notice) -> NoticeDecider | None:
        """The source that decides `notice`: the longest matching key prefix."""
        prefixes = sorted((p for p in self.deciders if notice.key.startswith(p)), key=len, reverse=True)
        return self.deciders[prefixes[0]] if prefixes else None

    # Grants in the payload -------------------------------------------------------------------------------------------

    def offer(self, notice: Notice, device: PushDevice) -> GrantOffer | None:
        """The grant `device`'s copy of `notice` carries, or None: no key, no scope, or nothing it could act on."""
        if device.action_key is None:
            return None
        offered = actions(notice)
        try:
            if "reply" in offered and "notice.reply" in device.action_scopes:
                return self._reply_offer(notice, device)
            if "decide" in offered and "notice.decide" in device.action_scopes:
                return self._decide_offer(notice, device)
        except Exception as exc:  # noqa: BLE001 - isolation boundary: without a grant the notice opens the app
            log_event(_EVENTS, "notify.grant.unavailable", level=logging.WARNING, problem=type(exc).__name__)
        return None

    def _keep(self, grant: str, device: PushDevice, notice: Notice, digest: str | None) -> Callable[[bool], None]:
        def keep(direct: bool) -> None:
            chosen: list[GrantAction] = (
                ["reply"] if digest is None else (["approve", "reject"] if direct else ["reject"])
            )
            expires = int((self.clock() + GRANT_FOR).timestamp())
            kept = Grant(device=device.device, notice=notice.id, actions=chosen, digest=digest, expires=expires)
            self.grants.issue(grant, kept, self.clock())

        return keep

    def _reply_offer(self, notice: Notice, device: PushDevice) -> GrantOffer | None:
        if self.replier is None or chat_session(notice) is None:
            return None
        grant = secrets.token_urlsafe(24)
        return GrantOffer({"grant": grant}, self._keep(grant, device, notice, None))

    def _decide_offer(self, notice: Notice, device: PushDevice) -> GrantOffer | None:
        decider = self.decider(notice)
        terms = decider.terms(notice) if decider is not None else None
        if terms is None or not re.fullmatch(DIGEST, terms.digest):
            return None
        grant = secrets.token_urlsafe(24)
        fits = len(terms.text.encode()) <= MAX_TERMS
        fields: dict[str, object] = {"grant": grant, "digest": terms.digest, "direct": fits}
        if fits:
            fields["terms"] = terms.text
        return GrantOffer(fields, self._keep(grant, device, notice, terms.digest))

    # The actions -----------------------------------------------------------------------------------------------------

    def _notice(self, notice_id: str) -> Notice | None:
        return next((n for n in self.notices() if n.id == notice_id), None)

    def _take(self, grant: str, device: PushDevice, action: GrantAction, replay: str | None = None) -> Grant | Answer:
        try:
            return self.grants.take(grant, device.device, action, self.clock(), replay)
        except GrantRefusedError:
            log_event(_EVENTS, "notify.grant.refused", level=logging.WARNING, action=action)
            return _answer(HTTPStatus.FORBIDDEN, "refused", SPENT)

    def reply(self, device: PushDevice, body: bytes) -> Answer:
        """Send the reply into the notice's chat, once per grant; a retry with the same id and text is that message."""
        try:
            request = _Reply.model_validate_json(body)
        except ValidationError:
            return _answer(
                HTTPStatus.BAD_REQUEST, "invalid", f"A reply is 1 to {MAX_REPLY} characters, sent with its id"
            )
        replay = hashlib.sha256(f"{request.id}\0{request.text}".encode()).hexdigest()
        taken = self._take(request.grant, device, "reply", replay)
        if not isinstance(taken, Grant):
            return taken
        notice = self._notice(taken.notice)
        session = chat_session(notice) if notice is not None else None
        if session is None or self.replier is None:
            return _answer(HTTPStatus.GONE, "refused", SPENT)
        status, answer = self.replier(device, session, request.id, request.text)
        if status == HTTPStatus.OK:
            self.acted(taken.notice, device.device)
        return status, answer

    def decide(self, device: PushDevice, body: bytes) -> Answer:
        """Approve (only with a `direct` grant) or reject exactly the terms shown, after reading them again."""
        try:
            request = _Decide.model_validate_json(body)
        except ValidationError:
            return _answer(HTTPStatus.BAD_REQUEST, "invalid", "A decision is approve or reject, with its digest")
        taken = self._take(request.grant, device, request.decision)
        if not isinstance(taken, Grant):
            return taken
        notice = self._notice(taken.notice)
        decider = self.decider(notice) if notice is not None else None
        if notice is None or decider is None or taken.digest is None:
            return _answer(HTTPStatus.GONE, "refused", SPENT)
        try:
            self._decide(decider, notice, request, taken.digest, device)
        except StaleTermsError:
            return _answer(HTTPStatus.CONFLICT, "refused", CHANGED)
        except (HeinzelError, OSError, ValueError) as exc:
            log_event(_EVENTS, "notify.decide.failed", level=logging.WARNING, problem=type(exc).__name__)
            return _answer(HTTPStatus.SERVICE_UNAVAILABLE, "unavailable", NOT_DECIDED)
        self.acted(taken.notice, device.device)
        word = "Approved" if request.decision == "approve" else "Rejected"
        return HTTPStatus.OK, {"status": word.lower(), "text": f"{word}: {notice.title}"[:200]}

    @staticmethod
    def _decide(decider: NoticeDecider, notice: Notice, request: "_Decide", granted: str, device: PushDevice) -> None:
        """Decide only when the digest sent, the one granted and the current terms' digest are all the same.

        Raises:
            StaleTermsError: If any of them differs; nothing was decided.
        """
        if not secrets.compare_digest(request.digest, granted):
            raise StaleTermsError
        current = decider.terms(notice)
        if current is None or not secrets.compare_digest(current.digest, granted):
            raise StaleTermsError
        decider.decide(notice, request.decision, granted, f"paired device {device.name}, from a notification")


def _operation(kernel: Kernel, module: str, name: str) -> OperationLet | None:
    return next((op for record, op in kernel.lets(OperationLet) if record.qualname == module and op.name == name), None)


def kernel_replier(kernel: Kernel, start: Callable[[Callable[[], None]], None] | None = None) -> Replier:
    """A reply as the composer sends it: accepted into the chat (`heinzel chat`), then answered (`answer-chat`).

    The call is the owner's, through the paired device the key belongs to (`web-device`), so the message's origin is
    the same as the page's. Acceptance is the answer; the turn runs after it, in the background (`start`).
    """

    def background(job: Callable[[], None]) -> None:
        threading.Thread(target=job, name="hz-notice-reply", daemon=True).start()

    launch = start or background

    def reply(device: PushDevice, session: str, request: str, text: str) -> Answer:
        accept, answer = _operation(kernel, "heinzel", "chat"), _operation(kernel, "heinzel", "answer-chat")
        if accept is None or answer is None:
            return _answer(HTTPStatus.SERVICE_UNAVAILABLE, "unavailable", UNAVAILABLE)
        try:
            user = kernel.resolve(CurrentUser)
            permissions = frozenset({PRIVATE_WRITE})  # the two write operations it runs, nothing to read
            identity = CallIdentity(user.owner(), "web-device", device.parent or device.device, AUDIENCE, permissions)
            with user.using(identity):
                kernel.invoke(accept, session_id=session, request_id=request, message=text, when_busy="follow_up")
        except (HeinzelError, OSError, ValueError) as exc:
            log_event(_EVENTS, "notify.reply.failed", level=logging.WARNING, problem=type(exc).__name__)
            return _answer(HTTPStatus.SERVICE_UNAVAILABLE, "unavailable", UNAVAILABLE)

        def run() -> None:
            try:
                with user.using(identity):
                    kernel.invoke(answer, session_id=session, request_id=request)
            except Exception as exc:  # noqa: BLE001 - the message is in the chat; the page shows how its turn went
                log_event(_EVENTS, "notify.reply.unanswered", level=logging.WARNING, problem=type(exc).__name__)

        launch(run)
        return HTTPStatus.OK, {"status": "sent"}

    return reply
