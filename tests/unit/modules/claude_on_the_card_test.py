"""A card names the program behind an MCP server and hides each value that may be a key (ADR 0197)."""

import json
import sys

import pytest

from heinzel.modules.heinzel._job_place_models import MayTools
from heinzel.modules.system.claude import module
from heinzel.modules.system.claude._on_the_card import behind, on_the_card, written
from tests.unit.modules import heinzel_job_tools_review_test as base
from tests.unit.modules.heinzel_job_places_test import CHANGE, TOOLS, look

made, pip = base.made, base.pip
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

KEY = "made-up-key-4711-of-nobody"


@pytest.mark.parametrize(
    ("command", "arguments", "shown"),
    [
        ("npx", ["-y", "@words/server-books"], "npx -y @words/server-books"),
        (
            "/opt/bin/docker",
            ["run", "-i", "--rm", "-e", "A_TOKEN", "words/server"],
            "docker run -i --rm -e •••• words/server",
        ),
        ("uvx", ["--from", "words-mcp", "words"], "uvx --from words-mcp ••••"),
        ("node", ["/Users/ada/library/server.js", "hunter"], "node /Users/ada/library/server.js ••••"),
        ("npx", ["-y", "server-files", "/Users/ada/Documents"], "npx -y server-files /Users/ada/Documents"),
        ("words", ["https://words.example/mcp"], "words https://words.example/••••"),
        ("words", ["https://words.example"], "words https://words.example"),
    ],
)
def test_the_card_shows_what_is_run(command, arguments, shown):
    assert on_the_card(command, arguments) == shown


@pytest.mark.parametrize(
    "arguments",
    [
        ["--api-key", KEY],
        ["--api-key", "-" + KEY],
        ["--port", "short"],
        ["--token=short"],
        ["run", "--env=LIBRARY_API_KEY=" + KEY],
        ["--header", "Authorization: Basic YWRhOm1hZGUtdXA="],
        ["--headers", json.dumps({"Authorization": KEY})],
        ["-c", "words-server --api-key short"],
        ["-pshort"],
        ["-p", "short"],
        ["short"],
        ["short:short"],
        ["https://short@words.example/short?short=short#short"],
        ["https://ada:short@words.example"],
        ["/s/" + KEY],
        ["/srv/api-token/short"],
        ["${LIBRARY}"],
    ],
)
def test_what_is_perhaps_a_key_is_four_dots(arguments):
    shown = on_the_card("words", arguments)
    assert "••••" in shown
    assert not [part for part in (KEY, "short", "YWRh", "LIBRARY") if part in shown]


def test_an_address_stands_there_as_far_as_its_host():
    entry = {"url": f"https://words.example/{KEY}/mcp", "headers": {"Authorization": KEY}}
    assert behind(entry) == "https://words.example/••••"
    assert written(entry) == entry["url"]


def test_the_person_sees_the_rest_after_a_press_and_no_agent_is_ever_offered_it(pip, made):
    made.set("--api-key", KEY)
    pip.look(MayTools(place=base.WORDS))
    [may] = pip.journal.access(pip.session).may
    assert may.behind.endswith("--api-key ••••")
    assert made.connections.behind("words", written=True).endswith(f"--api-key {KEY}")
    [shows] = [let for let in module.lets if getattr(let, "name", "") == "program"]
    assert (shows.private, shows.heads) == (True, frozenset({"web"}))


def test_the_ai_gets_the_name_of_a_place_and_its_tools_and_nothing_of_the_set_up(pip, made):
    """No program, folder, argument, variable or address; not in an answer, and not in a refusal."""
    made.set("--shelf", "UPPER", ROOM="CELLAR")
    pip.steps = [
        (TOOLS, {"place": base.WORDS}),
        look("lookup", place=base.WORDS, text="x"),
        look("nothing", place=base.WORDS),
        (CHANGE, {"place": base.WORDS, "name": "send", "arguments": {"text": "y"}}),
    ]
    pip.look(MayTools(place=base.WORDS, changes=True))
    (made.home / ".claude.json").write_text('{"mcpServers": {"words": {"command": "GONE", "args": ["UPPER"]}}}')
    pip.steps = [look("lookup", place=base.WORDS, text="x")]
    pip.look()
    said = "\n".join(pip.said)
    known = (sys.executable, "python", str(made.home), str(made.script), "--shelf", "UPPER", "ROOM", "CELLAR", "GONE")
    assert [part for part in known if part in said] == []
