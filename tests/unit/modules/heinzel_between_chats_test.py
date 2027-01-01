"""A chat with a Heinzel in another workspace: whoever is not that workspace gets nothing in or out (ADR 0243)."""

import json
import re
from pathlib import Path

import pytest

from heinzel import CallIdentity, HeinzelError
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _between_chats
from heinzel.modules.heinzel._between_call import NotThereError, Opened
from heinzel.modules.heinzel._between_chats import Chats
from heinzel.modules.heinzel._between_keys import CONNECTION, NONCE, SIGNATURE, new_key, seal, sign_answer, sign_request
from heinzel.modules.heinzel._between_reach import FOR_ONCE, PARTS_OF_HZ, Here, refusal, stays
from heinzel.spec._between_chats import AUDIENCE, Errand
from tests.unit.modules.heinzel_between_support import ALL, Two, invoke, two  # noqa: F401 - the fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
REPO = Path(__file__).resolve().parents[3]
SAID = b'{"session_id": "x", "messages": []}'
BEGINS = b'{"status": 200, "media": "application/json"}'


class Post:
    """What stands between the two: it gives larch the parts it was told to, in place of birch's own."""

    def __init__(self, two: Two) -> None:  # noqa: F811
        self.two, self.asked = two, list[tuple[dict[str, str], bytes]]()
        self.makes = lambda sign: [sign(0, BEGINS), sign(1, SAID), sign(2, b"", last=True)]
        self.closed = 0
        self.reads = 0

    def open(self, address: str, door: str, headers, body: bytes, wanted=lambda: True) -> Opened:
        assert (address, door) == (self.two.birch.address, "chat")
        lower = {name.lower(): value for name, value in headers.items()}
        self.asked.append((lower, body))
        errand = self.two.birch.between.chats.knock(lower, body)
        if not isinstance(errand, Errand):
            told, signature, status = errand.body, errand.headers.get(SIGNATURE, ""), errand.status
        else:
            told, signature, status = b"".join(self.makes(self._sign(errand))), "", 200

        def read(size: int) -> bytes:
            nonlocal told
            self.reads += 1
            if len(told) < size:
                raise NotThereError
            some, told = told[:size], told[size:]
            return some

        def rest(most: int) -> bytes:
            return read(min(most, len(told)))

        return Opened(status, signature, read, rest, lambda: setattr(self, "closed", self.closed + 1))

    @staticmethod
    def _sign(errand: Errand):
        return lambda number, part, last=False: errand.seal(number, part, last)

    def key(self, side):
        return side.between._keys.get(side.connection.id)


class Talks:
    """Larch and birch, connected, and the chats of birch open at larch."""

    def __init__(self, two: Two) -> None:  # noqa: F811
        two.connect()
        self.two, self.post = two, Post(two)
        self.pip = two.birch.heinzel("Pip")
        larch = two.larch.between
        self.chats = Chats(
            larch.store,
            larch._keys,
            larch.doors,
            self.post,
            here=Here(cards=lambda _: {}),
            lives_here=larch.lives_here,
            lives_there=larch.lives_there,
            as_owner=larch.as_owner,
            nudge=lambda: None,
            clock=two.clock,
        )
        self.let()

    def let(self, *, on: bool = True) -> None:
        two = self.two  # noqa: F811
        [seen] = invoke(two.birch, "workspaces").connections
        invoke(two.birch, "workspace-chats-let", connection=seen.id, shown=seen.shown, on=on)
        two.rounds()

    def ask(self, path: str = "heinzel/session", method: str = "GET", body: bytes = b"", **query: str):
        query = query or ({"session_id": self.pip} if method == "GET" else {})
        came = self.chats.ask(self.two.larch.connection.id, self.pip, method, path, query, body)
        try:
            return came.status, b"".join(came.parts)
        finally:
            came.close()

    def says(self, request: str = "one", text: str = "Hello"):
        body = json.dumps({"session_id": self.pip, "request_id": request, "message": text}).encode()
        status, told = self.ask("heinzel/chat", "POST", body)
        return status, json.loads(told).get("code")


@pytest.fixture
def talks(two) -> Talks:  # noqa: F811
    return Talks(two)


def test_what_birch_says_arrives_whole(talks):
    assert talks.ask() == (200, SAID)
    assert talks.post.closed


FORGED = {
    "another key": lambda sign, me: [me(0, BEGINS), me(1, SAID), me(2, b"", last=True)],
    "in another order": lambda sign, me: [sign(0, BEGINS), sign(2, SAID), sign(1, b"", last=True)],
    "said twice": lambda sign, me: [sign(0, BEGINS), sign(1, SAID), sign(1, SAID), sign(2, b"", last=True)],
    "without its end": lambda sign, me: [sign(0, BEGINS), sign(1, SAID)],
    "with another text": lambda sign, me: [
        sign(0, BEGINS),
        sign(1, SAID).replace(b'"x"', b'"y"'),
        sign(2, b"", last=True),
    ],
    "ended early": lambda sign, me: [sign(0, BEGINS), sign(1, SAID)[:4] + b"\x01" + sign(1, SAID)[5:]],
    "too long": lambda sign, me: [sign(0, BEGINS), (2**30).to_bytes(4) + sign(1, SAID)[4:]],
}


@pytest.mark.parametrize("how", FORGED)
def test_an_answer_that_is_not_all_of_birchs_words_is_no_answer(talks, how):
    connection = talks.two.larch.connection.id
    stranger = new_key()

    def parts(sign):
        nonce = talks.post.asked[-1][0][NONCE]
        mine = lambda number, body, last=False: seal(stranger, connection, nonce, number, body, last=last)  # noqa: E731
        return FORGED[how](sign, mine)

    talks.post.makes = parts
    if how == "another key":  # not even its beginning is taken
        status, told = talks.ask()
        assert (status, json.loads(told)["code"]) == (424, "away")
    else:
        with pytest.raises(NotThereError):
            talks.ask()
    assert talks.post.closed


def test_an_answer_to_another_question_is_no_answer(talks):
    earlier = list[bytes]()
    makes = talks.post.makes
    talks.post.makes = lambda sign: earlier.extend(makes(sign)) or earlier
    assert talks.ask() == (200, SAID)
    talks.post.makes = lambda sign: earlier  # what was heard once is played again
    assert talks.ask()[0] == 424


@pytest.mark.parametrize("signs", ["nobody", "a stranger"])
def test_a_no_that_birch_did_not_sign_closes_nothing(talks, signs, monkeypatch):
    connection = talks.two.larch.connection.id
    body = b'{"error": "Chats are not open from there"}'

    def forges(address, door, headers, _body, _wanted):
        signed = {} if signs == "nobody" else sign_answer(new_key(), connection, door, headers[NONCE], 403, body)
        return Opened(403, signed.get(SIGNATURE, ""), lambda size: body[:size], lambda most: body[:most], lambda: None)

    with monkeypatch.context() as between:
        between.setattr(talks.post, "open", forges)
        assert json.loads(talks.ask()[1])["code"] == "away"
    assert talks.ask() == (200, SAID)


def test_a_request_counts_once_and_only_from_larch(talks):
    two, birch = talks.two, talks.two.birch.between.chats  # noqa: F811
    talks.ask()
    headers, body = talks.post.asked[-1]
    assert birch.knock(headers, body).status == 401, "the same once more"
    connection, larch = headers[CONNECTION], talks.post.key(two.larch)

    def signed(key, door="chat", at=None, signs=body):
        asked = sign_request(key, connection, door, signs, two.clock.now if at is None else at)
        return {name.lower(): value for name, value in asked.headers.items()}

    refused = {
        "a stranger's key": birch.knock(signed(new_key()), body),
        "birch's own key": birch.knock(signed(talks.post.key(two.birch)), body),
        "for another door": birch.knock(signed(larch, "message"), body),
        "another text": birch.knock(signed(larch, signs=b"{}"), body),
        "an hour ago": birch.knock(signed(larch, at=two.clock.now - 3600), body),
        "a new nonce": birch.knock({**headers, NONCE: "n" * 32}, body),
    }
    assert {how: answer.status for how, answer in refused.items()} == dict.fromkeys(refused, 401) | {"an hour ago": 409}
    assert isinstance(birch.knock(signed(larch), body), Errand), "the test signs as larch does"


def test_switched_off_there_the_next_request_is_refused_and_an_open_one_no_longer_stands(talks):
    birch = talks.two.birch.between.chats
    held = list[Errand]()
    knock = birch.knock
    birch.knock = lambda headers, body: held.append(knock(headers, body)) or held[-1]
    assert talks.ask()[0] == 200
    assert held[-1].stands()
    [seen] = invoke(talks.two.birch, "workspaces").connections
    invoke(talks.two.birch, "workspace-chats-let", connection=seen.id, shown=seen.shown, on=False)
    assert not held[-1].stands()
    assert json.loads(talks.ask()[1])["code"] == "chats-closed"
    assert talks.says()[1] == "chats-closed", "and nothing is kept for a closed door"
    assert talks.chats.kept(talks.two.larch.connection.id, talks.pip).messages == []


def test_a_cut_connection_ends_the_chats_too(talks):
    birch, connection = talks.two.birch, talks.two.birch.connection.id
    invoke(birch, "workspace-cut", connection=connection)
    assert not birch.between.chats.has()
    headers, body = sign_request(new_key(), connection, "chat", b"{}", talks.two.clock.now).headers, b"{}"
    assert birch.between.chats.knock({name.lower(): value for name, value in headers.items()}, body).status == 401


def test_a_message_waits_and_goes_once_in_its_order(talks):
    two, connection = talks.two, talks.two.larch.connection  # noqa: F811
    opens, talks.post.open = talks.post.open, lambda *_: (_ for _ in ()).throw(NotThereError())
    assert [talks.says("one", "First"), talks.says("two", "Second"), talks.says("one", "First")] == [(424, "kept")] * 3
    assert [each.text for each in talks.chats.kept(connection.id, talks.pip).messages] == ["First", "Second"]
    talks.post.open = opens
    talks.post.makes = lambda sign: [sign(0, BEGINS), sign(1, b"{}"), sign(2, b"", last=True)]
    talks.chats.deliver(connection)
    talks.chats.deliver(connection)
    went = [json.loads(json.loads(body)["body"]) for _, body in talks.post.asked]
    assert [each.get("message", "answered") for each in went] == ["First", "Second", "answered"]
    assert went[-1]["request_id"] == "one"
    assert talks.chats.kept(connection.id, talks.pip).messages == []
    assert two.larch.connection.state == "joined"


PRESSES = {
    "taken back": lambda side, connection, last: invoke(
        side, "kept-message-drop", connection=connection, request_id=last
    ),
    "switched off here": lambda side, connection, last: invoke(
        side, "workspace-chats-show", connection=connection, on=False
    ),
}


@pytest.mark.parametrize("how", PRESSES)
@pytest.mark.parametrize("texts", [["First"], ["First", "Second"]])
def test_a_press_while_the_first_one_goes_over_counts_for_what_comes_after_it(talks, how, texts):
    larch, connection = talks.two.larch, talks.two.larch.connection
    opens, talks.post.open = talks.post.open, lambda *_: (_ for _ in ()).throw(NotThereError())
    for text in texts:
        talks.says(text, text)
    talks.post.makes = lambda sign: [sign(0, BEGINS), sign(1, b"{}"), sign(2, b"", last=True)]

    def slow(*request):
        came = opens(*request)
        if len(talks.post.asked) == 1:  # birch has the first one
            PRESSES[how](larch, connection.id, texts[-1])
        return came

    talks.post.open = slow
    talks.chats.deliver(connection)
    went = [json.loads(json.loads(body)["body"]).get("message", "answered") for _, body in talks.post.asked]
    # The first one is still wanted only where the second one was taken back.
    assert went == (["First", "answered"] if (how, len(texts)) == ("taken back", 2) else ["First"])
    assert larch.between.store.kept(connection.id) == []


def test_an_answer_that_does_not_begin_is_not_waited_for_without_end(talks, monkeypatch):
    talks.post.makes = lambda sign: [sign(number, b"") for number in range(50)]
    monkeypatch.setattr(_between_chats, "SHORT", 0.0)
    assert json.loads(talks.ask()[1])["code"] == "away"
    assert (talks.post.reads, talks.post.closed) == (1, 1)


def test_switched_off_here_nobody_waits_for_the_beginning_of_an_answer(talks, monkeypatch):
    larch = talks.two.larch
    opens = talks.post.open

    def pressed(*request):
        came = opens(*request)
        invoke(larch, "workspace-chats-show", connection=larch.connection.id, on=False)
        return came

    talks.post.open = pressed
    talks.post.makes = lambda sign: [sign(number, b"") for number in range(50)]
    monkeypatch.setattr(_between_chats, "LOOKS", 0.0)
    assert talks.says() == (400, "chats-closed")
    assert (talks.post.reads, talks.post.closed) == (1, 1)
    assert larch.between.store.kept(larch.connection.id) == [], "and nothing waits for a door that was shut"


def test_what_a_workspace_says_of_a_heinzel_that_lives_here_moves_nobody(talks):
    larch, helmi = talks.two.larch, talks.two.larch.heinzel("Helmi")
    one = larch.connection
    pip = one.people[0]
    larch.between.store.people(one.id, [pip, pip.model_copy(update={"id": helmi})], talks.two.clock())
    assert [each.id for each in larch.between.neighbours()] == [talks.pip]
    body = json.dumps({"session_id": helmi, "request_id": "one", "message": "Hello"}).encode()
    asked = len(talks.post.asked)
    came = talks.chats.ask(one.id, helmi, "POST", "heinzel/chat", {}, body)
    assert json.loads(b"".join(came.parts))["code"] == "only-there"
    with larch.user.local("cli"):
        larch.sessions.retire(helmi, "retire-one")
    assert [each.id for each in larch.between.neighbours()] == [talks.pip], "nor of one that lived here"
    assert (len(talks.post.asked), larch.between.store.kept(one.id)) == (asked, [])


def test_a_heinzel_stays_with_the_workspace_that_named_it_first(talks):
    store, one = talks.two.larch.between.store, talks.two.larch.connection
    other, about = f"ws-{'9' * 32}", {"name": "oak", "address": "https://oak.example.ts.net", "folder": "oak"}
    store.add(other, "joined", **about, shares="everything", made=1.0, until=0.0, peer_key="k")  # the older one
    store.set_chats(other, there=True)
    store.people(other, one.people, talks.two.clock())
    [seen] = talks.two.larch.between.neighbours()
    assert (seen.id, seen.connection) == (talks.pip, one.id)
    body = json.dumps({"session_id": talks.pip, "request_id": "one", "message": "Hello"}).encode()
    came = talks.chats.ask(other, talks.pip, "POST", "heinzel/chat", {}, body)
    assert json.loads(b"".join(came.parts))["code"] == "only-there"
    assert store.kept(other) == []


def _bytes_of(store) -> bytes:
    return b"".join(each.read_bytes() for each in store.folder.glob("between.db*"))


def test_what_waited_and_may_not_go_is_gone_from_the_disk_too(talks):
    larch = talks.two.larch.between
    for end in (
        lambda: larch.show_chats(talks.two.larch.connection.id, on=False),
        lambda: larch.cut(talks.two.larch.connection.id),
    ):
        larch.show_chats(talks.two.larch.connection.id, on=True)
        talks.two.off(talks.two.birch)
        talks.post.makes = lambda sign: []
        assert talks.says(text="The-key-lies-under-the-stone " * 300) == (424, "kept")
        assert b"under-the-stone" in _bytes_of(larch.store)
        end()
        assert b"under-the-stone" not in _bytes_of(larch.store)


def test_cut_over_there_what_waited_for_it_never_goes(talks):
    talks.post.makes = lambda sign: []
    assert talks.says() == (424, "kept")
    talks.two.birch.between.cut(talks.two.birch.connection.id)
    assert talks.two.larch.connection.state == "ended"
    assert talks.two.larch.between.store.kept(talks.two.larch.connection.id) == []


@pytest.mark.parametrize("status", [204, 205, 302, 401, 403])
def test_a_word_about_signing_in_or_another_place_is_none_that_birch_can_say(talks, status):
    begins = json.dumps({"status": status, "media": "application/json"}).encode()
    talks.post.makes = lambda sign: [sign(0, begins), sign(1, SAID), sign(2, b"", last=True)]
    told, said = talks.ask()
    assert (told, json.loads(said)["code"]) == (502, "only-there")
    assert talks.post.closed


def test_an_answer_that_is_shown_whole_has_to_come_in_time(talks, monkeypatch):
    monkeypatch.setattr(_between_chats, "SHORT", 0.0)
    came = [BEGINS, SAID]
    talks.post.makes = lambda sign: [
        *(sign(number, part) for number, part in enumerate(came)),
        *(sign(number, b"") for number in range(2, 50)),
        sign(50, b"", last=True),
    ]
    talks.chats._first = lambda to, opened, nonce, within: (talks.chats._part(to, opened, nonce, 0)[0], False, 1)
    with pytest.raises(NotThereError):
        talks.ask()
    came[0] = b'{"status": 200, "media": "text/event-stream"}'
    assert talks.ask() == (200, SAID), "a long answer may take its time"


def test_what_waited_two_weeks_is_told_and_never_goes(talks):
    connection = talks.two.larch.connection
    opens, talks.post.open = talks.post.open, lambda *_: (_ for _ in ()).throw(NotThereError())
    talks.says()
    talks.post.open = opens
    talks.two.clock.later(15 * 86_400)
    talks.chats.deliver(connection)
    assert talks.post.asked == []
    [told] = talks.chats.kept(connection.id, talks.pip).messages
    assert "14 days" in told.why


def test_another_heinzel_or_one_that_left_is_not_asked_for(talks):
    other = talks.two.birch.heinzel("Nele")
    status, told = talks.ask(session_id=other)
    assert (status, json.loads(told)["code"]) == (400, "only-there")
    assert talks.post.asked == [], "larch does not even ask"
    connection = talks.two.larch.connection.id
    gone = "hz-" + "0" * 26
    came = talks.chats.ask(connection, gone, "GET", "heinzel/session", {"session_id": gone}, b"")
    assert (came.status, json.loads(b"".join(came.parts))["code"]) == (400, "only-there")


# The press ------------------------------------------------------------------------------------------------------------

WAYS = [
    ("cli", "hz-local", "person"),
    ("mcp-stdio", "hz-local", "person"),
    ("mcp-http", "hz-mcp", "person"),
    ("self-chat", "hz-local", "person"),
    ("daemon", "hz-local", "person"),
    ("web-device", AUDIENCE, "person"),
    ("web-session", "hz-web", "local-agent"),
]


@pytest.mark.parametrize(("way", "audience", "caller"), WAYS)
def test_no_heinzel_no_program_and_no_chat_from_elsewhere_can_press_the_switch(talks, way, audience, caller):
    side = talks.two.larch
    [seen] = invoke(side, "workspaces").connections
    from heinzel.kernel._lets import OperationLet

    lets = {let.name: let for record, let in side.kernel.lets(OperationLet) if record.qualname == "heinzel"}
    presses = {
        "workspace-chats-let": {"connection": seen.id, "shown": seen.shown, "on": True},
        "workspace-chats-show": {"connection": seen.id, "on": False},
        "kept-message-drop": {"connection": seen.id, "request_id": "one"},
        "workspace-rename": {"name": "mine"},
    }
    identity = CallIdentity(side.user.owner(), way, "someone", audience, ALL)
    for name, arguments in presses.items():
        assert lets[name].agents == "never"
        assert set(lets[name].heads) == {"web"}, name
        with side.user.using(identity), calling(Caller(caller, way, attended=True)), pytest.raises(HeinzelError):
            side.kernel.invoke(lets[name], **arguments)
    [now] = invoke(side, "workspaces").connections
    assert (now.lets_chats, now.chats) == (False, "open")


def test_a_press_for_something_else_than_was_shown_opens_nothing(talks):
    side = talks.two.larch
    [seen] = invoke(side, "workspaces").connections
    with pytest.raises(HeinzelError):
        invoke(side, "workspace-chats-let", connection=seen.id, shown="0" * 32, on=True)
    assert invoke(side, "workspaces").connections[0].lets_chats is False


def test_chats_open_only_where_everything_is_shared(two):  # noqa: F811
    two.connect("handed-over", "handed-over")
    [seen] = invoke(two.birch, "workspaces").connections
    with pytest.raises(HeinzelError, match="share everything"):
        invoke(two.birch, "workspace-chats-let", connection=seen.id, shown=seen.shown, on=True)
    assert not two.birch.between.chats.has()


# The short list -------------------------------------------------------------------------------------------------------

REACHED = {
    "GET heinzel/session",
    "GET heinzel/tool-activity",
    "GET heinzel/input-snapshot-history",
    "GET heinzel/chat-turn-state",
    "GET heinzel/chat-turn-steps",
    "GET heinzel/files",
    "GET heinzel/file-view",
    "GET heinzel/made-file",
    "GET heinzel/artifacts",
    "GET heinzel/artifact-value",
    "GET heinzel/changes",
    "GET heinzel/answer-done",
    "GET heinzel/jobs",
    "GET heinzel/workflow",
    "GET heinzel/data-rights",
    "GET heinzel/web-searches",
    "GET heinzel/level",
    "GET system/runner/chat/heinzel-actions",
    "POST heinzel/chat",
    "POST heinzel/answer-chat",
    "POST stream/heinzel/answer-chat",
    "POST heinzel/stop-chat-turn",
    "POST heinzel/abandon-chat-turn",
    "POST heinzel/answer-data-question",
    "POST heinzel/answer-web-search",
    "POST heinzel/answer-ask",
    "POST system/runner/chat/confirm",
    "POST system/runner/chat/decline",
    "POST system/runner/chat/recover",
}


def test_of_all_that_hz_can_do_only_the_chat_is_reached():
    pip = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV"
    paths = {path.removeprefix("/") for path in json.loads((REPO / "web" / "openapi.json").read_text())["paths"]}
    assert len(paths) > 300, "every operation of the API"
    reached = set[str]()
    for path in paths | {f"stream/{path}" for path in paths}:
        about = {"session_id": pip, "durable_session": pip}
        for name in about:
            said, body = {name: pip}, json.dumps({name: pip, "answer": "once"}).encode()
            if refusal(pip, "GET", path, said, b"") is None:
                reached.add(f"GET {path}")
            for each in (body, json.dumps({name: pip}).encode(), json.dumps({name: pip, "yes": False}).encode()):
                if refusal(pip, "POST", path, {}, each) is None:
                    reached.add(f"POST {path}")
        if refusal(pip, "POST", path, {"session": "c", "action": "a", "seen": "s"}, b"") is None or (
            refusal(pip, "POST", path, {"session": "c", "action": "a"}, b"") is None
        ):
            reached.add(f"POST {path}")
    assert reached == REACHED


@pytest.mark.parametrize(
    ("method", "path", "query", "body"),
    [
        ("GET", "heinzel/session", {}, {}),
        ("GET", "heinzel/session", {"session_id": "PIP", "whose": "x"}, {}),
        ("DELETE", "heinzel/session", {"session_id": "PIP"}, {}),
        ("GET", "heinzel/answer-done", {"session_id": "OTHER", "turn_id": "t"}, {}),
        ("GET", "heinzel/answer-context", {"session_id": "PIP", "turn_id": "t"}, {}),
        ("GET", "heinzel/../system/config/show", {"session_id": "PIP"}, {}),
        ("GET", "/heinzel/session", {"session_id": "PIP"}, {}),
        ("GET", "heinzel/workflow", {"session_id": "OTHER"}, {}),
        ("GET", "heinzel/workflow", {"session_id": "PIP", "file": "anything"}, {}),
        ("POST", "heinzel/workflow", {}, {"session_id": "PIP"}),
        ("POST", "heinzel/chat", {"session_id": "PIP"}, {"session_id": "PIP"}),
        ("POST", "heinzel/chat", {}, {"session_id": "PIP", "attachment_ids": ["file"]}),
        ("POST", "heinzel/chat", {}, {"session_id": "OTHER", "message": "Hi"}),
        ("POST", "heinzel/answer-data-question", {}, {"session_id": "PIP", "question": "q", "answer": "always"}),
        ("POST", "heinzel/answer-data-question", {}, {"session_id": "PIP", "question": "q", "answer": "hour"}),
        ("POST", "heinzel/answer-ask", {}, {"session_id": "PIP", "ask_id": "a", "digest": "d", "yes": True}),
        ("POST", "heinzel/answer-ask", {}, {"session_id": "PIP", "ask_id": "a", "digest": "d", "yes": 0}),
        ("POST", "heinzel/answer-ask", {}, {"session_id": "PIP", "ask_id": "a", "digest": "d"}),
        ("POST", "system/runner/chat/confirm", {"session": "c", "action": "a"}, {}),
        ("POST", "system/runner/chat/confirm", {"session": "c", "action": "other", "seen": "s"}, {}),
        ("POST", "system/runner/chat/confirm", {"session": "c", "action": "a", "seen": "s", "always": "1"}, {}),
    ],
)
def test_nothing_slips_through_beside_an_allowed_name(method, path, query, body):
    names = {"PIP": "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV", "OTHER": "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW"}
    here = Here(cards=lambda _: {"c/a": "tracker"})
    said = {name: names.get(value, value) for name, value in query.items()}
    sent = json.dumps({name: names.get(str(value), value) for name, value in body.items()}).encode() if body else b""
    assert refusal(names["PIP"], method, path, said, sent, here) is not None


def test_a_card_of_hz_itself_is_pressed_where_the_heinzel_lives(two):  # noqa: F811
    pip, press = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV", {"session": "c", "action": "a"}

    def why(what: str, module: str) -> str | None:
        here = Here(cards=lambda _: {"c/a": module})
        seen = {"seen": "s"} if what == "confirm" else {}
        return refusal(pip, "POST", f"system/runner/chat/{what}", press | seen, b"", here)

    hz = {record.qualname for record in two.birch.kernel.modules if record.origin.builtin}
    assert {module.partition(".")[0] for module in hz} == PARTS_OF_HZ | {"mail", "tracker"}, "decide about a new one"
    for module in hz | {""}:
        assert (why("confirm", module) is None) == (module in FOR_ONCE), module
        assert why("decline", module) is None, "a no can come from anywhere"
    assert [stays(module) for module in ("google", "mcp:library")] == [False, False]


def test_the_page_offers_a_yes_for_the_same_cards():
    page = (REPO / "web" / "src" / "api" / "there.ts").read_text(encoding="utf-8")
    lists = re.findall(r"const (?:FOR_ONCE|PARTS_OF_HZ) = \[(.*?)\];", page, re.DOTALL)
    assert [set(re.findall(r'"([^"]+)"', each)) for each in lists] == [FOR_ONCE, PARTS_OF_HZ]
