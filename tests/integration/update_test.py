"""`hz system update` through the CLI with a fake `uv` on PATH, a uv tool receipt and a fake GitHub. Offline.

The fake `uv` updates an isolated receipt and distribution metadata or simulates a resolver failure.
An isolated Python wrapper answers the target version and plugin-list probes without running installed code.
"""

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from packaging.version import Version
from typer.testing import CliRunner

from heinzel import __version__
from heinzel.heads.cli import build
from heinzel.modules.system import _github
from heinzel.modules.system.lifecycle._service import WebService
from heinzel.modules.system.lifecycle._web_models import SCHEDULE_UNAVAILABLE, UpdateSchedule
from tests._versions import stable_latest

pytestmark = [pytest.mark.integration, pytest.mark.real_system]

runner = CliRunner()
KEPT = "kept at 1.0.0 (pinned to v1.0.0; newer releases not checked)"
AUTOMATIC = (
    "Automatic updates: on. The web server checks about every 30 minutes and installs the newest published stable "
    "release (not a prerelease) once it is 6 h old (plugins 24 h). "
    "An update run by hand installs that same release now."
)
REPO = "https://github.com/example-org/heinzel"
PLUGIN = "heinzel-acme @ git+https://github.com/example-org/heinzel-acme@v1.0.0"

FAKE_UV = """#!{python}
import json, pathlib, shutil, sys
root = pathlib.Path({env!r})
binary = pathlib.Path({binary!r})
python = pathlib.Path({fake_python!r})
assert root.resolve().is_relative_to(pathlib.Path({test_root!r}).resolve())
assert sys.argv[sys.argv.index("--python") + 1] == str(python)
assert pathlib.Path(__import__("os").environ["UV_TOOL_DIR"]) == root.parent
assert pathlib.Path(__import__("os").environ["UV_TOOL_BIN_DIR"]) == binary
if "--constraints" in sys.argv:
    constraint = pathlib.Path(sys.argv[sys.argv.index("--constraints") + 1])
    assert constraint.read_text() == "heinzel-acme<2\\n"
with (root.parent.parent / "uv.log").open("a") as log:  # beside the tool: a put-back takes the folder back as it was
    log.write(" ".join(sys.argv[1:]) + "\\n")
if (root / "block").exists() and "--with" in sys.argv:
    sys.stderr.write("error: No solution found when resolving dependencies\\n  cause: Because heinzel-acme==1.0.0 "
                     "depends on heinzel<0.3 and you require heinzel, we can conclude that your requirements are "
                     "unsatisfiable.\\n")
    sys.exit(1)
core = sys.argv[sys.argv.index("--python") + 2]
url, tag = core.split(" @ git+", 1)[1].rsplit("@", 1)
version = tag[1:] if tag.startswith("v") else (root / "main-version").read_text()
(root / "version").write_text(version)
site = root / "lib/python3.14/site-packages"
for old in site.glob("heinzel-*.dist-info"):
    assert old.resolve().is_relative_to(root.resolve()) and not old.is_symlink()
    shutil.rmtree(old)
metadata = site / ("heinzel-" + version + ".dist-info")
metadata.mkdir()
(metadata / "METADATA").write_text("Metadata-Version: 2.1\\nName: heinzel\\nVersion: " + version + "\\n")
observed = url + ("-wrong" if (root / "wrong-source").exists() else "")
source = {{"url":observed,"vcs_info":{{"vcs":"git", "requested_revision":tag,"commit_id":"a" * 40}}}}
(metadata / "direct_url.json").write_text(json.dumps(source))
if "--with" not in sys.argv:
    plugin = site / "heinzel_acme-1.0.0.dist-info"
    assert plugin.resolve().is_relative_to(root.resolve()) and not plugin.is_symlink()
    shutil.rmtree(plugin)
receipt = (root / "uv-receipt.toml").read_text().splitlines()
receipt[2] = '    {{ name = "heinzel", git = "' + url + '?rev=' + tag + '" }},'
if "--with" not in sys.argv:
    receipt = [line for line in receipt if 'name = "heinzel-acme"' not in line]
(root / "uv-receipt.toml").write_text("\\n".join(receipt) + "\\n")
"""
FAKE_PYTHON = """#!{python}
import json, pathlib, sys
root = pathlib.Path({env!r})
# The probe adds -B where the suite runs without bytecode (PYTHONDONTWRITEBYTECODE), as on agent machines.
sys.argv[1:] = [arg for arg in sys.argv[1:] if arg != "-B"]
assert sys.argv[1:4] == ["-I", "-m", "heinzel"]
if (root.parent.parent / "uv.log").exists():
    [installed] = (root / "lib/python3.14/site-packages").glob("heinzel-*.dist-info/direct_url.json")
    with (root.parent.parent / "post-uv-probes").open("a") as out:
        out.write(json.loads(installed.read_text())["url"] + "\\n")
if sys.argv[4:7] == ["system", "plugin", "list"]:
    info = root / "lib/python3.14/site-packages/heinzel_acme-1.0.0.dist-info"
    print(json.dumps([{{"distribution":"heinzel-acme", "version":"1.0.0"}}] if info.exists() else []))
else:
    assert sys.argv[4:] == ["--version"]
    print("hz " + (root / "version").read_text())
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A private receipt, physical metadata and disposable interpreter; fake uv and GitHub stay offline."""
    original_python = Path(sys.executable).resolve(strict=True)
    original_base = Path(sys._base_executable).resolve(strict=True)
    env = tmp_path / "tools" / "heinzel"
    (env / "bin").mkdir(parents=True)
    (env / "version").write_text(__version__)
    (env / "uv-receipt.toml").write_text(
        "[tool]\nrequirements = [\n"
        f'    {{ name = "heinzel", git = "{REPO}?rev=v{__version__}" }},\n'
        f'    {{ name = "heinzel-acme", git = "{REPO}-acme?rev=v1.0.0" }},\n'
        "]\n"
    )
    binary = tmp_path / "entrypoints"
    binary.mkdir()
    (env / "bin/hz").write_text("owned fixture entrypoint")
    (binary / "hz").symlink_to(env / "bin/hz")
    receipt = env / "uv-receipt.toml"
    receipt.write_text(
        receipt.read_text() + f"entrypoints = [{{ name = 'hz', install-path = {str(binary / 'hz')!r} }}]\n"
    )
    fake_python = tmp_path / "fake-python"
    assert fake_python.parent.resolve() == tmp_path.resolve()
    assert not fake_python.exists()
    assert not fake_python.is_symlink()
    fake_python.write_text(FAKE_PYTHON.format(python=original_python, env=str(env)))
    assert fake_python.resolve().is_relative_to(tmp_path.resolve())
    assert not fake_python.samefile(original_python)
    assert not fake_python.samefile(original_base)
    fake_python.chmod(0o700)
    (env / "bin/python").symlink_to(fake_python)
    uv = env / "bin/uv"
    assert uv.parent.resolve().is_relative_to(tmp_path.resolve())
    assert not uv.exists()
    assert not uv.is_symlink()
    uv.write_text(
        FAKE_UV.format(
            python=original_python,
            env=str(env),
            binary=str(binary),
            fake_python=str(fake_python),
            test_root=str(tmp_path),
        )
    )
    assert uv.resolve().is_relative_to(tmp_path.resolve())
    assert not uv.samefile(original_python)
    assert not uv.samefile(original_base)
    uv.chmod(0o700)
    site = env / "lib/python3.14/site-packages"
    for name, version, url, revision in (
        ("heinzel", __version__, REPO, f"v{__version__}"),
        ("heinzel_acme", "1.0.0", REPO + "-acme", "v1.0.0"),
    ):
        metadata = site / f"{name}-{version}.dist-info"
        metadata.mkdir(parents=True)
        (metadata / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n")
        (metadata / "direct_url.json").write_text(
            json.dumps({"url": url, "vcs_info": {"vcs": "git", "requested_revision": revision, "commit_id": "a" * 40}})
        )
    monkeypatch.setenv("PATH", f"{env / 'bin'}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(sys, "prefix", str(env))
    monkeypatch.setattr(sys, "executable", str(fake_python))
    # The probe adds -B when this interpreter writes no bytecode (installation_test covers both); a shell with
    # PYTHONDONTWRITEBYTECODE=1 must not change the arguments the fake interpreter checks.
    monkeypatch.setattr(sys, "dont_write_bytecode", False)
    return env


def github_releases(monkeypatch, *tags):
    """GitHub with the releases `tags`; its Latest, which Stable takes (ADR 0209), is the highest final one."""
    releases = "https://api.github.com/repos/example-org/heinzel/releases"

    def get_json(url, token, timeout):
        assert token is None
        if url == f"{releases}/latest":
            newest = max((tag for tag in tags if not Version(tag).is_prerelease), key=Version)
            page = f"https://github.com/example-org/heinzel/releases/tag/{newest}"
            return {"tag_name": newest, "html_url": page, "draft": False, "prerelease": False}
        assert url == f"{releases}?per_page=32&page=1"
        return [{"tag_name": tag, "draft": False, "prerelease": False} for tag in tags]

    monkeypatch.setattr(_github, "get_json", get_json)


@pytest.fixture
def app(make_kernel):
    return build(make_kernel(builtins=True))


def uv_log(env: Path) -> list[str]:
    log = env.parent.parent / "uv.log"
    return log.read_text().splitlines() if log.exists() else []


def test_update_help_explains_automatic_updates_desktop_handoff_and_progress(app):
    result = runner.invoke(app, ["system", "update", "--help"], env={"COLUMNS": "160"})
    assert result.exit_code == 0, result.output
    help_text = " ".join(result.stdout.split())
    assert "hz system config set hz.auto_update true" in help_text
    assert "About every 30 minutes" in help_text
    assert "hz app install" in help_text
    assert "each step goes to stderr as one JSON object per line" in help_text
    assert "2>&1" in help_text


def test_a_tag_pinned_install_updates_to_the_latest_release_and_keeps_plugins(app, env, monkeypatch, no_desktop_app):
    github_releases(monkeypatch, "v99.0.0", f"v{__version__}", "v99.1.0rc1")
    result = runner.invoke(app, ["system", "update"], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    lines = result.stdout.rstrip().splitlines()
    assert lines[:2] == [f" ✓ {'hz':<27}{__version__} → 99.0.0", f" ✓ {'heinzel-acme':<27}{KEPT}"]
    assert lines[2].startswith("Updated to hz 99.0.0 in ")
    assert lines[2].endswith(". What's new: hz system changelog --newer")
    assert lines[3:] == [AUTOMATIC]
    # Not a terminal: one line when each step starts and ends, on stderr, the same steps the web dialog shows.
    assert result.stderr.splitlines() == [
        "[1/2] hz ...",
        f"[1/2] hz: done ({__version__} → 99.0.0)",
        "[2/2] heinzel-acme: done (Kept at 1.0.0 (pinned to v1.0.0; newer releases not checked))",
    ]
    [command] = uv_log(env)
    assert command.startswith("tool install --reinstall --refresh ")
    assert command.endswith(f"heinzel @ git+{REPO}@v99.0.0 --with {PLUGIN}")
    assert "rev=v99.0.0" in (env / "uv-receipt.toml").read_text()


def test_json_carries_before_after_latest_and_the_pin(app, env, monkeypatch):
    github_releases(monkeypatch, "v99.0.0")
    invoked = runner.invoke(app, ["system", "update", "--json"])
    assert invoked.exit_code == 0, invoked.output
    result = json.loads(invoked.stdout)
    assert result["automatic"] == {
        "enabled": True,
        "channel": "stable",
        "check_every_minutes": 30,
        "core_min_age_hours": 6,
        "plugin_min_age_hours": 24,
        "next_check_at": None,
        "check_hold": SCHEDULE_UNAVAILABLE,
        "not_accepted": [],
    }
    # The steps go to stderr as one JSON object per line, so stdout stays exactly the result.
    events = [json.loads(line) for line in invoked.stderr.splitlines()]
    assert {event["event"] for event in events} == {"phase"}
    assert [event["state"] for event in events if event["id"] == "check"] == ["pending", "running", "done"]
    assert {k: result[k] for k in ("before", "after", "latest", "pinned_to", "updated")} == {
        "before": __version__,
        "after": "99.0.0",
        "latest": "99.0.0",
        "pinned_to": "v99.0.0",
        "updated": True,
    }


LATEST = stable_latest(__version__)
STANDS = "newest release" if __version__ == LATEST else f"stays, newer than {LATEST}"
"""How the installed hz stands to the newest stable release: a release candidate is never called that."""


def test_the_latest_release_installed_is_said_not_silent(app, env, monkeypatch):
    github_releases(monkeypatch, f"v{stable_latest(__version__)}")  # an rc is never its own Latest (ADR 0114)
    result = runner.invoke(app, ["system", "update"], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    assert result.stdout.rstrip().splitlines() == [
        f" ✓ {'hz ' + __version__:<27}{STANDS}",
        "Everything is up to date.",
    ]
    assert uv_log(env) == []


def test_the_output_names_the_next_automatic_check_and_what_it_holds_back(make_kernel, env, monkeypatch):
    """The web server's real next check and the releases its age gate holds back, in text and JSON (0ttc.1, 0ttc.2)."""
    github_releases(monkeypatch, f"v{stable_latest(__version__)}")  # an rc is never its own Latest (ADR 0114)
    at = datetime(2026, 11, 28, 21, 30, tzinfo=UTC)
    line = "heinzel-acme 1.1.0 waits: it is under 24 hours old; it installs itself from 2026-11-29 08:00 UTC."
    kernel = make_kernel(builtins=True)
    kernel.bind(WebService, SimpleNamespace(update_schedule=lambda: UpdateSchedule(next_check_at=at, held=[line])))
    app = build(kernel)
    result = runner.invoke(app, ["system", "update"], env={"COLUMNS": "80"})
    assert result.exit_code == 0, result.output
    assert result.stdout.rstrip().splitlines() == [
        f" ✓ {'hz ' + __version__:<27}{STANDS}",
        "Everything is up to date.",
        f"Next automatic update check: {at.astimezone():%Y-%m-%d %H:%M %Z}.",
        "Not installed automatically yet:",
        f"  {line}",
    ]
    assert all(len(text) <= 80 for text in result.stdout.splitlines()[:3])
    automatic = json.loads(runner.invoke(app, ["system", "update", "--json"]).stdout)["automatic"]
    assert (automatic["next_check_at"], automatic["check_hold"], automatic["not_accepted"]) == (
        "2026-11-28T21:30:00Z",
        None,
        [line],
    )
    held = UpdateSchedule(hold="Automatic updates are off.")
    kernel.bind(WebService, SimpleNamespace(update_schedule=lambda: held))
    lines = runner.invoke(build(kernel), ["system", "update"], env={"COLUMNS": "80"}).stdout.rstrip().splitlines()
    assert lines[2:] == ["No automatic update check is scheduled: Automatic updates are off."]


def test_a_main_pin_is_updated_in_place_to_the_newest_commit(app, env, monkeypatch, no_desktop_app):
    receipt = env / "uv-receipt.toml"
    receipt.write_text(receipt.read_text().replace(f"rev=v{__version__}", "rev=main"))
    (env / "main-version").write_text("99.0.0.dev7")
    github_releases(monkeypatch, "v0.0.1")
    result = runner.invoke(app, ["system", "update", "--channel", "main"], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    lines = result.stdout.rstrip().splitlines()
    assert lines[:2] == [f" ✓ {'hz':<27}{__version__} \u2192 99.0.0.dev7", f" ✓ {'heinzel-acme':<27}{KEPT}"]
    assert lines[3:] == [AUTOMATIC]
    [command] = uv_log(env)
    assert command.endswith(f"heinzel @ git+{REPO}@main --with {PLUGIN}")
    assert "rev=main" in receipt.read_text()


def test_a_branch_pin_is_left_alone_with_the_command_that_moves_it(app, env, monkeypatch):
    receipt = env / "uv-receipt.toml"
    receipt.write_text(receipt.read_text().replace(f"rev=v{__version__}", "rev=feature"))
    github_releases(monkeypatch, "v99.0.0")
    plan = json.loads(runner.invoke(app, ["system", "update", "--preview", "--json"]).stdout)["plan"]
    assert (plan["latest"], plan["target"]) == ("99.0.0", None)  # the preview promises no move either
    assert plan["core"].startswith(f"hz {__version__} stays. Pinned to feature; to get its newest commit run: ")
    result = runner.invoke(app, ["system", "update"], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    assert (
        f"Pinned to feature; to get its newest commit run: hz system update --source git+{REPO}@feature"
        in result.output
    )
    assert f"run hz system update --source git+{REPO}@v99.0.0 to switch to releases" in " ".join(result.output.split())
    assert uv_log(env) == []


def test_a_blocking_plugin_is_taken_out_and_hz_still_updates(app, env, monkeypatch):
    (env / "block").touch()
    github_releases(monkeypatch, "v99.0.0")
    result = runner.invoke(app, ["system", "update"], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    output = " ".join(result.output.split())
    assert f"✓ hz {__version__} → 99.0.0" in output
    assert "! heinzel-acme" in result.stdout
    assert f"hz system plugin add '{PLUGIN}' --confirm" in output
    first, second, third = uv_log(env)
    assert first == second  # kept at its spec, which fails too
    assert "--with" not in third  # then hz alone
    assert "rev=v99.0.0" in (env / "uv-receipt.toml").read_text()


def test_json_reports_each_plugin(app, env, monkeypatch):
    (env / "block").touch()
    github_releases(monkeypatch, "v99.0.0")
    invoked = runner.invoke(app, ["system", "update", "--json"])
    assert invoked.exit_code == 0, invoked.output
    [acme] = json.loads(invoked.stdout)["plugins"]
    assert (acme["distribution"], acme["status"], acme["disabled"]) == ("heinzel-acme", "failed", True)
    assert acme["next"] == [f"hz system plugin add '{PLUGIN}' --confirm"]


def test_channel_release_switches_a_main_pin_to_the_newest_release(app, env, monkeypatch):
    receipt = env / "uv-receipt.toml"
    receipt.write_text(receipt.read_text().replace(f"rev=v{__version__}", "rev=main"))
    github_releases(monkeypatch, "v99.0.0")
    result = runner.invoke(app, ["system", "update"], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    assert result.stdout.rstrip().splitlines()[0] == f" ✓ {'hz':<27}{__version__} \u2192 99.0.0"
    assert "rev=v99.0.0" in receipt.read_text()


def test_existing_constraints_are_used_for_real_fake_uv_subprocess(app, env, monkeypatch):
    receipt = env / "uv-receipt.toml"
    receipt.write_text(receipt.read_text() + 'constraints = [{name = "heinzel-acme", specifier = "<2"}]\n')
    github_releases(monkeypatch, "v99.0.0")
    result = runner.invoke(app, ["system", "update"])
    assert result.exit_code == 0, result.output
    assert "--constraints" in uv_log(env)[0]


def test_wrong_installed_source_never_starts_the_changed_interpreter(app, env, monkeypatch):
    (env / "wrong-source").touch()

    def files() -> dict[Path, bytes]:
        return {path: path.read_bytes() for path in env.rglob("*") if path.is_file()}

    before = files()
    github_releases(monkeypatch, "v99.0.0")
    result = runner.invoke(app, ["system", "update"])
    assert result.exit_code != 0
    assert len(uv_log(env)) == 1  # it did install the wrong source
    assert not (env.parent.parent / "post-uv-probes").exists()
    assert files() == before  # and it is gone again


# One update for everything: the plan, the question on a terminal, and the answers in advance.


@pytest.fixture(autouse=True)
def no_desktop_app(tmp_path, monkeypatch):
    """A home without a desktop app, so no machine's own app adds a question or a step to these runs."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))


PLAN = (
    f"hz {__version__} → 99.0.0\nPlugins:\n  heinzel-acme: kept at 1.0.0. Pinned to v1.0.0, which names no release "
    "to follow; an update leaves it as it is."
)


def test_a_preview_shows_the_plan_and_changes_nothing(app, env, monkeypatch, no_desktop_app):
    github_releases(monkeypatch, "v99.0.0", f"v{__version__}")
    result = runner.invoke(app, ["system", "update", "--preview"], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    assert result.stdout.strip() == (f"{PLAN}\nThis was a preview; nothing was changed.\nTo update: hz system update")
    assert uv_log(env) == []


def test_a_preview_as_json_carries_the_plan_for_scripts_and_the_app(app, env, monkeypatch, no_desktop_app):
    github_releases(monkeypatch, "v99.0.0", f"v{__version__}")
    result = runner.invoke(app, ["system", "update", "--preview", "--json"])
    assert result.exit_code == 0, result.output
    answer = json.loads(result.stdout)
    assert (answer["previewed"], answer["updated"], answer["next"]) == (True, False, ["hz system update"])
    assert answer["plan"]["latest"] == "99.0.0"
    assert [(p["distribution"], p["action"]) for p in answer["plan"]["plugins"]] == [("heinzel-acme", "kept")]
    assert answer["plan"]["desktop"] is False
    assert uv_log(env) == []


def test_on_a_terminal_nothing_is_asked_and_the_update_just_runs(app, env, monkeypatch, no_desktop_app):
    from heinzel.heads.cli import _command

    github_releases(monkeypatch, "v99.0.0", f"v{__version__}")
    monkeypatch.setattr(_command, "has_terminal", lambda: True)
    result = runner.invoke(app, ["system", "update"], input="", env={"COLUMNS": "200"})  # no answer is ever read
    assert result.exit_code == 0, result.output
    assert "[Y/n]" not in result.stdout
    assert "Update now?" not in result.stdout
    assert " ✓ hz" in result.stdout
    assert len(uv_log(env)) == 1


def test_yes_updates_without_a_question_where_nobody_can_answer(app, env, monkeypatch, no_desktop_app):
    github_releases(monkeypatch, "v99.0.0", f"v{__version__}")
    result = runner.invoke(app, ["system", "update", "--yes"], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    assert "[Y/n]" not in result.stdout  # `--yes` is accepted and does nothing
    assert result.stdout.startswith(f" ✓ {'hz':<27}{__version__} → 99.0.0")
    assert len(uv_log(env)) == 1


def test_json_on_a_terminal_asks_nothing(app, env, monkeypatch, no_desktop_app):
    from heinzel.heads.cli import _command

    github_releases(monkeypatch, "v99.0.0", f"v{__version__}")
    monkeypatch.setattr(_command, "has_terminal", lambda: True)
    result = runner.invoke(app, ["system", "update", "--json"])
    assert result.exit_code == 0, result.output
    answer = json.loads(result.stdout)
    assert (answer["updated"], answer["after"], answer["plan"]["latest"]) == (True, "99.0.0", "99.0.0")


def test_yes_with_the_token_of_the_previewed_plan_installs_and_a_stale_token_changes_nothing(
    app, env, monkeypatch, no_desktop_app
):
    github_releases(monkeypatch, "v99.0.0", f"v{__version__}")
    shown = json.loads(runner.invoke(app, ["system", "update", "--preview", "--json"]).stdout)["plan"]["token"]
    assert len(shown) == 32
    stale = runner.invoke(app, ["system", "update", "--yes", "--plan", "0" * 32, "--json"])
    assert stale.exit_code == 0, stale.output
    answer = json.loads(stale.stdout)
    assert (answer["updated"], answer["previewed"], answer["plan"]["token"]) == (False, True, shown)
    assert answer["message"] == "The plan changed since it was shown, so nothing was changed. This is the plan now."
    assert uv_log(env) == []
    agreed = runner.invoke(app, ["system", "update", "--yes", "--plan", shown, "--json"])
    assert agreed.exit_code == 0, agreed.output
    assert json.loads(agreed.stdout)["after"] == "99.0.0"
    assert len(uv_log(env)) == 1


def test_a_release_that_appears_between_the_plan_and_the_agreement_is_never_installed_unseen(
    app, env, monkeypatch, no_desktop_app
):
    github_releases(monkeypatch, "v99.0.0", f"v{__version__}")
    shown = json.loads(runner.invoke(app, ["system", "update", "--preview", "--json"]).stdout)["plan"]["token"]
    github_releases(monkeypatch, "v99.1.0", "v99.0.0", f"v{__version__}")  # uploaded while the person read the plan
    result = runner.invoke(app, ["system", "update", "--yes", "--plan", shown, "--json"])
    assert result.exit_code == 0, result.output
    answer = json.loads(result.stdout)
    assert (answer["updated"], answer["previewed"], answer["plan"]["latest"]) == (False, True, "99.1.0")
    assert uv_log(env) == []


def test_the_text_output_knows_the_words_of_a_web_server_that_did_not_answer():
    from heinzel.modules.system import _render

    assert _render.UNANSWERED == SCHEDULE_UNAVAILABLE
