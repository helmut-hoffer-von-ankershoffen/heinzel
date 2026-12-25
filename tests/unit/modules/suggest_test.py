"""A suggestion becomes an issue: its title, its text, its picture, what happens when a part of it fails, and the list
that follows what became of it."""

import base64
import os
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from heinzel import Attachment, HeinzelError, Issue, NotSupportedError, Window, __version__
from heinzel.modules.suggest._followed import (
    KEPT,
    OVERLAP,
    SETTLED,
    Suggestions,
    followed,
    listed,
    listed_now,
    look,
    next_look,
    waiting,
)
from heinzel.modules.suggest._models import TITLE_LENGTH, Place, SuggestSettings
from heinzel.modules.suggest._picture import (
    ENCODED_LIMIT,
    PICTURE_LIMIT,
    decoded_picture,
    picture_file,
    picture_type,
)
from heinzel.modules.suggest._service import body_of, file_suggestion, standing, title_of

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


def test_the_name_of_a_tracker_is_no_essay():
    assert SuggestSettings(tracker="a" * 200).tracker == "a" * 200
    with pytest.raises(ValueError, match="tracker"):
        SuggestSettings(tracker="a" * 201)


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
        return [issue for issue in self.issues if window.since <= issue.updated_at < window.until]


def test_the_list_keeps_what_was_sent_for_the_owner_alone_and_only_the_newest(tmp_path):
    suggestions = Suggestions(tmp_path)
    assert suggestions.read().sent == []
    for number in range(KEPT + 2):
        assert suggestions.follow("acme", "heinzel", an_issue(f"ACME-{number}"), "wish", NOW)
    keys = [shown.key for shown in listed(suggestions.read()).suggestions]
    assert (len(keys), keys[0], keys[-1]) == (KEPT, f"ACME-{KEPT + 1}", "ACME-2")
    assert suggestions.path.stat().st_mode & 0o077 == 0
    assert suggestions.path.parent.stat().st_mode & 0o077 == 0
    assert sorted(file.name for file in suggestions.path.parent.iterdir()) == ["sent.json", "sent.lock"]


def test_an_issue_is_never_lost_because_the_list_could_not_be_written(tmp_path):
    (tmp_path / "suggestions").write_text("a file where the folder should be")
    assert Suggestions(tmp_path).follow("acme", "heinzel", an_issue(), "wish", NOW) is False


def test_a_damaged_list_is_kept_beside_the_new_one(tmp_path):
    suggestions = Suggestions(tmp_path)
    suggestions.follow("acme", "heinzel", an_issue(), "wish", NOW)
    suggestions.path.write_text('{"sent": [')
    assert suggestions.follow("acme", "heinzel", an_issue("ACME-2"), "bug", NOW)
    assert [kept.shown.key for kept in suggestions.read().sent] == ["ACME-2"]
    assert [file.read_text() for file in suggestions.path.parent.glob("*.damaged-*")] == ['{"sent": [']


def test_a_look_takes_the_trackers_own_words_and_asks_only_for_what_changed_since(tmp_path):
    suggestions = Suggestions(tmp_path)
    suggestions.follow("acme", "heinzel", an_issue(), "wish", NOW)
    suggestions.follow("acme", "heinzel", an_issue("ACME-2"), "bug", NOW + timedelta(minutes=1))
    later = NOW + timedelta(days=2)
    board = Tracked(an_issue(state="in_progress", title="Larger letters", updated_at=later), an_issue("ACME-99"))

    looked = look(board, "acme", waiting(suggestions.read(), later), later)  # type: ignore[arg-type]

    assert [
        (shown.key, shown.state, shown.title)
        for shown in listed_now(suggestions.read(), "acme", looked, later).suggestions
    ] == [
        ("ACME-2", "open", "Larger"),
        ("ACME-1", "in_progress", "Larger letters"),
    ]
    assert board.asked == [("heinzel", Window(since=NOW - OVERLAP, until=later + OVERLAP))]
    assert suggestions.settle(looked, lambda _: False) == []
    again = later + timedelta(minutes=10)
    look(board, "acme", waiting(suggestions.read(), again), again)  # type: ignore[arg-type]
    assert board.asked[-1][1].since == later - OVERLAP


class Story:
    """One suggestion through the looks of the job, at minutes after it was sent; `told` is what the person heard."""

    def __init__(self, folder: Path) -> None:
        self.suggestions, self.board, self.told = Suggestions(folder), Tracked(), list[str]()
        self.records = True
        self.suggestions.follow("acme", "heinzel", an_issue(), "wish", NOW)

    def tell(self, shown: object) -> bool:
        if self.records:
            self.told.append(standing(shown))  # type: ignore[arg-type]
        return self.records

    def changes(self, at: timedelta, **parts: object) -> None:
        """The issue is changed in the tracker."""
        self.board.issues = [an_issue(updated_at=NOW + at, **parts)]

    def looks(self, at: timedelta) -> str:
        """The job runs; how the suggestion stands then."""
        now = NOW + at
        looked = look(self.board, "acme", waiting(self.suggestions.read(), now), now)  # type: ignore[arg-type]
        self.suggestions.settle(looked, self.tell)
        return standing(self.suggestions.read().sent[0].shown)


MINUTE, HOUR, DAY = timedelta(minutes=1), timedelta(hours=1), timedelta(days=1)


def test_what_is_done_is_told_once_and_again_after_it_was_opened_again(tmp_path):
    one = Story(tmp_path)
    one.changes(4 * MINUTE, state="in_progress")
    assert one.looks(5 * MINUTE) == "Being worked on"
    assert one.told == []
    one.changes(9 * MINUTE, state="closed", closed_at=NOW + 9 * MINUTE)
    assert one.looks(10 * MINUTE) == "Done"
    assert one.looks(20 * MINUTE) == "Done"
    assert one.told == ["Done"]
    one.changes(HOUR, state="closed", closed_at=NOW + 9 * MINUTE, released_in="1.4.0")
    assert one.looks(DAY + HOUR) == "Done, in 1.4.0"
    one.changes(DAY + 2 * HOUR, state="open")
    assert one.looks(2 * DAY + 2 * HOUR) == "Not started yet"
    one.changes(2 * DAY + 3 * HOUR, state="closed", closed_at=NOW + 2 * DAY + 3 * HOUR)
    one.looks(2 * DAY + 4 * HOUR)
    assert one.told == ["Done", "Done"]


@pytest.mark.parametrize(
    ("says", "outcome"),
    [
        ("The letters are\n larger now", "The letters are larger now."),
        ("They follow the system's size!", "They follow the system's size!"),
        (" ", None),
        (None, None),
        ("word " * 100, f"{'word ' * 58}word…"),
    ],
)
def test_the_one_who_asked_reads_what_was_done(tmp_path, says, outcome):
    one = Story(tmp_path)
    one.changes(MINUTE, state="in_progress", outcome="Half of it")
    one.looks(2 * MINUTE)
    assert one.suggestions.read().sent[0].shown.outcome is None
    one.changes(HOUR, state="closed", closed_at=NOW + HOUR, outcome=says)
    one.looks(2 * HOUR)
    assert one.suggestions.read().sent[0].shown.outcome == outcome


def test_a_notice_that_could_not_be_recorded_is_told_at_a_later_look_however_late(tmp_path):
    """The next look must ask for the time of the first one again: the tracker lists only what changed in the window."""
    one = Story(tmp_path)
    one.changes(5 * MINUTE, state="closed", closed_at=NOW + 5 * MINUTE)
    one.records = False
    for hour in range(3, 9):  # the Mac slept through the closing, then the notices could not be written for hours
        assert one.looks(hour * HOUR) == "Not started yet"
    one.records = True
    assert one.looks(9 * HOUR) == "Done"
    assert one.told == ["Done"]


def test_a_failed_notice_holds_back_nothing_else(tmp_path):
    suggestions, board = Suggestions(tmp_path), Tracked()
    for key in ("ACME-1", "ACME-2"):
        suggestions.follow("acme", "heinzel", an_issue(key), "wish", NOW)
    board.issues = [an_issue(key, updated_at=NOW, state="closed", closed_at=NOW) for key in ("ACME-1", "ACME-2")]
    now = NOW + 3 * HOUR
    looked = look(board, "acme", waiting(suggestions.read(), now), now)  # type: ignore[arg-type]
    told = suggestions.settle(looked, lambda shown: shown.key == "ACME-2")
    assert [shown.key for shown in told] == ["ACME-2"]
    assert [kept.looked_at for kept in suggestions.read().sent] == [None, NOW + 3 * HOUR]


@pytest.mark.parametrize(
    ("state", "stands"),
    [
        *((word, "Done") for word in ("done", "closed", "Fixed", "RESOLVED", "completed", " released ")),
        ("not_planned", "Not planned"),
        ("Won't do", "Won't do"),
        ("duplicate", "Duplicate"),
        ("undone", "Undone"),
        ("", "Closed"),
    ],
)
def test_only_what_the_tracker_calls_done_is_done(tmp_path, state, stands):
    one = Story(tmp_path)
    one.changes(MINUTE, state=state, closed_at=NOW + MINUTE)
    assert one.looks(HOUR) == stands
    assert one.told == [stands]
    assert one.suggestions.read().sent[0].shown.done is (stands == "Done")


@pytest.mark.parametrize(
    ("state", "stands"),
    [
        ("open", "Not started yet"),
        ("To Do", "Not started yet"),
        ("", "Not started yet"),
        ("in_progress", "Being worked on"),
        ("In Review", "Being checked"),
        ("blocked", "Stuck"),
        ("deferred", "Set aside for now"),
        ("waiting_for_design", "Waiting for design"),
    ],
)
def test_an_open_one_says_in_plain_words_how_it_stands(tmp_path, state, stands):
    one = Story(tmp_path)
    one.changes(MINUTE, state=state)
    assert one.looks(HOUR) == stands


def test_a_closed_one_is_looked_at_once_a_day_for_two_weeks_and_then_no_more(tmp_path):
    one = Story(tmp_path)
    one.changes(MINUTE, state="closed", closed_at=NOW + MINUTE)
    one.looks(HOUR)
    for hours in range(2, 30 * 24):
        one.looks(hours * HOUR)
    first, *daily = [window.until - OVERLAP - NOW for _, window in one.board.asked]
    assert first == HOUR
    assert daily == [HOUR + day * DAY for day in range(1, 14)]
    book = one.suggestions.read()
    assert waiting(book, NOW + SETTLED) == followed(book, NOW + SETTLED + HOUR) == []
    assert next_look(book, NOW + HOUR) == NOW + HOUR + 14 * DAY
    assert next_look(book, NOW + SETTLED + HOUR) is None
    assert one.told == ["Done"]


def test_a_repository_never_says_which_tracker_or_project_gets_it():
    assert set(SuggestSettings.model_fields) == SuggestSettings.ignored_in_project


def test_two_of_an_older_hz_with_the_same_key_stay_apart(tmp_path):
    """The bound tracker may have changed in between: each kept its own title and address, and only one is here."""
    suggestions = Suggestions(tmp_path)
    suggestions.follow("acme", "heinzel", an_issue(), "wish", NOW)
    suggestions.follow(
        "acme", "heinzel", an_issue(url="https://work.invalid/ACME-1", title="Mine"), "bug", NOW + MINUTE
    )
    book = suggestions.read()
    for kept in book.sent:
        kept.tracker = None
    suggestions.path.write_text(book.model_dump_json())
    later = NOW + HOUR
    board = Tracked(an_issue(state="in_progress", updated_at=later))
    looked = look(board, "acme", waiting(suggestions.read(), later), later)  # type: ignore[arg-type]
    suggestions.settle(looked, lambda _: True)
    assert [(kept.tracker, kept.not_in, kept.shown.title, kept.shown.state) for kept in suggestions.read().sent] == [
        ("acme", [], "Larger", "in_progress"),
        (None, ["acme"], "Mine", "open"),
    ]


def test_an_issue_sent_while_a_look_was_under_way_stays_in_the_list(tmp_path):
    suggestions = Suggestions(tmp_path)
    suggestions.follow("acme", "heinzel", an_issue(), "wish", NOW)
    looked = look(Tracked(an_issue(state="in_progress")), "acme", waiting(suggestions.read(), NOW), NOW)  # type: ignore[arg-type]
    suggestions.follow("acme", "heinzel", an_issue("ACME-2"), "wish", NOW)
    suggestions.settle(looked, lambda _: True)
    assert [(kept.shown.key, kept.shown.state) for kept in suggestions.read().sent] == [
        ("ACME-1", "in_progress"),
        ("ACME-2", "open"),
    ]
