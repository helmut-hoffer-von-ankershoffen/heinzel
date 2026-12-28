"""A person reads an answer along while Claude Code writes it, in a real browser at a desktop's and a phone's width.

The program in Claude Code's place is scripted: it prints the events Claude Code prints, a few words at a time.
The journey itself says how it keeps pictures of the growing answer.
"""

import inspect
import json
import os
import sys
from pathlib import Path

import pytest

from heinzel import Config, Settings
from heinzel.modules.heinzel._user_chat import UserChatService
from tests._fake_claude import request_of
from tests.e2e._browser_result import check_browser, require_browser, wait_browser
from tests.e2e._mounted import MountedServer
from tests.e2e._person import known_person
from tests.e2e.docs_test import GuardedCommand
from tests.e2e.durable_five_minute_journey_test import BROWSER_CACHE, web_build
from tests.unit.modules.claude_pieces_test import HELP, in_words, result, written
from tests.unit.modules.user_chat_test import FixtureConfig

pytestmark = pytest.mark.e2e

ROOT = Path(__file__).resolve().parents[2]
VERSE = "The gate is painted, the apples are in, and the old ladder leans on the wall where Emil left it. "
LONG = "Here is what I know of the garden.\n\n" + "\n\n".join(f"**Bed {n}.** {VERSE * 3}" for n in range(1, 9))
LONG += "\n\nThat is all of it."
SHORT = "I am here."


def _program(folder: Path) -> Path:
    """Prints the recorded lines of the answer that was asked for, piece by piece."""
    second = in_words("The second try is the one that counts.")
    answers = {
        "garden": [*written(in_words(LONG), size=24), result(in_words(LONG))],
        "twice": [
            *written(in_words("A first try that nobody keeps."), size=6),
            *written(second, size=6),
            result(second),
        ],
        "poem": written(in_words("The gate stands open, the apples are in, and "), size=12)[:-1],
        "else": [*written(in_words(SHORT)), result(in_words(SHORT))],
    }
    for name, lines in answers.items():
        (folder / f"{name}.jsonl").write_text("".join(lines), encoding="utf-8")
    program = folder / "fake-claude"
    program.write_text(
        f"""#!{sys.executable}
import json,sys,time
if sys.argv[1:] == ['auth','status','--json']:
 print(json.dumps({{'loggedIn':True,'authMethod':'claude.ai','apiProvider':'firstParty'}})); raise SystemExit
if sys.argv[1:] == ['--version']:
 print('2.1.332 (Claude Code)'); raise SystemExit
if sys.argv[1:] == ['--help']:
 print({HELP!r}); raise SystemExit
{inspect.getsource(request_of)}
heard=[part['message'] for message in request_of(sys.argv, sys.stdin.read())['messages'] for part in message]
lines=[line for told in heard for text in (told if isinstance(told, list) else [told]) for line in text.splitlines()]
asked=[each['text'] for each in map(json.loads, lines) if each['role'] == 'user'][-1]
name=next((n for n in ('garden','twice','poem') if n in asked), 'else')
for line in open({str(folder)!r}+'/'+name+'.jsonl', encoding='utf-8'):
 if '--include-partial-messages' in sys.argv or '"type": "result"' in line:
  print(line, end='', flush=True)
  time.sleep(1 if name == 'twice' and 'content_block_stop' in line else 0.03)
if name == 'poem': time.sleep(600)
""",
        encoding="utf-8",
    )
    program.chmod(0o700)
    return program


@pytest.fixture
def served(make_kernel, tmp_path, monkeypatch):
    """A real `hz ui` with a home of its own, whose AI access is the scripted program."""
    known_person(monkeypatch)
    web_build.ensure_built()
    for name, folder in {
        "HOME": "home",
        "XDG_CONFIG_HOME": "config",
        "XDG_DATA_HOME": "xdg-data",
        "XDG_STATE_HOME": "xdg-state",
        "XDG_CACHE_HOME": "xdg-cache",
    }.items():
        monkeypatch.setenv(name, str(tmp_path / folder))
    (tmp_path / "home").mkdir()
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(BROWSER_CACHE))
    settings = Settings(
        data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache",
        state_dir=tmp_path / "state",
        log_dir=tmp_path / "logs",
    )
    kernel = make_kernel(builtins=True, settings_=settings, config=Config.load(tmp_path / "home"))
    program = _program(tmp_path)
    monkeypatch.setattr(kernel.resolve(UserChatService), "_load", lambda: FixtureConfig(program))
    with MountedServer(kernel, monkeypatch) as server:
        yield server


# Both engines run on Linux; the hosted Mac's browser lanes are at their share, and nothing here is a Mac's.
@pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes")
@pytest.mark.timeout(600)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_the_words_show_while_they_are_written_and_nothing_jumps(served, engine):
    command = [sys.executable, str(ROOT / "scripts/web_build.py"), "exec", "node", "e2e/reads-along.mjs"]
    guarded = GuardedCommand([*command, served.url, engine], cwd=ROOT, env=os.environ.copy())
    try:
        returncode = require_browser(wait_browser(guarded, 240))
    finally:
        guarded.stop()
    stdout, stderr = guarded.capture.text("stdout"), guarded.capture.text("stderr")
    check_browser(returncode, (stderr + "\n" + stdout).replace(served.token, "<redacted-session>"))
    assert json.loads(stdout.strip().splitlines()[-1])["readsAlong"] == "verified"
