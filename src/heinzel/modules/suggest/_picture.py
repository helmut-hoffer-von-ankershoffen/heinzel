"""The picture of a suggestion: a small PNG or JPEG, checked by its bytes and never by what the sender calls it."""

import base64
import binascii
import os
from pathlib import Path

from heinzel import HeinzelError

PICTURE_LIMIT = 3 * 1024 * 1024
"""The largest picture in bytes; the app scales a larger one down before it sends it."""
ENCODED_LIMIT = 4 * (PICTURE_LIMIT // 3 + 1)
"""The same picture in base64."""
_PNG = b"\x89PNG\r\n\x1a\n"
_JPEG = b"\xff\xd8\xff"


def picture_type(data: bytes) -> tuple[str, str]:
    """The file name and the media type of `data`, by its first bytes.

    Raises:
        HeinzelError: If it is no PNG or JPEG, or larger than `PICTURE_LIMIT`.
    """
    if len(data) > PICTURE_LIMIT:
        msg = f"The picture is larger than {PICTURE_LIMIT // (1024 * 1024)} MB. Send a smaller one."
        raise HeinzelError(msg)
    if data.startswith(_PNG):
        return "picture.png", "image/png"
    if data.startswith(_JPEG):
        return "picture.jpg", "image/jpeg"
    msg = "The picture must be a PNG or a JPEG."
    raise HeinzelError(msg)


def decoded_picture(text: str) -> bytes:
    """The bytes of a picture sent as base64.

    Raises:
        HeinzelError: If it is no base64.
    """
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        msg = "The picture could not be read: it must be base64."
        raise HeinzelError(msg) from None


def picture_file(path: str) -> bytes:
    """The bytes of the picture at `path`, never more than one byte past the limit.

    Raises:
        HeinzelError: If the file can't be read.
    """
    file = Path(path).expanduser()
    try:
        # Without waiting: a pipe or a device named by mistake must not hang the command.
        with os.fdopen(os.open(file, os.O_RDONLY | os.O_NONBLOCK), "rb") as opened:
            return opened.read(PICTURE_LIMIT + 1)
    except OSError as exc:
        msg = f"The picture {file} can't be read: {exc.strerror or 'unknown reason'}."
        raise HeinzelError(msg) from None
