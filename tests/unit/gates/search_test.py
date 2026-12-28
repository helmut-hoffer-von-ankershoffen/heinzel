"""The gates of a search in the web: no private word goes out without the press that saw it (ADR 0213)."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from heinzel import SessionEvent
from heinzel.kernel import HeinzelError
from heinzel.modules.heinzel import _page_fetch, _search_operations
from heinzel.modules.heinzel._picture_tools import PictureTools, TurnPictures
from heinzel.modules.heinzel._search_claude_code import ClaudeCodeSearch, executable_digest
from heinzel.modules.heinzel._search_journal import ANSWERED, ASKED, JournalNotes, PageNotes, approved, question_id
from heinzel.modules.heinzel._web_fetch import TurnFetch
from heinzel.services.core._claude_code import CONTRACT_OPTIONS
from tests._fail_closed import Case, Gate, assert_fails_closed, give, ids
from tests.unit.gates.data_test import OWNER, STRANGER, WRITES

pytestmark = pytest.mark.unit

ASKING, NOW, LATER = "interactive-asking", "interactive-now", "interactive-later"
QUESTION = question_id(ASKING)


def journal(evidence):
    """A conversation in which a turn asked for a search, and somebody answered."""

    def event(seq, kind, key, turn, data):
        return SessionEvent.model_construct(
            seq=seq, ts=datetime(2026, 12, 25, tzinfo=UTC), kind=kind, key=key, turn=turn, data=data
        )

    said = SimpleNamespace(
        events=[
            event(1, ASKED, QUESTION, ASKING, {}),
            event(2, evidence["what"], evidence["key"], evidence["turn"], evidence["said"]),
        ]
    )
    return SimpleNamespace(
        repository=SimpleNamespace(control_read=lambda _session: give(evidence["journal"]) or said),
        read_body=lambda _session, _event: give(evidence["text"]),
    )


def pressed():
    return Case(
        what=ANSWERED,
        key=QUESTION,
        turn=NOW,
        said={"answer": "yes"},
        text={"words": "trains to Bremen", "goes_to": "Anthropic"},
        journal=None,
    )


ALLOWED = {
    "parts": [("said", "answer"), ("key",), ("turn",), ("text",)],
    "also": {
        "they said no": (("said", "answer"), "no"),
        "somebody wrote that they agreed": (("said", "answer"), "yes, always"),
        "the press was for another answer": (("turn",), LATER),
        "the press was on another card": (("key",), f"search-{'0' * 32}"),
        "it was only asked": (("what",), ASKED),
        "the words are not kept any more": (("text",), FileNotFoundError("the text is gone")),
        "the words are empty": (("text", "words"), ""),
        "the words are no text": (("text", "words"), ["trains"]),
        "the words are a whole letter": (("text", "words"), "x" * 5_000),
        "the journal can't be read": (("journal",), HeinzelError("needs repair")),
    },
    "refusal": HeinzelError,
    "crash": "hz writes the journal itself, and its turn ends when it can't be read",
}


def ask_admit(evidence, world):
    """Whether this Claude Code may be started for a search."""
    program = world.tmp / "claude"
    program.write_text("one version")
    digest = executable_digest(program) if evidence["same"] is True else evidence["same"]

    def run(option, **_more):
        said = {"--version": evidence["version"], "--help": evidence["help"]}[option]
        return SimpleNamespace(
            returncode=evidence["code"], timed_out=evidence["late"], truncated=evidence["cut"], stdout=give(said)
        )

    ClaudeCodeSearch._admit(program, digest, run)
    return "admitted"


def listed(options):
    return "\n".join(f"  {option}  what it does" for option in options)


def ask_press(evidence, world):
    caller = evidence["caller"]
    world.patch.setattr(_search_operations, "caller_or_none", lambda: caller and SimpleNamespace(kind=caller))
    context = SimpleNamespace(
        authentication=evidence["way"], principal=evidence["who"], permissions=evidence["permissions"]
    )
    _search_operations._pressed(SimpleNamespace(context=lambda: give(context), owner=lambda: OWNER))
    return "passed"


PAGE = "https://larch.org/prices?a=1"


def pressed_page():
    return pressed() | {"text": {"kind": "page", "words": PAGE, "goes_to": "larch.org"}}


def ask_address(evidence, _world):
    """Whether this address goes out."""
    asked = []
    fetch = TurnFetch(
        lambda: give(evidence["private"]),
        lambda: None,
        SimpleNamespace(ask=lambda address: asked.append(address) or True, ask_for_pages=lambda *_: False),
        asks=evidence["asks"],
        approved=evidence["pressed"],
        typed=lambda: give(evidence["typed"]),
    )
    fetch._refuse(PAGE)
    assert not asked
    return "goes out"


def ask_picture(evidence, _world):
    """Whether the press lets out this line to this receiver."""
    pictures = TurnPictures(journal(evidence), "hz-1", NOW, fetch=None, search=lambda _: False, most=200)
    return pictures._allowed(PAGE, "larch.org")


def pressed_pictures():
    return pressed() | {"text": {"kind": "pictures", "words": f"Robin\n{PAGE}", "goes_to": "Wikipedia and larch.org"}}


def ask_name(evidence, _world):
    """Whether a name goes to Wikipedia without a press."""
    asks = SimpleNamespace(words=lambda _: give(evidence["asks"]))
    tools = SimpleNamespace(
        holds_something_private=lambda: give(evidence["private"]),
        search=SimpleNamespace(asks=asks) if evidence["searches"] else None,
    )
    return PictureTools._may_be_searched(tools, "Robin")


def ask_status(evidence, _world):
    """Whether hz reads the page of this answer."""
    _page_fetch._refuse(evidence["status"], evidence["headers"], sure=True)
    return "passed"


GATES = [
    Gate(
        function=_page_fetch._refuse,
        ask=ask_status,
        good=lambda: Case(status=200, headers={}),
        parts=[("status",)],
        also={"it says no": (("status",), 403), "it is broken": (("status",), 500), "it is gone": (("status",), 404)},
        refusal=(_page_fetch._DownError, _page_fetch._ClosedError, _page_fetch._UnknownError),
        crash="the library gives a status as a number, and a look that breaks is no page that answered",
    ),
    Gate(function=approved, ask=lambda said, _world: approved(journal(said), "hz-1", NOW), good=pressed, **ALLOWED),
    Gate(
        function=JournalNotes.approved,
        ask=lambda said, _world: JournalNotes(journal(said), "hz-1", NOW).approved(),
        good=pressed,
        **ALLOWED,
    ),
    Gate(
        function=PageNotes.approved,
        ask=lambda said, _world: PageNotes(journal(said), "hz-1", NOW).approved(),
        good=lambda: Case(pressed_page()),
        refused=lambda address: not address,
        **ALLOWED | {"also": ALLOWED["also"] | {"the press was for a search": (("text", "kind"), "search")}},
    ),
    Gate(
        function=TurnFetch._refuse,
        ask=ask_address,
        good=lambda: Case(private=False, asks=True, pressed="", typed=[]),
        parts=[("private",)],
        also={"something private was read": (("private",), True)},
        refusal=HeinzelError,
        crash="the turn says itself whether it has read, and ends when it can't",
    ),
    Gate(
        function=TurnFetch._refuse,
        ask=ask_address,
        good=lambda: Case(private=True, asks=True, pressed="", typed=[f"Look at {PAGE}"]),
        parts=[("typed", 0)],
        also={
            "it was typed with less": (("typed", 0), "Look at https://larch.org/prices"),
            "it was typed with more": (("typed", 0), f"Look at {PAGE}2"),
            "another site was typed": (("typed", 0), "Look at https://larch.net/prices?a=1"),
        },
        refusal=HeinzelError,
        crash="the messages of a person are text, and the turn ends when they can't be read",
    ),
    Gate(
        function=TurnFetch._refuse,
        ask=ask_address,
        good=lambda: Case(private=True, asks=True, pressed=PAGE, typed=[]),
        parts=[("pressed",)],
        also={"the press was for another page": (("pressed",), f"{PAGE}&b=2")},
        refusal=HeinzelError,
        crash="what was pressed comes from hz's own journal as text",
    ),
    Gate(
        function=TurnPictures._allowed,
        ask=ask_picture,
        good=lambda: Case(pressed_pictures()),
        refused=lambda allowed: allowed is False,
        **ALLOWED
        | {
            "also": ALLOWED["also"]
            | {
                "the press was for a page": (("text", "kind"), "page"),
                "another line stood on the card": (("text", "words"), f"{PAGE}&b=2"),
                "the card named another receiver": (("text", "goes_to"), "Wikipedia"),
            }
        },
    ),
    Gate(
        function=PictureTools._may_be_searched,
        ask=ask_name,
        good=lambda: Case(private=False, searches=True, asks=True),
        parts=[("private",)],
        also={"something private was read": (("private",), True)},
        refused=lambda allowed: allowed is False,
        refusal=HeinzelError,
        crash="the turn says itself whether it has read, and ends when it can't",
    ),
    Gate(
        function=PictureTools._may_be_searched,
        ask=ask_name,
        good=lambda: Case(private=True, searches=True, asks=False),
        parts=[("asks",)],
        also={
            "the words need a press": (("asks",), True),
            "nobody can say whether they do": (("searches",), False),
        },
        refused=lambda allowed: allowed is False,
        refusal=HeinzelError,
        crash="the rule for the words of a search is hz's own, and the turn ends when it breaks",
    ),
    Gate(
        function=ClaudeCodeSearch._admit,
        ask=ask_admit,
        good=lambda: Case(
            same=True,
            version="2.1.332 (Claude Code)",
            help=listed(CONTRACT_OPTIONS),
            code=0,
            late=False,
            cut=False,
        ),
        parts=[("version",), ("help",)],
        also={
            "another program than the turn began with": (("same",), "of another version"),
            "the turn has checked none yet": (("same",), None),
            "it lacks an option": (("help",), listed(CONTRACT_OPTIONS[:-1])),
            "an option is only spoken of": (("help",), f"what {' '.join(CONTRACT_OPTIONS)} do"),
            "it ended with an error": (("code",), 1),
            "it took too long": (("late",), True),
            "it said more than hz reads": (("cut",), True),
        },
        refusal=HeinzelError,
        crash="hz's own runner always gives text, and the search ends when it does not",
    ),
    Gate(
        function=_search_operations._pressed,
        ask=ask_press,
        good=lambda: Case(way="web-session", who=OWNER, permissions=WRITES, caller="person"),
        parts=[("way",), ("who",)],
        also={f"by {way}": (("way",), way) for way in ("cli", "api-bearer", "mcp-stdio", "daemon", "self-chat")}
        | {f"by a {kind}": (("caller",), kind) for kind in ("heinzel", "local-agent", "token", "daemon")}
        | {
            "another account": (("who",), STRANGER),
            "a call that may only read": (("permissions",), frozenset({"private:read"})),
        },
        refusal=HeinzelError,
        crash="how a call came in is a word the head sets itself, never text from outside",
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_of_a_search_refuses_what_it_cannot_read(gate):
    assert_fails_closed(gate)
