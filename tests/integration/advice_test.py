"""Advice given in a broken state works in that very state: each is made for real, and the advice followed there.

`hz system config show` was the advice for exit 78, and ended with exit 78 itself (December 2026). So a state here
names what a person reads, runs every `hz` command in it, and then does what it says.
"""

import json
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from heinzel import CredentialLet, Credentials
from heinzel.heads.cli import build
from heinzel.modules.ai.access._pydantic import SET_KEY
from heinzel.modules.system._models import KeptReport
from heinzel.modules.system.updater._update import UpdateService
from heinzel.testing import MemoryBackend, scaled
from tests._printed_commands import Printed, in_python, problem

pytestmark = pytest.mark.integration

NO_START = 78


@dataclass
class Home:
    """A computer of its own: nothing of this one's configuration, state or plugins."""

    folder: Path
    more: dict[str, str]

    @property
    def config(self) -> Path:
        return self.folder / "config/config.toml"

    def hz(self, *words: str) -> tuple[int, str]:
        """Run hz here, with nobody at a terminal."""
        places = {f"HZ_{name}_DIR": str(self.folder / name.lower()) for name in ("STATE", "DATA", "CACHE", "LOG")}
        kept = {name: os.environ[name] for name in ("PATH", "LANG", "SYSTEMROOT") if name in os.environ}
        own = {"HOME": str(self.folder), "HZ_CONFIG_HOME": str(self.config.parent), "HZ_PLUGINS_ENABLED": "false"}
        done = subprocess.run(
            [sys.executable, "-B", "-m", "heinzel", *words],
            env=kept | places | own | {"HZ_UPDATE_CHECK": "false", "COLUMNS": "500"} | self.more,
            cwd=self.folder,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=scaled(60),
        )
        return done.returncode, done.stdout + done.stderr


@pytest.fixture
def home(tmp_path):
    place = Home(tmp_path / "home", {})
    place.config.parent.mkdir(parents=True)
    yield place
    if place.config.exists():
        place.config.chmod(0o600)


def told(text: str) -> list[Printed]:
    return list(in_python(f"say({text!r})"))


def advised(text: str) -> list[list[str]]:
    """The hz commands of a message, as a person would copy them."""
    return [shlex.split(one.text) for one in told(text) if one.quoted]


def wrote(content: str | bytes, mode: int = 0o600) -> Callable[[Home], None]:
    def act(home: Home) -> None:
        home.config.write_bytes(content if isinstance(content, bytes) else content.encode())
        home.config.chmod(mode)

    return act


def deletes_the_named_line(home: Home, said: str) -> None:
    key, file = re.search(r"Correct or delete (\S+) under \[\w+\] in (.+?\.toml)\.", said).groups()
    kept = [line for line in Path(file).read_text().splitlines() if not line.startswith(key)]
    Path(file).write_text("\n".join(kept))


def corrects_the_named_file(home: Home, said: str) -> None:
    file = re.search(r"Configuration error: (.+?\.toml) is not valid TOML.*Correct it in a text editor", said)[1]
    Path(file).write_text("[hz]\n")


def makes_the_named_file_readable(home: Home, said: str) -> None:
    file = re.search(r"Configuration error: (.+?\.toml) can't be read: .*Make it readable for your user", said)[1]
    Path(file).chmod(0o600)


def unsets_the_named_variable(home: Home, said: str) -> None:
    del home.more[re.search(r"run `unset (\w+)`", said)[1]]


@pytest.mark.parametrize(
    ("make", "follow"),
    [
        pytest.param(wrote('[hz]\nlog_level = "NOPE"\n'), deletes_the_named_line, id="a wrong value"),
        pytest.param(wrote("[capabilities]\nai_access = 5\n"), deletes_the_named_line, id="a wrong binding"),
        pytest.param(wrote("[hz\nlog_level = 1"), corrects_the_named_file, id="a damaged file"),
        pytest.param(wrote(b"\xff\xfe[hz]\n"), corrects_the_named_file, id="a file that is no text"),
        pytest.param(
            wrote("[hz]\n", 0o000),
            makes_the_named_file_readable,
            id="no permission",
            marks=pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file"),
        ),
        pytest.param(lambda home: home.more.update(HZ_LOG_LEVEL="NOPE"), unsets_the_named_variable, id="a variable"),
    ],
)
def test_what_exit_78_says_works_while_hz_cannot_start(home, make, follow):
    make(home)
    code, said = home.hz("system", "info")
    assert code == NO_START, said
    assert "Traceback" not in said
    assert "NOPE" not in said, "a value can be a secret"
    for words in advised(said):
        assert home.hz(*words)[0] != NO_START, f"it sends people to `hz {shlex.join(words)}`, which can't start either"
    follow(home, said)
    assert home.hz("system", "info")[0] == 0


def test_a_modules_wrong_setting_is_named_shown_and_corrected_with_hz(home):
    """Only what needs the setting fails; `hz system config` still shows it, and takes it out."""
    wrote('[org]\ntimezone = 5\nhandle = "ada"\n')(home)
    code, said = home.hz("org", "show")
    assert (code, "This is a bug" in said) == (1, False), said
    assert "org.timezone: Input should be a valid string" in said
    assert f"Correct or delete timezone under [org] in {home.config}." in said
    code, shown = home.hz("system", "config", "show", "--json")
    values = {f"{one['section']}.{one['key']}": one["value"] for one in json.loads(shown)["settings"]}
    assert (code, values["org.timezone"], values["org.handle"], "hz.log_level" in values) == (0, 5, "ada", True)
    assert home.hz("system", "config", "unset", "org.timezone")[0] == 0
    assert home.hz("org", "show")[0] == 0


MARK = "ghp_marker0123"


@pytest.mark.parametrize(
    ("setting", "commands"),
    [
        (f'[team]\nrepository = "http://me:{MARK}@github.com/me/x"\n', [["team", "show"], ["team", "show", "--json"]]),
        (f'[heinzel]\nschedule_team = ["{MARK} x"]\n', [["heinzel", "list"], ["system", "daemon", "status"]]),
        (f'[hz]\nui_port = "{MARK}"\n', [["system", "info"], ["system", "uninstall", "--dry-run"]]),
    ],
    ids=["a token", "a list the jobs are made from", "hz's own"],
)
def test_no_command_shows_the_value_of_a_wrong_setting(home, setting, commands):
    """It can be a token, and what a person reads goes into issues. `hz system config show` alone shows it, as asked."""
    wrote(setting)(home)
    for words in [*commands, ["system", "doctor"], ["system", "doctor", "--json"]]:
        code, said = home.hz(*words)
        assert MARK not in said, f"hz {shlex.join(words)} (exit {code})"


def test_a_variable_that_is_no_json_is_named_and_unset(home):
    home.more["HZ_HEINZEL__SCHEDULE_TEAM"] = "x"
    code, said = home.hz("heinzel", "list")
    assert (code, "This is a bug" in said) == (1, False), said
    assert "the environment variable HZ_HEINZEL__SCHEDULE_TEAM holds no JSON" in said
    unsets_the_named_variable(home, said)
    assert home.hz("heinzel", "list")[0] == 0


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes every folder")
def test_a_state_folder_hz_may_not_write_is_named(home):
    state = home.folder / "state"
    state.mkdir(mode=0o500)
    code, said = home.hz("system", "info")
    assert (code, "Traceback" in said) == (1, False), said
    assert "Permission denied" in said
    assert "state folder (HZ_STATE_DIR) must be yours, and only you may open and write it" in said
    state.chmod(0o700)
    assert home.hz("system", "info")[0] == 0


def nothing_yet(_home: Home) -> None:
    """No background service, no web service, nobody signed in."""


def damages_its_files(home: Home) -> None:
    for name in ("daemon/install.json", "daemon/state.json", "ui/service.json", "plugins.json", "start.json"):
        file = home.folder / "state" / name
        file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        file.write_text("{broken")
        file.chmod(0o600)


def takes_the_data_folder(home: Home) -> None:
    (home.folder / "data").mkdir(mode=0o500)


@pytest.mark.parametrize(
    "make",
    [nothing_yet, damages_its_files, takes_the_data_folder, wrote("[heinzel]\nretention_days = 'x'\n")],
    ids=["nothing set up or signed in", "damaged files", "no permission", "a wrong setting"],
)
def test_each_command_the_doctor_advises_exists_with_the_names_filled_in(home, make_kernel, make):
    """Every text is checked as it is written (`printed_commands_test.py`); this is how the doctor says it."""
    make(home)
    code, said = home.hz("system", "doctor", "--json")
    assert code in {0, 1}, said
    report, _ = json.JSONDecoder().raw_decode(said[said.index("{") :])  # what a log says may follow
    checks = [check for group in report["checks"].values() for check in group]
    advised_here = [one for check in checks for text in (check["fix"], check["detail"]) for one in told(text)]
    root = typer.main.get_command(build(make_kernel(builtins=True)))
    assert len(advised_here) > 3
    assert [f"{one}: {why}" for one in advised_here if (why := problem(one, root))] == []


def test_the_advice_for_a_missing_key_stores_the_key_the_access_reads(make_kernel):
    kernel, backend = make_kernel(builtins=True), MemoryBackend()
    kernel.bind(Credentials, Credentials(backend, [(r.qualname, let) for r, let in kernel.lets(CredentialLet)]))
    done = CliRunner().invoke(build(kernel), shlex.split(SET_KEY)[1:], input="made-up-key\n")
    assert done.exit_code == 0, done.output
    assert backend.get("ai.access", "api-key") == "made-up-key"


@pytest.mark.parametrize("name", [["heinzel-gone"], ["--plugin", "heinzel-gone"]], ids=["as advised", "as before"])
def test_keep_takes_the_name_where_every_message_writes_it(make_kernel, monkeypatch, name):
    asked = []
    monkeypatch.setattr(UpdateService, "keep", lambda _self, plugin, undo: asked.append((plugin, undo)) or KeptReport())
    done = CliRunner().invoke(build(make_kernel(builtins=True)), ["system", "keep", *name, "--undo"])
    assert (done.exit_code, asked) == (0, [("heinzel-gone", True)]), done.output
