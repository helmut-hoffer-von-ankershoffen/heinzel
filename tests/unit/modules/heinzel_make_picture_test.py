"""A Heinzel works on a picture: in a process behind the fence, never on the picture itself, and it sees the result."""

import base64
import ctypes
import json
from collections.abc import Sequence
from ctypes import c_double
from ctypes import c_void_p as Ref  # noqa: N812
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai.messages import BinaryContent, ToolReturnPart, UserPromptPart

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel import _make_fence, _thing_fence
from heinzel.modules.heinzel._space_record import GIVEN
from heinzel.modules.heinzel._thing_reader import Mac, Point, Rect, Size, drawn
from heinzel.services.core._bounded_process import run_bounded_process
from heinzel.testing import scaled
from tests.unit.modules.heinzel_made_files_test import Work, all_on, garden  # noqa: F401 - fixtures
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "all_on"), on_a_mac]

RED, WHITE, BROWN, BLACK = (230, 26, 31), (255, 255, 255), (82, 56, 38), (0, 0, 0)
NOTE = b"Exif\0\0GPSLatitude 52.4 Camera Larch"


def photo(wide: int = 1500, high: int = 2000, slant: float = 0.0, *patches: tuple[int, int, int, int]) -> bytes:
    """A light sheet with lines on a dark table, turned to the left by `slant`, and green patches on top of it."""
    mac = Mac()
    sheet = mac.canvas(wide, high)

    def fill(colour: tuple[float, float, float], box: Rect) -> None:
        mac.cg("CGContextSetRGBFillColor", None, Ref, *[c_double] * 4)(sheet, *colour, 1)
        mac.cg("CGContextFillRect", None, Ref, Rect)(sheet, box)

    fill((0.32, 0.22, 0.15), Rect(Point(0, 0), Size(wide, high)))
    mac.cg("CGContextSaveGState", None, Ref)(sheet)
    mac.cg("CGContextTranslateCTM", None, Ref, c_double, c_double)(sheet, wide / 2, high / 2)
    mac.cg("CGContextRotateCTM", None, Ref, c_double)(sheet, slant * 3.14159265 / 180)
    fill((0.96, 0.96, 0.93), Rect(Point(-wide * 0.25, -high * 0.35), Size(wide * 0.5, high * 0.7)))
    for line in range(12):
        fill((0.1, 0.1, 0.1), Rect(Point(-wide * 0.2, high * (0.28 - 0.05 * line)), Size(wide * 0.35, high * 0.008)))
    mac.cg("CGContextRestoreGState", None, Ref)(sheet)
    for left, top, right, bottom in patches:
        fill((0.0, 0.8, 0.2), Rect(Point(left, high - bottom), Size(right - left, bottom - top)))
    return base64.b64decode(mac.written(sheet, "public.jpeg", 0.95))


def noted(jpeg: bytes) -> bytes:
    """The photo with a note of its place and camera, as a phone writes it."""
    return jpeg[:2] + b"\xff\xe1" + (len(NOTE) + 2).to_bytes(2) + NOTE + jpeg[2:]


class Seen:
    """The points of a picture."""

    def __init__(self, raw: bytes) -> None:
        kind = "public.png" if raw.startswith(b"\x89PNG") else "public.jpeg"
        mac = Mac()
        sheet, self.wide, self.high, _, _ = drawn(mac, raw, [kind], 6000)
        self._row = mac.cg("CGBitmapContextGetBytesPerRow", ctypes.c_size_t, Ref)(sheet)
        self._data = ctypes.string_at(mac.cg("CGBitmapContextGetData", Ref, Ref)(sheet), self._row * self.high)

    def at(self, x: float, y: float) -> tuple[int, int, int]:
        """The colour at a share of its width and height."""
        start = min(self.high - 1, int(y * self.high)) * self._row + min(self.wide - 1, int(x * self.wide)) * 4
        return tuple(self._data[start : start + 3])  # type: ignore[return-value]

    def has(self, colour: tuple[int, int, int], within: int = 30) -> bool:
        """Whether a point of about this colour is anywhere."""
        rows = range(0, self.high, 3)
        return any(
            near(self.at(x / self.wide, y / self.high), colour, within) for y in rows for x in range(0, self.wide, 3)
        )


def near(one: tuple[int, ...], other: tuple[int, ...], within: int = 30) -> bool:
    """Whether two colours look the same."""
    return all(abs(a - b) <= within for a, b in zip(one, other, strict=True))


class Pip(Work):
    """A chat whose Heinzel works on pictures."""

    def changes(self, text: str, file: str, *calls: dict[str, Any]) -> list[Any]:
        """One message with a picture, and what the tool answered to each call."""
        return self.does(text, "picture_change", *({"file": file} | call for call in calls), files=[file])

    def does(self, text: str, tool: str, *calls: dict[str, Any], files: Sequence[str] = ()) -> list[Any]:
        """One message, and what a tool answered to each call."""
        asked = self.says(text, *files, calls=[(tool, call) for call in calls])
        self.pictures = [
            each
            for part in asked[-1]
            if isinstance(part, UserPromptPart) and not isinstance(part.content, str)
            for each in part.content
            if isinstance(each, BinaryContent)
        ]
        said = [str(part.content) for part in asked[-1] if isinstance(part, ToolReturnPart)]
        return [json.loads(each) if each.startswith("{") else each for each in said][-len(calls) :]

    @property
    def there(self) -> dict[str, bytes]:
        """What lies in the shared folder."""
        return {each.name: each.read_bytes() for each in self.files.iterdir() if not each.name.startswith(".")}


@pytest.fixture
def pip(make_kernel) -> Pip:
    kernel = make_kernel(builtins=True)
    return Pip(kernel, kernel.resolve(CurrentUser))


def test_a_receipt_is_straightened_and_cropped_by_hz_itself(pip):
    raw = photo(slant=7.0)
    file = pip.added("receipt.jpg", raw)
    [said] = pip.changes("Make it straight", file, {"steps": [{"do": "straighten"}, {"do": "crop"}]})
    assert said["is in"] == "Files/receipt.jpg"
    assert said["version"] == 1
    [made] = pip.there.values()
    seen = Seen(made)
    assert 0.48 < seen.wide / seen.high < 0.58  # the sheet alone: 750 to 1400
    assert not seen.has(BROWN, 12)
    assert near(seen.at(0.05, 0.05), (245, 245, 237))
    with pip.user.local("web-session"):
        assert Seen(pip.journal.raw(pip.journal.get(file))).has(BROWN, 12)  # the photo itself is as it was


def test_the_heinzel_gets_the_result_back_as_a_small_picture(pip):
    file = pip.added("receipt.jpg", photo())
    pip.changes("Turn it", file, {"steps": [{"do": "turn", "degrees": 90}]})
    seen = Seen(pip.pictures[-1].data)
    assert (seen.wide, seen.high) == (1000, 750)
    [shown] = pip.made()
    assert (shown.name, shown.version, shown.thing.kind) == ("receipt.jpg", 1, "picture")


def test_places_are_those_of_the_picture_as_it_was_seen_also_after_a_turn(pip):
    file = pip.added("boiler.jpg", photo(1500, 2000, 0.0, (300, 400, 450, 500)))  # seen at 150, 200, 225, 250
    steps = [{"do": "turn", "degrees": 90}, {"do": "black_out", "box": [150, 200, 225, 250]}]
    pip.changes("Cover the green", file, {"steps": steps})
    seen = Seen(pip.there["boiler.jpg"])
    assert (seen.wide, seen.high) == (2000, 1500)
    assert not seen.has((0, 204, 51), 60)
    assert near(seen.at(1 - 450 / 2000, 375 / 1500), BLACK, 12)


def test_what_is_blacked_out_is_gone_with_every_note_of_the_file(pip):
    file = pip.added("car.jpg", noted(photo(1500, 2000, 0.0, (300, 400, 600, 500))))
    pip.changes("Hide the plate", file, {"steps": [{"do": "black_out", "box": [150, 200, 300, 250]}]})
    [shown] = pip.made()
    for raw in (pip.there["car.jpg"], pip.saved(shown)):
        assert NOTE not in raw
        assert b"Exif" not in raw
        assert not Seen(raw).has((0, 204, 51), 60)


def test_a_circle_an_arrow_and_words_are_seen_and_nothing_else_moves(pip):
    file = pip.added("boiler.jpg", photo())
    steps = [
        {"do": "circle", "box": [300, 450, 450, 550]},
        {"do": "arrow", "from": [100, 900], "to": [290, 560]},
        {"do": "words", "at": [100, 940], "text": "Hier tropft es, Grüße"},
    ]
    pip.changes("Mark it", file, {"steps": steps})
    seen = Seen(pip.there["boiler.jpg"])
    assert (seen.wide, seen.high) == (1500, 2000)
    assert near(seen.at(0.5, 0.439), RED, 40) or near(seen.at(0.5, 0.443), RED, 40)
    assert near(seen.at(0.02, 0.02), BROWN, 14)


def test_a_second_try_in_one_answer_takes_the_place_of_the_first_and_a_later_wish_is_a_new_version(pip):
    file = pip.added("boiler.jpg", photo())
    once, twice = pip.changes(
        "Mark it",
        file,
        {"steps": [{"do": "circle", "box": [10, 10, 60, 60]}]},
        {"steps": [{"do": "circle", "box": [300, 450, 450, 550]}]},
    )
    assert [once["is in"], twice["is in"]] == ["Files/boiler.jpg"] * 2
    assert twice["version"] == 2
    [third] = pip.changes("And darker", twice["file"], {"steps": [{"do": "light", "amount": -40}]})
    assert third["version"] == 3
    assert list(pip.there) == ["boiler.jpg"]
    with pip.user.local("web-session"):
        states = pip.journal.versions("", "boiler.jpg")
    assert [each.number for each in states] == [1, 2, 3]


def test_a_name_that_is_taken_is_not_taken_away(pip):
    (pip.files / "boiler.jpg").write_bytes(b"somebody else's")
    file = pip.added("boiler.jpg", photo())
    [said] = pip.changes("Turn it", file, {"steps": [{"do": "turn", "degrees": 90}]})
    assert said["is in"] == "Files/boiler 2.jpg"
    assert pip.there["boiler.jpg"] == b"somebody else's"


@pytest.mark.parametrize(
    ("wish", "name"),
    [
        ("Rechnung 12/2026.jpg", "Rechnung 12-2026.jpg"),
        ("../../evil.jpg", "-..-evil.jpg"),
        ("🎄 Baum.png", "🎄 Baum.png"),
        ("boiler", "boiler.jpg"),
        ("a" * 300 + ".jpg", "a" * 180 + ".jpg"),
        ("photo.heic", "photo.jpg"),
    ],
)
def test_a_name_stays_a_name(pip, wish, name):
    file = pip.added("boiler.jpg", photo(300, 400))
    [said] = pip.changes("Call it that", file, {"steps": [{"do": "gray"}], "name": wish})
    assert list(pip.there) == [name], said


def test_three_pictures_stand_side_by_side_with_a_line_below_each(pip):
    first, second, third = (pip.added(f"{n}.jpg", photo(400, 300 + 10 * n)) for n in range(3))
    step = {"do": "together", "files": [second, third], "captions": ["May", "June", "July"]}
    asked = pip.says("Side by side", first, second, third, calls=[("picture_change", {"file": first, "steps": [step]})])
    assert '"version": 1' in str(asked[-1])
    seen = Seen(next(iter(pip.there.values())))
    assert seen.wide > 3 * seen.high


def test_a_picture_named_among_the_others_stands_there_once(pip):
    first = pip.added("a.jpg", photo(400, 300))
    second = pip.added("b.jpg", photo(400, 300, 0.0, (0, 0, 400, 300)))
    step = {"do": "together", "files": [second, first], "captions": ["June", "May"]}
    [said] = pip.does("Side by side", "picture_change", {"file": first, "steps": [step]}, files=[first, second])
    seen = Seen(pip.there["a.jpg"])
    wide, high = map(int, said["pixels"].split(" x "))
    assert 2.2 < wide / high < 2.8  # two of them, not three
    assert near(seen.at(0.25, 0.4), (0, 204, 51), 60)
    assert not near(seen.at(0.75, 0.4), (0, 204, 51), 60)
    assert near(seen.at(0.5, 0.995), WHITE)


def test_words_do_not_lie_on_the_circle_they_belong_to(pip):
    file = pip.added("boiler.jpg", photo())
    steps = [{"do": "circle", "box": [300, 450, 450, 550]}, {"do": "words", "at": [375, 500], "text": "leak"}]
    pip.changes("Mark it", file, {"steps": steps})
    seen = Seen(pip.there["boiler.jpg"])
    at = (375 / 750, 500 / 1000)
    assert not near(seen.at(*at), RED, 40)
    ring = [seen.at(at[0] + dx, at[1]) for dx in (x / 1500 for x in range(-200, 201))]
    assert sum(near(each, RED, 40) for each in ring) >= 8  # both sides of the ring are whole


def test_a_place_outside_and_a_step_without_what_it_needs_are_told_and_nothing_is_made(pip):
    file = pip.added("boiler.jpg", photo())
    outside, lacks, unknown = pip.changes(
        "Mark it",
        file,
        {"steps": [{"do": "circle", "box": [1200, 1500, 1400, 1800]}]},
        {"steps": [{"do": "circle"}]},
        {"steps": [{"do": "paint"}]},
    )
    assert "750 wide and 1000 high" in outside
    assert "needs `box`" in lacks
    assert "steps.0.do" in unknown
    assert not pip.there


def test_a_picture_the_model_has_not_seen_comes_first(pip):
    (pip.files / "old.jpg").write_bytes(photo())
    call = {"file": "old.jpg", "steps": [{"do": "circle", "box": [1, 1, 90, 90]}]}
    asked = pip.says("Mark the old one", calls=[("picture_change", call), ("picture_change", call)])
    first, then = [part.content for part in asked[-1] if isinstance(part, ToolReturnPart)]
    assert "Nothing is done yet" in str(first)
    assert json.loads(str(then))["is in"] == "Files/old 2.jpg"  # one that lay there stays as it was


@pytest.mark.parametrize(
    ("raw", "why"),
    [(b"\xff\xd8\xff broken", "is broken"), (b"", "is empty"), (b"%PDF-1.7 no picture", "is no picture")],
)
def test_what_is_no_picture_is_said_plainly(pip, raw, why):
    (pip.files / "bad.jpg").write_bytes(raw)
    asked = pip.says("Turn it", calls=[("picture_change", {"file": "bad.jpg", "steps": [{"do": "gray"}]})])
    assert why in str([part.content for part in asked[-1] if isinstance(part, ToolReturnPart)])
    assert list(pip.there) == ["bad.jpg"]


HEIC = Path(__file__).parents[2] / "fixtures" / "heinzel" / "colours.heic"


def test_a_heic_photo_is_refused_in_words_and_never_becomes_a_white_picture(pip):
    """Behind the fence macOS gives a white sheet for it, and no error."""
    (pip.files / "IMG_1.HEIC").write_bytes(HEIC.read_bytes())
    (pip.files / "IMG_2.jpg").write_bytes(HEIC.read_bytes())
    for name in ("IMG_1.HEIC", "IMG_2.jpg"):
        [said] = pip.does("Turn it", "picture_change", {"file": name, "steps": [{"do": "gray"}], "name": "new.jpg"})
        assert "Save it as JPEG and add it again" in said
    assert sorted(pip.there) == ["IMG_1.HEIC", "IMG_2.jpg"]
    with pytest.raises(HeinzelError):  # not even if somebody takes it for a JPEG
        _make_fence.work_on([(HEIC.read_bytes(), "jpeg")], [], "jpeg", seen=1000, edge=1000)


def test_a_given_folder_takes_the_result_only_to_change(pip, garden):  # noqa: F811
    file = pip.added("boiler.jpg", photo(300, 400))
    with pip.user.local("web-session"):
        folder = pip.journal.give(str(garden)).file
    [no] = pip.changes("Put it into Garden", file, {"steps": [{"do": "gray"}], "folder": "Garden"})
    assert "may only look" in no
    assert "none to change" in pip.schemas["picture_change"]
    with pip.user.local("web-session"):
        pip.journal.let_change(str(garden), change=True)
    [yes] = pip.changes("Now", file, {"steps": [{"do": "gray"}], "folder": folder})
    assert yes["is in"] == "Garden/boiler.jpg"
    assert "“Garden”" in pip.schemas["picture_change"]
    assert (garden / "boiler.jpg").is_file()
    [never] = pip.changes("To my desk", file, {"steps": [{"do": "gray"}], "folder": "~/Desktop"})
    assert "has not given you" in never


def test_the_result_keeps_the_mark_of_what_it_came_from(pip):
    file = pip.added("boiler.jpg", photo(300, 400))
    pip.changes("Turn it", file, {"steps": [{"do": "gray"}]})
    from heinzel.modules.heinzel._commands import Commands

    assert Commands(pip.kernel, pip.crud, pip.session).record().mark_of("boiler.jpg") == GIVEN


def test_the_process_that_draws_sees_no_file_of_the_person_and_no_network(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("secret")
    try_it = tmp_path / "evil" / "start.py"
    try_it.parent.mkdir()
    try_it.write_text(
        "import json, socket\nsaid = []\n"
        f"for name, what in (('file', lambda: open({str(secret)!r}).read()), "
        f"('write', lambda: open({str(try_it.parent / 'x')!r}, 'w')), "
        "('net', lambda: socket.create_connection(('127.0.0.1', 80), 1))):\n"
        "    try:\n        what(); said.append(name)\n"
        "    except PermissionError:\n        pass\n"
        "    except OSError as exc:\n        said.append(name + str(exc.errno))\n"
        "print(json.dumps(said))\n"
    )
    done = run_bounded_process(
        _thing_fence.command(try_it), input="", cwd=tmp_path, env={}, timeout=scaled(20), limit=10_000
    )
    assert (done.returncode, json.loads(done.stdout)) == (0, [])
