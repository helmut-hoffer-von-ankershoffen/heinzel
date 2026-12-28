"""The optional guided installer needs no Python and delegates to the same managed app launcher."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang

pytestmark = pytest.mark.integration
INSTALLER = Path(__file__).resolve().parents[2] / "docs/install.sh"


def script(path, text):
    path.write_text("#!/bin/sh\nset -eu\n" + text)
    path.chmod(0o755)


@pytest.fixture
def machine(tmp_path):
    commands = tmp_path / "commands"
    commands.mkdir()
    for name in ("sh", "dirname", "mktemp", "rm", "rmdir", "mkdir", "cp", "chmod"):
        (commands / name).symlink_to(shutil.which(name))
    script(commands / "uname", 'printf "%s\\n" "${TEST_PLATFORM:-Darwin}"\n')
    binary = tmp_path / "fake-uv"
    script(
        binary, 'printf "%s\\n" "$@" > "$TRACE"\nif [ -n "${JSON_OUTPUT:-}" ]; then printf "%s\\n" "$JSON_OUTPUT"; fi\n'
    )
    upstream = tmp_path / "upstream.sh"
    upstream.write_text(
        'printf "upstream uv installed\\n"\nmkdir -p "$UV_INSTALL_DIR"\n'
        'cp "$UV_FAKE_BINARY" "$UV_INSTALL_DIR/uv"\nchmod +x "$UV_INSTALL_DIR/uv"\n'
    )
    env = {
        **os.environ,
        "PATH": str(commands),
        "UV_INSTALL_DIR": str(tmp_path / "uv bin"),
        "UV_FAKE_BINARY": str(binary),
        "UV_FAKE_INSTALLER": str(upstream),
        "TRACE": str(tmp_path / "trace"),
        "DOWNLOADS": str(tmp_path / "downloads"),
        "FLAGS": str(tmp_path / "flags"),
        "TMPDIR": str(tmp_path),
    }
    return tmp_path, commands, binary, env


def invoke(machine, *args):
    return subprocess.run(
        ["/bin/sh", "-s", "--", *args],
        input=INSTALLER.read_text(),
        env=machine[3],
        capture_output=True,
        text=True,
        check=False,
        timeout=process_hang(),
        start_new_session=True,  # no terminal, also when a person runs the tests in one
    )


def downloader(machine, name):
    """A fake curl or wget that records its URL and flags, and writes the fake upstream installer."""
    script(
        machine[1] / name,
        """
if [ "${1:-}" = --help ]; then
    if [ -z "${NO_HTTPS_ONLY:-}" ]; then printf '%s\\n' '  --https-only  follow only HTTPS'; fi
    exit 0
fi
output=
url=
while [ "$#" -gt 0 ]; do
    case "$1" in
        -o|-O) output=$2; shift ;;
        https://*|http://*) url=$1 ;;
        *) printf '%s\\n' "$1" >> "$FLAGS" ;;
    esac
    shift
done
printf '%s\\n' "$url" >> "$DOWNLOADS"
if [ "${DOWNLOAD_FAIL:-0}" = 1 ]; then exit 22; fi
if [ -n "${REDIRECT_TO:-}" ] && [ "$url" = https://astral.sh/uv/install.sh ]; then
    printf '%s\\n' '  HTTP/1.1 301 Moved Permanently' "  Location: $REDIRECT_TO" >&2
    printf '%s\\n' "Location: $REDIRECT_TO [following]" >&2
    exit 8
fi
cp "$UV_FAKE_INSTALLER" "$output"
""",
    )


def test_existing_uv_needs_no_download_and_preserves_command_arguments(machine):
    root, commands, binary, _ = machine
    (commands / "uv").symlink_to(binary)
    result = invoke(machine, "system", "info", "--json")
    assert result.returncode == 0, result.stderr
    assert (root / "trace").read_text().splitlines() == ["tool", "run", "heinzel@latest", "system", "info", "--json"]
    assert not (root / "downloads").exists()


def test_first_use_keeps_upstream_progress_out_of_runtime_json_stdout(machine):
    _, _, _, env = machine
    downloader(machine, "curl")
    env["JSON_OUTPUT"] = '{"ok":true}'
    result = invoke(machine, "system", "info", "--json")
    assert result.returncode == 0, result.stderr
    assert result.stdout == '{"ok":true}\n'
    assert "upstream uv installed" in result.stderr


def test_an_installed_uv_outside_path_is_reused_without_another_download_or_shell_restart(machine):
    root, _, binary, env = machine
    installed = Path(env["UV_INSTALL_DIR"]) / "uv"
    installed.parent.mkdir(parents=True)
    shutil.copy2(binary, installed)
    result = invoke(machine, "system", "info", "--json")
    assert result.returncode == 0, result.stderr
    assert (root / "trace").read_text().splitlines() == ["tool", "run", "heinzel@latest", "system", "info", "--json"]
    assert not (root / "downloads").exists()


@pytest.mark.parametrize("platform", ["Darwin", "Linux"])
@pytest.mark.parametrize("client", ["curl", "wget"])
def test_missing_uv_uses_the_official_installer_and_runs_without_a_shell_restart(machine, platform, client):
    root, _, _, env = machine
    env["TEST_PLATFORM"] = platform
    downloader(machine, client)
    result = invoke(machine)
    assert result.returncode == 0, result.stderr
    assert (root / "downloads").read_text().splitlines() == ["https://astral.sh/uv/install.sh"]
    assert (root / "trace").read_text().splitlines() == ["tool", "run", "heinzel@latest"]
    assert not list(root.glob("heinzel-install.*"))
    flags = (root / "flags").read_text().split()
    if client == "curl":  # HTTPS for the first request and for every redirect
        assert {"--proto", "=https", "--proto-redir", "--tlsv1.2"} <= set(flags)
        assert flags[flags.index("--proto") + 1] == flags[flags.index("--proto-redir") + 1] == "=https"
    else:
        assert {"--https-only", "--max-redirect=0"} <= set(flags)


def test_wget_without_https_only_is_refused_before_anything_is_downloaded_or_executed(machine):
    root, _, _, env = machine
    env["NO_HTTPS_ONLY"] = "1"
    downloader(machine, "wget")
    result = invoke(machine)
    assert result.returncode == 1
    assert "Install curl" in result.stderr
    assert not (root / "downloads").exists()
    assert not (root / "trace").exists()
    assert not Path(env["UV_INSTALL_DIR"]).exists()


def test_wget_follows_a_redirect_only_by_hand_and_only_over_https(machine):
    root, _, _, env = machine
    env["REDIRECT_TO"] = "https://releases.example.test/uv-installer.sh"
    downloader(machine, "wget")
    result = invoke(machine)
    assert result.returncode == 0, result.stderr
    assert (root / "downloads").read_text().splitlines() == [
        "https://astral.sh/uv/install.sh",
        "https://releases.example.test/uv-installer.sh",
    ]


@pytest.mark.parametrize(
    "target", ["http://evil.example.test/uv-installer.sh", "ftp://evil.example.test/x", "/relative"]
)
def test_wget_never_follows_a_redirect_off_https(machine, target):
    root, _, _, env = machine
    env["REDIRECT_TO"] = target
    downloader(machine, "wget")
    result = invoke(machine)
    assert result.returncode == 1
    assert "Install curl" in result.stderr
    assert (root / "downloads").read_text().splitlines() == ["https://astral.sh/uv/install.sh"]
    assert not (root / "trace").exists()
    assert not list(root.glob("heinzel-install.*"))


def test_curl_is_preferred_over_wget_when_both_exist(machine):
    root, _, _, _ = machine
    downloader(machine, "curl")
    downloader(machine, "wget")
    assert invoke(machine).returncode == 0
    assert "--proto-redir" in (root / "flags").read_text().split()


def test_failed_download_never_executes_or_reports_a_completed_install(machine):
    root, _, _, env = machine
    downloader(machine, "curl")
    env["DOWNLOAD_FAIL"] = "1"
    result = invoke(machine)
    assert result.returncode == 22
    assert not (root / "trace").exists()
    assert not Path(env["UV_INSTALL_DIR"]).exists()
    assert not list(root.glob("heinzel-install.*"))


@pytest.mark.parametrize("problem", ["upstream-failure", "missing-binary", "nonexecutable-binary"])
def test_upstream_failure_or_missing_executable_never_launches_heinzel_and_cleans_up(machine, problem):
    root, _, _, env = machine
    downloader(machine, "curl")
    upstream = Path(env["UV_FAKE_INSTALLER"])
    if problem == "upstream-failure":
        upstream.write_text("exit 23\n")
    elif problem == "missing-binary":
        upstream.write_text("exit 0\n")
    else:
        upstream.write_text('mkdir -p "$UV_INSTALL_DIR"\nprintf "not executable" > "$UV_INSTALL_DIR/uv"\n')
    result = invoke(machine)
    assert result.returncode == (23 if problem == "upstream-failure" else 1)
    assert not (root / "trace").exists()
    assert not list(root.glob("heinzel-install.*"))


def test_the_official_installer_never_reads_what_was_piped_in_for_the_command(machine):
    root, _, _, env = machine
    downloader(machine, "curl")
    upstream = Path(env["UV_FAKE_INSTALLER"])
    upstream.write_text('if IFS= read -r line; then printf "%s" "$line" > "$TRACE.read"; fi\n' + upstream.read_text())
    result = subprocess.run(
        ["/bin/sh", str(INSTALLER)], input="data\n", env=env, capture_output=True, text=True, check=False,
        timeout=process_hang(), start_new_session=True,
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    assert not (root / "trace.read").exists()


def test_a_download_that_was_cut_off_starts_nothing_and_never_ends_well(machine):
    """`curl … | sh` runs what arrives: half of the last line would name another package than heinzel."""
    root, commands, binary, env = machine
    (commands / "uv").symlink_to(binary)
    script = INSTALLER.read_bytes()
    lines = [place for place, byte in enumerate(script) if byte == ord("\n") and place > script.index(b"\n{ ") + 1]
    for size in [*lines[:-1], *range(len(script) - 60, len(script) - 1)]:
        result = subprocess.run(
            ["/bin/sh"], input=script[:size], env=env, capture_output=True, check=False, timeout=process_hang(),
            start_new_session=True,
        )  # fmt: skip
        assert result.returncode, f"cut after {size} bytes"
        assert not (root / "trace").exists(), f"cut after {size} bytes"


def test_missing_downloader_is_actionable_and_has_no_side_effects(machine):
    root, _, _, _ = machine
    result = invoke(machine)
    assert result.returncode == 1
    assert "Install curl" in result.stderr
    assert not (root / "trace").exists()


def test_windows_is_explicitly_unsupported_before_any_installation(machine):
    root, _, _, env = machine
    env["TEST_PLATFORM"] = "MINGW64_NT"
    result = invoke(machine)
    assert result.returncode == 1
    assert "macOS and Linux" in result.stderr
    assert "Windows is not supported" in result.stderr
    assert not (root / "trace").exists()


LAUNCHER = """
import json, os, sys
from pathlib import Path

from heinzel import HeinzelError
from heinzel.heads import bootstrap

app, saved = Path("/fixture/bin/hz"), Path(os.environ["SAVED"])
missing = [] if os.environ.get("COMPLETE") else [("org.name", [], None)]


def ensure(**_):
    if os.environ.get("BROKEN"):
        raise HeinzelError("The download failed.")
    if os.environ.get("STOPPED"):
        raise KeyboardInterrupt
    return app


bootstrap._ensure_app = ensure
bootstrap.installed_app = lambda: app
bootstrap._supports_app = lambda: False
bootstrap._service_choices = lambda _arguments: []
bootstrap._workspace_command = lambda *_: ["ui", "open"]
bootstrap._profile_questions = lambda *_, **__: missing
bootstrap._write_setting = lambda _app, _environment, key, value: saved.write_text(f"{key}={value}")
bootstrap._configure_ai = bootstrap._verify_setup = lambda *_: None
bootstrap._launch_app = lambda _app, workspace, environment: print("opened", *workspace, sorted(
    name for name in environment if name.startswith("HEINZEL_")))
if sys.argv[4:]:  # a command of hz, which reads what it is given
    bootstrap._launch_app = lambda _app, command, _environment: print("ran", *command, "with", sys.stdin.readline())
sys.argv = ["heinzel", *sys.argv[4:]]
bootstrap.main()
"""
"""The real launcher behind the installer, with only the managed app replaced: what it asks and how it ends is real."""
IN_A_TERMINAL = "import os, pty, sys; sys.exit(os.waitstatus_to_exitcode(pty.spawn(sys.argv[1:])))"
"""Runs a command in a new session that has a pseudo-terminal, types standard input into it and shows what it shows."""


@pytest.fixture
def new_computer(machine, monkeypatch):
    """A throwaway home whose uv starts this checkout's launcher; nothing of the installed hz is read or changed."""
    root, commands, _, env = machine
    (commands / "cat").symlink_to(shutil.which("cat"))
    (root / "launcher.py").write_text(LAUNCHER)
    script(commands / "uv", 'exec "$PYTHON" "$LAUNCHER" "$@"\n')
    for name in [name for name in env if name.startswith(("HZ_", "HEINZEL_", "XDG_"))]:
        del env[name]
    env |= {"HOME": str(root), "SAVED": str(root / "saved"), "INSTALLER": str(INSTALLER)}
    env |= {"PYTHON": sys.executable, "LAUNCHER": str(root / "launcher.py"), "TERM": "dumb"}
    env |= {f"HZ_{kind}": str(root / kind.lower()) for kind in ("CONFIG_HOME", "DATA_DIR", "STATE_DIR", "CACHE_DIR")}
    return root, env


def run(env, command, *, terminal, typed=""):
    """`command` in a shell: with a terminal that a person types into, or in a session that has none."""
    shell = ["/bin/sh", "-c", command]
    return subprocess.run(
        [sys.executable, "-c", IN_A_TERMINAL, *shell] if terminal else shell,
        input=typed, env=env, capture_output=True, text=True, check=False, timeout=process_hang(),
        start_new_session=True,
    )  # fmt: skip


PIPED = 'cat "$INSTALLER" | sh'


@pytest.mark.parametrize(
    "command",
    [PIPED, 'cat "$INSTALLER" | /bin/bash', 'sh "$INSTALLER"'],
    ids=["piped", "piped into a shell named by its path", "started from its file"],
)
def test_in_a_terminal_the_setup_asks_there_and_opens_the_app(new_computer, command):
    root, env = new_computer
    result = run(env, command, terminal=True, typed="Mira\n")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Your name" in result.stdout
    assert (root / "saved").read_text() == "org.name=Mira"
    assert "opened ui open []" in result.stdout, "and the app never sees the installer's own variable"


@pytest.mark.parametrize(
    ("command", "given"),
    [('echo piped | sh "$INSTALLER" status', "piped"), ('cat "$INSTALLER" | sh -s -- status', "typed")],
    ids=["the script is a file", "the script is the pipe"],
)
def test_a_command_gets_what_is_piped_into_it_unless_that_was_the_script(new_computer, command, given):
    _, env = new_computer
    result = run(env, command, terminal=True, typed="typed\n")
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"ran status with {given}" in result.stdout


def test_without_a_terminal_the_install_ends_well_and_says_in_one_line_what_to_run(new_computer):
    root, env = new_computer
    result = run(env, PIPED, terminal=False)
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    (line,) = result.stderr.splitlines()
    assert line.startswith("Heinzelmännchen is installed.")
    assert "`uvx heinzel@latest`" in line
    assert not (root / "saved").exists()


def test_without_a_terminal_a_complete_profile_still_opens_the_app(new_computer):
    _, env = new_computer
    result = run({**env, "COMPLETE": "1"}, PIPED, terminal=False)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "opened ui open []"


@pytest.mark.parametrize("terminal", [True, False])
def test_an_install_that_failed_still_ends_as_a_failure(new_computer, terminal):
    _, env = new_computer
    result = run({**env, "BROKEN": "1"}, PIPED, terminal=terminal)
    assert result.returncode == 1
    assert "The download failed." in result.stdout + result.stderr


def test_after_a_stop_the_named_command_is_found_in_the_same_window(new_computer):
    """The window has the PATH from before the script installed uv."""
    root, env = new_computer
    folder = Path(env["UV_INSTALL_DIR"])
    folder.mkdir()
    (root / "commands/uv").rename(folder / "uv")
    script(folder / "uvx", 'printf "found"\n')
    stopped = run({**env, "STOPPED": "1"}, PIPED, terminal=True)
    assert stopped.returncode == 130, stopped.stdout
    command = stopped.stdout.partition("What finished stays; ")[2].partition(" continues.")[0]
    assert run(env, command, terminal=False).stdout == "found", stopped.stdout


def test_input_a_person_took_away_is_not_given_back(new_computer):
    """`</dev/null` in a terminal says that nobody answers: nothing is asked."""
    root, env = new_computer
    result = run(env, 'sh "$INSTALLER" </dev/null', terminal=True, typed="Mira\n")
    assert result.returncode == 0, result.stdout
    assert "Your name" not in result.stdout
    assert not (root / "saved").exists()
