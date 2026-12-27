"""The gates of a Heinzel's places: only one on its card, the same program behind it, and only to look (ADR 0197)."""

import contextlib
from dataclasses import dataclass, field
from types import SimpleNamespace

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.kernel import FoundMcpServers
from heinzel.kernel._browser import BROWSER_MODULE
from heinzel.modules.heinzel import _job_place_tools
from heinzel.modules.heinzel._job_place_models import MayTools
from heinzel.modules.heinzel._job_place_tools import RunPlaces
from heinzel.modules.heinzel._job_places import offered
from heinzel.modules.heinzel._job_yes import JobYes
from heinzel.modules.system.claude._offers import mark_of_offer
from heinzel.spec._run_changes import FromRun
from tests._fail_closed import Case, Gate, assert_fails_closed, give, ids

pytestmark = pytest.mark.unit

WORDS, STAMP = "mcp:words", "a" * 64


def run_of(evidence) -> RunPlaces:
    """A run whose person said yes to one MCP server."""
    known = {
        CurrentUser: SimpleNamespace(local_read=lambda _: contextlib.nullcontext()),
        FoundMcpServers: SimpleNamespace(stamp=lambda *_: give(evidence["stands"])),
    }
    return RunPlaces(
        SimpleNamespace(resolve=known.__getitem__, provides=lambda _: False),
        SimpleNamespace(actions="actions", tools=[]),
        None,
        lambda: SimpleNamespace(may=[MayTools.model_construct(**entry) for entry in give(evidence["journal"])]),
        SimpleNamespace(note_place=lambda *_: None),
    )


def ask_allowed(evidence, _world):
    return run_of(evidence)._allowed(evidence["asked"]).name


def ask_look(evidence, world):
    """Whether a tool of an allowed server runs in a run that may only look."""
    ran = []

    @dataclass(frozen=True)
    class Found:
        read_only: object
        name: str = "lookup"
        description: str = "Look."
        schema: dict[str, object] = field(default_factory=dict)

        @property
        def only_looks(self):
            return self.read_only

        @property
        def mark(self):
            return mark_of_offer(self.name, self.description, self.schema)

    @dataclass(frozen=True)
    class Tool:
        found: Found

        @property
        def read_only(self):
            return self.found.read_only

        def schema(self):
            return {}

        def call(self, given):
            ran.append(given)
            return "found"

    world.patch.setattr(_job_place_tools, "found_tools", lambda *_, **__: [Tool(Found(evidence["only looks"]))])
    run_of(evidence).looked_up(evidence["asked"], "lookup", {})
    return bool(ran)


def ask_change(evidence, world):
    """Whether a card for the person is stored by a run whose person allowed changes, or not."""
    stored = []

    @dataclass(frozen=True)
    class Tool:
        read_only: object
        run: str = ""

        def schema(self):
            return {}

        def call(self, _arguments):
            stored.append(self.run)
            return "Not run"

    run = run_of(evidence)
    run.run, run.yes = "job/run", lambda: standing(evidence)
    run.unread = SimpleNamespace(note_place=lambda *_: None, waits=[], knows=set())
    world.patch.setattr(RunPlaces, "_tool", lambda *_: Tool(give(evidence["only looks"])))
    run.prepared(evidence["asked"], "send", {})
    assert stored == [FromRun("job/run", WORDS, STAMP, yes=7)]
    return True


def standing(evidence) -> dict:
    """The number of the person's yes, as the journal has it."""
    return {(WORDS, STAMP): give(evidence["number"])}


def ask_press(evidence, _world):
    """Whether the change on a card is still made at the press: hz says why not, or nothing."""
    yes = JobYes.__new__(JobYes)
    yes._kernel = run_of(evidence).kernel
    yes._journal = SimpleNamespace(access=lambda _: run_of(evidence).may(), yes_to_changes=lambda _: standing(evidence))
    return yes.refusal("a heinzel", evidence["asked"], evidence["stood"], evidence["prepared under"])


def ask_offered(evidence, _world):
    operation = SimpleNamespace(
        name="day", requires=(), **{key: evidence[key] for key in ("audience", "private", "data", "agents")}
    )
    record = SimpleNamespace(qualname=evidence["module"], module=SimpleNamespace(lets=[]))
    return offered(SimpleNamespace(record=record, operation=operation))


def on_the_card(name: str = "lookup", description: str = "Look.") -> list[str]:
    return [mark_of_offer(name, description, {})]


def good(**more) -> Case:
    entry = {"place": WORDS, "name": "words", "changes": False, "stamp": STAMP, "known": on_the_card()}
    return Case(asked=WORDS, stands=STAMP, journal=[entry], **more)


def changing(**more) -> Case:
    case = good(**more)
    case["journal"][0]["changes"] = True
    return case


ANOTHER = {
    "another place was asked for": (("asked",), "mcp:mail"),
    "hz itself was asked for": (("asked",), "hz"),
    "no place is on the card": (("journal",), []),
    "another program stands behind the name": (("stands",), "b" * 64),
    "hz can't tell what stands behind the name": (("stands",), HeinzelError("no such file")),
    "the journal can't be read": (("journal",), HeinzelError("needs repair")),
}
GATES = [
    Gate(
        function=RunPlaces._allowed,
        ask=ask_allowed,
        good=good,
        parts=[("asked",), ("stands",), ("journal", 0, "place"), ("journal", 0, "stamp")],
        also=ANOTHER,
        refusal=HeinzelError,
        crash="the entry is the text of a question whose digest a press named; the journal holds it to its shape",
    ),
    Gate(
        function=RunPlaces.looked_up,
        ask=ask_look,
        good=lambda: good(**{"only looks": True}),
        parts=[("only looks",)],
        also=ANOTHER
        | {
            "it changes something": (("only looks",), False),
            "it did not stand on the card": (("journal", 0, "known"), on_the_card("another")),
            "it said something else on the card": (("journal", 0, "known"), on_the_card(description="Look and tell.")),
            "none stood on the card": (("journal", 0, "known"), []),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=RunPlaces.prepared,
        ask=ask_change,
        good=lambda: changing(**{"only looks": False, "number": 7}),
        parts=[("only looks",), ("journal", 0, "changes"), ("number",)],
        also=ANOTHER
        | {
            "it only looks": (("only looks",), True),
            "to look only": (("journal", 0, "changes"), False),
            "no yes has a number": (("number",), 0),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=JobYes.refusal,
        ask=ask_press,
        good=lambda: changing(**{"stood": STAMP, "number": 7, "prepared under": 7}),
        parts=[
            *[("stands",), ("stood",), ("journal", 0, "place"), ("journal", 0, "stamp"), ("journal", 0, "changes")],
            *[("number",), ("prepared under",)],
        ],
        also=ANOTHER
        | {
            "another program was on the card": (("stood",), "b" * 64),
            "only a look": (("journal", 0, "changes"), False),
            "a newer yes stands now": (("number",), 8),
            "it was prepared under none": (("prepared under",), 0),
        },
        refused=lambda said: isinstance(said, str) and "Nothing was done" in said,
        refusal=HeinzelError,
        crash="the entry is the text of a question whose digest a press named; the journal holds it to its shape",
    ),
    Gate(
        function=offered,
        ask=ask_offered,
        good=lambda: Case(audience="everyday", private=False, data=None, agents="propose", module="library"),
        parts=[("audience",), ("private",)],
        also={
            "it reads private data": (("private",), True),
            "it reads a kind of private data": (("data",), "mail"),
            "it is the person's own to do": (("agents",), "never"),
            "it is a tab of the person's browser": (("module",), BROWSER_MODULE),
            "it answers a card in a chat": (("module",), "system.runner.chat"),
        },
        refused=lambda is_there: is_there is False,
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_of_a_place_refuses_what_it_cannot_read(gate):
    assert_fails_closed(gate)
