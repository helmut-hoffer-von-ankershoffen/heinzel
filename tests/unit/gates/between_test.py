"""The gates between two workspaces of one person: who is connected, and what may come in (ADR 0219)."""

import time
from types import SimpleNamespace

import pytest

from heinzel.kernel import HeinzelError
from heinzel.modules.heinzel import _between_messages, _move_offers
from heinzel.modules.heinzel._between import Between, _shown
from heinzel.modules.heinzel._between_doors import Doors
from heinzel.modules.heinzel._between_files import may_go
from heinzel.modules.heinzel._between_keys import new_key, public, sign_request
from heinzel.modules.heinzel._between_messages import MessageCargo
from heinzel.modules.heinzel._between_store import Store
from heinzel.modules.heinzel._move_offers import OFFERS_FOR, Offers, There
from heinzel.modules.heinzel._move_places import PlacesTold
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._this_workspace import name_workspace
from tests._fail_closed import Case, Gate, assert_fails_closed, give, ids

pytestmark = pytest.mark.unit

ONE = "ws-" + "1" * 32
NOW = 1_000_000.0
AS_SHOWN = "as it was shown"
KEY = new_key()


def workspace(world, **parts):
    """A `Between` with a real store and nothing else but `parts`."""
    name_workspace(world.tmp, "larch")
    one = object.__new__(Between)
    one.__dict__.update(
        store=Store(world.tmp),
        _state_dir=world.tmp,
        _clock=lambda: NOW,
        _keys=SimpleNamespace(drop=lambda _: None, problem=lambda: ""),
        _cargo=SimpleNamespace(waiting=lambda _: []),
        _erased=SimpleNamespace(problem=lambda _: ""),
        _unread="",
        skills=SimpleNamespace(unread=""),
        _visits=SimpleNamespace(problems={}, skill_problems={}, skills_there={}, behind={}),
        rounds=SimpleNamespace(nudge=lambda: None),
        known=SimpleNamespace(of=lambda _: None),
    )
    one.__dict__.update(parts)
    return one


def connected(store, state, until, name="birch"):
    store.add(
        ONE, "invited", name=name, address="https://birch.example.ts.net", shares="everything", made=1, until=until
    )
    store.change(ONE, "invited", state=state, peer_key=public(KEY))


def ask_accept(evidence, world):
    one = workspace(world)
    connected(one.store, evidence["state"], evidence["until"], evidence["name"])
    shown = _shown(one.store.connection(ONE)) if evidence["shown"] == AS_SHOWN else evidence["shown"]
    if evidence["changed"]:
        one.store.change(ONE, "asks", address="https://elsewhere.example.ts.net")
    return one.accept(ONE, shown)


def ask_ready(evidence, world):
    keys = SimpleNamespace(drop=lambda _: None, problem=lambda: give(evidence["problem"]))
    workspace(world, _keys=keys, _address=lambda: (give(evidence["address"]), False))._ready()
    return True


def ask_written_to(evidence, world):
    one = workspace(world, lives_here=lambda heinzel: heinzel in give(evidence["living"]))
    one.store = SimpleNamespace(handed=lambda *_: give(evidence["handed"]))
    return one.may_be_written_to(SimpleNamespace(id=ONE, shares=evidence["shares"]), "helmi")


def ask_may_read(evidence, world):
    """Whether Helmi, whom nobody handed over, gets a message from there because it asked for one."""
    asked = SimpleNamespace(is_by=lambda place: place == evidence["by"], to=[SimpleNamespace(workspace=evidence["to"])])
    between = SimpleNamespace(
        may_be_written_to=lambda *_: give(evidence["handed"]),
        lives_here=lambda _: give(evidence["lives"]),
        sessions=None,
    )
    cargo = MessageCargo(between, lambda: None)
    facts = SimpleNamespace(written=give(evidence["written"]) and {"msg-1": asked})
    world.patch.setattr(_between_messages, "MessageJournal", lambda _: SimpleNamespace(facts=lambda: facts))
    return cargo._may_read(SimpleNamespace(id=ONE), "helmi", evidence["answers"])


def ask_door(evidence, world):
    """Whether a request of a connected workspace is answered with what it wants."""
    store, given = Store(world.tmp), []
    connected(store, evidence["state"], None)
    inside = SimpleNamespace(notes=lambda _: given.append(1) or {})
    keys = SimpleNamespace(get=lambda _: give(evidence["key"]))
    asked = sign_request(evidence["signed by"], ONE, "notes", b"{}", evidence["at"]).headers
    headers = {name.lower(): value for name, value in asked.items()} | evidence["headers"]
    doors = Doors(store, keys, inside, lambda: NOW)
    if evidence["before"]:
        doors.knock("notes", headers, evidence["body"])
        given.clear()
    answer = doors.knock(evidence["door"], headers, evidence["body"])
    assert bool(given) == (answer.status == 200), "what is refused is not even looked for"
    return answer.status == 200


def ask_allowed(evidence, world):
    """Whether the skills go to a workspace, as its connection stands and its switches are."""
    store = Store(world.tmp)
    connected(store, evidence["state"], None)
    store.change(ONE, evidence["state"], shares=evidence["shares"])
    store.allow(ONE, evidence["switched off"], on=False)
    return store.allows(store.connection(ONE), "skills")


def ask_switch(evidence, world):
    """Whether the switch of a connection can be put on."""
    one = workspace(world, view=lambda: None, _view=lambda _: True)
    connected(one.store, evidence["state"], None)
    one.store.change(ONE, evidence["state"], shares=evidence["shares"])
    return one.allow(evidence["connection"], "skills", on=True)


def request():
    parts = {"state": "joined", "key": KEY, "signed by": KEY, "at": NOW, "headers": {}, "door": "notes", "body": b"{}"}
    return Case(**parts, before=False)


def ask_offer(evidence, world):
    """Whether the places of Helmi, who moved to that workspace, may go there now."""
    links = Store(world.tmp)
    connected(links, evidence["state"], None)
    links.change(ONE, evidence["state"], shares=evidence["shares"])
    links.allow(ONE, "heinzels", on=evidence["here"] is True)
    world.patch.setattr(_move_offers, "leaves_by", lambda _: give(evidence["left by"]))
    world.patch.setattr(_move_offers, "takes", lambda _: give(evidence["places"]))
    crud = SimpleNamespace(repository=SimpleNamespace(control_read=lambda _: SimpleNamespace(events=[])))
    kernel = SimpleNamespace(resolve=lambda kind: {SessionCrud: crud}[kind])
    told = PlacesTold(world.tmp)
    if evidence["departed"]:
        told.departed("move-1")
    if evidence["expired"]:
        told.expire("move-1")
    offers = Offers(kernel, None, told, links, clock=lambda: evidence["now"])
    one = SimpleNamespace(move="move-1", heinzel="helmi", connection=evidence["link"], changed=NOW)
    people = evidence["people"]
    there = There(evidence["takes"], evidence["there"], frozenset(people or []), whole=people is not None)
    return offers._may(one, there, evidence["hand"])


GATES = [
    Gate(
        function=Offers._may,
        ask=ask_offer,
        good=lambda: Case(
            **{
                "left by": "move-1",
                "state": "joined",
                "shares": "everything",
                "link": ONE,
                "here": True,
                "there": True,
                "places": True,
                "takes": "points",
                "people": ["helmi"],
                "now": NOW,
                "expired": False,
                "departed": True,
                "hand": print,
            }
        ),
        parts=[("left by",), ("places",), ("there",), ("takes",)],
        also={
            "it is back": (("left by",), None),
            "it went on by another move": (("left by",), "move-2"),
            "its record can't be read": (("left by",), HeinzelError("no")),
            "it doesn't live there": (("people",), ["nele"]),
            "its presence is unknown": (("people",), None),
            "a press is missing": (("state",), "asks"),
            "it was cut": (("state",), "ended"),
            "there is no such connection": (("link",), "ws-" + "2" * 32),
            "it gets only what is handed over": (("shares",), "handed-over"),
            "switched off here": (("here",), False),
            "switched off there": (("there",), False),
            "places are off here": (("places",), False),
            "an older hz": (("takes",), ""),
            "no record of a first attempt": (("departed",), False),
            "the day is over": (("now",), NOW + OFFERS_FOR),
            "the day ended before a clock correction": (("expired",), True),
            "the clock was set back": (("now",), NOW - OFFERS_FOR),
            "nobody takes them now": (("hand",), None),
        },
        refused=lambda said: said != "go",
        refusal=HeinzelError,
    ),
    Gate(
        function=Between.accept,
        ask=ask_accept,
        good=lambda: Case(state="asks", until=NOW + 60, shown=AS_SHOWN, changed=False, name="birch"),
        parts=[("shown",)],
        also={
            "nobody used the code": (("state",), "invited"),
            "it is the other side's to press": (("state",), "asked"),
            "it stands already": (("state",), "joined"),
            "it was cut": (("state",), "ended"),
            "a day has gone by": (("until",), NOW - 1),
            "another address than was shown": (("changed",), True),
            "it has this workspace's own name": (("name",), "Larch"),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=Between._ready,
        ask=ask_ready,
        good=lambda: Case(problem="", address="https://larch.example.ts.net"),
        also={
            "no place for a key": (("problem",), "no keychain"),
            "the keychain can't be read": (("problem",), HeinzelError("no")),
            "nobody can reach it": (("address",), ""),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=Between.may_be_written_to,
        ask=ask_written_to,
        good=lambda: Case(shares="handed-over", handed=frozenset({"helmi"}), living=["helmi"]),
        also={
            "somebody else was handed over": (("handed",), frozenset({"nele"})),
            "nobody was": (("handed",), frozenset()),
            "what was can't be read": (("handed",), HeinzelError("no")),
            "it retired": (("living",), ["nele"]),
            "who lives here can't be read": (("living",), HeinzelError("no")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=Store.allows,
        ask=ask_allowed,
        good=lambda: Case(**{"state": "joined", "shares": "everything", "switched off": "heinzels"}),
        also={
            "the person switched it off": (("switched off",), "skills"),
            "it gets only what is handed over": (("shares",), "handed-over"),
            "a press is missing": (("state",), "asks"),
            "it was cut": (("state",), "ended"),
        },
        refused=lambda passed: passed is False,
    ),
    Gate(
        function=Between.allow,
        ask=ask_switch,
        good=lambda: Case(state="joined", shares="everything", connection=ONE),
        also={
            "it gets only what is handed over": (("shares",), "handed-over"),
            "a press is missing": (("state",), "asks"),
            "it was cut": (("state",), "ended"),
            "there is no such connection": (("connection",), "ws-" + "2" * 32),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=MessageCargo._may_read,
        ask=ask_may_read,
        good=lambda: Case(handed=False, by=("", "helmi"), to=ONE, lives=True, written=True, answers="msg-1"),
        parts=[("answers",)],
        also={
            "it answers nothing": (("answers",), None),
            "it answers what nobody here wrote": (("answers",), "msg-2"),
            "somebody else here had asked": (("by",), ("", "nele")),
            "a Heinzel of that workspace had asked": (("by",), (ONE, "helmi")),
            "another workspace was asked": (("to",), "ws-" + "2" * 32),
            "it retired": (("lives",), False),
            "who lives here can't be read": (("lives",), HeinzelError("no")),
            "who was handed over can't be read": (("handed",), HeinzelError("no")),
            "the journal can't be read": (("written",), HeinzelError("no")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=Doors.knock,
        ask=ask_door,
        good=request,
        also={
            "a press is missing here": (("state",), "asks"),
            "a press is missing there": (("state",), "asked"),
            "it was cut": (("state",), "ended"),
            "its key is gone": (("key",), None),
            "its key can't be read": (("key",), HeinzelError("no")),
            "somebody else signed it": (("signed by",), new_key()),
            "too old": (("at",), NOW - 301),
            "from the future": (("at",), NOW + 302),
            "it came before": (("before",), True),
            "signed for another door": (("door",), "note"),
            "another body": (("body",), b"{ }"),
            "no signature": (("headers",), {"heinzel-signature": ""}),
            "another connection": (("headers",), {"heinzel-connection": "ws-" + "2" * 32}),
            "a time that is no number": (("headers",), {"heinzel-timestamp": "now"}),
        },
    ),
    Gate(
        function=may_go,
        ask=lambda evidence, _world: may_go(evidence["path"]),
        good=lambda: Case(path="in/offer.txt"),
        also={
            f"a file at {path!r}": (("path",), path)
            for path in (
                "",
                "/etc/hosts",
                "../a.txt",
                "in/../../a.txt",
                ".ssh/config",
                "Library/a.txt",
                "a\u202etxt.exe",
            )
        },
        refused=lambda passed: passed is False,
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_between_workspaces_refuses_what_it_cannot_read(gate):
    assert_fails_closed(gate)


def test_a_press_that_never_came_ends_what_can_be_asked(tmp_path):
    """`until` is kept on a connection that waits; after it not even the name is told."""
    store = Store(tmp_path)
    connected(store, "asks", time.time() - 1)
    doors = Doors(store, SimpleNamespace(get=lambda _: KEY), SimpleNamespace(name="larch"))
    asked = sign_request(KEY, ONE, "who", b'{"state":"asked"}').headers
    assert doors.knock("who", {name.lower(): it for name, it in asked.items()}, b'{"state":"asked"}').status == 401
