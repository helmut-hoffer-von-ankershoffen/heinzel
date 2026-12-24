"""A suggestion becomes an issue: its title, its text, its picture, what happens when a part of it fails, and the list
that follows what became of it."""

import base64
import os
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

import pytest

from heinzel import Attachment, HeinzelError, Issue, NotSupportedError, Window, __version__
from heinzel.modules.suggest._followed import KEPT, OVERLAP, SETTLED, Suggestions, listed, look, waiting
from heinzel.modules.suggest._models import TITLE_LENGTH, Place, SuggestSettings
from heinzel.modules.suggest._picture import (
    ENCODED_LIMIT,
    PICTURE_LIMIT,
    decoded_picture,
    picture_file,
    picture_type,
)
from heinzel.modules.suggest._service import body_of, file_suggestion, title_of

pytestmark = pytest.mark.unit

PNG = b"\x89PNG\r\n\x1a\n" + b"made up"
JPEG = b"\xff\xd8\xff\xe0" + b"made up"


class Board:
    """What a tracker is asked, in order; `takes` leaves out what it can't do."""

    def __init__(self, *, fields: bool = True, files: Exception | None = None, notes: Exception | None = None) -> None:
        self.fields, self.files, self.notes = fields, files, notes
        self.asked: list[tuple[object, ...]] = []

    def create(  # noqa: PLR0913 - the protocol's shape
        self,
        project: str,
        title: str,
        body: str,
        reporter: str,
        labels: list[str],
        *,
        fields: Mapping[str, str] | None = None,
    ) -> Issue:
        if fields and not self.fields:
            raise NotSupportedError("tracker", "create", "it takes no fields")  # noqa: EM101 - its parts, no message
        self.asked.append(("create", project, title, body, reporter, tuple(labels), dict(fields or {})))
        return Issue(
            key="ACME-1",
            title=title,
            url="https://acme.invalid/1",
            state="open",
            updated_at=datetime(2026, 12, 24, tzinfo=UTC),
        )

    def attach(self, key: str, name: str, data: bytes, media_type: str, actor: str) -> Attachment:
        self.asked.append(("attach", key, name, data, media_type, actor))
        if self.files:
            raise self.files
        return Attachment(name=name, media_type=media_type, size=len(data), ref=name)

    def note(self, key: str, text: str, actor: str) -> Issue:
        self.asked.append(("note", key, text, actor))
        if self.notes:
            raise self.notes
        return Issue(key=key, title="", url="", state="open", updated_at=datetime(2026, 12, 24, tzinfo=UTC))


def filed(board: Board, picture: bytes | None = PNG, kind: str = "wish"):
    issue, sent = file_suggestion(board, "heinzel", "u-mira", kind, "Larger", "Larger, please.", picture)  # type: ignore[arg-type]
    assert issue.key == sent.key
    return sent


@pytest.mark.parametrize(
    ("text", "title"),
    [
        ("The clock should show seconds.", "The clock should show seconds"),
        ("The clock should show seconds. I count them.", "The clock should show seconds"),
        ("Why is this red?\nIt is fine.", "Why is this red?"),
        ("  \n Larger \t letters\nplease", "Larger letters"),
        ("Version 0.9.99 is slow here", "Version 0.9.99 is slow here"),
        ("Hide\u202e this\u200b", "Hide this"),
        ("größer!", "größer!"),
    ],
)
def test_the_title_is_the_first_sentence_on_one_line(text, title):
    assert title_of(text) == title


def test_a_long_title_is_cut_between_words_and_never_longer_than_the_limit():
    title = title_of("word " * 40)
    assert title.endswith("word…")
    assert len(title) <= TITLE_LENGTH
    assert len(title_of("x" * 300)) == TITLE_LENGTH
    assert title_of("a" * TITLE_LENGTH) == "a" * TITLE_LENGTH


@pytest.mark.parametrize("text", ["", "  ", "...", "\u200b", "?!"])
def test_words_without_a_letter_are_refused(text):
    with pytest.raises(HeinzelError, match="Say in a few words"):
        title_of(text)


def test_the_text_names_what_goes_along_one_line_each_and_leaves_out_what_is_unknown():
    place = Place(page="Today (/)", element="Clock:\nnow\u202e", window="1440 x 900", theme=" ")
    assert body_of("Larger, please.\n\nI am far away.", place) == (
        "Larger, please.\n\nI am far away.\n\n"
        f"- Page: Today (/)\n- Element: Clock: now\n- Version: {__version__}\n- Window: 1440 x 900"
    )


@pytest.mark.parametrize(("kind", "type_"), [("wish", "feature"), ("bug", "bug")])
def test_the_issue_is_created_whole_for_the_owner_and_then_gets_its_picture(kind, type_):
    board = Board()
    sent = filed(board, kind=kind)
    assert board.asked == [
        ("create", "heinzel", "Larger", "Larger, please.", "u-mira", ("from-hz", kind), {"type": type_}),
        ("attach", "ACME-1", "picture.png", PNG, "image/png", "u-mira"),
    ]
    assert (sent.key, sent.url, sent.picture, sent.problem) == ("ACME-1", "https://acme.invalid/1", "attached", None)


def test_without_a_picture_nothing_is_attached():
    board = Board()
    assert filed(board, None).picture == "none"
    assert [call[0] for call in board.asked] == ["create"]


def test_a_tracker_that_takes_no_fields_still_gets_one_issue_whose_label_says_the_kind():
    board = Board(fields=False)
    assert filed(board, kind="bug").key == "ACME-1"
    assert [call[0] for call in board.asked] == ["create", "attach"]
    assert board.asked[0][5:] == (("from-hz", "bug"), {})


@pytest.mark.parametrize(
    ("failure", "problem"),
    [
        (HeinzelError("No room\nfor files"), "No room for files"),
        (NotSupportedError("tracker", "attach"), str(NotSupportedError("tracker", "attach"))),
        (RuntimeError("secret internals"), "the tracker did not take it"),
    ],
)
def test_an_issue_whose_picture_failed_stays_and_says_so(failure, problem):
    board = Board(files=failure)
    sent = filed(board)
    assert (sent.key, sent.picture, sent.problem) == ("ACME-1", "missing", problem)
    assert board.asked[-1] == ("note", "ACME-1", f"The picture is missing: {problem}", "u-mira")


def test_a_tracker_that_refuses_the_note_too_changes_nothing_for_the_person():
    sent = filed(Board(files=HeinzelError("No room"), notes=RuntimeError("down")))
    assert (sent.picture, sent.problem) == ("missing", "No room")


@pytest.mark.parametrize("data", [b"", b"GIF89a", b"<svg onload=alert(1)>", b"\x89PNG", PNG + b"x" * PICTURE_LIMIT])
def test_what_is_no_small_picture_is_refused_before_anything_is_filed(data):
    board = Board()
    with pytest.raises(HeinzelError):
        filed(board, data)
    assert board.asked == []


def test_a_picture_is_named_by_its_bytes():
    assert picture_type(PNG) == ("picture.png", "image/png")
    assert picture_type(JPEG) == ("picture.jpg", "image/jpeg")


def test_the_largest_picture_fits_the_text_field():
    assert len(base64.b64encode(b"x" * PICTURE_LIMIT)) <= ENCODED_LIMIT


@pytest.mark.parametrize("text", ["not base64!", "data:image/png;base64,AAAA", "AAA"])
def test_a_picture_that_is_no_base64_is_refused(text):
    with pytest.raises(HeinzelError, match="base64"):
        decoded_picture(text)


def test_a_picture_file_is_read_up_to_the_limit_and_a_missing_one_named(tmp_path):
    file = tmp_path / "large.png"
    file.write_bytes(b"x" * (PICTURE_LIMIT + 10))
    assert len(picture_file(str(file))) == PICTURE_LIMIT + 1
    with pytest.raises(HeinzelError, match=r"gone\.png can't be read"):
        picture_file(str(tmp_path / "gone.png"))
    with pytest.raises(HeinzelError, match="can't be read"):
        picture_file(str(tmp_path))


def test_a_pipe_named_by_mistake_does_not_hang(tmp_path):
    os.mkfifo(tmp_path / "pipe")
    assert picture_file(str(tmp_path / "pipe")) == b""


@pytest.mark.parametrize("project", ["", " ", " heinzel"])
def test_the_project_is_a_name(project):
    with pytest.raises(ValueError, match="project"):
        SuggestSettings(project=project)


NOW = datetime(2026, 12, 24, 12, tzinfo=UTC)


def an_issue(key: str = "ACME-1", **parts: object) -> Issue:
    return Issue.model_validate({
        "key": key, "title": "Larger", "url": f"https://acme.invalid/{key}", "state": "open", "updated_at": NOW, **parts
    })  # fmt: skip


class Tracked:
    """A tracker that answers with `issues`, and notes what it was asked."""

    def __init__(self, *issues: Issue) -> None:
        self.issues, self.asked = list(issues), list[tuple[str, Window]]()

    def issues_updated(self, project: str, window: Window) -> list[Issue]:
        self.asked.append((project, window))
        return self.issues


def test_the_list_keeps_what_was_sent_for_the_owner_alone_and_only_the_newest(tmp_path):
    suggestions = Suggestions(tmp_path)
    assert suggestions.read().sent == []
    for number in range(KEPT + 2):
        assert suggestions.follow("heinzel", an_issue(f"ACME-{number}"), "wish", NOW)
    keys = [shown.key for shown in listed(suggestions.read(), None, None).suggestions]
    assert (len(keys), keys[0], keys[-1]) == (KEPT, f"ACME-{KEPT + 1}", "ACME-2")
    assert suggestions.path.stat().st_mode & 0o077 == 0
    assert suggestions.path.parent.stat().st_mode & 0o077 == 0
    assert sorted(file.name for file in suggestions.path.parent.iterdir()) == ["sent.json", "sent.lock"]


def test_an_issue_is_never_lost_because_the_list_could_not_be_written(tmp_path):
    (tmp_path / "suggestions").write_text("a file where the folder should be")
    assert Suggestions(tmp_path).follow("heinzel", an_issue(), "wish", NOW) is False


def test_a_damaged_list_is_kept_beside_the_new_one(tmp_path):
    suggestions = Suggestions(tmp_path)
    suggestions.follow("heinzel", an_issue(), "wish", NOW)
    suggestions.path.write_text('{"sent": [')
    assert suggestions.follow("heinzel", an_issue("ACME-2"), "bug", NOW)
    assert [kept.shown.key for kept in suggestions.read().sent] == ["ACME-2"]
    assert [file.read_text() for file in suggestions.path.parent.glob("*.damaged-*")] == ['{"sent": [']


def test_a_look_takes_the_trackers_own_words_and_asks_only_for_what_changed_since(tmp_path):
    suggestions = Suggestions(tmp_path)
    suggestions.follow("heinzel", an_issue(), "wish", NOW)
    suggestions.follow("heinzel", an_issue("ACME-2"), "bug", NOW + timedelta(minutes=1))
    later = NOW + timedelta(days=2)
    board = Tracked(an_issue(state="in_progress", title="Larger letters"), an_issue("ACME-99"))

    looked = look(board, suggestions.read(), later)  # type: ignore[arg-type]

    assert [(kept.shown.key, kept.shown.state, kept.shown.title) for kept in looked] == [
        ("ACME-1", "in_progress", "Larger letters"),
        ("ACME-2", "open", "Larger"),
    ]
    assert board.asked == [("heinzel", Window(since=NOW - OVERLAP, until=later + OVERLAP))]
    assert suggestions.settle(looked, later, lambda _: False) == []
    look(board, suggestions.read(), later + timedelta(minutes=5))  # type: ignore[arg-type]
    assert board.asked[-1][1].since == later - OVERLAP


def test_what_is_done_is_told_once_and_again_after_it_was_opened_again(tmp_path):
    suggestions = Suggestions(tmp_path)
    suggestions.follow("heinzel", an_issue(), "wish", NOW)
    told: list[str] = []

    def tell(shown) -> bool:
        told.append(f"{shown.state} {shown.released_in}")
        return True

    def step(minutes: int, **parts: object) -> None:
        now = NOW + timedelta(minutes=minutes)
        suggestions.settle(look(Tracked(an_issue(**parts)), suggestions.read(), now), now, tell)  # type: ignore[arg-type]

    step(5, state="in_progress")
    assert told == []
    step(10, state="closed", closed_at=NOW + timedelta(minutes=9))
    step(15, state="closed", closed_at=NOW + timedelta(minutes=9))
    step(20, state="closed", closed_at=NOW + timedelta(minutes=9), released_in="1.4.0")
    assert told == ["closed None"]
    assert suggestions.read().sent[0].shown.released_in == "1.4.0"
    step(25, state="open")
    assert suggestions.read().sent[0].shown.done_at is None
    step(30, state="closed", closed_at=NOW + timedelta(minutes=29))
    assert len(told) == 2


def test_a_notice_that_could_not_be_recorded_is_told_at_the_next_look(tmp_path):
    suggestions = Suggestions(tmp_path)
    suggestions.follow("heinzel", an_issue(), "wish", NOW)
    done = look(Tracked(an_issue(closed_at=NOW)), suggestions.read(), NOW)  # type: ignore[arg-type]
    assert suggestions.settle(done, NOW, lambda _: False) == []
    assert suggestions.read().sent[0].shown.done_at is None
    assert [shown.key for shown in suggestions.settle(done, NOW, lambda _: True)] == ["ACME-1"]


def test_what_was_done_long_ago_is_no_longer_asked_for(tmp_path):
    suggestions = Suggestions(tmp_path)
    suggestions.follow("heinzel", an_issue(), "wish", NOW)
    suggestions.settle(look(Tracked(an_issue(closed_at=NOW)), suggestions.read(), NOW), NOW, lambda _: True)  # type: ignore[arg-type]
    book = suggestions.read()
    assert waiting(book, NOW + SETTLED - timedelta(days=1))
    assert waiting(book, NOW + SETTLED) == []
    board = Tracked()
    assert look(board, book, NOW + SETTLED) == book.sent  # type: ignore[arg-type]
    assert board.asked == []


def test_an_issue_sent_while_a_look_was_under_way_stays_in_the_list(tmp_path):
    suggestions = Suggestions(tmp_path)
    suggestions.follow("heinzel", an_issue(), "wish", NOW)
    looked = look(Tracked(an_issue(state="in_progress")), suggestions.read(), NOW)  # type: ignore[arg-type]
    suggestions.follow("heinzel", an_issue("ACME-2"), "wish", NOW)
    suggestions.settle(looked, NOW, lambda _: True)
    assert [(kept.shown.key, kept.shown.state) for kept in suggestions.read().sent] == [
        ("ACME-1", "in_progress"),
        ("ACME-2", "open"),
    ]
