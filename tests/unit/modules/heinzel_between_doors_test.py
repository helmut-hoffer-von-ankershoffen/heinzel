"""Each door of a workspace: what it gives, to whom, and that there is no other one (ADR 0219)."""

import json

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _between_doors
from heinzel.modules.heinzel._between_keys import CONNECTION, new_key, sign_request
from heinzel.modules.heinzel._between_models import MOST_NOTE, Who
from heinzel.modules.heinzel._between_store import MOST_NONCES
from tests.unit.modules.heinzel_between_support import Side, Two, record, two  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

BODIES = {
    "who": b'{"state":"joined"}',
    "message": record().model_dump_json().encode(),
    "notes": b"{}",
    "note": json.dumps({"want": ["0" * 64]}).encode(),
    "skills": b"{}",
    "skill": json.dumps({"name": "water-the-plants", "stamp": "0" * 16}).encode(),
    "cut": b"{}",
}


def signed(side: Side, door: str, body: bytes, **more):
    """The headers of a request that `side` signs, by their names in lower case."""
    connection = side.connection.id
    key = more.get("key") or side.between._keys.get(connection)
    asked = sign_request(
        key, connection, more.get("signs", door), more.get("signs_body", body), more.get("at", side.clock.now)
    )
    return {name.lower(): value for name, value in asked.headers.items()} | more.get("headers", {})


def asks(two: Two, door: str, body: bytes | None = None, **more):  # noqa: F811
    """Birch knocks at a door of larch."""
    body = BODIES[door] if body is None else body
    answer = two.larch.between.knock(door, signed(two.birch, door, body, **more), body)
    return answer.status, json.loads(answer.body)


@pytest.mark.parametrize("door", BODIES)
@pytest.mark.parametrize("wrong", ["key", "door", "body", "connection", "nothing"])
def test_a_door_opens_only_for_the_signature_of_the_connection(two: Two, door, wrong):  # noqa: F811
    two.connect()
    two.larch.note("Garden.md", "Beans\n")
    body = BODIES[door]
    more = {
        "key": {"key": new_key()},
        "door": {"signs": "who" if door != "who" else "notes"},
        "body": {"signs_body": body + b" "},
        "connection": {"headers": {CONNECTION.lower(): "ws-" + "0" * 32}},
        "nothing": {"headers": {"heinzel-signature": ""}},
    }[wrong]
    assert asks(two, door, **more) == (401, {"error": "Refused"})
    assert two.larch.crate.takes == 0
    assert two.larch.connection.state == "joined"


@pytest.mark.parametrize("door", BODIES)
def test_the_same_request_counts_once(two: Two, door):  # noqa: F811
    two.connect()
    body = BODIES[door]
    headers = signed(two.birch, door, body)
    if door in {"skills", "skill"}:  # there is no folder of skills in this test
        two.larch.between.allow(two.larch.connection.id, "skills", on=False)
    answered = 403 if door in {"skills", "skill"} else 200
    assert two.larch.between.knock(door, headers, body).status == answered
    assert two.larch.between.knock(door, headers, body).status == 401


@pytest.mark.parametrize("off", [-301, 301])
def test_a_request_counts_for_five_minutes(two: Two, off):  # noqa: F811
    two.connect()
    status, told = asks(two, "message", at=two.clock.now + off)
    assert (status, two.larch.crate.takes) == (409, 0)
    assert "clocks" in told["error"]


def test_too_many_requests_are_refused_and_none_is_forgotten(two: Two):  # noqa: F811
    two.connect()
    store, connection = two.larch.between.store, two.larch.connection.id
    first = signed(two.birch, "who", BODIES["who"])
    assert two.larch.between.knock("who", first, BODIES["who"]).status == 200
    with store._open() as db:
        db.executemany(
            "INSERT INTO nonce VALUES (?,?,?)",
            [(connection, f"n{each}", two.clock.now + 300) for each in range(MOST_NONCES)],
        )
    assert asks(two, "message")[0] == 429
    assert two.larch.between.knock("who", first, BODIES["who"]).status == 401


@pytest.mark.parametrize("door", ["", "chat", "jobs", "read", "mail", "calendar", "WHO", "who/", "../who", "connect "])
def test_there_is_no_other_door(two: Two, door):  # noqa: F811
    two.connect()
    assert not two.larch.between.has(door)
    headers = signed(two.birch, "who", b"{}", signs=door)
    assert two.larch.between.knock(door, headers, b"{}").status == 404


@pytest.mark.parametrize("door", ["message", "notes", "note", "skills", "skill"])
def test_before_the_press_only_the_name_is_told(two: Two, door):  # noqa: F811
    two.larch.heinzel("Helmi")
    two.larch.note("Garden.md", "Beans\n")
    two.birch.between.join(two.larch.between.invite("everything").code, "everything")
    assert asks(two, door)[0] == 403
    status, who = asks(two, "who")
    assert status == 200
    assert Who.model_validate(who) == Who(name="larch", state="waits", shares="everything")
    assert two.larch.connection.state == "asks"  # nothing birch says makes up for the press
    assert two.larch.crate.takes == 0


@pytest.mark.parametrize(
    ("door", "body"),
    [
        ("who", b""),
        ("who", b'{"state":"asks"}'),
        ("message", b'{"id":"../../x","kind":"message","made":1,"body":{}}'),
        ("message", b"[]"),
        ("note", b'{"want":["Garden.md"]}'),
        ("note", b'{"want":[]}'),
    ],
)
def test_a_door_takes_only_what_it_is_for(two: Two, door, body):  # noqa: F811
    two.connect()
    assert asks(two, door, body)[0] == 422
    assert (two.larch.crate.takes, two.larch.connection.state) == (0, "joined")


@pytest.mark.parametrize("door", ["who", "notes", "note"])
def test_what_a_door_does_not_know_changes_nothing(two: Two, door):  # noqa: F811
    two.larch.note("Garden.md", "Beans\n")
    two.connect()
    known = {"who": {"state": "joined"}, "notes": {}, "note": {"want": list(hashes(two).values())[:1]}}[door]
    more = known | {"path": "/etc", "all": True}
    assert asks(two, door, json.dumps(more).encode()) == asks(two, door, json.dumps(known).encode())


@pytest.mark.parametrize(
    ("odd", "says"),
    [
        ({"weather": "rain", "people": [{"id": f"hz-{'0' * 26}", "name": "Helmi", "hobby": "chess"}]}, ""),
        ({"people": "many", "hz": "99.0.0"}, "Update hz here; larch has a newer one"),
        ({"people": "many", "hz": "0.0.1"}, "Update hz on larch"),
        ({"people": "many", "hz": ["?"]}, "Update hz here and on larch"),
    ],
)
def test_another_version_is_understood_or_named(two: Two, monkeypatch, odd, says):  # noqa: F811
    two.connect()
    with monkeypatch.context() as other:
        plain = _between_doors._json
        other.setattr(_between_doors, "_json", lambda said: plain(said | odd if "people" in said else said))
        two.rounds()
    [seen] = two.birch.between.view().connections
    assert (seen.there, seen.problem) == (not says, says)
    two.rounds(4)
    [seen] = two.birch.between.view().connections
    assert (seen.there, seen.problem) == (True, "")


def test_what_goes_wrong_inside_is_not_told(two: Two, monkeypatch):  # noqa: F811
    two.connect()

    def broken(*_: object) -> None:
        msg = "/Users/somebody/secret"
        raise HeinzelError(msg)

    monkeypatch.setattr(two.larch.crate, "take", broken)
    assert asks(two, "message") == (503, {"error": "Not now"})

    def worse(*_: object) -> None:
        msg = "/Users/somebody/secret"
        raise RuntimeError(msg)

    monkeypatch.setattr(two.larch.crate, "take", worse)
    assert asks(two, "message") == (503, {"error": "Not now"})


def test_nothing_that_comes_over_counts_as_a_press(two: Two, monkeypatch):  # noqa: F811
    two.connect()
    ways = []
    real = two.larch.crate.take

    def look(connection, one):
        ways.append(two.larch.user.context().authentication)
        return real(connection, one)

    monkeypatch.setattr(two.larch.crate, "take", look)
    assert asks(two, "message")[0] == 200
    assert ways == ["daemon"]
    with pytest.raises(HeinzelError):
        two.larch.user.context()  # and nothing of it stays


# The doors for notes --------------------------------------------------------------------------------------------------


def hashes(two: Two) -> dict[str, str]:  # noqa: F811
    return {each["path"]: each["sha256"] for each in asks(two, "notes")[1]["notes"]}


def test_notes_are_told_by_name_and_hash_and_given_by_hash(two: Two):  # noqa: F811
    two.connect()
    two.larch.note("Garden.md", "Beans\n")
    two.larch.note("Travel/Paris.md", "Train\n")
    told = hashes(two)
    assert set(told) == {"Garden.md", "Travel/Paris.md"}
    [note] = asks(two, "note", json.dumps({"want": [told["Garden.md"]]}).encode())[1]["notes"]
    assert note == {"sha256": told["Garden.md"], "text": "Beans\n"}


def test_only_notes_of_its_own_and_nothing_odd_is_given(two: Two, tmp_path):  # noqa: F811
    two.connect()
    outside = tmp_path / "secret.md"
    outside.write_text("Not a note\n")
    mine = two.larch.root / "larch"
    (mine / "link.md").symlink_to(outside)
    (mine / "folder").symlink_to(tmp_path)
    (mine / ".hidden.md").write_text("no\n")
    (mine / "list.txt").write_text("no\n")
    (mine / "large.md").write_text("x" * (MOST_NOTE + 1))
    (mine / "raw.md").write_bytes(b"\xff\xfe")
    (two.larch.root / "elm").mkdir()
    (two.larch.root / "elm" / "Copy.md").write_text("of a third workspace\n")
    assert hashes(two) == {}


def test_only_the_notes_handed_over_whatever_hashes_are_known(two: Two):  # noqa: F811
    two.larch.note("Garden.md", "Beans\n")
    two.larch.note("Private.md", "Private\n")
    two.connect("handed-over")
    assert hashes(two) == {}
    known = {note.path: note.sha256 for note in two.larch.between._all_own().values()}
    body = json.dumps({"want": [*known.values()]}).encode()
    assert asks(two, "note", body)[1]["notes"] == []
    with two.larch.user.local("web-session"):
        two.larch.between.hand_over(two.larch.connection.id, "note", "Garden.md", on=True)
    assert set(hashes(two)) == {"Garden.md"}
    assert [each["text"] for each in asks(two, "note", body)[1]["notes"]] == ["Beans\n"]


def test_a_new_note_of_an_old_name_is_not_handed_over(two: Two):  # noqa: F811
    note = two.larch.note("Garden.md", "Beans\n")
    two.connect("handed-over")
    with two.larch.user.local("web-session"):
        two.larch.between.hand_over(two.larch.connection.id, "note", "Garden.md", on=True)
    note.unlink()
    two.rounds()
    two.larch.note("Garden.md", "Another one, and private\n")
    assert hashes(two) == {}
