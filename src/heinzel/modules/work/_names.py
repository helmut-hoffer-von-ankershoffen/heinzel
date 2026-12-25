"""What a TLS client asks for: the server name in its first message."""

RECORD, HANDSHAKE, CLIENT_HELLO = 5, 22, 1
SERVER_NAME, HIDDEN_NAME = 0, 0xFE0D


def missing(data: bytes) -> int:
    """How many bytes of the first record are still to come."""
    return RECORD - len(data) if len(data) < RECORD else RECORD + int.from_bytes(data[3:5]) - len(data)


def server_name(record: bytes) -> str:
    """The server name in a complete first TLS record; empty if it names none, several, or an encrypted one too."""
    try:
        return _parsed(record)
    except (IndexError, UnicodeDecodeError):
        return ""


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
    hello, _ = _take(record, RECORD + 1, 3)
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
