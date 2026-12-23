"""Release entry points refuse missing summaries before doing release work."""

import os
import re
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from heinzel.testing import process_hang, scaled

pytestmark = pytest.mark.unit
REPO = Path(__file__).resolve().parents[2]
UI_PLANNER = runpy.run_path(str(REPO / "scripts/prepare_release_ui.py"))


@pytest.mark.parametrize("intro", [None, "", " \t\n "])
@pytest.mark.parametrize("entry", ["script", "release", "release-local", "workflow"])
def test_blank_summary_cannot_start_a_release(tmp_path: Path, intro: str | None, entry: str):
    calls = tmp_path / "calls"
    for name in ("gh", "uv", "git", "mktemp"):
        stub = tmp_path / name
        stub.write_text(f'#!/bin/sh\nprintf "%s\\n" "{name}" >> "$CALLS"\nexit 1\n')
        stub.chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", CALLS=str(calls))
    env.pop("INTRO", None)
    # The release target invokes the hook under a parent `make ... INTRO=...`. Do not let GNU make's recursive
    # command-line overrides make this fresh, intentionally argument-free invocation look like it got a summary.
    env.pop("MAKEFLAGS", None)
    env.pop("MAKEOVERRIDES", None)
    if intro is not None:
        env["INTRO"] = intro
    if entry == "workflow":
        workflow = yaml.safe_load((REPO / ".github/workflows/prepare-release.yml").read_text())
        step = workflow["jobs"]["pull-request"]["steps"][0]
        assert step["name"] == "Require a release summary"
        env.setdefault("INTRO", "")
        command = ["bash", "-e", "-c", step["run"]]
    elif entry == "script":
        command = ["bash", str(REPO / "scripts/release.sh"), "patch", "--open-pr"]
    else:
        shutil.copyfile(REPO / "Makefile", tmp_path / "Makefile")
        command = ["make", "--no-print-directory", entry]
    result = subprocess.run(
        command, cwd=tmp_path, env=env, capture_output=True, text=True, check=False, timeout=process_hang()
    )
    assert result.returncode != 0
    assert "is required" in result.stderr
    # Make reads remote names while parsing; it must never dispatch or invoke release tooling.
    assert not calls.exists() or calls.read_text().splitlines() == ["git"]


@pytest.mark.parametrize("entry", ["release", "release-local"])
def test_make_passes_summary_as_data(tmp_path: Path, entry: str):
    shutil.copyfile(REPO / "Makefile", tmp_path / "Makefile")
    gh = tmp_path / "gh"
    gh.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$ARGS"\nexit 7\n')
    gh.chmod(0o755)
    script = tmp_path / "scripts/release.sh"
    script.parent.mkdir()
    script.write_text('printf "%s\\n" "$INTRO" > "$ARGS"; exit 7\n')
    summary = 'Settings improve. $(shell touch INJECTED) `touch INJECTED` "quoted"'
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", ARGS=str(tmp_path / "args"))
    env.pop("INTRO", None)
    subprocess.run(
        ["make", "--no-print-directory", entry, f"INTRO={summary}"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        check=False,
        timeout=process_hang(),
    )
    expected = f"intro={summary}" if entry == "release" else summary
    assert (tmp_path / "args").read_text().splitlines()[-1] == expected
    assert not (tmp_path / "INJECTED").exists()


def test_dispatch_requires_summary_input():
    workflow = yaml.safe_load((REPO / ".github/workflows/prepare-release.yml").read_text())
    # PyYAML's YAML 1.1 loader treats the unquoted GitHub Actions key `on` as True.
    assert workflow[True]["workflow_dispatch"]["inputs"]["intro"]["required"] is True


@pytest.mark.parametrize(
    ("project", "versions", "plan", "calls"),
    [
        ("heinzel", ("0.9.19", "0.9.20"), "known", ["prices", "plan", "switch", "check", "bump"]),
        ("heinzel", ("0.9.20", "0.9.21"), "new", ["prices", "plan", "switch", "apply", "check", "bump"]),
        ("heinzel", ("0.9.21", "0.9.21"), "new", ["prices", "plan", "switch", "apply", "check", "lock"]),
        ("heinzel", ("0.9.20", "0.9.21"), "refused", ["prices", "plan"]),
        ("heinzel", ("0.9.20", "0.9.21"), "stale-prices", ["prices"]),
        ("heinzel-example", ("0.9.20", "0.9.21"), "plugin", ["switch", "bump"]),
    ],
)
def test_core_records_the_exact_ui_contract_in_the_release_branch(tmp_path, project, versions, plan, calls):
    current, version = versions
    git = tmp_path / "git"
    git.write_text(
        """#!/bin/sh
case "$1 $2" in
  'status --porcelain'|'fetch --tags') exit 0 ;;
  'rev-parse --abbrev-ref') echo main ;;
  'rev-parse -q') exit 1 ;;
  'tag --merged') echo v0.9.20 ;;
  'switch --quiet') echo switch >> "$CALLS" ;;
  'apply --index') echo apply >> "$CALLS"; exec "$REAL_GIT" apply "$3" ;;
  *) exit 98 ;;
esac
"""
    )
    uv = tmp_path / "uv"
    uv.write_text(
        """#!/bin/sh
case "$*" in
  *'bump-my-version show current_version') echo "$CURRENT" ;;
  *'bump-my-version show --increment patch new_version') echo "$NEXT" ;;
  *'git-cliff --offline --bumped-version') echo v0.9.22 ;;
  'run --frozen --no-sync --no-build python scripts/release_version.py '*)
    shift 6
    exec "$TEST_PYTHON" "$VERSION_SCRIPT" "$@"
    ;;
  'version --color never') printf '%s %s\n' "$PROJECT" "$CURRENT" ;;
  'run --frozen --no-sync --no-build python -I scripts/price_freshness.py')
    echo prices >> "$CALLS"
    if [ "$PLAN" = stale-prices ]; then exit 1; fi
    ;;
  'run --frozen --no-sync --no-build python -I scripts/prepare_release_ui.py '*)
    echo plan >> "$CALLS"
    test "$*" = "run --frozen --no-sync --no-build python -I scripts/prepare_release_ui.py $NEXT" || exit 97
    if [ "$PLAN" = refused ]; then exit 1; fi
    cat planned.patch
    ;;
  'run --frozen --no-sync --no-build python -I scripts/acceptance/run_acceptance.py --check-foreground-ui '*)
    shift 5
    echo check >> "$CALLS"
    exec "$TEST_PYTHON" "$@"
    ;;
  *'bump-my-version bump '*) echo bump >> "$CALLS"; exit 29 ;;
  'lock --quiet') echo lock >> "$CALLS"; exit 29 ;;
  *) exit 99 ;;
esac
"""
    )
    for stub in (git, uv):
        stub.chmod(0o755)
    harness = tmp_path / "scripts/acceptance/run_acceptance.py"
    original = (REPO / "scripts/acceptance/run_acceptance.py").read_text()
    previous = '    "0.9.20": ("ui", "serve"),\n'
    before, opening, remainder = original.partition("FOREGROUND_UI = {\n")
    _, closing, after = remainder.partition("}\n")
    assert opening
    assert closing
    original = before + opening + previous + closing + after
    if project == "heinzel":
        harness.parent.mkdir(parents=True)
        harness.write_text(original)
        (tmp_path / "planned.patch").write_text(UI_PLANNER["policy_patch"](harness, version))
    events = tmp_path / "calls"
    env = dict(
        os.environ,
        PATH=f"{tmp_path}:{os.environ['PATH']}",
        INTRO="A release summary",
        CURRENT=current,
        NEXT=version,
        PROJECT=project,
        PLAN=plan,
        CALLS=str(events),
        REAL_GIT=shutil.which("git") or "git",
        TEST_PYTHON=sys.executable,
        VERSION_SCRIPT=str(REPO / "scripts/release_version.py"),
    )
    result = subprocess.run(
        ["bash", str(REPO / "scripts/release.sh"), "auto" if current == version else "patch", "--open-pr"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=process_hang(),
    )
    assert result.returncode == (1 if plan in {"refused", "stale-prices"} else 29), result.stderr
    assert events.read_text().splitlines() == calls
    if plan == "new":
        expected = original.replace(previous, previous + f'    "{version}": ("ui", "serve"),\n')
        assert harness.read_text() == expected
    elif project == "heinzel":
        assert harness.read_text() == original


@pytest.mark.parametrize("version", ["0.9.21.dev1", "0.9.021", "v0.9.21", "0.9.21rc0", "0.9.21RC1", "0.9.21rc01"])
def test_ui_policy_patch_requires_a_canonical_version(version):
    with pytest.raises(ValueError, match="exact Core version"):
        UI_PLANNER["policy_patch"](REPO / "scripts/acceptance/run_acceptance.py", version)


def test_a_release_candidate_gets_its_own_explicit_ui_policy_row(tmp_path):
    """The sm release driver checks the release PR for exactly one explicit row of the candidate."""
    harness = tmp_path / "run_acceptance.py"
    harness.write_text('FOREGROUND_UI = {\n    "0.9.21": ("ui", "serve"),\n}\n')
    patch = UI_PLANNER["policy_patch"](harness, "0.9.22rc1")
    assert '+    "0.9.22rc1": ("ui", "serve"),' in patch.splitlines()
    assert [line for line in patch.splitlines() if line.startswith(("+ ", "-     ", "+    "))] == [
        '+    "0.9.22rc1": ("ui", "serve"),'
    ]


def test_ui_policy_patch_refuses_conflicting_existing_version(tmp_path):
    harness = tmp_path / "run_acceptance.py"
    harness.write_text('FOREGROUND_UI = {\n    "0.9.21": ("ui", "open"),\n}\n')
    with pytest.raises(ValueError, match="conflicting foreground UI"):
        UI_PLANNER["policy_patch"](harness, "0.9.21")


@pytest.mark.parametrize("defect", ["alias", "hidden", "hidden-parent", "missing-option", "duplicate"])
def test_ui_policy_probe_refuses_unverified_command_metadata(defect):
    serve = {
        "command": "hz ui open" if defect == "alias" else "hz ui serve",
        "hidden": defect == "hidden",
        "deprecated": False,
        "parameters": [{"opts": ["--port"], "secondary_opts": [] if defect == "missing-option" else ["--no-browser"]}],
    }
    commands = [serve, serve] if defect == "duplicate" else [serve]
    ui = {"command": "hz ui", "hidden": defect == "hidden-parent", "deprecated": False, "commands": commands}
    metadata = {"schema_version": 1, "root": {"commands": [ui]}}
    with pytest.raises(ValueError, match="does not verify the reviewed foreground contract"):
        UI_PLANNER["verify_foreground"](metadata)


def _release_sh(
    tmp_path: Path, bump: str, current: str, tags: str = "v0.9.97\nv0.9.98"
) -> subprocess.CompletedProcess[str]:
    """release.sh with stub git and uv: a clean main at `current` with the release `tags`.

    The version order check runs the real scripts/release_version.py; any other uv call stops with exit 9.
    """
    (tmp_path / "git").write_text(
        '#!/bin/sh\ncase "$*" in "rev-parse --abbrev-ref HEAD") echo main;; rev-parse*) exit 1;;'
        ' "tag --merged HEAD"*) printf "%s\\n" "$TAGS";; esac\n'
    )
    (tmp_path / "uv").write_text(
        f'#!/bin/sh\ncase "$*" in *"bump-my-version show current_version"*) echo {current}; exit 0;;\n'
        f'  *"scripts/release_version.py exact"*) shift 6;\n'
        f'    exec "{sys.executable}" -I "{REPO}/scripts/release_version.py" "$@";;\n'
        'esac\necho "uv $*" >&2\nexit 9\n'
    )
    for name in ("git", "uv"):
        (tmp_path / name).chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", INTRO="A release.", TAGS=tags)
    return subprocess.run(
        ["bash", str(REPO / "scripts/release.sh"), bump],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=process_hang(),
    )


@pytest.mark.parametrize(
    "bump", ["0.9.99rc0", "0.9.99RC1", "0.9.99rc01", "0.9.99rc", "1.0rc1", "0.9.99.dev1", "v0.9.99", "0.9.099", "fix"]
)
def test_the_release_script_refuses_a_malformed_version_before_any_work(tmp_path: Path, bump: str):
    result = _release_sh(tmp_path, bump, "0.9.98")
    assert result.returncode == 1
    assert "bump must be auto, patch, minor, major or an exact version" in result.stderr


@pytest.mark.parametrize(
    ("bump", "current"), [("0.9.99rc1", "0.9.98"), ("0.9.99rc2", "0.9.99rc1"), ("0.9.99", "0.9.99rc1")]
)
def test_the_release_script_takes_an_exact_version(tmp_path: Path, bump: str, current: str):
    result = _release_sh(tmp_path, bump, current)
    assert result.returncode == 9  # past the version: the next step is the project's own tooling
    assert "error:" not in result.stderr


@pytest.mark.parametrize(
    ("bump", "current", "reason"),
    [
        ("0.9.98rc1", "0.9.98", "lower than the current version 0.9.98"),  # a candidate of a released final
        ("0.9.97rc1", "0.9.98", "lower than the current version"),
        ("0.1.0", "0.9.98", "lower than the current version"),
        ("0.9.99rc1", "0.9.99rc2", "lower than the current version 0.9.99rc2"),
        ("0.9.98", "0.9.98", "not above the released 0.9.98"),
        ("0.9.100rc1", "0.9.98", "not (a release candidate of) the next patch"),
        ("0.9.100", "0.9.98", "not (a release candidate of) the next patch"),
        ("99.0.0", "0.9.98", "not (a release candidate of) the next patch"),
        ("0.11.0rc1", "0.9.98", "not (a release candidate of) the next patch"),
    ],
)
def test_an_exact_version_only_moves_up_to_the_next_version(tmp_path: Path, bump: str, current: str, reason: str):
    result = _release_sh(tmp_path, bump, current)
    assert result.returncode == 1
    assert reason in result.stderr
    assert f"the exact version {bump} is refused" in result.stderr


@pytest.mark.parametrize("bump", ["auto", "patch", "minor", "major"])
def test_from_a_release_candidate_only_an_exact_version_is_taken(tmp_path: Path, bump: str):
    """`patch` from 0.9.99rc1 would give 0.9.100 and skip the final 0.9.99."""
    result = _release_sh(tmp_path, bump, "0.9.99rc1")
    assert result.returncode == 1
    assert "is a release candidate: give the exact next version" in result.stderr


def _bump_config() -> dict:
    import tomllib

    return tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["tool"]


@pytest.mark.parametrize(
    ("version", "parts"),
    [("0.9.99", ("0", "9", "99", None)), ("0.9.99rc1", ("0", "9", "99", "1")), ("1.0.0rc12", ("1", "0", "0", "12"))],
)
def test_the_version_bump_parses_and_writes_a_release_candidate(version: str, parts: tuple):
    import re

    bump = _bump_config()["bumpversion"]
    match = re.search(bump["parse"], version)
    assert match is not None
    assert match.group("major", "minor", "patch", "rc") == parts
    values = dict(match.groupdict(), rc=match["rc"] or bump["parts"]["rc"]["optional_value"])
    written = next(
        form.format(**values)
        for form in bump["serialize"]
        if "{rc}" not in form or values["rc"] != bump["parts"]["rc"]["optional_value"]
    )
    assert written == version


@pytest.mark.parametrize(
    "version", ["0.9.99rc0", "0.9.99RC1", "0.9.99rc01", "0.9.99rc", "1.0rc1", "0.9.99.dev1", "x0.9.99"]
)
def test_the_version_bump_refuses_a_malformed_version(version: str):
    """bump-my-version searches with `parse`; unanchored, `0.9.99rc01` would silently become the final 0.9.99."""
    import re

    assert re.search(_bump_config()["bumpversion"]["parse"], version) is None


@pytest.mark.parametrize(("tag", "boundary"), [("v0.9.98", True), ("v1.0.0", True), ("v0.9.99rc1", False)])
def test_a_final_changelog_section_spans_its_release_candidates(tag: str, boundary: bool):
    import re

    assert bool(re.search(_bump_config()["git-cliff"]["git"]["tag_pattern"], tag)) is boundary


def _check_foreground_ui(harness: Path, version: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", str(harness), "--check-foreground-ui", version],
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(30),
    )


def _unregistered_candidate(harness: Path) -> str:
    """An rc above every registered version: the release tooling registers only the version it cuts, never this one."""
    from packaging.version import Version

    highest = max(map(Version, runpy.run_path(str(harness))["FOREGROUND_UI"]))
    major, minor, micro = highest.release
    return f"{major}.{minor}.{micro + 1}rc1"


@pytest.mark.parametrize("live", [None, "0.9.99rc1"], ids=["main", "rc-release-pr"])
def test_the_foreground_contract_stops_an_unregistered_release_candidate_and_passes_a_registered_one(
    tmp_path: Path, live: str | None
):
    """The stop before publication (release.sh and publish.yml) refuses every rc without its reviewed row.

    The rc release PR itself adds its row (`prepare_release_ui.py`), so the refused rc is derived from the table, never
    the version being released, and the registered rc passes: the sentinel must not block its own release PR.
    """
    harness = tmp_path / "run_acceptance.py"
    shutil.copyfile(REPO / "scripts/acceptance/run_acceptance.py", harness)
    if live is not None and live not in runpy.run_path(str(harness))["FOREGROUND_UI"]:
        harness.write_text(_with_row(harness, live))  # the rc release PR's own row, as on its branch
    unregistered = _unregistered_candidate(harness)
    refused = _check_foreground_ui(harness, unregistered)
    assert refused.returncode == 1
    assert "No reviewed foreground UI command" in refused.stdout + refused.stderr
    registered = live or unregistered
    if registered not in runpy.run_path(str(harness))["FOREGROUND_UI"]:
        harness.write_text(_with_row(harness, registered))
    assert _check_foreground_ui(harness, registered).returncode == 0
    assert _check_foreground_ui(harness, _unregistered_candidate(harness)).returncode == 1


def _with_row(harness: Path, version: str) -> str:
    """The harness with exactly the row the release PR adds for `version`, as `prepare_release_ui.py` plans it."""
    source = harness.read_text()
    before, opening, remainder = source.partition("FOREGROUND_UI = {\n")
    table, closing, after = remainder.partition("}\n")
    assert opening
    assert closing
    assert UI_PLANNER["policy_patch"](harness, version)
    return before + opening + table + f'    "{version}": ("ui", "serve"),\n' + closing + after


@pytest.mark.parametrize(
    ("start", "steps"),
    # Together every kind of step: final to candidate, candidate to candidate, and either candidate to the final.
    [("0.9.98", ("0.9.99rc1", "0.9.99")), ("0.9.99rc1", ("0.9.99rc2", "0.9.99"))],
    ids=["from-a-final", "from-a-candidate"],
)
def test_a_candidate_bump_keeps_copier_at_the_last_final_and_the_final_bumps_it(
    tmp_path: Path, start: str, steps: tuple[str, ...]
):
    """The sm release driver checks exactly this: rc1 and rc2 leave copier.yml at 0.9.98, the final 0.9.99 bumps it.

    The fixture starts from `start`, not from the live version, so main and an rc release PR run the same test.
    """
    script = (REPO / "scripts/release.sh").read_text(encoding="utf-8")
    keep = 'if [[ "$next" == *rc* && -f copier.yml ]]; then git checkout --quiet -- copier.yml; fi'
    assert script.index("bump-my-version bump") < script.index(keep) < script.index("make --no-print-directory fix")
    (tmp_path / "agent-skills/.claude-plugin").mkdir(parents=True)
    for name in ("pyproject.toml", "copier.yml", "agent-skills/.claude-plugin/plugin.json"):
        shutil.copyfile(REPO / name, tmp_path / name)
    current = _bump_config()["bumpversion"]["current_version"]
    for name in ("pyproject.toml", "agent-skills/.claude-plugin/plugin.json"):
        text = (tmp_path / name).read_text()
        assert f'"{current}"' in text
        (tmp_path / name).write_text(text.replace(f'"{current}"', f'"{start}"'))
    last_final = "0.9.98"
    copier_line = re.compile(r'default: "[^"]*" # bumped by the release process')
    copier_text = (tmp_path / "copier.yml").read_text()
    assert copier_line.search(copier_text)
    (tmp_path / "copier.yml").write_text(
        copier_line.sub(f'default: "{last_final}" # bumped by the release process', copier_text)
    )
    git = ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid"]

    # The real bump-my-version of the `test` group; no user or system git configuration reaches the fixture.
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)

    def run(*argv: str) -> None:
        done = subprocess.run(
            argv, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=scaled(30), check=False
        )
        assert done.returncode == 0, f"{argv}: {done.stdout}{done.stderr}"

    run("git", "init", "-q")
    run(*git, "add", "-A")
    run(*git, "commit", "-qm", "base")
    for version in steps:
        copier = last_final if "rc" in version else version
        run(
            sys.executable,
            "-m",
            "bumpversion",
            "bump",
            "--new-version",
            version,
            "--no-commit",
            "--no-tag",
            "--allow-dirty",
        )
        if "rc" in version:
            run("git", "checkout", "--quiet", "--", "copier.yml")
        assert f'default: "{copier}" # bumped by the release process' in (tmp_path / "copier.yml").read_text()
        assert f'"version": "{version}"' in (tmp_path / "agent-skills/.claude-plugin/plugin.json").read_text()
        assert f'name = "heinzel"\nversion = "{version}"' in (tmp_path / "pyproject.toml").read_text()
        run(*git, "commit", "-qam", version)
