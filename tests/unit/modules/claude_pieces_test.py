"""The words of Claude Code's answer show while they are written; only the closed result at the end is an answer."""

import asyncio
import json
import sys
from pathlib import Path

import pytest
from pydantic_ai.exceptions import OutputRetriesExceeded

from heinzel import CurrentUser
from heinzel.kernel._claude_code import (
    CONTRACT_OPTIONS,
    SubscriptionDeniedError,
    command_flags,
    structured_result,
)
from heinzel.modules.heinzel import _claude_pieces
from heinzel.modules.heinzel._claude_pieces import (
    ReplyPieces,
    offers_pieces,
    pieces_flags,
    remember_offer,
    words,
)
from heinzel.modules.heinzel._claude_verifier import ClaudeVerifier
from heinzel.modules.heinzel._engine import LONGEST_ANSWER, build_agent
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._turn_stop import ask_to_stop
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.modules.system.runner._process import Outcome
from heinzel.modules.system.runner._snapshot import RunnerSnapshotService
from heinzel.services.core._claude_wire import MAX_STREAM
from tests.unit.modules.claude_subscription_model_test import FixtureVerifier, admission, fake_cli, fixture_model
from tests.unit.modules.reply_stream_test import Events
from tests.unit.modules.user_chat_test import FixtureConfig, setup_chat

pytestmark = pytest.mark.unit

HELP = " ".join([*CONTRACT_OPTIONS, "--verbose", "--include-partial-messages"])
OUTPUTS = frozenset({"final_result"})
SKY = "It is blue, for the air scatters blue light most."


@pytest.fixture(autouse=True)
def nothing_known(monkeypatch):
    monkeypatch.setattr(_claude_pieces, "_known", {})


def in_words(text):
    return {"kind": "text", "name": None, "arguments": None, "text": text}


def event(**inner):
    return json.dumps({"type": "stream_event", "event": inner}) + "\n"


def written(wire, *, name="StructuredOutput", size=7):
    """The events with which Claude Code writes one form, in pieces of `size` characters."""
    raw = wire if isinstance(wire, str) else json.dumps(wire)
    return [
        event(type="message_start"),
        event(type="content_block_start", index=0, content_block={"type": "tool_use", "name": name}),
        *(
            event(type="content_block_delta", index=0, delta={"partial_json": raw[at : at + size]})
            for at in range(0, len(raw), size)
        ),
        event(type="content_block_stop", index=0),
    ]


def result(wire, **more):
    fields = {"type": "result", "subtype": "success", "is_error": False, "structured_output": wire}
    return json.dumps(fields | more) + "\n"


def heard(*lines):
    events = Events()
    pieces = ReplyPieces(events)
    pieces.begins(OUTPUTS)
    for line in lines:
        pieces.hear(line)
    return events, pieces


# The flags ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("model", [None, "haiku", "sonnet", "opus"])
def test_the_flags_differ_from_every_other_request_in_one_alone(model):
    whole, pieces = command_flags(model), pieces_flags(model)
    at = whole.index("--output-format") + 1
    assert pieces[at : at + 3] == ("stream-json", "--verbose", "--include-partial-messages")
    assert (*pieces[: at + 2], *pieces[at + 3 :]) == whole


def test_an_hz_that_holds_the_older_flags_asks_for_the_events_too(monkeypatch):
    """It has replaced its files while it runs, and what it loaded before asks for one result."""
    monkeypatch.setattr(_claude_pieces, "command_flags", lambda _: ("-p", "--output-format", "json", "--safe-mode"))
    form = ("stream-json", "--verbose", "--include-partial-messages")
    assert pieces_flags(None) == ("-p", "--output-format", *form, "--safe-mode")


@pytest.mark.parametrize("option", ["--tools", "--allowed-tools", "--setting-sources"])
def test_no_tool_and_no_settings_are_open(option):
    flags = pieces_flags("sonnet")
    assert flags.count(option) == 1
    assert flags[flags.index(option) + 1] == ""
    assert {"--safe-mode", "--restricted", "--strict-mcp-config", "--no-session-persistence"} <= set(flags)
    assert "--mcp-config" not in flags


def test_the_host_admits_these_two_sets_of_flags_and_no_other(tmp_path):
    policy = admission(model="sonnet")
    verifier = ClaudeVerifier(lambda: True, tmp_path, "digest", policy)

    def admits(flags):
        return verifier.verify(tmp_path, "digest", "2.1.332", flags, policy)

    assert admits(command_flags("sonnet"))
    assert admits(pieces_flags("sonnet"))
    for other in (pieces_flags("opus"), (*pieces_flags("sonnet"), "--tools", "Bash"), pieces_flags("sonnet")[:-2]):
        assert not admits(other)


@pytest.mark.parametrize(
    ("helps", "offers"),
    [
        ("  --verbose    Say more\n  --include-partial-messages    Include chunks", True),
        ("  --verbose    Say more, see --include-partial-messages", False),  # named in a description alone
        ("  --verbose    Say more\n  --include-partial-messages-too    Another one", False),
        ("", False),
    ],
)
def test_a_program_offers_it_when_its_help_defines_the_options(helps, offers):
    assert offers_pieces(Path("/claude"), "digest") is None
    remember_offer(Path("/claude"), "digest", helps)
    assert offers_pieces(Path("/claude"), "digest") is offers
    assert offers_pieces(Path("/claude"), "another") is None


# The words ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("form", "shown"),
    [
        ("", ""),
        ('{"kind": "te', ""),
        ('{"kind": "text", "name": null, "arguments": null, "text": "It is bl', "It is bl"),
        ('{"kind": "text", "text": "One\\nand \\"two\\" \\', 'One\nand "two" '),
        ('{"kind": "text", "text": "\\ud83c\\udf3b and \\ud83c', "\N{SUNFLOWER} and "),
        ('{"kind": "text", "text": "{\\"report\\": \\"Hell', ""),  # the output written out, which hz reads as such
        ('{"kind": "tool", "name": "final_result", "arguments": {"report": "Done, an', "Done, an"),
        ('{"kind": "tool", "name": null, "arguments": {"report": "Done, an', "Done, an"),
        ('{"kind": "tool", "name": null, "arguments": {"report": "Done', ""),  # one word waits for what may follow
        ('{"kind": "tool", "name": "final_result", "arguments": {"report": "Done", "summary": "All', "All"),
        ('{"kind": "tool", "name": "use_tool", "arguments": {"report": "not for people', ""),
        ('{"kind": "tool", "arguments": {"question": "Which flat did the bank refuse', ""),  # whose it is comes later
        ('{"kind": "tool", "name": "final', ""),
        ('{"kind": "tool", "name": "final_result", "arguments": "report', ""),
        ("[1, 2", ""),
        ("no form", ""),
    ],
)
def test_what_a_person_would_read_of_an_answer_so_far(form, shown):
    assert words(form, OUTPUTS) == shown


def test_the_words_grow_on_the_screen():
    events, pieces = heard(*written(in_words(SKY)))
    assert len(events) > 3
    assert not any(data.get("replace") for _, data in events)
    assert events.text() == pieces.text == SKY


def test_a_form_claude_code_sends_back_leaves_the_screen_when_the_next_one_begins():
    first, second = written(in_words("A first try")), written(in_words(SKY))
    events, _ = heard(*first, *second)
    assert ("text", {"text": "", "replace": True}) in events
    assert events.text() == SKY


def several(*wires):
    """One answer in which the model calls the form once for each of `wires`."""
    blocks = [each for n, wire in enumerate(wires) for each in written(wire)[1:]]
    at = -1
    for n, line in enumerate(blocks):
        at += "content_block_start" in line
        blocks[n] = line.replace('"index": 0', f'"index": {at}')
    return [event(type="message_start"), *blocks]


PAUSE = {"kind": "tool", "name": "pause", "arguments": {"name": "a"}, "text": None}


def test_words_beside_an_action_are_neither_shown_nor_kept():
    """They were written before the action was done; hz drops them, so a Stop must not keep them either."""
    events, pieces = heard(*several(PAUSE, in_words(SKY))[:-1])
    assert (events.text(), pieces.text) == ("", "")
    events, pieces = heard(*several(in_words(SKY), PAUSE)[:-1])
    assert (events.text(), pieces.text) == ("", "")
    events, _ = heard(*several(PAUSE), *written(in_words(SKY)))  # the next answer is one of its own
    assert events.text() == SKY


@pytest.mark.parametrize(
    "lines",
    [
        written(in_words("Not the answer"), name="run_command"),
        ["no json\n", "[]\n", '{"type":"stream_event"}\n', '{"type":"stream_event","event":[]}\n'],
        [event(type="content_block_delta", index=0, delta={"partial_json": json.dumps(in_words("No form began"))})],
        [json.dumps({"type": "user", "message": written(in_words("Quoted by a stranger"))}) + "\n"],
    ],
)
def test_nothing_else_the_program_prints_is_shown(lines):
    events, pieces = heard(*lines)
    assert events == []
    assert pieces.text == ""


def test_a_piece_that_ends_in_the_middle_of_a_sign_waits_for_the_rest():
    form = json.dumps(in_words("A \N{SUNFLOWER} for you"), ensure_ascii=False)
    first, rest = form.split("\N{SUNFLOWER}")
    begins, *_ = written(in_words(""))[:2], None
    pieces = [
        event(type="content_block_delta", index=0, delta={"partial_json": piece})
        for piece in (f"{first}\ud83c", f"\udf3b{rest[:4]}", rest[4:])
    ]
    events, _ = heard(*begins, pieces[0])
    assert events.text() == "A "
    events, _ = heard(*begins, *pieces)
    assert events.text() == "A \N{SUNFLOWER} for you"


def test_a_line_nested_without_end_is_passed_over():
    events, _ = heard('{"type":"stream_event","event":' + "[" * 200_000, *written(in_words(SKY)))
    assert events.text() == SKY


def test_only_an_answer_that_was_cut_off_may_be_kept():
    events, pieces = heard(*written(in_words(SKY))[:14])
    assert SKY.startswith(pieces.text)
    assert pieces.text
    pieces.ends(refused=False)
    assert pieces.text == ""
    assert events.text()  # it stands until the message of the turn takes its place
    pieces.ends(refused=True)
    assert events.text() == ""
    pieces.hear(written(in_words("Too late"))[2])
    assert events.text() == ""


# The answer -----------------------------------------------------------------------------------------------------------


def test_the_answer_is_the_one_result_among_the_events():
    lines = "".join([*written(in_words(SKY)), result(in_words("The closed one\u2028in two lines"))])
    assert structured_result(Outcome(0, lines, "")).text == "The closed one\u2028in two lines"
    with pytest.raises(SubscriptionDeniedError):
        structured_result(Outcome(0, lines, "", truncated=True))


@pytest.mark.parametrize("lines", [[], [result(in_words("one")), result(in_words("two"))]])
def test_no_result_or_two_are_no_answer(lines):
    with pytest.raises(SubscriptionDeniedError):
        structured_result(Outcome(0, "".join([*written(in_words("x")), *lines]), ""))


def run(tmp_path, answers, *, helps=HELP, watched=True):
    """One turn with these answers of Claude Code, each as the lines it prints; what it said and what was shown."""
    policy, asked, events = admission(max_requests=6, max_output_bytes=128 * 1024), [], Events()

    def execute(command, *, on_line=None, env=None, limit=None, **_more):
        if command[-1] == "--version":
            return Outcome(0, "2.1.332 (Claude Code)\n", "")
        if command[-1] == "--help":
            return Outcome(0, helps, "")
        lines = answers[min(len(asked), len(answers) - 1)]
        asked.append((tuple(command[1:-2]), env, limit, events.text()))  # the last two are hz's own words
        for line in lines if on_line else ():
            on_line(line)
        return Outcome(0, "".join(lines), "")

    model = fixture_model(fake_cli(tmp_path), policy, FixtureVerifier(), lambda: policy, execute=execute)
    pieces = ReplyPieces(events, model.show_to)
    agent = build_agent(model, "Be brief.")
    try:
        said = asyncio.run(agent.run("private", deps=None, capabilities=[pieces] if watched else [])).output.report
    except (OutputRetriesExceeded, SubscriptionDeniedError) as error:
        said = type(error)
    return said, events, asked, pieces


def test_a_watched_turn_shows_the_words_and_answers_with_the_result(tmp_path):
    said, events, [(flags, env, limit, _)], _ = run(tmp_path, [[*written(in_words(SKY)), result(in_words(SKY))]])
    assert said == events.text() == SKY
    assert len(events) > 3
    assert flags == pieces_flags(None)
    assert env["CLAUDE_CODE_ENABLE_FINE_GRAINED_TOOL_STREAMING"] == "1"
    assert limit == _claude_pieces.MAX_PIECES


def test_a_turn_nobody_watches_is_not_asked_for_the_events(tmp_path):
    said, events, [(flags, env, limit, _)], _ = run(tmp_path, [[result(in_words(SKY))]], watched=False)
    assert (said, events) == (SKY, [])
    assert flags == command_flags(None)
    assert "CLAUDE_CODE_ENABLE_FINE_GRAINED_TOOL_STREAMING" not in env
    assert limit == MAX_STREAM


def test_a_program_without_the_options_answers_whole(tmp_path):
    said, events, [(flags, _, _, _)], _ = run(tmp_path, [[result(in_words(SKY))]], helps=" ".join(CONTRACT_OPTIONS))
    assert (said, events) == (SKY, [])
    assert flags == command_flags(None)


def test_the_result_counts_and_not_the_words_before_it(tmp_path):
    said, *_ = run(tmp_path, [[*written(in_words("Something else")), result(in_words(SKY))]])
    assert said == SKY


def test_an_answer_hz_refuses_is_gone_before_the_next_request(tmp_path):
    long = in_words("x" * (LONGEST_ANSWER + 1))  # more than the person can be given
    said, events, asked, pieces = run(
        tmp_path, [[*written(long, size=999), result(long)], [*written(in_words(SKY)), result(in_words(SKY))]]
    )
    assert said == events.text() == SKY
    assert [shown for *_, shown in asked] == ["", ""]
    assert pieces.text == ""


@pytest.mark.parametrize(
    "lines",
    [
        [*written(in_words(SKY))],  # it ended without a result
        [*written(in_words(SKY)), result(in_words(SKY), is_error=True)],
        [*written(in_words(SKY)), result(in_words(SKY), permission_denials=[{"tool_name": "Bash"}])],
        [*written(in_words(SKY)), result(in_words(SKY) | {"unexpected": 1})],
    ],
)
def test_an_answer_that_fails_the_check_leaves_the_screen_and_is_not_kept(tmp_path, lines):
    said, events, _, pieces = run(tmp_path, [lines])
    assert said is SubscriptionDeniedError
    assert len(events) > 3
    assert events.text() == pieces.text == ""


# The whole way --------------------------------------------------------------------------------------------------------


def chatting(tmp_path, lines, *, attended, stops=False):
    """A turn of the chat with a real process in the place of Claude Code; its reply, the screen and the journal."""
    printed = tmp_path / "printed"
    printed.write_text("".join(lines), encoding="utf-8")
    executable = tmp_path / "fake-claude"
    executable.write_text(
        f"""#!{sys.executable}
import json,sys,time
if sys.argv[1:] == ['auth','status','--json']:
 print(json.dumps({{'loggedIn':True,'authMethod':'claude.ai','apiProvider':'firstParty'}})); raise SystemExit
if sys.argv[1:] == ['--version']:
 print('2.1.332 (Claude Code)'); raise SystemExit
if sys.argv[1:] == ['--help']:
 print({HELP!r}); raise SystemExit
sys.stdin.read()
open({str(tmp_path / "flags")!r},'w').write(json.dumps(sys.argv[1:]))
for line in open({str(printed)!r}, encoding='utf-8'):
 if '--include-partial-messages' in sys.argv or '"type": "result"' in line:
  print(line, end='', flush=True)
time.sleep({30 if stops else 0})
""",
        encoding="utf-8",
    )
    executable.chmod(0o700)
    events, current = Events(), CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        chat = UserChatService(
            crud,
            current,
            RunnerSnapshotService(),
            load=lambda: FixtureConfig(executable),
        )
        chat.which = lambda _name: str(executable)

        def told(kind, data):
            if kind == "text":
                events(kind, data)
                if stops and SKY.startswith(events.text()) and len(events.text()) > len(SKY) // 2:
                    ask_to_stop(crud.repository, session, "hello", "web-session")

        chat._emitter = lambda: told
        reply = asyncio.run(
            chat.dispatch(
                session,
                "hello",
                lambda: chat._owner(session, "hello"),
                4,
                30,
                user_proposals=True,
                attended=attended,
                pace=chat.pace(),
            )
        )
        kept = SessionCrud.snapshot(crud, session).messages
    return reply.message.text, events, json.loads((tmp_path / "flags").read_text()), [m.text for m in kept]


def test_the_person_in_the_chat_reads_along_and_the_journal_keeps_the_final_message(tmp_path):
    lines = [*written(in_words(SKY)), result(in_words(SKY))]
    reply, events, flags, kept = chatting(tmp_path, lines, attended=True)
    assert reply == events.text() == SKY
    assert len(events) > 3
    assert tuple(flags)[: len(pieces_flags(None))] == pieces_flags(None)
    assert kept == ["Hello", SKY]


def test_a_turn_without_its_person_keeps_todays_way(tmp_path):
    lines = [*written(in_words(SKY)), result(in_words(SKY))]
    reply, events, flags, _ = chatting(tmp_path, lines, attended=False)
    assert (reply, events) == (SKY, [])
    assert "--include-partial-messages" not in flags


def test_the_chat_never_keeps_an_answer_that_was_refused(tmp_path):
    _, events, _, kept = chatting(tmp_path, written(in_words(SKY)), attended=True)  # it ends without a result
    assert events.text() == ""
    assert not any(SKY[:12] in text for text in kept)


def test_what_the_person_has_read_stays_when_they_stop_the_answer(tmp_path):
    cut = written(in_words(SKY))[:-4]
    reply, events, _, kept = chatting(tmp_path, cut, attended=True, stops=True)
    assert events.text()
    assert SKY.startswith(events.text())
    assert events.text() in reply
    assert kept[-1] == reply
