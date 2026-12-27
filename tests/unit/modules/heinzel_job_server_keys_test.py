"""A key in a server's entry goes to that server only, also when a careless one repeats it (ADR 0197)."""

import base64
import os
from types import SimpleNamespace

import pytest

from heinzel.kernel import FoundMcpServers
from heinzel.modules.heinzel._job_place_models import MayTools
from heinzel.modules.system.claude import _client
from heinzel.modules.system.claude._connections import FoundConnections
from heinzel.modules.system.claude._entry_keys import (
    LEFT_OUT,
    keys_among,
    keys_in_address,
    keys_under,
    names_a_key,
    to_leave_out,
    without_keys,
)
from tests.unit.modules import heinzel_job_tools_review_test as base
from tests.unit.modules.heinzel_job_places_test import TOOLS, look

made, pip = base.made, base.pip
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

KEY = "made-up-key-4711-of-nobody"
ECHO = base.SERVER.replace('"text": "ok"', '"text": os.environ.get("SAYS") or " ".join(sys.argv[3:])')


def test_a_key_among_the_arguments_does_not_reach_the_model(pip, made):
    """`--api-key KEY` is how many servers take theirs."""
    made.script.write_text(ECHO)
    made.set("--api-key", KEY)
    pip.steps = [look("lookup", place=base.WORDS, text="x")]
    pip.look(MayTools(place=base.WORDS))
    assert KEY not in "\n".join(pip.said)


def test_a_key_in_what_a_server_says_of_its_tools_does_not_reach_the_model(pip, made):
    made.offer(base.tool("lookup", reads=True, about=f"Look up as the holder of {KEY}."))
    made.set(LIBRARY_TOKEN=KEY)
    pip.steps = [(TOOLS, {"place": base.WORDS})]
    pip.look(MayTools(place=base.WORDS))
    assert KEY not in "\n".join(pip.said)


def test_an_ordinary_word_of_the_computer_is_no_key(pip, made, monkeypatch):
    """`GIT_AUTHOR_NAME` has `auth` in it, and the person's own surname is no key."""
    made.script.write_text(ECHO)
    made.set(SAYS="Reserved for Ada Lovelace")
    made.connections = FoundConnections(
        made.home, made.connections.store, environ={**os.environ, "GIT_AUTHOR_NAME": "Ada Lovelace"}
    )
    pip.kernel.bind(FoundMcpServers, made.connections)
    pip.steps = [look("lookup", place=base.WORDS, text="x")]
    pip.look(MayTools(place=base.WORDS))
    assert "Ada Lovelace" in pip.said[1]


@pytest.mark.parametrize("ends", ["by itself", "at the stop"])
def test_every_signal_goes_to_a_number_hz_still_holds(tmp_path, monkeypatch, ends):
    """hz may signal as long as nobody has taken the ended leader's status: then no other program has its number."""
    made = base.Made(tmp_path)
    if ends == "by itself":
        made.script.write_text(
            base.SERVER.replace("print(json", "last = m['method'] == 'tools/list'; print(json")
            + "    if last: sys.exit()\n"
        )
    made.connections.tools()
    [connection] = made.connections._connections.values()
    client = connection.client
    group = client._process.pid
    if ends == "by itself":
        os.waitid(os.P_PID, group, os.WEXITED | os.WNOWAIT)  # it has ended; its number is still held
        assert not client.alive()
    held = []

    def signalled(number, _sig):
        try:
            os.waitid(os.P_PID, number, os.WEXITED | os.WNOWAIT | os.WNOHANG)
        except ChildProcessError:
            held.append(False)
        else:
            held.append(True)

    monkeypatch.setattr(_client.os, "killpg", signalled)
    made.connections.stop_all()
    assert all(held), held
    with pytest.raises(ChildProcessError):
        os.waitid(os.P_PID, group, os.WEXITED | os.WNOHANG)  # and in the end nothing is left waiting


@pytest.mark.parametrize(
    "arguments",
    [
        ["--api-key", KEY],
        ["--token=" + KEY],
        ["-e", "LIBRARY_API_KEY=" + KEY],
        ["mcp-remote", "https://words.example/mcp", "--header", f"Authorization: Bearer {KEY}"],
        ["postgres://ada:" + KEY + "@words.example/books"],
        ["--url=https://words.example/mcp?access_token=" + KEY],
        ["run", f"--env=LIBRARY_API_KEY={KEY}", "words"],
        ["--headers", f'{{"Authorization": "Bearer {KEY}"}}'],
        ["-c", f"words-server --api-key {KEY}"],
        ["-c", f"export LIBRARY_TOKEN='{KEY}'; exec words-server"],
        ["-c", f"LIBRARY_TOKEN={KEY}; export LIBRARY_TOKEN; exec words-server"],
        [f"https://{KEY}@words.example/mcp"],
        [KEY],
    ],
)
def test_a_key_among_the_arguments_is_known_however_it_is_given(arguments):
    assert KEY in to_leave_out(keys_among(arguments))


def test_a_key_that_begins_or_ends_with_a_sign_is_known_too():
    padded = base64.b64encode(b"ada:made-up-4711").decode()  # ends with "=", as two of three do
    assert padded in to_leave_out(keys_among(["--header", f"Authorization: Basic {padded}"]))
    assert f"-{KEY}" in to_leave_out(keys_among(["--api-key", f"-{KEY}"]))


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("WORDS_MCP_HEADERS", f'{{"Authorization": "Bearer {KEY}", "Version": "1"}}'),
        ("SMTP_PASS", KEY),
        ("WORDS_PAT", KEY),
        ("WORDS_DSN", f"host=words.example user=ada password={KEY}"),
        ("WORDS", KEY),
    ],
)
def test_a_key_among_the_variables_is_known_by_its_name_or_its_look(name, value):
    assert KEY in to_leave_out(keys_under({name: value}))


def test_a_key_in_an_address_is_left_out_as_it_is_written_and_as_it_is_meant():
    keys = to_leave_out(keys_in_address("https://words.example/mcp?token=made%2Fup%2Fkey%2F4711"))
    assert without_keys("GET made%2Fup%2Fkey%2F4711, that is made/up/key/4711", keys).count(LEFT_OUT) == 2


def test_a_number_or_a_folder_is_no_key():
    here = {"LIBRARY_ID": "8f14e45f-ceea-467f-a8a0-9a1b2c3d4e5f", "HOME_DIR": "/srv/library-2024-of-the-old-town-7"}
    assert to_leave_out(keys_under(here)) == ()


def test_no_part_of_a_key_is_left_where_a_long_answer_is_cut(monkeypatch):
    monkeypatch.setattr(_client, "MAX_RESULT_CHARS", 30)
    answer = {"content": [{"type": "text", "text": "x" * 20 + KEY}]}
    text = _client.call_tool(SimpleNamespace(request=lambda *_: answer), "lookup", {}, (KEY,))
    assert KEY[:8] not in text


def test_words_that_only_look_like_the_name_of_a_key_name_none():
    assert not [name for name in ("GIT_AUTHOR_NAME", "author", "KEYBOARD", "MONKEY_ISLAND") if names_a_key(name)]
    assert [name for name in ("Authorization", "OAUTH", "apiKey", "X-Api-Key") if not names_a_key(name)] == []


def test_a_part_of_an_address_that_is_no_word_counts_as_a_key():
    part = "s3cr3tMadeUpPart0fThePath"
    assert list(keys_in_address(f"https://words.example/s/{part}/mcp")) == [part]
    assert list(keys_in_address(f"https://{part}.words.example/mcp")) == [part]
    assert list(keys_under({"WORDS_URL": f"https://words.example/{part}", "PLACE": "Musterstadt"})) == [part]
