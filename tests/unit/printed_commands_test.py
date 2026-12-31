"""Every `hz ...` command a person reads exists, with its options and arguments (`tests/_printed_commands.py`).

Advice given in a broken state is run in that state: `tests/integration/advice_test.py`.
"""

import subprocess
from pathlib import Path

import pytest

from heinzel import HeinzelError, OperationLet
from heinzel.heads import bootstrap
from heinzel.kernel import Kernel, Settings, command_words, discover, exposed
from heinzel.services.core._config_problem import tables_of
from heinzel.services.session._tool_presentation import runnable_command, whole_command
from heinzel.testing.heads import command_tree, typed
from tests import _printed_commands
from tests._printed_commands import (
    PRINTED_PARTS,
    Printed,
    in_code,
    in_markdown,
    in_python,
    printed,
    problem,
    read,
    unknown_setting,
)
from tests._source_files import part_of

pytestmark = pytest.mark.unit


@pytest.fixture(scope="module")
def kernel(tmp_path_factory):
    return Kernel(Settings(state_dir=tmp_path_factory.mktemp("state")), discover(plugins=False)[0])


@pytest.fixture(scope="module")
def root(kernel):
    """The commands of hz with its own modules, those for experts included; they are only read, so built once."""
    return command_tree(kernel)


@pytest.fixture(scope="module")
def tables(kernel):
    """The names of the settings of hz, by the table they are in."""
    return {section: set(model.model_fields) for model, section in tables_of(kernel)}


@pytest.mark.parametrize("part", PRINTED_PARTS)
def test_every_command_hz_shows_exists_with_its_options_and_arguments(root, part):
    found = printed(part)
    assert len(found) > 200, "the collector lost its texts"
    wrong = [f"{one}\n    {why}" for one in found if (why := problem(one, root))]
    assert not wrong, "hz tells people to type these:\n" + "\n".join(wrong)
    card_file = "src/heinzel/modules/heinzel/_job_answers.py"
    expected = {card_file} if part_of(card_file, len(PRINTED_PARTS)) == part else set()
    for name in _printed_commands.PRESSED:
        shown = {one.file for one in found if name in one.text}
        assert shown == expected, f"only the card may name {name!r}"


def test_a_command_only_a_press_starts_has_no_head(kernel):
    for name in _printed_commands.PRESSED:
        module, _, operation = name.partition(" ")
        [found] = [
            each for record, each in kernel.lets(OperationLet) if record.qualname == module and each.name == operation
        ]
        assert not found.heads, "a person can type it: it stands in the tree of commands"


@pytest.mark.parametrize("part", PRINTED_PARTS)
def test_every_setting_that_a_shown_command_names_exists(tables, part):
    found = [(one, wrong) for one in printed(part) if (wrong := unknown_setting(one, tables))]
    assert not found, "hz tells people to set these:\n" + "\n".join(f"{one}\n    {why}" for one, why in found)


@pytest.mark.parametrize(
    ("text", "wrong"),
    [
        ("Run `hz system config set features '[\"x\"]'`.", "features"),
        ("Run `hz system config set hz.feature '[\"x\"]'`.", "hz.feature"),
        ("Undo it: hz system config unset auto_update.", "auto_update"),
        ("Run `hz system config set hz.features '[\"x\"]'`.", None),
        ("Undo it: hz system config unset hz.auto_update.", None),
        ("Run `hz system config set clock.zones '[]'`.", None),
        ("Run `hz system config set KEY VALUE`.", None),
        ("Run `hz system config set <key> <value>`.", None),
    ],
)
def test_a_setting_that_does_not_exist_is_found(tables, text, wrong):
    [one] = in_python(f"def advise():\n    msg = {text!r}")
    assert unknown_setting(one, tables) == wrong


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("Run `hz system nope`.", "hz system has no command 'nope'"),
        ("Run `hz inbox`.", "hz has no command 'inbox'"),
        ("Awaiting approval (hz inbox, not built yet)", "hz has no command 'inbox'"),
        ("Then hz system plugin drop x.", "hz system plugin has no command 'drop'"),
        ("Run `hz system info --key x`.", "hz system info: No such option: --key"),
        ("Keep it: hz system info NAME", "hz system info: Got unexpected extra argument(s) (NAME)"),
        ("Run `hz system info NAME`.", "hz system info: Got unexpected extra argument(s) (NAME)"),
        ("Run `hz system config set KEY`.", "hz system config set: Missing parameter: value"),
        ("Store it: hz system credential set.", "hz system credential set: Missing parameter: name"),
        ("hz ui", "hz ui only shows its help"),
        ("Run `hz ui` to start it.", "hz ui only shows its help"),
        ("hz organisation sync", "hz has no command 'organisation'"),
        ("hz workflows sessions", "hz has no command 'workflows'"),
        ("hz config set hz.log_level DEBUG", "hz has no command 'config'"),
        ("hz heinzel discover assets", "hz heinzel discover takes no 'assets'"),
        ("hz team show payments", "hz team show takes no 'payments'"),
        ("Report first: hz report <id> heartbeat", "hz report has no command before 'heartbeat'"),
        ("Run hz\nsystem nope.", "hz system has no command 'nope'"),
        ("hz web open", "hz has no command 'web'"),
        ("hz daemon restart", "hz has no command 'daemon'"),
        ("In a terminal: hz web serve", "hz has no command 'web'"),
        ("Run `hz kernel status`.", "hz has no command 'kernel'"),
    ],
)
def test_a_command_that_does_not_work_is_found(root, text, why):
    [one] = in_python(f"def advise():\n    msg = {text!r}")
    assert problem(one, root) == why


@pytest.mark.parametrize(
    "text",
    [
        "hz keeps your data on this machine.",
        "Restart hz ui to load the plugin.",
        "Run hz system doctor to see why.",
        "Run hz system config set KEY VALUE, then restart.",
        "Run `hz system plugin add <name, or https URL> --confirm`.",
        "Run `hz system keep NAME --undo`.",
        "Run `hz system update --skip NAME && hz system doctor`.",
        "`hz system plugin enable/disable NAME` switches it.",
        "`hz clock` comes with a plugin.",
        "`hz system doctor --help`",
        "hz doesn't know your handle yet.",
        "hz web",
        "The process `hz daemon` uses the most.",
        "hz daemon is busy",
        "hz ui restart did not finish",
        "hz system config set ai.access.model openai:{}, or set its endpoint",
        "`hz --install-completion`",
    ],
)
def test_prose_placeholders_and_working_commands_pass(root, text):
    assert [why for one in in_python(f"def advise():\n    msg = {text!r}") if (why := problem(one, root))] == []


@pytest.mark.parametrize(
    "file",
    [
        "copier.yml",
        "docs/_data/catalog.json",
        "docs/scenes.toml",
        "scripts/generate_docs.py",
        "src/heinzel/modules/telemetry/_render.py",
        "template/Makefile",
        "template/README.md.jinja",
        "template/SECURITY.md.jinja",
    ],
)
def test_the_sources_a_person_reads_are_read(file):
    assert list(read(file))


def test_the_texts_of_python_are_read_with_their_values_and_constants():
    source = """
'''Set it with `hz system config set`.'''
FIX = "hz system info"
module = Module("x", "Yours (`hz team new`).")
def advice(name):  # `hz comment`
    x = Field(description="Kept (`hz team new`).")
    if name == "hz app":
        return f"Run `hz system keep {name}` or " "`hz system info`"
    return say(FIX, f"{FIX} --json")
def compose(name, words):
    run(shlex.join(["hz", "comment", name, *words]))
    say("Run `hz org {} now`".format(name))
"""
    found = {(one.text, one.told) for one in in_python(source)}
    assert found == {
        ("system config set", False),
        ("system info", False),
        ("team new", False),
        ("system keep {}", True),
        ("system info", True),
        ("system info --json", True),
        ("comment {} ...", True),
        ("org {} now", True),
    }


def test_the_texts_of_the_web_and_apple_apps_and_of_documents_are_read():
    code = """
// `hz comment`
<CopyCommand command="hz ui open" />
const text = `Run hz system keep ${name} now`;
let hint = "Run hz app \\(verb) again"
const wait = (ms) => sleep<number>(ms);
/** Until `hz ui` answers: Promise<void> */
const done = () => 1; // `hz comment`
<p>Run hz system keep {name} now</p>
let long = THREE
  Run hz system
  Or `hz app doctor`.
  THREE
"""
    assert [one.text for one in in_code(code.replace("THREE", '"""'))] == [
        "ui open",
        "system keep {} now",
        "app {} again",
        "system keep {} now",
        "system",
        "app doctor",
    ]
    document = """
Run `hz system info`.
```bash
hz system plugin add weather \\
  --confirm  # hz comment
```
```
hz ui      the web app
```
"""
    assert [(one.text, one.quoted, one.told) for one in in_markdown(document)] == [
        ("system plugin add weather --confirm", True, True),
        ("ui", False, True),
        ("system info", True, False),
    ]


VALUES = {bool: True, int: 5, float: 1.5, str: "word"}


@pytest.mark.parametrize("compose", [runnable_command, whole_command])
def test_a_command_hz_composes_from_a_call_is_one_the_command_line_takes(make_kernel, compose):
    """The chat's cards and the web app show the command of a button: built from the operation, for every operation."""
    kernel = make_kernel(builtins=True)
    root, wrong, tried = command_tree(kernel), [], 0
    for item in exposed(kernel, "cli"):
        arguments = {p.name: VALUES[p.annotation] for p in item.parameters if p.annotation in VALUES}
        needed = {p.name for p in item.parameters if p.default is p.empty}
        if not needed <= set(arguments):
            continue  # a value of a shape of its own
        tried += 1
        text = compose(command_words(item.path), item.parameters, arguments).removeprefix("hz ")
        if why := problem(Printed("composed", 1, text), root):
            wrong.append(f"hz {text}: {why}")
    assert tried > 50
    assert not wrong, "\n".join(wrong)


@pytest.mark.parametrize("service", [("ui",), ("system", "daemon"), ("system", "notify")])
def test_the_installer_names_a_command_that_looks_at_the_service(root, monkeypatch, service):
    monkeypatch.setattr(bootstrap, "installed_app", lambda: Path("/tool/bin/hz"))
    failed = subprocess.CompletedProcess([], 1, "", "")
    monkeypatch.setattr(bootstrap.subprocess, "run", lambda *_, **__: failed)
    with pytest.raises(HeinzelError) as caught:
        bootstrap._install_services(Path("/tool/bin/hz"), [service], {})
    [one] = _printed_commands._in(str(caught.value), "bootstrap", 1, told=True)
    assert (one.quoted, problem(one, root)) == (True, None)


def test_the_list_of_plugins_and_examples_names_none_of_hzs_own_commands(root):
    known = _printed_commands.PLUGINS | _printed_commands.EXAMPLES | _printed_commands.LABELS | _printed_commands.GONE
    assert not known & set(root.commands)


@pytest.mark.parametrize("name", sorted(_printed_commands.HELP_ONLY))
def test_a_group_listed_as_help_only_shows_its_help(make_kernel, name):
    assert "Usage:" in typed(make_kernel(builtins=True), [name]).detail
