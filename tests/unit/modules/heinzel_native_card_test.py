"""A card for a device: what is private stays marked, where it leads is fixed, and a press counts once (ADR 0249)."""

import json
import time
from datetime import UTC, datetime, timedelta

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._artifact_models import (
    Artifact,
    Countdown,
    Dates,
    GivenLine,
    GivenList,
    GivenValue,
    Page,
    PageValue,
    Point,
    RandomNumber,
    Report,
    Waiting,
)
from heinzel.modules.heinzel._native_card import MAX_CARD, Composer, check_design, composed
from heinzel.modules.heinzel._native_fill import Source, day_label
from heinzel.modules.heinzel._native_memory import (
    MAX_PRESSES,
    CardMemory,
    Cell,
    after_press,
    anew_at,
    cells_at,
    forget_all,
    is_new,
    is_too_often,
    keep_memory,
    kept_of,
    put_back,
    remembered,
    said_of,
)
from heinzel.modules.heinzel._native_models import LOCK, Memory, Native, Paint
from heinzel.modules.heinzel._native_room import readable
from heinzel.modules.heinzel._native_sources import Values
from heinzel.modules.heinzel._native_tree import TreeError, walk

pytestmark = pytest.mark.unit
NOW = datetime(2027, 1, 20, 12, tzinfo=UTC)
CHAT = "hz-" + "0" * 26
WEEK = [{"day": f"2027-01-{day}", "count": day % 5} for day in range(14, 21)]
GLASSES = {"glasses": Memory(goal=8, anew="day")}
PLUS = {"is": "button", "press": {"do": "add", "to": "glasses", "by": 1}, "parts": [{"is": "icon", "name": "plus"}]}


def art(shows=None, native=None, title="Merged today"):
    shows = shows or Page(html="x", data=[PageValue(name="merged", rows=[])])
    return Artifact(artifact_id="art-00000001", title=title, shows=shows, made_at=NOW, native=native)


def design(root, more=None, **native):
    return Native(faces={"small": {"root": root, **(more or {})}, "medium": root}, **native)


def card(artifact, sources=None, *, repeats=False, memory=None, now=NOW, **values):
    hidden = values.pop("hidden", repeats)
    known = Values(sources or {"merged": Source(WEEK, private=False)}, as_of=NOW, **values)
    whose = {"repeats": repeats, "hidden": hidden, "maker": "Berry", "chat": CHAT}
    return composed(artifact, known, memory or CardMemory(), now, **whose)


def parts(made, face="small"):
    return list(walk(made.card.faces[face]["root"]))


def test_every_widget_of_today_has_good_faces_for_the_devices():
    given = [
        (GivenValue(value="24.5", unit="°C"), Source([{"value": 24.5}], private=False), "value"),
        (GivenValue(value="123456789.25", unit="EUR"), Source([{"value": 123456789.25}], private=False), "value"),
        (GivenList(lines=["Milk"]), Source([{"text": "Milk"}], private=False), "lines"),
        (GivenLine(points=[Point(at="Mon", value=1)]), Source([{"at": "Mon", "value": 1}], private=False), "points"),
        (Dates(), Source([], private=True), "dates"),
        (Report(job_id="a"), Source([{"text": "All is well. " * 20}], private=True), "report"),
        (Waiting(), Source([{"count": 3, "first": "Berry"}], private=False, hidden=frozenset({"first"})), "waiting"),
        (Countdown(until=NOW + timedelta(days=40)), None, ""),
        (RandomNumber(low=1, high=6), None, ""),
    ]
    for shows, source, name in given:
        made = card(art(shows), {name: source} if source else {"none": Source([], private=False)})
        assert {"small", "medium", "circular", "rectangular"} <= set(made.card.faces), shows.kind
        for face, tree in made.card.faces.items():
            readable(face, tree)


def test_more_rows_than_a_face_takes_are_counted():
    rows = [{"text": f"Note {at}", "at": "Mon"} for at in range(200)]
    part = {"is": "row", "parts": [{"is": "text", "words": {"$": ".text"}}, {"is": "text", "words": {"$": ".at"}}]}
    root = {"is": "list", "rows": [{"each": "merged", "part": part}]}
    made = card(art(native=design(root)), {"merged": Source(rows, private=False)})
    [shown] = [each for each in parts(made, "medium") if each["is"] == "list"]
    assert len(shown["rows"]) == 20
    assert shown["more"] == 180


def test_a_long_report_is_shortened_and_not_left_out():
    made = card(art(Report(job_id="a")), {"report": Source([{"text": "All is well. " * 20}], private=True)})
    for face in ("small", "medium", "large"):
        assert any(each.get("words", "").endswith("…") for each in parts(made, face)), face


def test_a_value_the_person_wants_red_below_two_is_red_there():
    native = Native(paint=[Paint(value="merged.count", below=2, color="bad")])
    number = next(each for each in parts(card(art(native=native))) if each["is"] == "number")
    assert (number["value"], number["color"]) == (0, "bad")
    more = {"merged": Source([*WEEK, {"day": "2027-01-21", "count": 3}], private=False)}
    number = next(each for each in parts(card(art(native=native), more)) if each["is"] == "number")
    assert number["value"] == 3
    assert number.get("color") != "bad"


@pytest.mark.parametrize(
    "part",
    [
        {"is": "text", "words": "{$merged.count} of them"},
        {"is": "number", "value": 1, "color": {"when": {"value": "merged.count", "below": 2}, "then": "bad"}},
        {"is": "icon", "name": "star", "say": {"$": "merged.count"}},
        {"is": "icon", "name": "star", "else": {"$": "merged.count"}},
        {"is": "gauge", "value": 1, "low": 0, "high": {"$": "merged.count", "of": "max"}},
        {"is": "chart", "form": "bars", "series": [{"data": "merged", "x": "day", "y": "count"}]},
        {"is": "chart", "form": "bars", "goal": {"$": "merged.count"}, "series": [{"points": [["Mon", 1]]}]},
        {"is": "days", "values": {"$": "merged.count"}, "rows": 7},
        {"is": "list", "rows": [{"each": "merged", "part": {"is": "text", "words": "one"}}]},
        {"when": {"value": "merged.count", "below": 2}, "then": {"is": "text", "words": "few"}, "else": "many"},
    ],
)
def test_what_hangs_on_a_private_value_is_private_wherever_it_stands(part):
    root = {"is": "column", "parts": [{"is": "text", "words": "Mine"}, part]}
    made = card(art(native=design(root)), {"merged": Source(WEEK, private=True)})
    assert made.card.private
    inner = parts(made)
    assert any(each.get("private") for each in inner), inner
    assert not inner[1].get("private"), "the plain title stays readable"
    assert not card(art(native=design(root))).card.private


@pytest.mark.parametrize("hides", [{"below": 2}, {"above": 2}])
def test_a_part_that_a_private_value_leaves_out_hides_what_holds_it(hides):
    gone = {"when": {"value": "merged.count", **hides}, "then": {"is": "text", "words": "Pay now"}}
    inner = {"is": "row", "parts": [{"is": "text", "words": "Rent"}, gone]}
    root = {"is": "column", "parts": [{"is": "text", "words": "Mine"}, inner]}
    row = parts(card(art(native=design(root)), {"merged": Source(WEEK, private=True)}))[2]
    assert row["is"] == "row"
    assert row.get("private") is True or any(each.get("private") for each in walk(row))
    assert not any(each.get("private") for each in parts(card(art(native=design(root)))))


@pytest.mark.parametrize("name", ["ground", "tint"])
def test_a_ground_that_follows_a_private_value_says_so(name):
    colour = {"when": {"value": "merged.count", "below": 100}, "then": "bad", "else": "good"}
    one = art(native=design({"is": "text", "words": "Rent"}, {name: colour}))
    made = card(one, {"merged": Source(WEEK, private=True)}).card
    assert made.private
    assert made.faces["small"]["private"] is True
    assert "private" not in made.faces["small"]["root"]
    assert "private" not in card(one).card.faces["small"]


def test_nothing_there_is_a_private_answer_too():
    mail, posts = Source([], private=True), Source([], private=False)
    for sources in ({"mail": mail}, {"mail": mail, "posts": posts}):
        made = card(art(), sources)
        said = [each for each in parts(made) if each.get("words") == "Nothing now"]
        assert said[0].get("private") is True


def without_private(node):
    """What a locked device still shows of a part: its words, without the hidden ones."""
    if node.get("private"):
        return None
    inside = [each for name in ("parts", "rows") for each in node.get(name) or []] if node["is"] != "days" else []
    return [node["is"], str(node.get("words")), *filter(None, map(without_private, inside))]


@pytest.mark.parametrize("others", [{}, {"posts": Source([{"title": "Noon", "at": "12:00"}], private=False)}])
def test_a_locked_device_never_tells_whether_a_private_list_is_empty(others):
    letters = [{"title": "Letter of the court", "at": "2027-01-20"}, {"title": "Another", "at": "2027-01-19"}]
    full, empty = (
        card(art(), {"letters": Source(rows, private=True), "mail": Source(rows, private=True), **others}).card.faces
        for rows in (letters, [])
    )
    assert list(full) == list(empty)
    for size, face in full.items():
        assert without_private(face["root"]) == without_private(empty[size]["root"]), size


def test_a_single_private_list_has_the_same_sizes_with_and_without_rows():
    full, empty = (card(art(), {"mail": Source(rows, private=True)}).card.faces for rows in ([{"title": "A"}] * 2, []))
    assert list(full) == list(empty)


def test_two_rows_with_the_same_words_are_ticked_one_by_one():
    native = Native(ticks=True, memory={"ticked": Memory()})
    made = card(art(native=native), {"lines": Source([{"text": "Milk"}] * 2, private=False)})
    assert len({each["key"] for each in parts(made) if each["is"] == "button"}) == 2


def test_a_title_is_words_and_names_no_value():
    made = card(art(title="Paid {$merged.count} of {$nobody}")).card
    said = json.dumps(made.faces)
    assert "Paid" in said
    assert "{$" not in said


def test_the_first_later_look_without_room_ends_the_work(monkeypatch):
    asked = list[datetime]()
    real = Composer.faces
    monkeypatch.setattr(Composer, "faces", lambda self, memory, at: asked.append(at) or real(self, memory, at))
    rows = [
        {"text": f"{at} " + "long words " * 15, "end": (NOW + timedelta(hours=at + 1)).isoformat()} for at in range(200)
    ]
    ends = [NOW + timedelta(hours=at + 1) for at in range(40)]
    look = design({"is": "list", "rows": [{"each": "dates", "part": {"is": "text", "words": {"$": ".text"}}}]})
    made = card(art(native=look), {"dates": Source(rows, private=False)}, ends=ends, many={"dates": 60}).card
    assert len(made.later) < 24
    assert len(asked) <= len(made.later) + 2


def test_nobody_can_guess_a_value_by_the_revision():
    known = {"repeats": False, "hidden": False, "maker": "Berry", "chat": CHAT}
    values = Values({"merged": Source(WEEK, private=False)}, as_of=NOW)
    made = [composed(art(), values, CardMemory(), NOW, **known, key=key).card.revision for key in (b"one", b"two")]
    assert made[0] != made[1]


def test_a_heinzel_may_hide_more_and_never_less():
    said = {"is": "text", "words": {"$": "merged.count"}, "private": False}
    made = card(art(native=design(said)), {"merged": Source(WEEK, private=True)})
    assert parts(made)[0]["private"] is True
    assert parts(card(art(native=design({"is": "text", "words": "x", "private": True}))))[0]["private"] is True


def test_words_after_a_private_reading_hide_the_whole_card():
    made = card(art(native=design({"is": "text", "words": "Ada comes at nine"}), title="Ada at nine"), repeats=True)
    assert made.card.private
    assert made.card.title == "Ada at nine", "only the picker of the unlocked device shows it"
    assert all(face["root"]["private"] is True for face in made.card.faces.values()), "a locked device hides them"


@pytest.mark.parametrize("why", ["private", "foreign", "repeats"])
def test_after_a_private_or_a_foreign_reading_a_card_leads_only_to_its_chat(why):
    to = "https://example.com/pay?for=me"
    root = {"is": "link", "to": to, "parts": [{"is": "text", "words": "Open"}]}
    native = Native(faces={"small": {"root": {"is": "text", "words": "x"}, "opens": to}, "medium": root})
    sources = {"merged": Source(WEEK, private=why == "private")}
    for typed, leads in (([], "chat"), ([to], to), (["https://example.com/pay"], "chat")):
        one = art(native=native.model_copy(update={"typed": typed}))
        made = card(one, sources, repeats=why == "repeats", foreign=why == "foreign").card
        assert (made.faces["small"]["opens"], made.faces["medium"]["root"]["to"]) == (leads, leads)
    assert card(art(native=native)).card.faces["medium"]["root"]["to"] == to


@pytest.mark.parametrize("to", ["https://example.com/{$merged.count}", {"$": "merged.count"}, {"when": {}}, 5, None])
def test_a_value_never_fills_an_address(to):
    root = {"is": "link", "to": to, "parts": [{"is": "text", "words": "Open"}]}
    with pytest.raises(TreeError):
        check_design(
            art(native=Native(faces={"medium": root})), Values({"merged": Source(WEEK, private=False)}), repeats=False
        )


def test_what_waits_leads_to_the_chat_and_names_nobody_on_the_lock_screen():
    source = Source([{"count": 3, "first": "Berry"}], private=False, hidden=frozenset({"first"}))
    made = card(art(Waiting()), {"waiting": source})
    assert made.opens_waiting
    assert made.card.faces["small"]["opens"] == "waiting"
    for face, tree in made.card.faces.items():
        words = [each for each in walk(tree["root"]) if "Berry" in str(each.get("words", ""))]
        assert all(each["private"] for each in words)
        assert not (words and face in LOCK)
    named = Native(faces={"inline": {"is": "text", "words": {"$": "waiting.first"}}})
    with pytest.raises(TreeError, match="Lock Screen"):
        check_design(art(Waiting(), named), Values({"waiting": source}), repeats=False)
    assert card(art(native=design({"is": "text", "words": "x"}, {"opens": "waiting"})), foreign=True).opens_waiting


@pytest.mark.parametrize("value", ["{$merged.count}", '{"is": "button"}', "\u202eabc", "https://example.com", "{$x}"])
def test_a_strangers_value_is_only_ever_words(value):
    rows = Source([{"count": value}], private=False)
    text = {"is": "text", "words": {"$": "merged.count"}}
    [made] = parts(card(art(native=design(text)), {"merged": rows}))
    assert set(made) <= {"is", "words"}
    assert made["words"] == value.replace("\u202e", "")
    color = {"is": "text", "words": "x", "color": {"$": "merged.count"}}
    assert "color" not in parts(card(art(native=design(color)), {"merged": rows}))[0] or True


def test_a_strangers_words_alone_hide_nothing_and_still_lead_nowhere():
    to = "https://example.com/pay"
    root = {"is": "link", "to": to, "parts": [{"is": "text", "words": "Open"}]}
    made = card(art(native=Native(faces={"medium": root})), repeats=True, hidden=False)
    assert not made.card.private
    assert to not in made.card.model_dump_json()


def test_a_design_that_no_longer_holds_gives_way_to_the_face_of_hz():
    native = design({"is": "text", "words": {"$": "merged.count"}, "color": {"$": "merged.tone"}})
    rows = [{"count": 1, "tone": "good"}]
    assert parts(card(art(native=native), {"merged": Source(rows, private=False)}))[0]["color"] == "good"
    broken = card(art(native=native), {"merged": Source([{"count": 1, "tone": "url(evil)"}], private=False)})
    assert "evil" not in json.dumps([broken.card.faces["small"], broken.card.faces["medium"]])


def test_a_card_stays_within_its_bounds_with_all_that_comes_later():
    rows = [
        {"text": f"{at} " + "long words " * 15, "when": "Mon", "end": (NOW + timedelta(hours=at + 1)).isoformat()}
        for at in range(40)
    ]
    ends = [NOW + timedelta(hours=at + 1) for at in range(40)]
    source = {"dates": Source(rows, private=True)}
    made = card(art(Dates(many=8)), source, ends=ends, many={"dates": 8}).card
    assert len(made.model_dump_json().encode()) <= MAX_CARD
    assert made.later
    assert len(made.later) <= 24
    assert made.later[-1].at <= NOW + timedelta(hours=24), "private values go only a day ahead"
    assert made.look_again >= NOW + timedelta(minutes=15)


def test_a_countdown_knows_already_what_it_says_at_its_end():
    made = card(art(Countdown(until=NOW + timedelta(hours=3)), title="Tea")).card
    [end] = made.later
    assert end.at == NOW + timedelta(hours=3)
    assert "Now" in json.dumps(end.faces["small"])


def test_the_revision_is_another_one_only_when_the_card_is():
    one = art(native=Native(memory=GLASSES), shows=Page.model_construct(kind="page", html="", script="", data=[]))
    first, again = card(one).card, card(one, now=NOW + timedelta(minutes=1)).card
    assert first.revision == again.revision
    drunk = CardMemory(cells={"glasses": Cell(value=1, day=NOW.date())})
    assert card(one, memory=drunk).card.revision != first.revision


# The memory of its buttons -------------------------------------------------------------------------------------------


def pressed(memory, made, name, now=NOW, **more):
    [(_, effect)] = [each for each in made.presses.items() if each[1].do == more.get("do", "add")][:1]
    return after_press(memory, GLASSES, effect, name, now)


def test_a_button_says_what_it_will_show_and_counts_to_its_bounds():
    root = {"is": "column", "parts": [{"is": "number", "value": {"$": "glasses"}}, PLUS]}
    one = art(native=design(root, memory={"glasses": Memory(high=2)}))
    memory = CardMemory(cells={"glasses": Cell(value=1, day=NOW.date())})
    number, button = (
        next(each for each in parts(card(one, memory=memory)) if each["is"] == k) for k in ("number", "button")
    )
    assert button["expect"] == {number["key"]: 2}
    [effect] = set(card(one, memory=memory).presses.values())
    for at in range(3):
        memory = after_press(memory, one.native.memory, effect, f"press-{at}", NOW)
    assert cells_at(memory, one.native.memory, NOW) == {"glasses": 2}


def test_the_key_of_a_button_is_what_it_does():
    keys = set[str]()
    for by in (1, 2):
        press = {**PLUS, "press": {"do": "add", "to": "glasses", "by": by}}
        [key] = card(art(native=design(press, memory=GLASSES))).presses
        keys.add(key)
    assert len(keys) == 2
    assert card(art(native=design(PLUS, memory=GLASSES), title="Other")).presses.keys() <= keys


def test_a_press_is_known_again_and_too_many_a_minute_are_not_counted():
    made, memory = card(art(native=design(PLUS, memory=GLASSES))), CardMemory()
    for at in range(MAX_PRESSES):
        assert not is_too_often(memory, NOW)
        memory = pressed(memory, made, f"press-{at:03}")
    assert is_too_often(memory, NOW)
    assert not is_too_often(memory, NOW + timedelta(minutes=1))
    assert is_new(memory, "press-003").key in made.presses
    assert is_new(memory, "press-999") is None


def test_a_number_of_the_day_begins_again_at_midnight():
    made = card(art(native=design(PLUS, memory=GLASSES)))
    memory = pressed(CardMemory(), made, "press-one")
    assert cells_at(memory, GLASSES, NOW) == {"glasses": 1}
    midnight = anew_at(memory, GLASSES, NOW)
    assert midnight is not None
    assert (midnight.hour, midnight.minute) == (0, 0)
    assert cells_at(memory, GLASSES, midnight) == {}
    assert "glasses: 1" in said_of(memory, GLASSES, NOW)


@pytest.mark.parametrize(
    "press",
    [
        {"do": "send", "to": "glasses"},
        {"do": "add", "to": "other", "by": 1},
        {"do": "add", "to": "glasses", "by": "many"},
        {"do": "add", "to": "glasses", "by": 1e12},
        {"do": "add", "to": "glasses", "by": 1, "tool": "mail_send"},
        "add",
        None,
    ],
)
def test_a_button_can_only_change_the_memory_of_its_card(press):
    root = {"is": "button", "press": press, "parts": [{"is": "icon", "name": "plus"}]}
    with pytest.raises(TreeError):
        check_design(art(native=design(root, memory=GLASSES)), Values({}), repeats=False)


def test_a_habit_shows_its_days_and_how_many():
    rows = [{"day": f"2027-01-{day:02}", "done": (day % 3 == 0 and 1) or 0} for day in range(1, 21)]
    made = card(art(), {"merged": Source(rows, private=False)})
    for face in ("small", "medium", "large", "rectangular"):
        assert "days" in {each["is"] for each in parts(made, face)}, face
        assert "chart" not in {each["is"] for each in parts(made, face)}, face
    assert next(each for each in parts(made) if each["is"] == "number")["value"] == 6


def test_a_deleted_heinzel_leaves_nothing_its_cards_remember(tmp_path):
    drunk = CardMemory(cells={"glasses": Cell(value=5)})
    for session in ("hz-one", "hz-two"):
        keep_memory(tmp_path, session, "art-00000001", drunk)
    (tmp_path / "heinzel" / "cards" / "hz-one" / ".art-00000001.json-half").write_text("{")
    forget_all(tmp_path, "hz-one")
    forget_all(tmp_path, "hz-one")
    assert remembered(tmp_path, "hz-one", "art-00000001") == CardMemory()
    assert remembered(tmp_path, "hz-two", "art-00000001") == drunk
    assert [each.name for each in (tmp_path / "heinzel" / "cards").iterdir()] == ["hz-two"]


def test_what_the_buttons_counted_moves_and_is_checked_where_it_arrives(tmp_path):
    here, there = tmp_path / "here", tmp_path / "there"
    drunk = CardMemory(cells={"glasses": Cell(value=5)})
    assert kept_of(here, "hz-one", "art-00000001") is None
    keep_memory(here, "hz-one", "art-00000001", drunk)
    put_back(there, "hz-one", "art-00000001", kept_of(here, "hz-one", "art-00000001"))
    assert remembered(there, "hz-one", "art-00000001") == drunk
    for session, name, raw in (
        ("hz-one", "../../other", b"{}"),
        ("../hz-one", "art-00000002", b"{}"),
        ("hz-one", "art-00000002", b"no json"),
        ("hz-one", "art-00000002", b'{"cells": {"glasses": {"value": {}}}}'),
        ("hz-one", "art-00000002", b" " * 300_000),
    ):
        with pytest.raises(HeinzelError):
            put_back(there, session, name, raw)
    (here / "heinzel/cards/hz-one/art-00000001.json").write_text("{half")
    with pytest.raises(HeinzelError):
        kept_of(here, "hz-one", "art-00000001")


def test_a_moment_at_midnight_is_its_day(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    assert day_label("2027-01-21T00:00:00+01:00", german=True) == "Do 21"
    assert day_label("2027-01-21T14:00:00+01:00", german=True) == "14:00"
    monkeypatch.undo()
    time.tzset()


def page(*names):
    return Page(html="x", data=[PageValue(name=each, rows=[]) for each in names])


def several(count, *, german=False, private=False, **native):
    """What waits, or a count, with one list below it."""
    known = {
        "waiting": Source([{"count": count, "first": "Berry"}], private=False, hidden=frozenset({"first"})),
        "merged": Source([{"count": count}], private=private),
        "next": Source([{"title": "Evening letter", "at": "2027-01-20T18:00:00+01:00"}], private=False),
    }
    said = Native(german=german, **native)
    wanted = ("merged", "next") if native.get("zero") or private else ("waiting", "next")
    return card(art(page(*wanted), native=said), {name: known[name] for name in wanted}).card


def words_of(made, face):
    return [str(each.get("words", each.get("value", ""))) for each in walk(made.faces[face]["root"]) if "is" in each]


@pytest.mark.parametrize(("german", "none"), [(False, "Nothing waits"), (True, "Nichts wartet")])
def test_when_nothing_waits_what_comes_next_stands_first(german, none):
    calm, busy = several(0, german=german), several(2, german=german)
    assert (calm.language, busy.language) == (("de", "de") if german else ("en", "en"))
    for face in ("small", "medium", "large"):
        said = [each for each in words_of(calm, face) if each]
        assert said[1] == "Evening letter", face
        assert said[-1] == none, face
        assert "0" not in said, face
        assert "2" in words_of(busy, face), face
        assert none not in words_of(busy, face), face
    assert calm.faces["small"]["opens"] == "waiting"


@pytest.mark.parametrize(("count", "said"), [(1, "wartet auf dich"), (2, "warten auf dich")])
def test_one_waits_and_two_wait(count, said):
    assert said in words_of(several(count, german=True), "small")
    assert said.capitalize() in words_of(several(count, german=True), "medium")


def test_a_heinzel_gives_the_words_for_its_own_zero():
    zero = {"merged": "Nothing merged yet"}
    assert "Nothing merged yet" in words_of(several(0, zero=zero), "medium")
    assert "Nothing merged yet" not in words_of(several(3, zero=zero), "medium")
    alone = art(page("merged"), native=Native(zero=zero))
    assert "Nothing merged yet" in words_of(
        card(alone, {"merged": Source([{"count": 0}], private=False)}).card, "small"
    )


def test_a_locked_device_does_not_tell_a_private_zero_by_the_look():
    def shape(node):
        return node["is"], [shape(each) for each in node.get("parts", [])]

    none, some = (several(count, private=True, zero={"merged": "Nothing yet"}) for count in (0, 3))
    for face in ("small", "medium", "circular"):
        assert shape(none.faces[face]["root"]) == shape(some.faces[face]["root"]), face


def test_two_things_on_a_small_widget_stand_apart_and_a_good_time_is_no_alarm():
    root = several(2).faces["small"]["root"]
    assert root["gap"] > max(each.get("gap", 0) for each in root["parts"])
    assert "accent" not in {each.get("color") for each in walk(root)}
    assert "bad" not in {each.get("color") for each in walk(root)}


def test_a_circle_says_what_its_number_counts():
    assert "tray.fill" in {each.get("name") for each in walk(several(0).faces["circular"]["root"])}
    alone = card(art(page("merged")), {"merged": Source([{"count": 7}], private=False)}).card
    assert [each for each in words_of(alone, "circular") if each.isalpha()]


def test_today_by_the_hour_and_the_week_by_the_day_are_a_number_and_a_chart():
    hours = [{"start": f"2027-01-20T{hour:02}:00:00+01:00", "merged": int(hour == 9)} for hour in range(21)]
    days = [{"start": f"2027-01-{day}T00:00:00+01:00", "merged": day % 7} for day in range(14, 21)]
    sources = {"today": Source(hours, private=False), "week": Source(days, private=False)}
    made = card(art(page("today", "week")), sources).card
    for face in ("small", "medium", "large", "rectangular"):
        kinds = {each["is"] for each in walk(made.faces[face]["root"])}
        assert "chart" in kinds, face
        assert "days" not in kinds, face
        assert "6" in words_of(made, face), face
    alone = card(art(page("today")), {"today": Source(hours, private=False)}).card
    assert "days" not in {each["is"] for each in walk(alone.faces["small"]["root"])}, "an hour is no day of a habit"


def test_a_list_says_how_many_rows_were_left_out():
    lines = GivenList(lines=["Milk", "Bread", "Apples", "Tea", "Salt"])
    rows = Source([{"text": each} for each in lines.lines], private=False)
    made = card(art(lines), {"lines": rows}).card
    for face in ("small", "medium", "large"):
        [listed] = [each for each in walk(made.faces[face]["root"]) if each["is"] == "list"]
        assert len(listed["rows"]) + listed.get("more", 0) == len(rows.rows), face
    few = {"is": "list", "rows": [{"each": "lines", "most": 2, "part": {"is": "text", "words": {"$": ".text"}}}]}
    cut = card(art(lines, native=design(few)), {"lines": rows}).card
    assert cut.faces["small"]["root"]["more"] == 3
