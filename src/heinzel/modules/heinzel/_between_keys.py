"""The keys of the connections between workspaces, and what is signed with them (ADR 0219).

Each side has a key of its own for each connection. It never leaves this computer: it signs, and the other side has the
public half. It is kept in the keychain. A throwaway hz, which must not touch the keychain of the Mac it runs on, is
started with `HZ_BETWEEN_KEYS=folder` and keeps its keys in its own state folder. That wins over whatever backend the
other credentials have: this one is not even declared then, so nobody looks for it in a keychain. Any other value, or
keys in the folder and no variable, refuses: hz never guesses between the two.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import base64
import contextlib
import fcntl
import hashlib
import json
import os
import secrets
import time
from collections.abc import Generator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from pydantic import TypeAdapter

from heinzel import CredentialLet, Credentials, HeinzelError
from heinzel.services.core._private_control import private_directory

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

type Signer = Ed25519PrivateKey
"""What signs for one side of one connection."""
CONTEXT: Final = "heinzel-between-v1"
"""The first line of all that is signed here: no signature of 0176 or 0181 fits, and none of these fits there."""
PREFIX: Final = "/api/_web/between/"
CONNECTION: Final = "heinzel-connection"
TIMESTAMP: Final = "heinzel-timestamp"
NONCE: Final = "heinzel-nonce"
SIGNATURE: Final = "heinzel-signature"
IN_FOLDER: Final = "HZ_BETWEEN_KEYS"
NO_KEYCHAIN: Final = (
    "hz has no keychain here to keep the key of a connection in, so it can't connect to another workspace."
)
ODD: Final = f"{IN_FOLDER} can only be “folder”; until then hz connects to no other workspace."
FORGOTTEN: Final = f"This hz keeps its keys in its own folder. Start it with {IN_FOLDER}=folder, or it can't use them."
_KEYS = TypeAdapter(dict[str, str])
_KEY_BYTES: Final = 32


def in_folder() -> bool:
    """Whether this process was told to leave the keychain alone; an odd value counts, `Keys.problem` refuses it."""
    return bool(os.environ.get("HZ_BETWEEN_KEYS"))


def b64(raw: bytes) -> str:
    """Base64url without padding."""
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    """The bytes of `b64`.

    Raises:
        ValueError: If it is no base64url.
    """
    return base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)


def new_key() -> Signer:
    """A key for one connection."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: PLC0415 - 2 MB less else

    return Ed25519PrivateKey.generate()


def public(key: Signer) -> str:
    """The half the other side gets."""
    return b64(key.public_key().public_bytes_raw())


def _asked(connection: str, door: str, stamp: str, nonce: str, body: bytes) -> bytes:
    return "\n".join((CONTEXT, "asks", connection, door, stamp, nonce, hashlib.sha256(body).hexdigest())).encode()


def _answered(connection: str, door: str, nonce: str, status: int, body: bytes) -> bytes:
    told = (CONTEXT, "answers", connection, door, nonce, str(status), hashlib.sha256(body).hexdigest())
    return "\n".join(told).encode()


@dataclass(frozen=True, slots=True)
class Asked:
    """One signed request."""

    nonce: str
    headers: dict[str, str]


def sign_request(key: Signer, connection: str, door: str, body: bytes, now: float | None = None) -> Asked:
    """The headers that sign one request; each has a nonce of its own."""
    stamp, nonce = str(int(time.time() if now is None else now)), secrets.token_urlsafe(24)
    signature = b64(key.sign(_asked(connection, door, stamp, nonce, body)))
    headers = {CONNECTION: connection, TIMESTAMP: stamp, NONCE: nonce, SIGNATURE: signature}
    return Asked(nonce, headers)


def _fits(public_key: str, signature: str, told: bytes) -> bool:
    from cryptography.exceptions import InvalidSignature  # noqa: PLC0415 - only for a signed request, 2 MB less else
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey  # noqa: PLC0415 - as above

    try:
        Ed25519PublicKey.from_public_bytes(unb64(public_key)).verify(unb64(signature), told)
    except (InvalidSignature, ValueError):
        return False
    return True


def request_fits(public_key: str, headers: Mapping[str, str], door: str, body: bytes) -> bool:
    """Whether the holder of the key signed exactly this request; the time and the nonce are for the caller."""
    told = _asked(headers[CONNECTION], door, headers[TIMESTAMP], headers[NONCE], body)
    return _fits(public_key, headers[SIGNATURE], told)


def sign_answer(  # noqa: PLR0913, PLR0917 - every part of what is signed
    key: Signer, connection: str, door: str, nonce: str, status: int, body: bytes
) -> dict[str, str]:
    """The header that signs the answer to the request with this nonce."""
    return {SIGNATURE: b64(key.sign(_answered(connection, door, nonce, status, body)))}


def answer_fits(  # noqa: PLR0913, PLR0917 - every part of what is signed
    public_key: str, signature: str, connection: str, door: str, nonce: str, status: int, body: bytes
) -> bool:
    """Whether the other side gave this answer to that request."""
    return _fits(public_key, signature, _answered(connection, door, nonce, status, body))


def _tells(connection: str, nonce: str, number: int, *, last: bool, body: bytes) -> bytes:
    said = (CONTEXT, "tells", connection, nonce, str(number), str(int(last)), hashlib.sha256(body).hexdigest())
    return "\n".join(said).encode()


def seal(key: Signer, connection: str, nonce: str, number: int, body: bytes, *, last: bool) -> bytes:  # noqa: PLR0913 - every part of what is signed
    """One part of an answer that comes bit by bit: how long it is, whether it is the last, its signature, its text."""
    head = len(body).to_bytes(4) + bytes([last])
    return head + key.sign(_tells(connection, nonce, number, last=last, body=body)) + body


def seal_fits(  # noqa: PLR0913, PLR0917 - every part of what is signed
    public_key: str, signature: bytes, connection: str, nonce: str, number: int, body: bytes, *, last: bool
) -> bool:
    """Whether the other side said exactly this, at this place of its answer to that request."""
    return _fits(public_key, b64(signature), _tells(connection, nonce, number, last=last, body=body))


SEAL_HEAD: Final = 4 + 1 + 64
"""The bytes before what a part says: its length, whether it is the last, its signature."""


def _connects(connection: str, told: tuple[str, ...]) -> bytes:
    return json.dumps([CONTEXT, "connects", connection, *told], ensure_ascii=True).encode()


def seed(key: Signer) -> str:
    """The key of a code, as it stands in the code: this workspace keeps only its public half."""
    return b64(key.private_bytes_raw())


def prove(code_seed: str, connection: str, *told: str) -> str:
    """What only somebody with the code can say about `told`.

    Raises:
        ValueError: If the seed is none.
    """
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: PLC0415 - as above

    return b64(Ed25519PrivateKey.from_private_bytes(unb64(code_seed)).sign(_connects(connection, told)))


def proves(public_key: str, given: str, connection: str, *told: str) -> bool:
    """Whether whoever says this had the code."""
    return _fits(public_key, given, _connects(connection, told))


class Keys:
    """This side's key of each connection."""

    def __init__(self, folder: Path, credentials: Credentials | None, let: CredentialLet | None) -> None:
        """`folder`: hz's own for connections; `credentials` and `let`: the keychain, unless this is a throwaway hz."""
        self._folder, self._in_folder = folder, in_folder()
        # Not kept at all in a throwaway hz: what isn't here can't be asked by mistake.
        self._chain = None if self._in_folder or credentials is None or let is None else (credentials, let)

    @property
    def _file(self) -> Path:
        return self._folder / "keys.json"

    def problem(self) -> str:
        """Why no key can be kept here; empty when one can."""
        if self._in_folder:
            return "" if os.environ.get("HZ_BETWEEN_KEYS") == "folder" else ODD
        if self._file.exists():
            return FORGOTTEN
        return NO_KEYCHAIN if self._chain is None or self._chain[0].backend.name == "environment" else ""

    @contextlib.contextmanager
    def _alone(self) -> Generator[None]:
        private_directory(self._folder)
        descriptor = os.open(self._folder / "keys.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def _read(self) -> dict[str, str]:
        """All keys.

        Raises:
            HeinzelError: If they can't be read; the text never holds one.
        """
        if problem := self.problem():
            raise HeinzelError(problem)
        if self._chain is not None:
            kept: str | bytes | None = self._chain[0].get(self._chain[1])
        else:
            try:
                descriptor = os.open(self._file, os.O_RDONLY | os.O_NOFOLLOW)
            except FileNotFoundError:
                return {}
            with os.fdopen(descriptor, "rb") as handle:
                kept = handle.read()
        if not kept:
            return {}
        try:
            return _KEYS.validate_json(kept, strict=True)
        except ValueError:
            msg = "The keys of the connections to other workspaces are damaged"
            raise HeinzelError(msg) from None

    def _write(self, keys: dict[str, str]) -> None:
        text = json.dumps(keys)
        if self._chain is not None:
            self._chain[0].set(self._chain[1], text)
            return
        partial = self._folder / f".keys.{secrets.token_hex(6)}"
        descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(descriptor, "w", encoding="ascii") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            partial.replace(self._file)
        finally:
            partial.unlink(missing_ok=True)

    def keep(self, connection: str, key: Signer) -> None:
        """Keep the key of a new connection.

        Raises:
            HeinzelError: If there is nowhere to keep it.
        """
        with self._alone():
            self._write(self._read() | {connection: b64(key.private_bytes_raw())})

    def get(self, connection: str) -> Signer | None:
        """The key of a connection; None when it was cut.

        Raises:
            HeinzelError: If the keys can't be read.
        """
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: PLC0415 - as above

        kept = self._read().get(connection)
        if kept is None:
            return None
        try:
            raw = unb64(kept)
        except ValueError:
            raw = b""
        if len(raw) != _KEY_BYTES:
            msg = "The key of this connection is damaged; cut it and connect again"
            raise HeinzelError(msg)
        return Ed25519PrivateKey.from_private_bytes(raw)

    def drop(self, connection: str) -> None:
        """Forget the key of a connection: from now on nothing goes over and nothing is answered."""
        with self._alone():
            keys = self._read()
            if keys.pop(connection, None) is not None:
                self._write(keys)
