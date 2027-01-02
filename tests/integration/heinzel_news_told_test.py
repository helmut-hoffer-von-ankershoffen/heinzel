"""Whatever changes a Heinzel is told to every window, by whatever way it comes (ADR 0255).

Nobody can add a press, a tool or a kind of record and forget the windows: each stands here with a call that changes
something and the parts it must tell, or with the records it writes where the call needs an AI or a stranger, or with
the reason why there is nothing to tell. One that stands nowhere fails, and so does one that tells nothing.
"""

import ast
import base64
import importlib
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

import pytest

import heinzel
from heinzel import CallIdentity, CurrentUser, HeinzelError
from heinzel.kernel._lets import OperationLet
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.ai.access._models import AccessList
from heinzel.modules.ai.access._service import AccessService
from heinzel.modules.heinzel import _news_rows, _press_news, _thing_folder
from heinzel.modules.heinzel._alert_controls import AlertScreenOptions
from heinzel.modules.heinzel._alert_models import AlertView
from heinzel.modules.heinzel._alerts import Alerts
from heinzel.modules.heinzel._change_models import THE_PERSON
from heinzel.modules.heinzel._news_parts import KINDS, PARTS, QUIET_STORES
from heinzel.modules.heinzel._news_rows import news_since
from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._note_profile import Profiles
from heinzel.modules.heinzel._profile_ask import ask_for_profile
from heinzel.modules.heinzel._profile_models import ProfileAsk
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._skill_shelf import SkillShelf
from heinzel.modules.system.claude._models import ServerSwitch
from heinzel.modules.system.claude._service import ClaudeService
from heinzel.services.core import _heinzel_news as news
from heinzel.services.session._tool_places import McpPlace, McpPlaces, Renewed
from tests.unit.modules.heinzel_job_review_test import did, pip, turn  # noqa: F401 - the fixtures

pytestmark = pytest.mark.integration

ALL = frozenset({"private:read", "private:write"})
LOOK = {"age": "grown", "build": "regular", "hat": "blue"}
SKILL = {"text": "1. Look.", "description": "Water the plants. Use it when they are dry."}
GREET = "---\nname: greet\ndescription: Say hello. Use it in the morning.\n---\nSay hello.\n"
ENTRY = {"what": "Think of the garden", "prompt": "Think of the garden.", "at": ["08:00"]}


def presses_of(kernel) -> list[OperationLet]:
    """Every operation of the Heinzels."""
    return [let for record, let in kernel.lets(OperationLet) if record.qualname == "heinzel"]


class Places(McpPlaces):
    """A made-up list of places that takes every press."""

    def places(self) -> list[McpPlace]:
        return [McpPlace("mcp-1", "Town Library", "claude", "ready", namespace="library", tools=3)]

    def servers(self, places: frozenset[str]) -> frozenset[str]:
        return frozenset({"library"}) if places else frozenset()

    def refresh(self, place: str) -> Renewed:
        return Renewed([], [], [])

    def switch(self, place: str, *, on: bool) -> None:
        """Take it."""

    def add(self, address: str, name: str | None) -> None:
        """Take it."""

    def remove(self, place: str) -> None:
        """Take it."""

    def use_account(self) -> None:
        """Take it."""

    def show(self, place: str) -> None:
        """Take it."""


class Hands:
    """The person at a window, with one Heinzel, and what every other window hears of each press."""

    def __init__(self, kernel, folder: Path) -> None:
        self.kernel, self.folder, self.user = kernel, folder, kernel.resolve(CurrentUser)
        self.root = self.user.directory.parent
        self.requests, self.last, self.heard = 0, "", list[news.Word]()
        self.pip = self("new-chat", request_id="request-0", name="Pip").session_id

    def __call__(self, name: str, /, **arguments):
        """Press it; only what this last press told is kept."""
        [let] = [
            let for record, let in self.kernel.lets(OperationLet) if (record.qualname, let.name) == ("heinzel", name)
        ]
        before, self.last = news.number(self.root), name
        identity = CallIdentity(self.user.owner(), "web-session", "session", "hz-web", ALL)
        with self.user.using(identity), calling(Caller("person", "web", attended=True)):
            answer = self.kernel.invoke(let, **arguments)
        self.heard = list(news.since(self.root, before) or ())
        return answer

    def of(self, name: str, /, **arguments):
        """The same, of the one Heinzel."""
        return self(name, session_id=self.pip, **arguments)

    def once(self, name: str, /, **arguments):
        """The same, for one that names its request."""
        self.requests += 1
        return self.of(name, request_id=f"request-{self.requests}", **arguments)

    @property
    def revision(self) -> int:
        return self.of("session").profile_revision

    def job(self) -> str:
        return self.of("save-job", task="Say hello.", title="Hello", at=["08:00"]).jobs[0].job.job_id

    def entry(self) -> str:
        return self.of("save-own-entry", **ENTRY).entries[0].entry_id

    def asked(self):
        return self.of("ask-access", access={"may": [{"kind": "read", "data": "calendar"}]})

    def note(self) -> str:
        return self("note-save", title="Plants", text="The fern is dry.", tags=["garden"]).row.note

    def file(self) -> str:
        content = base64.b64encode(b"The fern is dry.").decode()
        return self.of("file-add", name="plants.txt", content=content).id

    def skill(self) -> None:
        self("skill-save", name="water-the-plants", new=True, **SKILL)

    def retired_skill(self) -> None:
        self.skill()
        self("skill-retire", name="water-the-plants")

    def profile(self) -> object:
        return self("person-profile-save", text="I live by the sea.", version=self("person-profile").version).version


def _told(hands: Hands) -> str:
    (hands.folder / "AGENTS.md").write_text("Use tabs.")
    return _folder(hands)


def _says_yes(hands: Hands) -> None:
    where = {"folder": _told(hands), "path": "AGENTS.md"}
    hands.of("goes-by")
    (hands.folder / "AGENTS.md").write_text("Use spaces.")
    [row] = [each for each in hands.of("goes-by").rows if each.path == "AGENTS.md"]
    hands.of("instructions-yes", **where, digest=row.digest)


def _headed(hands: Hands) -> None:
    hands.once("chat", message="Hello.")
    place = hands.of("chat-times", zone="Europe/Lisbon").sections[0].place
    hands.of("chat-heading", zone="Europe/Lisbon", place=place, title="Choir")


def _joined(hands: Hands) -> str:
    hands.note()
    return hands("note-tag-join", old="garden", new="plants").join


def _in_the_trash(hands: Hands) -> str:
    note = hands.note()
    hands("note-delete", note=note)
    return note


def _changed_skill(hands: Hands) -> None:
    hands.skill()
    hands(
        "skill-save",
        name="water-the-plants",
        saw=hands("skill", name="water-the-plants").print,
        text="1. Look.\n2. Water.",
    )


def _brought_in(hands: Hands) -> None:
    files = {"greet/SKILL.md": GREET}
    hands("skill-bring-in", files=files, seen=hands("skill-bring-in", files=files).print)


def _allowed(hands: Hands) -> None:
    with hands.user.local("cli"):
        folder = SkillShelf(hands.kernel).folder.root / "greet"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(GREET)
    hands("skills")
    hands("skill-allow", name="greet", saw=hands("skill", name="greet").print)


def _garden_alert(hands: Hands, screen: AlertScreenOptions | None = None) -> AlertView:
    alerts, now = Alerts(hands.kernel, hands.kernel.resolve(SessionCrud)), datetime.now(UTC)
    with hands.user.local("cli"):
        alerts.allow(hands.pip, "topic:garden", "New in #garden", watched=True, stranger=False, at_night=True)
        if screen is not None:
            [entry] = alerts.screen_entries(hands.pip)
            alerts.set_screen(hands.pip, entry.split()[0], screen, THE_PERSON)
        up = {"title": "Garden", "line": "It has rained", "opens": "chat", "key": "topic:garden", "at": now}
        alerts.alert(hands.pip, **up)
        [alert] = alerts.up().up
    return alert


def _alerted(hands: Hands) -> None:
    alert = _garden_alert(hands)
    hands("answer-alerts", alert_ids=[alert.alert_id], answer="got-it")


def _counted(hands: Hands) -> None:
    counter = {"label": "Drops", "start": 2, "buttons": [{"label": "Add", "by": 1}]}
    alert = _garden_alert(hands, AlertScreenOptions.model_validate({"counters": [counter]}))
    assert alert.counts is not None
    [changed] = hands(
        "press-alert-button", alert_id=alert.alert_id, counter=0, button=0, version=alert.counts.version
    ).up
    assert changed.counts.values == [3]
    assert changed.counts.version == alert.counts.version + 1


def _sounds(hands: Hands) -> None:
    alerts = Alerts(hands.kernel, hands.kernel.resolve(SessionCrud))
    with hands.user.local("cli"):
        alerts.allow(hands.pip, "topic:garden", "New in #garden", watched=True, stranger=False, at_night=True)
    [right] = hands.of("alert-rights").rights
    hands.of("sound-alert-right", right_id=right.right_id, on=True)


def _folder(hands: Hands) -> str:
    hands.of("folder-add", path=str(hands.folder))
    return str(hands.folder)


def _changed(hands: Hands) -> str:
    hands.of("set-role", role="Looks after the garden.")
    return hands.of("changes").changes[0].change_id


Press = Callable[[Hands], object]
PRESSES: dict[str, tuple[set[str], Press]] = {
    # Who it is
    "new-chat": ({"self"}, lambda h: h("new-chat", request_id="request-9", name="Nele")),
    "profile": ({"self", "changes"}, lambda h: h.once("profile", expected_revision=h.revision, appearance=LOOK)),
    "set-level": ({"level"}, lambda h: h.once("set-level", expected_revision=h.revision, level="high")),
    "retire": ({"self", "jobs"}, lambda h: h.once("retire")),
    "restore": ({"self", "jobs"}, lambda h: (h.once("retire"), h.once("restore"))),
    "delete-for-good": ({"self", "crew"}, lambda h: h.of("delete-for-good", cannot_be_undone=True)),
    "set-role": ({"self", "jobs", "changes"}, lambda h: h.of("set-role", role="Looks after the garden.")),
    "undo-change": ({"self", "changes"}, lambda h: h.of("undo-change", change_id=_changed(h))),
    "calendar-heinzel-choose": ({"calendar"}, lambda h: h("calendar-heinzel-choose", session_id=h.pip)),
    # Its chat
    "chat": ({"self", "chat"}, lambda h: h.once("chat", message="Hello.")),
    "chat-heading": ({"chat"}, _headed),
    "sum-up-at": ({"talk"}, lambda h: h.of("sum-up-at", kb=160)),
    "set-chat-model": ({"talk"}, lambda h: h.once("set-chat-model", effort="high")),
    # Its jobs
    "save-job": ({"self", "jobs", "changes"}, Hands.job),
    "pause-job": ({"jobs"}, lambda h: h.of("pause-job", job_id=h.job())),
    "resume-job": ({"jobs"}, lambda h: (job := h.job(), h.of("pause-job", job_id=job), h.of("resume-job", job_id=job))),
    "remove-job": ({"jobs"}, lambda h: h.of("remove-job", job_id=h.job())),
    "limit-jobs": ({"jobs"}, lambda h: h.of("limit-jobs", usd="3")),
    "ask-access": ({"self", "asks"}, Hands.asked),
    "answer-ask": (
        {"self", "asks", "jobs"},
        lambda h: (ask := h.asked(), h.of("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True)),
    ),
    "take-access": (
        {"jobs", "changes"},
        lambda h: (
            ask := h.asked(),
            h.of("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True),
            h.of("take-access"),
        ),
    ),
    # What it does by itself
    "save-own-entry": ({"own", "changes"}, Hands.entry),
    "pause-own-entry": ({"own"}, lambda h: h.of("pause-own-entry", entry_id=h.entry())),
    "resume-own-entry": (
        {"own"},
        lambda h: (
            entry := h.entry(),
            h.of("pause-own-entry", entry_id=entry),
            h.of("resume-own-entry", entry_id=entry),
        ),
    ),
    "sound-own-entry": ({"own"}, lambda h: h.of("sound-own-entry", entry_id=h.entry(), on=True)),
    "drop-own-entry": ({"own"}, lambda h: h.of("drop-own-entry", entry_id=h.entry())),
    "sound-alert-right": ({"alerts"}, _sounds),
    "answer-alerts": ({"alerts"}, _alerted),
    "press-alert-button": ({"alerts"}, _counted),
    "todo-change": ({"todo"}, lambda h: h.of("todo-change", do="add", what="Water the fern")),
    # What it has and may use
    "file-add": ({"folders"}, Hands.file),
    "file-drop": ({"folders"}, lambda h: h.of("file-drop", file=h.file())),
    "folder-add": ({"folders"}, _folder),
    "give-folder": ({"folders"}, lambda h: h.of("give-folder", path=_folder(h), change=True)),
    "take-folder": ({"folders"}, lambda h: h.of("take-folder", path=_folder(h))),
    "use-account": ({"places"}, lambda h: h("use-account")),
    "switch-place": ({"places"}, lambda h: h("switch-place", place="mcp-1", on=False)),
    "refresh-place": ({"places"}, lambda h: h("refresh-place", place="mcp-1")),
    "add-place": ({"places"}, lambda h: h("add-place", address="https://books.example/mcp")),
    "remove-place": ({"places"}, lambda h: h("remove-place", place="mcp-1")),
    "show-place": ({"places"}, lambda h: h("show-place", place="mcp-1")),
    # Notes, topics, skills and what it goes by
    "instructions-switch": (
        {"mind"},
        lambda h: h.of("instructions-switch", folder=_told(h), path="AGENTS.md", on=False),
    ),
    "instructions-yes": ({"mind"}, _says_yes),
    "person-profile-save": ({"notes"}, Hands.profile),
    "person-profile-undo": ({"notes"}, lambda h: h("person-profile-undo", version=h.profile())),
    "topic-write": ({"topics"}, lambda h: h("topic-write", topic="garden", text="It has rained.")),
    "topic-follow": ({"topics"}, lambda h: h("topic-follow", topic="garden", session_id=h.pip)),
    "note-save": ({"notes"}, Hands.note),
    "note-undo": (
        {"notes"},
        lambda h: (
            note := h.note(),
            h("note-save", note=note, text="The fern is wet.", version=h("note", note=note).version),
            h("note-undo", note=note),
        ),
    ),
    "note-delete": ({"notes"}, _in_the_trash),
    "note-bring-back": ({"notes"}, lambda h: h("note-bring-back", note=_in_the_trash(h))),
    "note-drop": ({"notes"}, lambda h: h("note-drop", note=_in_the_trash(h))),
    "note-section-save": (
        {"self", "notes"},
        lambda h: h("note-section-save", heinzel=h.pip, heading="What I know about you", text="Has a fern.", before=""),
    ),
    "note-tag-join": ({"notes", "topics"}, _joined),
    "note-tag-undo": ({"notes", "topics"}, lambda h: h("note-tag-undo", join=_joined(h))),
    "skill-save": ({"skills"}, Hands.skill),
    "skill-bring-in": ({"skills"}, _brought_in),
    "skill-allow": ({"skills"}, _allowed),
    "skill-undo": ({"skills"}, lambda h: (_changed_skill(h), h("skill-undo", name="water-the-plants"))),
    "skill-back-to": ({"skills"}, lambda h: (_changed_skill(h), h("skill-back-to", name="water-the-plants", number=1))),
    "skill-switch": (
        {"skills"},
        lambda h: (h.skill(), h("skill-switch", name="water-the-plants", heinzel=h.pip, on=False)),
    ),
    "skill-deleted-there": (
        {"skills"},
        lambda h: (h.skill(), h("skill-deleted-there", names=["water-the-plants"], keep=True)),
    ),
    "skill-retire": ({"skills"}, lambda h: (h.skill(), h("skill-retire", name="water-the-plants"))),
    "skill-bring-back": (
        {"skills"},
        lambda h: (
            h.skill(),
            h("skill-retire", name="water-the-plants"),
            h("skill-bring-back", name="water-the-plants"),
        ),
    ),
    "skill-drop": (
        {"skills"},
        lambda h: (h.retired_skill(), h("skill-drop", name="water-the-plants")),
    ),
}
"""Each press with what the other windows must hear of it."""

_CARD: Final = ("connected.proposed", "connected.approved", "connected.revoked")
_CARDS: Final = ("connected-set.proposed", "connected-set.reviewed", "connected-set.approved", "connected-set.revoked")
_DRAFT: Final = ("draft.workflow-message", "draft.published", "draft.activated", "draft.revoked")
_AGENT: Final = ("agent.proposed", "agent.contract-accepted", "agent.schedule-proposed", "agent.schedule-approved")
BY_RECORD: dict[str, tuple[str, ...]] = {
    "message-cancel": ("message.reached",),
    # A turn, which needs an AI
    "answer-chat": ("interactive.started", "message.replied"),
    "stop-chat-turn": ("interactive.stop",),
    "abandon-chat-turn": ("interactive.abandoned",),
    "sum-up": ("interactive.summary",),
    "stop-sum-up": ("interactive.summary",),
    "add-to-summary": ("interactive.summary-line",),
    "take-out-of-summary": ("interactive.summary-line",),
    "answer-data-question": ("data.answered",),
    "take-back-data": ("data.taken-back",),
    "answer-web-search": ("search.answered",),
    "undo-offered": ("crew.did", "crew.undo-offered"),
    "run-job-now": ("job.started", "job.ended"),
    "go-on": ("job.went-on",),
    "dream-now": ("dream.ended",),
    "undo-dream": ("dream.undone",),
    "rewind-chat": ("talk.rewound",),
    "undo-rewind": ("talk.rewind-undone",),
    "run-own-entry-now": ("own.began",),
    "task-runs-on": ("job.saved",),
    # What it did in the calendar and the files of its person
    **dict.fromkeys(("calendar-put", "calendar-change", "calendar-cancel", "hands-together"), ("hand.did",)),
    **dict.fromkeys(("files-make", "files-change", "files-trash"), ("hand.did",)),
    **dict.fromkeys(("calendar-take-back", "files-take-back", "hand-undo"), ("hand.undone",)),
    **dict.fromkeys(("calendar-take-in", "calendar-suggestion-answer"), ("hand.answered", "hand.did")),
    "person-profile-move": ("instructions.off",),
    # What a Heinzel made or asked for
    "take-over": ("session.created", "job.saved"),
    "heinzel-move-allow": ("heinzel.moved-decided",),
    "end-alert-right": ("alert.ended",),
    "change-artifact": ("artifact.saved",),
    "remove-artifact": ("artifact.removed",),
    "answer-artifact": ("artifact.value",),
    "associate-artifact": ("artifact.associated",),
    "press-device-card": ("artifact.value",),
    "made-undo": ("files.undone",),
    "made-back": ("files.back",),
    # An agent outside
    "take-away-agent": ("agent.away",),
    "let-agent-in": ("agent.back",),
    "task-give": ("task.given",),
    "task-say": ("task.said",),
    # Before the jobs: contracts, check-ins and drafts
    "propose-check-in": ("contract.proposed", "schedule.proposed"),
    "schedule-control": ("schedule.activated", "schedule.pause", "schedule.resume"),
    "propose-scheduled-agent": _AGENT,
    "amend-scheduled-agent": _AGENT,
    "accept-agent-contract": _AGENT,
    "propose-agent-schedule": _AGENT,
    "pause-agent-schedule": ("agent.schedule-paused",),
    "approve-agent-schedule": ("agent.schedule-approved", "agent.schedule-declined"),
    "propose-skill-draft": ("skill.draft",),
    "propose-skill-sharing": ("skill.sharing",),
    "queue-agent-notification": ("notification.proposed",),
    "resolve-scheduled-notification": ("scheduled-notification.recorded", "scheduled-notification.abandoned"),
    "propose-connected-read": _CARD,
    "propose-rolling-connected-read": _CARD,
    "approve-connected-read": _CARD,
    "revoke-connected-read": _CARD,
    "propose-connected-read-set": _CARDS,
    "approve-connected-read-set": _CARDS,
    "revoke-connected-read-set": _CARDS,
    "propose-model-policy": ("model.grant-proposed",),
    "approve-model-grant": ("model.grant-approved",),
    "start-release-workflow": _DRAFT,
    "publish-draft-workflow": _DRAFT,
    "approve-release-draft": _DRAFT,
    "share-draft-link": ("draft.share-approved",),
    "revoke-release-workflow": _DRAFT,
}
"""What needs an AI, a stranger or a day of set-up: it changes a Heinzel by these records, and each of them is told."""

_READS: Final = "it only looks, and writes at most how far it has looked"
_LIST: Final = "the list of workspaces is hz's own; its page asks for it again by itself"
_PROGRAM: Final = "what runs stands in the program's own file, and its card asks for it again by itself"
_KEY: Final = "a setting of hz, for all Heinzels, on its own page"
_TERMINAL: Final = "the drafts of the terminal, from before there were Heinzels one can talk to"
_AWAY: Final = "it sends a branch to where the code lives; nothing about the Heinzel is another one"
_DAMAGED: Final = "a damaged chat that no window shows; the question itself takes it off its list"
_MOVE: Final = "how far a move is stands on its own page, which asks again by itself; what comes with it is recorded"
_THEIRS: Final = "the list of Claude's scheduled tasks is on a page of its own, which asks when it opens"
_EARS: Final = "whether this computer can hear is asked for by the button that wants it"
_DEVICE: Final = "a card on a device is asked for by the device"
CHANGES_NO_HEINZEL: dict[str, str] = {
    "space-restore": "it brings back a file, and tells `notes`, for it may be one: `heinzel_command_off_test.py`",
    **dict.fromkeys(("search-agent-conversations", "search-conversation", "indexed-conversation-search"), _READS),
    **dict.fromkeys(("prepare-suggested-source", "prepare-connected-read-set-review"), _READS),
    **dict.fromkeys(("prepare-release-draft-share", "review-release-draft"), _READS),
    **dict.fromkeys(("workspace-rename", "workspace-invite", "workspace-code-read", "workspace-join"), _LIST),
    **dict.fromkeys(("workspace-accept", "workspace-cut", "workspace-hand-over"), _LIST),
    **dict.fromkeys(("run-command", "command-stop"), _PROGRAM),
    **dict.fromkeys(("set-web-search-key", "remove-web-search-key"), _KEY),
    **dict.fromkeys(("new", "sent", "wake", "prune"), _TERMINAL),
    **dict.fromkeys(("workspace-allow", "workspace-chats-let", "workspace-chats-show", "kept-message-drop"), _LIST),
    **dict.fromkeys(("heinzel-move-start", "heinzel-move-stop", "heinzel-move-take-back"), _MOVE),
    **dict.fromkeys(("propose-takeover", "offer-scheduled-task", "put-away-takeover", "old-task-is-off"), _THEIRS),
    **dict.fromkeys(("hear", "hearing-get", "hearing-stop"), _EARS),
    **dict.fromkeys(("chat-find", "person-profile-take", "try-web-search-key", "open-file-access"), _READS),
    "code-send": _AWAY,
    "delete-unclear-chat": _DAMAGED,
    **dict.fromkeys(("put-on-devices", "stop-device-readings"), _DEVICE),
}
"""Each of the others with the reason why no window has to hear of it."""


FOR_ALL = [
    ("ai.access.use", {"name": "chatgpt"}, {"level"}),
    ("system.claude.enable", {"server": "library"}, {"places"}),
    ("system.claude.disable", {"server": "library"}, {"places"}),
    ("system.config.set", {"key": "heinzel.message_max_usd", "value": "2"}, {"settings", "level"}),
    ("system.config.set", {"key": "hz.log_level", "value": "DEBUG"}, {"settings"}),
    ("system.config.set-many", {"assign": ["heinzel.session_max_usd=3"]}, {"settings", "level"}),
]
"""The settings outside of the Heinzels that every window shows at them."""


@pytest.fixture
def hands(make_kernel, tmp_path, monkeypatch) -> Hands:
    kernel = make_kernel(builtins=True)
    kernel.bind(McpPlaces, Places())
    folder = tmp_path / "garden"
    folder.mkdir()
    monkeypatch.setattr(_thing_folder, "_home", tmp_path.resolve)
    return Hands(kernel, folder)


@pytest.mark.parametrize("name", PRESSES)
def test_a_press_is_told_with_all_it_changes(hands, name):
    parts, press = PRESSES[name]
    press(hands)
    assert hands.last == name, "the press itself comes last"
    heard = {part for word in hands.heard for part in word.parts}
    assert parts <= heard
    assert heard <= set(PARTS)


def test_an_undo_of_a_look_is_told_with_the_jobs_which_say_what_came_of_it(hands):
    """A window doesn't read the jobs for another look alone (`newsParts.ts`), and an Undo button has a result there."""
    hands.once("profile", expected_revision=hands.revision, appearance=LOOK)
    assert not {part for word in hands.heard for part in word.parts} & {"jobs", "asks"}
    hands.of("undo-change", change_id=hands.of("changes").changes[0].change_id)
    assert "jobs" in {part for word in hands.heard for part in word.parts}


def test_every_press_there_is_stands_in_one_of_the_tables(make_kernel):
    """A new operation that changes something fails here until somebody says what the windows hear of it."""
    changing = {let.name for let in presses_of(make_kernel(builtins=True)) if not let.read_only}
    tables = [set(PRESSES), set(BY_RECORD), set(CHANGES_NO_HEINZEL)]
    assert set[str]().union(*tables) == changing
    assert sum(map(len, tables)) == len(changing), "one stands in two tables"


@pytest.mark.parametrize(("press", "said", "parts"), FOR_ALL)
def test_a_setting_of_hz_for_all_heinzels_is_told(hands, monkeypatch, press, said, parts):
    """Which AI answers and which tools there are is shown at every Heinzel, and each window has to know."""
    monkeypatch.setattr(AccessService, "use", lambda *_: AccessList(selected="chatgpt", options=[], uses=[]))
    switched = ServerSwitch(id="library", name="Library", scope=None, enabled=True, changed=True)
    monkeypatch.setattr(ClaudeService, "switch", lambda *_, **__: switched)
    [let] = [let for record, let in hands.kernel.lets(OperationLet) if f"{record.qualname}.{let.name}" == press]
    before = news.number(hands.root)
    with hands.user.using(CallIdentity(hands.user.owner(), "web-session", "session", "hz-web", ALL)):
        hands.kernel.invoke(let, **said)
    assert [(word.session, set(word.parts)) for word in news.since(hands.root, before) or ()] == [("", parts)]


def _kinds(module: object, wrote: ast.expr) -> set[str]:
    """What this names as the kind of a record; nothing for one that is only passed on."""
    found = set[str]()
    if isinstance(wrote, ast.JoinedStr):
        return found
    for node in ast.walk(wrote):
        value = node.value if isinstance(node, ast.Constant) else None
        if isinstance(node, ast.Name):
            value = getattr(module, node.id, None)
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            value = getattr(getattr(module, node.value.id, None), node.attr, None)
        if isinstance(value, str) and "." in value:
            found.add(value)
    return found


def test_every_record_there_is_says_which_parts_it_is_about():
    """One that is missing is told with all parts, so nothing stays old; written down, it costs fewer reads."""
    written, folder = dict[str, set[str]](), Path(heinzel.__file__).parent / "modules" / "heinzel"
    for path in folder.glob("*.py"):
        source = path.read_text(encoding="utf-8")
        counts = any(f'owner_store("{store}"' in source for store in QUIET_STORES)
        if counts or ".append(" not in source:
            continue
        module = importlib.import_module(f"heinzel.modules.heinzel.{path.stem}")
        for node in ast.walk(ast.parse(source)):
            named = isinstance(node, ast.Call) and {each.arg for each in node.keywords} & {"data", "key", "turn"}
            if named and isinstance(node.func, ast.Attribute) and node.func.attr == "append" and node.args:
                for kind in _kinds(module, node.args[0]):
                    written.setdefault(kind, set()).add(path.name)
    assert len(written) > 60, "the records are written in another way now: look for them there"
    assert {kind: files for kind, files in written.items() if kind not in KINDS} == {}
    assert {part for parts in KINDS.values() for part in parts} <= set(PARTS)


@pytest.mark.parametrize("name", BY_RECORD)
def test_what_needs_an_ai_writes_records_that_are_told(name):
    assert [kind for kind in BY_RECORD[name] if not KINDS.get(kind)] == []


# What a Heinzel does itself, in a turn --------------------------------------------------------------------------------

NOTE = {"title": "Plants", "text": "The fern is dry.", "why": "To remember."}
TOOLS: dict[str, tuple[set[str], tuple[str, dict[str, object]]]] = {
    "mood": ({"self"}, ("mood_set", {"mood": "proud"})),
    "note": ({"notes"}, ("note_write", NOTE)),
    "todo": ({"todo"}, ("todo", {"do": "add", "what": "Water the fern"})),
    "topic": ({"topics"}, ("message_send", {"to": "#garden", "text": "It has rained."})),
}
"""One for each way a tool writes: its own journal, the notes, its page, a topic."""


@pytest.mark.parametrize("name", TOOLS)
def test_what_a_heinzel_does_in_a_turn_is_told_like_a_press(pip, name):  # noqa: F811
    parts, tool = TOOLS[name]
    root = pip.user.directory.parent
    before = news.number(root)
    turn(pip, "day", tool)
    words = [word for word in news.since(root, before) or () if word.session in {pip.session, ""}]
    assert parts <= {part for word in words for part in word.parts}


def test_the_open_questions_of_the_news_are_those_of_its_page(hands):
    """A card closes with the news, so the news and `jobs` may never list different ones."""
    asked = hands.asked()
    listed = [ask.ask_id for ask in hands.of("jobs").asks]
    [row] = [one for one in hands("news", since=0).heinzels if one.now.session_id == hands.pip]
    assert row.asks == listed == [asked.ask_id]
    hands.of("answer-ask", ask_id=asked.ask_id, digest=asked.digest, yes=False)
    [row] = [one for one in hands("news", since=0).heinzels if one.now.session_id == hands.pip]
    assert row.asks == [ask.ask_id for ask in hands.of("jobs").asks] == []
    wanted, crud = ProfileAsk(before="", after="Short."), hands.kernel.resolve(SessionCrud)
    with hands.user.local("web-session"):
        ask_for_profile(crud, hands.pip, wanted, after_reading=True, turn="turn-1")
    listed = [ask.ask_id for ask in hands.of("jobs").asks]
    [row] = [one for one in hands("news", since=0).heinzels if one.now.session_id == hands.pip]
    assert row.asks == listed != []


@pytest.mark.parametrize(
    ("way", "caller", "person"),
    [
        ("web-session", Caller("person", "web", attended=True), True),
        ("web-device", Caller("person", "web", attended=True), True),
        ("web-session", Caller("agent", "web", attended=False), False),
        ("web-session", Caller("heinzel", "web", attended=False), False),
        ("mcp-stdio", Caller("person", "mcp", attended=True), False),
    ],
)
def test_only_the_person_reads_what_it_is_there_for_its_tags_and_its_questions(hands, way, caller, person):
    hands.of("set-role", role="Looks after the garden.")
    asked, crud = hands.asked(), hands.kernel.resolve(SessionCrud)
    with hands.user.using(CallIdentity(hands.user.owner(), way, "one", "hz-test", ALL)), calling(caller):
        [row] = news_since(hands.kernel, crud, 0).heinzels
    assert row.now.session_id == hands.pip
    wanted = ("Looks after the garden.", [], [asked.ask_id]) if person else (None, None, None)
    assert (row.role, row.tags, row.asks) == wanted


def test_a_press_is_done_and_answered_also_when_its_news_cannot_be_read(hands, monkeypatch):
    """The window asks for the news itself then; an error would say that nothing was done."""
    asked = hands.asked()

    def unreadable(*_, **__):
        raise OSError

    monkeypatch.setattr(_press_news, "news_since", unreadable)
    answered = hands.of("answer-ask", ask_id=asked.ask_id, digest=asked.digest, yes=False)
    assert (answered.news, answered.asks) == (None, [])


def test_a_damaged_heinzel_leaves_the_news_of_the_others(hands, monkeypatch):
    other, whole = hands("new-chat", request_id="request-9", name="Nele").session_id, _news_rows.summary_of

    def damaged(crud, head, now):
        if head.session == hands.pip:
            msg = "The record needs repair"
            raise HeinzelError(msg)
        return whole(crud, head, now)

    monkeypatch.setattr(_news_rows, "summary_of", damaged)
    assert [one.now.session_id for one in hands("news", since=0).heinzels] == [other]


def test_what_changes_nothing_is_not_told(hands):
    note = hands.note()
    kept = hands("note", note=note)
    hands.skill()
    hands("skills")
    hands("skills")
    assert hands.heard == []
    hands("note-save", note=note, title="Plants", text="The fern is dry.", tags=["garden"], version=kept.version)
    assert [word for word in hands.heard if "notes" in word.parts] == []


def test_a_heinzel_deleted_for_good_is_told_as_gone_and_never_again_as_one_that_stands(hands):
    """Without that word every other window would list it until its next look, and offer a chat that is gone."""
    before = news.number(hands.root)
    with news.told_here() as said:
        hands.of("delete-for-good", cannot_be_undone=True)
    now = hands("news", since=before)
    assert (now.gone, now.heinzels, now.all) == ([hands.pip], [], False)
    words = [word for word in said if word.session == hands.pip and word.parts == ("self", "crew")]
    assert len(words) == 2, "once when it begins, so nobody opens it any more, and once when nothing is left to read"


def test_a_new_look_reads_no_page_anew_and_a_new_word_on_it_does(hands):
    """hz keeps the look on the page, too, where no window shows it: told as a new page it cost three reads a press."""

    def told_by(write: Callable[[], object]) -> set[str]:
        before = news.number(hands.root)
        write()
        words = [word for word in news.since(hands.root, before) or () if word.session == hands.pip]
        return {part for word in words for part in word.parts}

    with hands.user.using(CallIdentity(hands.user.owner(), "web-session", "session", "hz-web", ALL)):
        pages = Profiles(hands.kernel)
        pages.refresh(hands.pip)
        hands.once("profile", appearance=LOOK, expected_revision=hands.revision)
        assert told_by(lambda: pages.refresh(hands.pip)) == set()
        assert pages.of(hands.pip).facts["look"]["hat"] == "blue"
        assert {"mind", "todo"} <= told_by(lambda: pages.lived(hands.pip, "I began today."))
        assert {"self", "mind"} <= told_by(lambda: pages.own(hands.pip, tags=["garden"], by=NoteBy()))
