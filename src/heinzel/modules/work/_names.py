"""What a TLS client asks for: the server name in its first message, and in the second one a server may want."""

import hashlib

RECORD, HANDSHAKE, CLIENT_HELLO, SERVER_HELLO = 5, 22, 1, 2
SERVER_NAME, HIDDEN_NAME = 0, 0xFE0D
AGAIN = hashlib.sha256(b"HelloRetryRequest").digest()
"""What stands for the random number in an answer that asks for another first message (RFC 8446, 4.1.3)."""


def missing(data: bytes) -> int:
    """How many bytes of the first record are still to come."""
    return RECORD - len(data) if len(data) < RECORD else RECORD + int.from_bytes(data[3:5]) - len(data)


def server_name(data: bytes) -> str:
    """The server name in the first TLS record; empty if it names none, several, or an encrypted one too.

    What follows the record counts for nothing, and a message that goes on there names nobody: a server puts the
    records together without their headers, so it could read another name than this one.
    """
    if missing(data) > 0:
        return ""
    try:
        return _parsed(data[: RECORD + int.from_bytes(data[3:5])])
    except (IndexError, UnicodeDecodeError):
        return ""


def wants_another(record: bytes) -> bool:
    """Whether a server's first record asks the client for a second first message, which may name another server.

    One that is cut too short to tell counts as if it did.
    """
    at = RECORD + 1 + 3 + 2  # kind, length, version
    kind, random = record[RECORD : RECORD + 1], record[at : at + 32]
    return record[0] == HANDSHAKE and bytes([SERVER_HELLO]).startswith(kind) and AGAIN.startswith(random)


def _take(data: bytes, at: int, size: int) -> tuple[bytes, int]:
    """The field at `at` whose length stands in its first `size` bytes, and where the next one starts.

    Raises:
        IndexError: If the data ends before the field does.
    """
    start = at + size
    end = start + int.from_bytes(data[at:start])
    if start > len(data) or end > len(data):
        raise IndexError
    return data[start:end], end


def _parsed(record: bytes) -> str:
    """The name, read strictly; an `IndexError` when the message ends early."""
    if record[0] != HANDSHAKE or record[RECORD] != CLIENT_HELLO:
        return ""
    hello, end = _take(record, RECORD + 1, 3)
    if end != len(record):
        return ""
    at = 2 + 32  # version, random
    for size in (1, 2, 1):  # session, ciphers, compression
        _, at = _take(hello, at, size)
    extensions, _ = _take(hello, at, 2)
    names: list[str] = []
    at = 0
    while at < len(extensions):
        kind = int.from_bytes(extensions[at : at + 2])
        body, at = _take(extensions, at + 2, 2)
        if kind == HIDDEN_NAME:
            return ""
        if kind == SERVER_NAME:
            entries, _ = _take(body, 0, 2)
            name, end = _take(entries, 1, 2)
            names.append(name.decode("ascii").lower() if entries[0] == 0 and end == len(entries) else "")
    return names[0] if len(names) == 1 else ""
