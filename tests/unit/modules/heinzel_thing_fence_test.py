"""Files from outside are opened in a process of their own that can do nothing else, and a picture is drawn anew."""

import base64
import json
import subprocess
from pathlib import Path

import pytest

from heinzel.modules.heinzel import _thing_fence as fence
from heinzel.modules.heinzel._thing_journal import told_by_its_bytes
from heinzel.testing import scaled
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac, png

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

WEBP = base64.b64decode(
    "UklGRkAAAABXRUJQVlA4IDQAAADwAQCdASoCAAIAAQAcJaACdLoB+AADSAAA/v7+AAAA/v7+/v7+/v7+/v7+/v7+/v7+AAAA"
)
PLACE = b"GPSLatitude 52.4"


def pdf(*pages: str) -> bytes:
    """A PDF with one line of text on each page; an empty text makes a page without words."""
    count = len(pages)
    kids = " ".join(f"{4 + 2 * n} 0 R" for n in range(count))
    parts = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {count} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for number, text in enumerate(pages):
        drawn = f"BT /F1 24 Tf 72 700 Td ({text}) Tj ET" if text else "0.2 0.5 0.3 rg 72 72 300 300 re f"
        parts += [
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> "
                f"/Contents {5 + 2 * number} 0 R >>"
            ),
            f"<< /Length {len(drawn)} >>\nstream\n{drawn}\nendstream",
        ]
    made, places = b"%PDF-1.4\n", []
    for number, part in enumerate(parts, 1):
        places.append(len(made))
        made += f"{number} 0 obj\n{part}\nendobj\n".encode()
    table = "".join(f"{place:010} 00000 n \n" for place in places)
    end = f"xref\n0 {len(parts) + 1}\n0000000000 65535 f \n{table}trailer\n<< /Size {len(parts) + 1} /Root 1 0 R >>\n"
    return made + f"{end}startxref\n{len(made)}\n%%EOF\n".encode()


def with_notes(jpeg: bytes) -> bytes:
    """The photo with a note of the camera in front, as a phone writes it."""
    note = b"Exif\0\0" + PLACE
    return jpeg[:2] + b"\xff\xe1" + (len(note) + 2).to_bytes(2) + note + jpeg[2:]


@on_a_mac
def test_the_words_of_a_pdf_are_read_page_by_page():
    count, words = fence.pdf_text(pdf("The boiler is serviced in March.", "", "Yours, Nele"))
    assert count == 3
    assert [each.strip() for each in words] == ["The boiler is serviced in March.", "", "Yours, Nele"]


@on_a_mac
def test_a_page_is_drawn_at_the_size_that_was_asked_for():
    seen = fence.pdf_page(pdf("One", "Two"), 2, 1000)
    assert (seen.width, seen.height, seen.pages) == (707, 1000, 2)
    with pytest.raises(fence.UnreadableError, match="no such page"):
        fence.pdf_page(pdf("One"), 2, 1000)


@on_a_mac
def test_a_photo_loses_where_it_was_taken():
    drawn = fence.picture(png(900, 600), "png", 3000)
    photo = with_notes(drawn.jpeg)
    assert PLACE in photo
    seen = fence.picture(photo, "jpeg", 300)
    assert (seen.width, seen.height) == (300, 200)
    assert PLACE not in seen.jpeg
    assert b"Exif" not in seen.jpeg
    assert PLACE not in fence.plain_jpeg(photo)[0]


@on_a_mac
@pytest.mark.parametrize(
    ("raw", "kind", "says"),
    [
        (b"\xff\xd8\xff\xe0 broken", "jpeg", "broken"),
        (png(20, 20), "jpeg", "first bytes"),
        (b"%PDF-1.4 nothing", "pdf", "broken"),
        (png(20_000, 6_000, bits=1), "png", "pixels"),
    ],
)
def test_a_file_that_is_not_what_it_says_is_refused(raw, kind, says):
    with pytest.raises(fence.UnreadableError, match=says):
        fence.picture(raw, kind, 300) if kind != "pdf" else fence.pdf_text(raw)


@pytest.mark.parametrize(
    ("raw", "says"),
    [
        (b"\0\0\0\x18ftypheic\0\0\0\0", "Save it as JPEG"),
        (b"PK\x03\x04 a letter", "Office files"),
        (b"\0\1\2\3" * 40, "none of them"),
    ],
)
def test_other_kinds_are_refused_in_words(raw, says):
    with pytest.raises(fence.UnreadableError, match=says):
        told_by_its_bytes(raw, "thing")


def test_a_kind_is_told_by_the_first_bytes_not_by_the_name():
    assert told_by_its_bytes(png(2, 2), "letter.pdf") == "png"
    assert told_by_its_bytes(WEBP, "a.jpg") == "webp"
    assert told_by_its_bytes(b"<svg onload='x()'/>", "a.png") == "text"


TRIES = """
import ctypes, json, os, socket, subprocess, sys
def can(what):
    try:
        what()
    except BaseException as exc:
        return type(exc).__name__
    return "yes"
def connect():
    socket.create_connection(("127.0.0.1", int(sys.argv[1])), 2).close()
def ask():
    link = socket.socket(socket.AF_UNIX); link.connect("/var/run/mDNSResponder")
def launchd():
    system = ctypes.CDLL(None)
    system.vproc_swap_string.restype = ctypes.c_void_p
    name = ctypes.c_char_p()
    if system.vproc_swap_string(None, 6, None, ctypes.byref(name)) or not name.value:
        raise OSError("no answer")
home = sys.argv[2]
print(json.dumps({
    "read": can(lambda: open(home + "/diary.md").read()),
    "list": can(lambda: os.listdir(home)),
    "see": can(lambda: os.stat(home + "/diary.md")),
    "write": can(lambda: open(home + "/new.md", "w")),
    "temp": can(lambda: open("/private/tmp/heinzel-thing-new", "w")),
    "connect": can(connect),
    "ask": can(ask),
    "launchd": can(launchd),
    "start": can(lambda: subprocess.run(["/bin/echo"], check=True)),
    "fork": can(lambda: os.fork() or os._exit(0)),
    "signal": can(lambda: os.kill(os.getppid(), 0)),
    "own": can(lambda: open(__file__).read()),
}))
"""


@on_a_mac
def test_the_process_that_opens_a_file_can_do_nothing_else(tmp_path):
    """The same fence with a script in it that tries everything a broken picture could make it do."""
    import socket

    home, tries = tmp_path / "home", tmp_path / "tries.py"
    home.mkdir()
    (home / "diary.md").write_text("Dear diary")
    tries.write_text(TRIES)
    command = [each.replace(str(Path(fence._thing_reader.__file__).resolve()), str(tries)) for each in fence.command()]
    with socket.create_server(("127.0.0.1", 0)) as server:
        done = subprocess.run(
            [*command, str(server.getsockname()[1]), str(home)],
            capture_output=True,
            text=True,
            timeout=scaled(60),
            check=False,
            env={"LANG": "C.UTF-8"},
            cwd="/",
        )
    could = json.loads(done.stdout)
    assert could.pop("own") == "yes", done.stderr
    assert "yes" not in could.values(), could
