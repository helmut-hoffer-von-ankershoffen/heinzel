"""Direct UI startup avoids schemas belonging to other CLI commands."""

import inspect
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import get_type_hints

import pytest
import typer
from typer.testing import CliRunner

from heinzel.heads import cli
from heinzel.kernel import OperationLet
from heinzel.testing import scaled

pytestmark = pytest.mark.integration


def test_ui_subtree_retains_every_command_option_and_help(make_kernel):
    kernel = make_kernel(builtins=True)
    runner = CliRunner()
    full = runner.invoke(cli.build(kernel), ["--command-tree"])
    direct = runner.invoke(cli.build(kernel, ui_only=True), ["--command-tree"])
    assert full.exit_code == 0, full.output
    assert direct.exit_code == 0, direct.output
    full_root = json.loads(full.stdout)["root"]
    direct_root = json.loads(direct.stdout)["root"]
    assert next(node for node in direct_root["commands"] if node["command"] == "hz ui") == next(
        node for node in full_root["commands"] if node["command"] == "hz ui"
    )
    assert direct_root["parameters"] == full_root["parameters"]


@pytest.mark.parametrize(
    "arguments", [["ui", "serve", "--devices"], ["ui", "serve", "--unknown"], ["ui", "serve", "--port", "bad"]]
)
def test_ui_parsing_and_read_only_results_match(arguments, make_kernel):
    kernel = make_kernel(builtins=True)
    runner = CliRunner()
    full = runner.invoke(cli.build(kernel), arguments)
    direct = runner.invoke(cli.build(kernel, ui_only=True), arguments)
    assert (direct.exit_code, direct.output) == (full.exit_code, full.output)


def test_direct_ui_does_not_construct_unrelated_operation_schemas(monkeypatch, make_kernel):
    kernel = make_kernel(builtins=True)
    original = cli.command
    seen = []

    def tracked(*args, **kwargs):
        seen.append(kwargs["module"])
        return original(*args, **kwargs)

    monkeypatch.setattr(cli, "command", tracked)
    typer.main.get_command(cli.build(kernel, ui_only=True))
    assert seen
    assert all(name == "ui" or name.startswith("ui.") for name in seen)


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        (["ui", "serve", "--port", "0", "--no-browser"], {"ui_only": True}),
        (["ui", "status"], {"ui_only": True}),
        (["ui", "--help"], {}),
        (["ui", "serve", "--help"], {}),
        (["--help", "ui"], {}),
        (["--command-tree"], {}),
        (["--version"], {"only": frozenset()}),
        (["--version", "system"], {}),
        (["system", "doctor"], {}),
        (["system"], {}),
        (["system", "docto"], {}),
        (["system", "bookmark", "list"], {"only": frozenset({"system", "system.bookmark", "system.bookmark.list"})}),
        (
            ["system", "bookmark", "list", "--json", "x"],
            {"only": frozenset({"system", "system.bookmark", "system.bookmark.list"})},
        ),
        (["system", "bookmark", "list", "--help"], {}),
        (["system", "runner", "chat", "send"], {}),
        (["chat", "send"], {}),
    ],
)
def test_entrypoint_builds_only_the_ui_or_the_command_written_out(arguments, expected, monkeypatch, make_kernel):
    kernel = make_kernel(builtins=True)
    seen = []
    monkeypatch.setattr(cli, "boot", lambda: kernel)
    monkeypatch.setattr(cli, "start_check", lambda _: None)
    monkeypatch.setattr(cli.sys, "argv", ["hz", *arguments])

    def build(*args, **kwargs):
        seen.append(dict(kwargs))
        return lambda: None

    monkeypatch.setattr(cli, "build", build)
    cli.main()
    assert seen == [expected]


def _leaves(command, path=()):
    """Every command that runs something, with its path: a group's own operation counts as one."""
    for name, child in getattr(command, "commands", {}).items():
        yield from _leaves(child, (*path, name))
    if path and (not getattr(command, "commands", None) or command.invoke_without_command):
        yield path, command


def _shape(command):
    """All that parsing and running a command reads; whether it is hidden matters only to lists, from the whole tree."""
    parameters = [
        {key: repr(value) for key, value in sorted(vars(parameter).items()) if " at 0x" not in repr(value)}
        for parameter in command.params
    ]
    group = [getattr(command, key, None) for key in ("invoke_without_command", "no_args_is_help", "chain")]
    return type(command), command.name, command.help, command.context_settings, group, parameters


@pytest.mark.parametrize("part", range(4))  # every fourth command each: one tree per command takes long
@pytest.mark.parametrize("expert", [False, True])
def test_every_command_written_out_is_the_same_alone_as_in_the_whole_tree(expert, part, make_kernel):
    from heinzel import Module, Settings
    from heinzel.heads.cli._mount import command_at

    single, group, inner = Module("single", "Single."), Module("group", "Group."), Module("inner", "Inner.")

    @single.operation(name="single")
    def one(value: int, flag: bool = False) -> int:
        """Run the module's only operation."""
        return value

    @group.operation(name="group")
    def itself(count: int = 1) -> int:
        """Run what the group does by itself."""
        return count

    @inner.operation(audience="expert", aliases=["group old"])
    def deep(text: str) -> str:
        """Run an operation below a group with its own."""
        return text

    kernel = make_kernel(
        builtins=True, settings_=Settings(expert=expert), single=single, group=group, group__inner=inner
    )
    whole = typer.main.get_command(cli.build(kernel))
    leaves = dict(_leaves(whole))
    alone = set()
    for number, path in enumerate(leaves):
        only = command_at(kernel, path)
        if only is None:
            continue
        alone.add(path)
        if number % 4 != part:
            continue
        narrow = typer.main.get_command(cli.build(kernel, only=only))
        in_narrow, in_whole = narrow, whole
        for word in path:
            assert list(in_narrow.commands) == [word]
            in_narrow, in_whole = in_narrow.commands[word], in_whole.commands[word]
            assert _shape(in_narrow) == _shape(in_whole), path
    assert {("single",), ("group", "inner", "deep"), ("system", "daemon", "run-job")} <= alone
    aliases = {tuple(alias.split()) for _, let in kernel.lets(OperationLet) for alias in let.aliases}
    whole_tree = {
        path
        for path, command in leaves.items()
        if path[0] in {"app", "chat", "join", "setup", "ui"}
        or path[:2] == ("system", "serve")
        or path in aliases
        or getattr(command, "commands", None)  # a group doing something by itself
    }
    assert leaves.keys() - alone == whole_tree


@pytest.mark.parametrize(
    "arguments",
    [
        ["system", "config", "get"],
        ["system", "config", "get", "--nope"],
        ["system", "bookmark", "list", "extra"],
        ["system", "bookmark", "list", "--json"],
        ["--nope", "system"],
        ["--version"],
    ],
)
def test_a_command_alone_answers_and_refuses_as_in_the_whole_tree(arguments, make_kernel):
    from heinzel.heads.cli._mount import command_at

    kernel = make_kernel(builtins=True)
    runner = CliRunner()
    whole = runner.invoke(cli.build(kernel), arguments)
    alone = runner.invoke(cli.build(kernel, only=command_at(kernel, arguments)), arguments)
    assert (alone.exit_code, alone.output) == (whole.exit_code, whole.output)


def test_a_command_alone_builds_no_other_operation(monkeypatch, make_kernel):
    kernel = make_kernel(builtins=True)
    original = cli.command
    seen = []
    monkeypatch.setattr(cli, "command", lambda *args, **kwargs: seen.append(args[1].name) or original(*args, **kwargs))
    only = frozenset({"system", "system.bookmark", "system.bookmark.list"})
    typer.main.get_command(cli.build(kernel, only=only))
    typer.main.get_command(cli.build(kernel, only=frozenset()))
    assert seen == ["list"]


def test_disabled_ui_keeps_plugin_aliases_on_complete_tree(monkeypatch, make_kernel):
    from heinzel import Module, Settings

    plugin = Module("example", "Example.")

    @plugin.operation(aliases=["ui legacy"])
    def legacy() -> str:
        """Run a retained alias."""
        return "legacy result"

    kernel = make_kernel(builtins=True, settings_=Settings(disabled_modules=frozenset({"ui"})), example=plugin)
    original = cli.build
    seen = []

    def build(kernel, **kwargs):
        seen.append(dict(kwargs))
        app = original(kernel, **kwargs)
        result = CliRunner().invoke(app, ["ui", "legacy", "--json"])
        assert result.exit_code == 0, result.output
        assert '"legacy result"' in result.output
        return lambda: None

    monkeypatch.setattr(cli, "boot", lambda: kernel)
    monkeypatch.setattr(cli, "start_check", lambda _: None)
    monkeypatch.setattr(cli.sys, "argv", ["hz", "ui", "legacy", "--json"])
    monkeypatch.setattr(cli, "build", build)
    cli.main()
    assert seen == [{}]


def test_cli_facade_runtime_annotations_and_names():
    assert cli.build.__module__ == "heinzel.heads.cli"
    assert inspect.signature(cli.build).parameters["kernel"].annotation is cli.HeadKernel
    assert get_type_hints(cli._root)["return"] == tuple[cli.typer.Typer, cli._Mount]
    assert cli._mount_ui.__name__ == "_mount_ui"


def test_hz_lists_plugins_from_a_deleted_folder(tmp_path):
    home, gone = tmp_path / "home", tmp_path / "gone"
    home.mkdir()
    gone.mkdir()
    folders = {f"HZ_{name}_DIR": str(tmp_path / name.lower()) for name in ("STATE", "DATA", "CACHE", "LOG")}
    environment = {key: value for key, value in os.environ.items() if not key.startswith("HZ_")}
    environment |= {**folders, "HOME": str(home), "HZ_CONFIG_HOME": str(home), "HZ_UPDATE_CHECK": "false"}
    source = Path(__file__).resolve().parents[2] / "src/_heinzel_launcher.py"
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
