"""Mounted notes with files (ADR 0266): a picture in a note, files that are there and that are not, and the picker."""

import json
import os
import struct
import sys
import zlib
from pathlib import Path

import pytest

from heinzel import Config, CurrentUser, Settings
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_models import NoteBy, NoteMark, Whose
from heinzel.modules.heinzel._session_crud import SessionCrud
from tests.e2e._browser_result import check_browser, require_browser, wait_browser
from tests.e2e._mounted import MountedServer
from tests.e2e._person import known_person, no_claude
from tests.e2e.docs_test import GuardedCommand
from tests.e2e.durable_five_minute_journey_test import BROWSER_CACHE, web_build

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(sys.platform != "darwin", reason="hz opens pictures only on a Mac"),
]

ROOT = Path(__file__).resolve().parents[2]
HELMI = NoteBy(heinzel="hz-1", name="Helmi", turn="t-1")


@pytest.fixture(autouse=True)
def _known_person(monkeypatch):
    """The required first setup step is answered, so the walk begins on the page."""
    known_person(monkeypatch)


def landscape(width: int, height: int) -> bytes:
    """A made-up picture: a sun above a hill."""

    def part(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    def point(x: int, y: int) -> bytes:
        if (x - width * 0.75) ** 2 + (y - height * 0.3) ** 2 < (height * 0.13) ** 2:
            return b"\xff\xd0\x50"
        if y > height * (0.6 + 0.5 * (x / width - 0.4) ** 2):
            return bytes((50, 110 + 40 * y // height, 70))
        return bytes((120 + 90 * y // height, 180, 230))

    lines = b"".join(b"\0" + b"".join(point(x, y) for x in range(width)) for y in range(height))
    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", head) + part(b"IDAT", zlib.compress(lines)) + part(b"IEND", b"")


def written(kernel) -> dict[str, str]:
    """The notes and files of the walk, by what each is for."""
    with kernel.resolve(CurrentUser).local("cli"):
        book = NoteBook(kernel)
        files = book.folder.root.parent / "Files"
        for folder in ("Trip", "Garden"):
            (files / folder).mkdir(parents=True)
        (files / "Photo.png").write_bytes(landscape(1500, 1000))
        (files / "Trip/Packing list.txt").write_text("Tent\nLamp\nTea\n")
        (files / "Trip/Plan.txt").write_text("By train to Porto.")
        (files / "Garden/Plan.txt").write_text("Beans.")
        (files / "Old name.txt").write_text("The one that gets another name.")
        (files / "Letter.txt").write_text("The one that is deleted.")
        (files / "Packed.zip").write_bytes(b"PK\x03\x04 made up")
        record = Commands(kernel, kernel.resolve(SessionCrud), "").record()
        record.look()
        text = (
            "A week in Porto.\n\n![[Photo.png]]\n\nTake [[Packing list.txt]] along, and [[Packed.zip|the maps]].\n\n"
            "- Then: [[Old name.txt]]\n- Post: [[Letter.txt]]\n- Which: [[Plan.txt]]\n- Never: ![[Beach.jpg]]\n\n"
            "![from the web](https://example.org/a.png)"
        )
        trip = book.make(Whose(HELMI), "Trip to Porto", text).note
        marked = book.make(Whose(HELMI, NoteMark(strangers=True)), "Ada", "A copy is here:\n\n![[Photo.png]]").note
        (files / "Old name.txt").rename(files / "New name.txt")
        (files / "Letter.txt").unlink()
        copy = book.folder.root / "birch/Boat.md"
        copy.parent.mkdir(parents=True)
        copy.write_text("The boat: ![Photo.png](../../Files/Photo.png)")
    return {"trip": trip, "marked": marked}


@pytest.mark.timeout(600)
def test_a_note_shows_its_picture_and_says_how_each_file_is(make_kernel, tmp_path, monkeypatch):
    web_build.ensure_built()
    for name, folder in {
        "HOME": "home",
        "XDG_CONFIG_HOME": "config",
        "XDG_DATA_HOME": "xdg-data",
        "XDG_STATE_HOME": "xdg-state",
        "XDG_CACHE_HOME": "xdg-cache",
    }.items():
        monkeypatch.setenv(name, str(tmp_path / folder))
    (tmp_path / "home").mkdir()
    no_claude(monkeypatch, tmp_path)
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(BROWSER_CACHE))
    settings = Settings(
        data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache",
        state_dir=tmp_path / "state",
        log_dir=tmp_path / "logs",
    )
    kernel = make_kernel(builtins=True, settings_=settings, config=Config.load(tmp_path / "home"))
    notes = written(kernel)

    with MountedServer(kernel, monkeypatch) as server:
        walk = [sys.executable, str(ROOT / "scripts/web_build.py"), "exec", "node", "e2e/note-files.mjs", server.url]
        guarded = GuardedCommand([*walk, json.dumps(notes)], cwd=ROOT, env=os.environ.copy())
        try:
            returncode = require_browser(wait_browser(guarded, 240))
        finally:
            guarded.stop()
        stdout, stderr = guarded.capture.text("stdout"), guarded.capture.text("stderr")
        check_browser(returncode, (stderr + "\n" + stdout).replace(server.token, "<redacted-session>"))
        assert json.loads(stdout.strip().splitlines()[-1])["noteFiles"] == "verified"
