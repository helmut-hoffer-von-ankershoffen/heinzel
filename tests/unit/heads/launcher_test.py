"""The package entry shim isolates Python before importing any application namespace."""

import json
import os
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("entry", "module"),
    [
        ("main", "heinzel.heads.bootstrap"),
        ("cli", "heinzel"),
        ("install", "heinzel.heads.install"),
    ],
)
def test_namespace_independent_entry_preserves_arguments_and_discards_stale_python_paths(monkeypatch, entry, module):
    main = runpy.run_path(str(Path(__file__).resolve().parents[3] / "src/_heinzel_launcher.py"))[entry]
    calls = []
    monkeypatch.setattr(sys, "dont_write_bytecode", False)
    monkeypatch.setenv("PYTHONPATH", "/a/stale/checkout")
    monkeypatch.setenv("PYTHONHOME", "/another/python")
    monkeypatch.setenv("HZ_LOG_LEVEL", "INFO")
    monkeypatch.setattr(sys, "argv", ["heinzel", "system", "info", "--json"])
    monkeypatch.setattr(os, "execve", lambda *arguments: calls.append(arguments))
    main()
    executable, arguments, environment = calls[0]
    assert executable == sys.executable
    assert arguments == [sys.executable, "-I", "-m", module, "system", "info", "--json"]
    assert "PYTHONPATH" not in environment
    assert "PYTHONHOME" not in environment
    assert environment["HZ_LOG_LEVEL"] == "INFO"


@pytest.mark.parametrize("entry", ["main", "cli", "install"])
@pytest.mark.parametrize("no_bytecode", [False, True])
def test_real_launcher_child_preserves_only_explicit_no_bytecode_mode(tmp_path, entry, no_bytecode):
    source = Path(__file__).resolve().parents[3] / "src/_heinzel_launcher.py"
    (tmp_path / "fictional_probe.py").write_text("VALUE = 1\n")
    # Retain the launcher's actual exec flags/environment/arguments; substitute only the application import.
    probe = (
        "import json,sys; "
        f"sys.path.insert(0,{str(tmp_path)!r}); import fictional_probe; "
        "print(json.dumps({'isolated':bool(sys.flags.isolated),"
        "'no_bytecode':sys.dont_write_bytecode,'arguments':sys.argv[1:]}))"
    )
    driver = (
        "import os,runpy,sys\n"
        "execute=os.execve\n"
        "def observe(executable,arguments,environment):\n"
        " position=arguments.index('-m')\n"
        f" execute(executable,[*arguments[:position],'-c',{probe!r},*arguments[position+2:]],environment)\n"
        "os.execve=observe\n"
        "sys.argv=['hz','fictional','--json']\n"
        f"runpy.run_path({str(source)!r})[{entry!r}]()\n"
    )
    result = subprocess.run(
        [sys.executable, "-I", *(["-B"] if no_bytecode else []), "-c", driver],
        capture_output=True,
        text=True,
        check=True,
        timeout=process_hang(),
    )
    assert json.loads(result.stdout) == {
        "isolated": True,
        "no_bytecode": no_bytecode,
        "arguments": ["fictional", "--json"],
    }
    assert bool(list(tmp_path.rglob("*.pyc"))) is not no_bytecode


@pytest.mark.parametrize("entry", ["main", "cli", "install"])
def test_a_deleted_current_folder_is_left_for_home_with_one_plain_sentence(tmp_path, entry):
    source = Path(__file__).resolve().parents[3] / "src/_heinzel_launcher.py"
    home, gone = tmp_path / "home", tmp_path / "gone"
    home.mkdir()
    gone.mkdir()
    driver = (
        "import os,runpy,sys\n"
        f"os.chdir({str(gone)!r})\n"
        f"os.rmdir({str(gone)!r})\n"
        "os.execve=lambda *_: print(os.getcwd())\n"
        f"runpy.run_path({str(source)!r})[{entry!r}]()\n"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", driver],
        capture_output=True,
        text=True,
        check=True,
        timeout=process_hang(),
        env={**os.environ, "HOME": str(home)},
    )
    assert Path(result.stdout.strip()).resolve() == home.resolve()
    assert result.stderr == "The current folder no longer exists, so hz runs from your home folder.\n"


def test_hz_lists_plugins_from_a_deleted_folder(tmp_path):
    home, gone = tmp_path / "home", tmp_path / "gone"
    home.mkdir()
    gone.mkdir()
    folders = {f"HZ_{name}_DIR": str(tmp_path / name.lower()) for name in ("STATE", "DATA", "CACHE", "LOG")}
    environment = {key: value for key, value in os.environ.items() if not key.startswith("HZ_")}
    environment |= {**folders, "HOME": str(home), "HZ_CONFIG_HOME": str(home), "HZ_UPDATE_CHECK": "false"}
    source = Path(__file__).resolve().parents[3] / "src/_heinzel_launcher.py"
    driver = f"import runpy; runpy.run_path({str(source)!r})['cli']()"
    leave = 'cd "$1" && rmdir "$1" && shift && exec "$@"'
    command = [sys.executable, "-I", "-c", driver, "system", "plugin", "list"]
    result = subprocess.run(
        ["/bin/sh", "-c", leave, "sh", str(gone), *command],
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(60),
        env=environment,
    )
    assert "Traceback" not in result.stderr
    assert result.returncode == 0, result.stderr
    assert result.stderr.startswith("The current folder no longer exists")
