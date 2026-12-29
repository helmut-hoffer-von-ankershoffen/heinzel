"""The acceptance harness's verdict logic, without network or installs (scripts/acceptance/)."""

import argparse
import ast
import contextlib
import http.client
import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
import urllib.error
import zipfile
from email.message import Message
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = pytest.mark.unit

HARNESS = Path(__file__).resolve().parents[2] / "scripts" / "acceptance"


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"acceptance_{name}", HARNESS / f"{name}.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


harness = load("run_acceptance")
summary = load("summary")
UNKNOWN_FOREGROUND_VERSION = f"{max(int(version.split('.')[0]) for version in harness.FOREGROUND_UI) + 1}.0.0"


@pytest.mark.parametrize(
    ("selected", "effective", "active", "keep_off", "passes"),
    [
        ("off", "off", "off", False, True),  # .55 default
        ("singularity", "singularity", "singularity", False, True),  # .56 default with the theme installed
        ("off", "off", "off", True, True),  # an explicit preference retained by the update
        ("singularity", "singularity", "singularity", True, False),  # lost explicit Off
        ("off", "singularity", "singularity", False, False),
        ("off", "off", "singularity", False, False),
        ("other", "other", "other", False, False),
    ],
)
def test_sound_choice_validation_distinguishes_defaults_from_explicit_off(
    selected, effective, active, keep_off, passes
):
    sound = {
        "selected": selected,
        "effective": effective,
        "soundscapes": [
            {"name": name, "selected": name == active, "effective": name == active}
            for name in ("off", "singularity", "other")
        ],
    }
    if passes:
        assert harness.verify_sound_choice(sound, keep_sound_off=keep_off) == selected
    else:
        with pytest.raises(harness.StepFailed, match=r"[Ss]oundscape"):
            harness.verify_sound_choice(sound, keep_sound_off=keep_off)


def run(**overrides):
    args = {
        "diagnostic_explicit_profile": False,
        "bootstrap": "literal",
        "candidate_wheel": None,
        "candidate_wheel_url": None,
    }
    return SimpleNamespace(**(args | overrides))


def cases(**statuses: str) -> dict:
    """Every case passes unless a status is given for it, e.g. cases(**{"3": "FAIL"})."""
    result = {ident: {"status": "PASS"} for ident in harness.CASES}
    result.update({ident: {"status": status} for ident, status in statuses.items()})
    return result


def test_a_clean_literal_run_is_accepted_and_unprovable_cases_are_named():
    assert harness.verdict(run(), cases()) == "ACCEPTED"
    mixed = cases(**{"11": "UNPROVABLE", "12": "UNPROVABLE"})
    assert harness.verdict(run(), mixed) == "ACCEPTED_EXCEPT_UNPROVABLE"
    assert harness.verdict(run(), cases(**{"13": "SKIPPED"})) == "ACCEPTED_EXCEPT_UNPROVABLE"


def test_a_failure_or_refusal_rejects_and_a_failure_wins_over_a_refusal():
    assert harness.verdict(run(), cases(**{"3": "FAIL"})) == "REJECTED"
    assert harness.verdict(run(), cases(**{"8": "REFUSED"})) == "REFUSED"
    assert harness.verdict(run(), cases(**{"3": "FAIL", "8": "REFUSED"})) == "REJECTED"


def test_a_subset_of_cases_is_partial_not_accepted():
    assert harness.verdict(run(), {"2": {"status": "PASS"}}) == "PARTIAL_PASS"


@pytest.mark.parametrize(
    "options",
    [
        {"diagnostic_explicit_profile": True},
        {"bootstrap": "explicit"},
        {"bootstrap": "candidate-app"},
        {"candidate_wheel": Path("heinzel.whl")},
    ],
)
def test_a_candidate_or_diagnostic_run_never_reads_as_a_public_path_pass(options):
    assert harness.verdict(run(**options), cases()) == "NOT_ACCEPTANCE_DIAGNOSTIC"
    assert harness.verdict(run(**options), cases(**{"3": "FAIL"})) == "NOT_ACCEPTANCE_DIAGNOSTIC"


def test_a_release_candidate_run_has_its_own_labels():
    release = run(candidate_wheel_url="https://example.invalid/heinzel.whl")
    assert harness.verdict(release, cases()) == "CANDIDATE_ACCEPTED"
    skipped = cases(**{"1": "SKIPPED", "5": "SKIPPED", "13": "SKIPPED"})
    assert harness.verdict(release, skipped) == "CANDIDATE_ACCEPTED_EXCEPT_UNPROVABLE"
    assert harness.verdict(release, cases(**{"6": "FAIL"})) == "CANDIDATE_REJECTED"
    assert harness.verdict(release, cases(**{"6": "REFUSED"})) == "REFUSED"
    assert harness.verdict(release, {"2": {"status": "PASS"}}) == "CANDIDATE_PARTIAL"
    labels = {harness.verdict(release, c) for c in (cases(), skipped, cases(**{"6": "FAIL"}))}
    assert not labels & {"ACCEPTED", "ACCEPTED_EXCEPT_UNPROVABLE", "REJECTED", "PARTIAL_PASS"}


@pytest.mark.parametrize(
    ("label", "code"),
    [
        ("ACCEPTED", 0),
        ("ACCEPTED_EXCEPT_UNPROVABLE", 0),
        ("PARTIAL_PASS", 0),
        ("CANDIDATE_ACCEPTED", 0),
        ("CANDIDATE_ACCEPTED_EXCEPT_UNPROVABLE", 0),
        ("REJECTED", 1),
        ("REJECTED_ISOLATION", 1),
        ("CANDIDATE_REJECTED", 1),
        ("NOT_ACCEPTANCE_DIAGNOSTIC", 1),
        ("INCOMPLETE", 1),
        ("PREFLIGHT_FAILED", 2),
        ("REFUSED", 3),
    ],
)
def test_the_exit_code_fails_the_job_unless_the_verdict_passes(label, code):
    assert harness.exit_code(label) == code


@pytest.mark.parametrize(
    ("version", "final"),
    [
        ("0.9.9", True),
        ("10.20.30", True),
        ("0.9.10.dev1234", False),
        ("0.10.0.dev3", False),
        ("1.0.0rc1", False),
        ("1.0.0a2", False),
        ("1.0.0.post1", False),
        ("1.0.0+local", False),
        ("1.0", False),
        ("published", False),
        ("", False),
        (None, False),
    ],
)
def test_only_x_y_z_is_a_final_version(version, final):
    assert harness.is_final_version(version) is final


@pytest.mark.parametrize(
    ("version", "command"),
    [
        ("0.9.66", ["ui", "serve"]),
        ("0.9.67", ["ui", "serve"]),
        ("0.9.68", ["ui", "serve"]),
        ("0.9.69", ["ui", "serve"]),
    ],
)
def test_installed_metadata_selects_the_canonical_foreground_command(version, command, tmp_path):
    calls = []
    session = object()

    def installed_version(argv, label, deadline):
        calls.append((argv, label, deadline))
        return 0, version + "\n", ""

    def foreground(argv, label):
        calls.append((argv, label))
        return session

    case = SimpleNamespace(
        prefix=tmp_path / "tools/heinzel",
        bin=tmp_path / "bin",
        expect_version=version,
        run=installed_version,
        foreground=foreground,
    )
    assert harness.ui_app(case, "plugin-ui") is session
    assert calls == [
        (
            [
                str(case.prefix / "bin/python"),
                "-I",
                "-c",
                "from importlib.metadata import version; print(version('heinzel'))",
            ],
            "plugin-ui-installed-version",
            harness.SHORT_DEADLINE,
        ),
        ([str(case.bin / "hz"), *command], "plugin-ui"),
    ]


@pytest.mark.parametrize(
    ("installed", "expected"),
    [
        ("0.9.65", "0.9.66"),
        ("0.9.66", "0.9.65"),
        *[
            (installed, expected)
            for installed in ("0.9.66", "0.9.67", "0.9.68", "0.9.69")
            for expected in ("0.9.66", "0.9.67", "0.9.68", "0.9.69")
            if installed != expected
        ],
        (UNKNOWN_FOREGROUND_VERSION, UNKNOWN_FOREGROUND_VERSION),
        *[
            (f"0.9.{patch}{suffix}", f"0.9.{patch}{suffix}")
            for patch in (66, 67, 68, 69)
            for suffix in ("+local", ".dev1", "rc1")
        ],
        # ADR 0180: an app older than 0.9.66 is no starting point, so the harness knows no command for it.
        *[(old, old) for old in ("0.9.7", "0.9.8", "0.9.15", "0.9.16", "0.9.43", "0.9.58", "0.9.65")],
        ("0.9.068", "0.9.068"),
        ("v0.9.69", "v0.9.69"),
        ("0.9.69 ", "0.9.69"),
        ("0.9.066", "0.9.066"),
        ("v0.9.66", "v0.9.66"),
        (" 0.9.66", "0.9.66"),
        ("0.9.66 ", "0.9.66"),
        ("0.9.66\n", "0.9.66"),
        ("0.9.66\n0.9.65", "0.9.66"),
        ("", "0.9.66"),
        ("help", "0.9.66"),
    ],
)
def test_unrecognized_or_wrong_installed_version_never_starts_foreground(installed, expected, tmp_path):
    case = SimpleNamespace(
        prefix=tmp_path / "tools/heinzel",
        bin=tmp_path / "bin",
        expect_version=expected,
        run=lambda *_args: (0, installed + "\n", ""),
        foreground=lambda *_args: pytest.fail("Unrecognized installed version started foreground"),
    )
    with pytest.raises(harness.StepFailed):
        harness.ui_app(case, "plugin-ui")


def test_missing_installed_metadata_never_starts_foreground(tmp_path):
    def missing_metadata(*_args):
        msg = "Installed metadata query failed"
        raise harness.StepFailed(msg)

    case = SimpleNamespace(
        prefix=tmp_path / "tools/heinzel",
        bin=tmp_path / "bin",
        expect_version="0.9.16",
        run=missing_metadata,
        foreground=lambda *_args: pytest.fail("Missing installed metadata started foreground"),
    )
    with pytest.raises(harness.StepFailed, match="metadata query failed"):
        harness.ui_app(case, "plugin-ui")


def test_noninteractive_cases_supply_fictional_profile_without_inheriting_identity(tmp_path, monkeypatch):
    monkeypatch.setenv("HZ_ORG__NAME", "Inherited Person")
    monkeypatch.setenv("HZ_TEAM__NAME", "Inherited Team")
    monkeypatch.setenv("HZ_ORG__EMAIL", "inherited@example.invalid")
    monkeypatch.setenv("HZ_CONFIG_HOME", "/inherited/configuration")
    monkeypatch.setenv("GITHUB_TOKEN", "inherited-token")
    case = harness.Case("2", tmp_path, {"args": SimpleNamespace(expect_version="0.9.16"), "explicit_profile": None})
    assert {key: case.env[key] for key in harness.PROFILE_FIXTURE} == {
        "HZ_ORG__NAME": "Mira Example",
        "HZ_ORG__HANDLE": "mira-example",
        "HZ_ORG__ROLE": "engineer",
        "HZ_ORG__TIMEZONE": "Europe/Berlin",
        "HZ_TEAM__NAME": "Example Team",
    }
    assert case.notes["fictional_profile_fixture"] == harness.PROFILE_FIXTURE
    assert "HZ_ORG__EMAIL" not in case.env
    assert "GITHUB_TOKEN" not in case.env
    assert "HZ_APP_PROFILE" not in case.env
    assert case.env["HOME"] == str(case.root / "home")
    assert case.env["HZ_CONFIG_HOME"] == str(case.root / "config_home")
    assert case.env["XDG_CONFIG_HOME"] == str(case.root / "xdg-config")
    assert case.env["HZ_SYSTEM_CREDENTIAL__BACKEND"] == "environment"
    assert case.env["HZ_DESKTOP_ISOLATED"] == "1"


def test_the_account_button_is_found_by_the_title_the_app_gives_it():
    """0.9.99rc75 was refused though the app was right: the role in the title had got a better word."""

    class Browser:
        @staticmethod
        def locate(selector, _text, _exact):
            return f"document.querySelector({json.dumps(selector)})"

    looked_for = harness.account_trigger(Browser)
    assert json.dumps("button[aria-haspopup='menu'][title^=\"Mira Example · \"]") in looked_for
    sidebar = (harness.Path(__file__).parents[2] / "web/src/layout/Sidebar.tsx").read_text(encoding="utf-8")
    title = next(line.strip() for line in sidebar.split("ref={trigger}", 1)[1].splitlines() if "title=" in line)
    assert title.startswith("title={[name, ")
    assert title.endswith('.join(" · ")}')


def test_private_case_child_inherits_desktop_isolation(tmp_path):
    case = harness.Case(
        "2",
        tmp_path,
        {
            "args": SimpleNamespace(expect_version="0.9.16"),
            "explicit_profile": None,
            "Guarded": load("vendor/guardian").Guarded,
        },
    )
    _, out, _ = case.run(
        [sys.executable, "-I", "-c", "import os; print(os.environ['HZ_DESKTOP_ISOLATED'])"],
        "desktop-isolation",
    )
    assert out.strip() == "1"


def test_release_candidate_urls_accept_only_this_projects_final_or_candidate_assets():
    wheel = harness.RELEASE_WHEEL_URL
    profile = harness.RELEASE_PROFILE_URL
    base = "https://github.com/helmut-hoffer-von-ankershoffen"
    assert wheel.fullmatch(f"{base}/heinzel/releases/download/v1.2.3/heinzel-1.2.3-py3-none-any.whl")
    assert profile.fullmatch(f"{base}/heinzel-plugins/releases/download/app-v1.2.3/standard.json")
    for bad in (
        f"{base}/heinzel/releases/download/v1.2.4.dev5/heinzel-1.2.4.dev5-py3-none-any.whl",
        f"{base}/heinzel/releases/download/nightly-v1.2.4/heinzel-1.2.4-py3-none-any.whl",
        f"{base}/heinzel/releases/download/v1.2.3/heinzel-1.2.4-py3-none-any.whl",
        f"{base}/other/releases/download/v1.2.3/heinzel-1.2.3-py3-none-any.whl",
        f"http://github.com/{base[19:]}/heinzel/releases/download/v1.2.3/heinzel-1.2.3-py3-none-any.whl",
        "https://example.invalid/heinzel-1.2.3-py3-none-any.whl",
    ):
        assert not wheel.fullmatch(bad), bad
    assert profile.fullmatch(f"{base}/heinzel-plugins/releases/download/app-v1.2.3.dev1/standard.json")
    assert not profile.fullmatch("https://example.invalid/standard.json")


def test_a_release_candidate_vx_y_zrcn_is_bound_like_a_final_tag_and_malformed_suffixes_are_refused():
    wheel = harness.RELEASE_WHEEL_URL
    profile = harness.RELEASE_PROFILE_URL
    base = "https://github.com/helmut-hoffer-von-ankershoffen"
    found = wheel.fullmatch(f"{base}/heinzel/releases/download/v1.2.4rc1/heinzel-1.2.4rc1-py3-none-any.whl")
    assert found
    assert found["version"] == "1.2.4rc1"
    assert profile.fullmatch(f"{base}/heinzel-plugins/releases/download/app-v1.2.4rc12/standard.json")
    assert harness.CANDIDATE_VERSION.fullmatch("1.2.4rc1")
    for bad in ("1.2.4rc0", "1.2.4rc", "1.2.4rc01", "1.2.4-rc1", "1.2.4rc1.dev1", "1.2.4a1", "1.2.4rc1rc2"):
        assert not harness.CANDIDATE_VERSION.fullmatch(bad), bad
        assert not wheel.fullmatch(f"{base}/heinzel/releases/download/v{bad}/heinzel-{bad}-py3-none-any.whl"), bad
        assert not profile.fullmatch(f"{base}/heinzel-plugins/releases/download/app-v{bad}/standard.json"), bad
    for bad in (
        f"{base}/heinzel/releases/download/nightly-v1.2.4rc1/heinzel-1.2.4rc1-py3-none-any.whl",
        f"{base}/heinzel/releases/download/v1.2.4rc1/heinzel-1.2.4-py3-none-any.whl",
        f"{base}/heinzel/releases/download/v1.2.4/heinzel-1.2.4rc1-py3-none-any.whl",
    ):
        assert not wheel.fullmatch(bad), bad


def test_a_release_candidate_is_never_a_final_or_public_path_version():
    """A public (literal) run refuses an rc outright; only an explicit candidate run may prove its bytes."""
    assert not harness.is_final_version("1.2.4rc1")
    assert not harness.is_accepted_core("1.2.4rc1")
    with pytest.raises(harness.StepFailed, match=r"final X\.Y\.Z"):
        harness.preflight(SimpleNamespace(expect_version="1.2.4rc1", expect_app_version="1.2.4rc1"), None)


def test_a_release_candidate_sorts_below_its_final_and_above_the_previous_one():
    """release_key orders the versions an rc acceptance compares (update fixture, scenario) as PEP 440 does."""
    key = harness.release_key
    assert key("0.9.98") < key("0.9.99rc1") < key("0.9.99rc2") < key("0.9.99rc10") < key("0.9.99") < key("0.9.100rc1")
    assert key("0.9.2") < key("0.9.66")


def test_an_unlisted_candidate_above_every_row_takes_the_newest_command(monkeypatch):
    """Its own row is on its release branch only; a final, or a version below the newest row, stays unknown."""
    rows = {"0.9.66": ("ui", "old"), "0.9.99rc10": ("ui", "ten"), "0.9.99rc2": ("ui", "two")}
    monkeypatch.setattr(harness, "FOREGROUND_UI", rows)
    for version, name in {"0.9.99rc2": "two", "0.9.99rc11": "ten", "0.9.100rc1": "ten"}.items():
        assert harness.foreground_ui_command(version) == ("ui", name)
    for version in ("0.9.99rc9", "0.9.67rc1", "0.9.99", "0.9.100", "0.9.100rc0", "0.9.100.dev1", ""):
        with pytest.raises(harness.StepFailed, match="no recognized foreground UI command"):
            harness.foreground_ui_command(version)


def bind_candidate_release(monkeypatch, tmp_path, version):
    """`bind_release_candidate` for a published release of `version` whose downloads are answered here."""
    base = "https://github.com/helmut-hoffer-von-ankershoffen"
    wheel_url = f"{base}/heinzel/releases/download/v{version}/heinzel-{version}-py3-none-any.whl"
    profile_url = f"{base}/heinzel-plugins/releases/download/app-v{version}/standard.json"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            f"heinzel-{version}.dist-info/METADATA", f"Metadata-Version: 2.1\nName: heinzel\nVersion: {version}\n"
        )
    data = buffer.getvalue()
    digest = harness.sha256(data)
    filename = f"heinzel-{version}-py3-none-any.whl"
    core = {"name": "heinzel", "version": version, "filename": filename, "sha256": digest}
    core["url"] = f"{base}/heinzel-plugins/releases/download/app-v{version}/{filename}"
    profile = json.dumps({"format": 2, "core_version": version, "artifacts": [core]}).encode()
    answers = {wheel_url: data, profile_url: profile, core["url"]: data}
    asked = []

    def fetch(url, *_args, **_kwargs):
        asked.append(url)
        return answers[url]

    monkeypatch.setattr(harness, "fetch", fetch)
    monkeypatch.setattr(harness, "PRERELEASE", None)
    args = SimpleNamespace(
        expect_version=version,
        expect_app_version=version,
        candidate_wheel_url=wheel_url,
        candidate_profile_url=profile_url,
        candidate_wheel_sha256=digest,
        accept_profile_sha256=None,
    )
    report, _, candidate = harness.bind_release_candidate(args, tmp_path)
    assert asked[0] == wheel_url  # its own release tag, never a Dev-v tag
    assert (report["core_wheel_sha256"], candidate["version"]) == (digest, version)


def test_a_release_candidate_run_binds_the_rc_tag_assets_and_accepts_only_that_core(monkeypatch, tmp_path):
    bind_candidate_release(monkeypatch, tmp_path, "1.2.4rc1")
    assert harness.is_accepted_core("1.2.4rc1")
    assert not harness.is_accepted_core("1.2.4rc2")


TABLE = '"""harness"""\nFOREGROUND_UI = {\n    "0.9.99": ("ui", "serve"),\n}\n'
PROJECT = '[project]\nname = "heinzel"\nversion = "0.9.99"\n'


class Stamps:
    """A Core repository whose release branches carry stamps; the harness clones it like GitHub's."""

    def __init__(self, folder, monkeypatch):
        self.root = folder / "origin"
        self.root.mkdir()
        self.git("init", "--quiet", "--initial-branch=main")
        self.base = self.commit(
            {"pyproject.toml": PROJECT, "scripts/acceptance/run_acceptance.py": TABLE, "code.py": ""}
        )
        monkeypatch.setenv("GIT_CONFIG_COUNT", "1")  # git alone finds the repository here instead of on GitHub
        monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{self.root.as_uri()}.insteadOf")
        monkeypatch.setenv("GIT_CONFIG_VALUE_0", harness.CORE_REPOSITORY)
        load_rule = importlib.util.spec_from_file_location

        def with_this_floor(name, path):
            spec = load_rule(name, path)
            if name == "_acceptance_source_rule":
                run = spec.loader.exec_module

                def exec_module(module):
                    run(module)
                    module.FLOOR = self.base

                monkeypatch.setattr(spec.loader, "exec_module", exec_module)
            return spec

        monkeypatch.setattr(importlib.util, "spec_from_file_location", with_this_floor)

    def git(self, *arguments):
        names = ("-c", "user.name=F", "-c", "user.email=f@example.invalid", "-c", "commit.gpgSign=false")
        command = ["git", *names, "-c", "tag.gpgSign=false", *arguments]
        done = subprocess.run(command, cwd=self.root, capture_output=True, text=True, check=True, timeout=scaled(20))
        return done.stdout.strip()

    def commit(self, files):
        for name, text in files.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text)
        self.git("add", "--all")
        self.git("commit", "--quiet", "--message", "change")
        return self.git("rev-parse", "HEAD")

    def stamp(self, version, *, row=True, more=None, annotated=True):
        """Cut `version` on its release branch and tag it, as candidate.yml does; `more` is what a stamp may not do."""
        self.git("checkout", "--quiet", "-b", f"release/v{version}", "main")
        files = {"pyproject.toml": PROJECT.replace("0.9.99", version)}
        if row:
            line = f'    "{version}": ("ui", "serve"),\n'
            files["scripts/acceptance/run_acceptance.py"] = TABLE.replace("}\n", line + "}\n")
        self.commit(files | (more or {}))
        self.git("tag", *(["--annotate", "--message", version] if annotated else []), f"v{version}")
        self.git("checkout", "--quiet", "main")


def test_a_plain_candidate_starts_with_the_command_that_its_stamp_lists(monkeypatch, tmp_path):
    """0.9.100 is a candidate by its stamp on release/v0.9.100; main's own table does not know it."""
    monkeypatch.setattr(harness, "FOREGROUND_UI", {"0.9.99": ("ui", "serve")})
    stamps = Stamps(tmp_path, monkeypatch)
    stamps.stamp("0.9.100")
    bind_candidate_release(monkeypatch, tmp_path, "0.9.100")
    assert harness.foreground_ui_command("0.9.100") == ("ui", "serve")
    assert harness.is_accepted_core("0.9.100")


@pytest.mark.parametrize(
    ("cut", "refusal"),
    [
        (lambda _: None, "git could not read the stamp"),  # no tag: never stamped
        (lambda stamps: stamps.git("tag", "--annotate", "--message", "x", "v0.9.100"), "a commit of main"),
        (lambda stamps: stamps.stamp("0.9.100", more={"code.py": "changed"}), "no genuine stamp"),
        (lambda stamps: stamps.stamp("0.9.100", more={"pyproject.toml": PROJECT}), "no genuine stamp"),
        (lambda stamps: stamps.stamp("0.9.100", more={"pyproject.toml": PROJECT + "#"}), "no genuine stamp"),
        (lambda stamps: stamps.stamp("0.9.100", annotated=False), "no genuine stamp"),
        (lambda stamps: stamps.stamp("0.9.100", row=False), "lists no foreground UI command"),
        (  # the branch moved on after the tag
            lambda stamps: (stamps.stamp("0.9.100"), stamps.git("branch", "--force", "release/v0.9.100", "main")),
            "no genuine stamp",
        ),
        (  # another version's stamp under this tag
            lambda stamps: (
                stamps.stamp("0.9.101"),
                stamps.git("branch", "release/v0.9.100", "release/v0.9.101"),
                stamps.git("tag", "--annotate", "--message", "x", "v0.9.100", "release/v0.9.101"),
            ),
            "no genuine stamp",
        ),
    ],
    ids=["untagged", "on-main", "code", "no-version", "more", "lightweight", "no-row", "branch-moved", "other-version"],
)
def test_a_plain_number_without_its_own_genuine_stamp_is_refused(monkeypatch, tmp_path, cut, refusal):
    monkeypatch.setattr(harness, "FOREGROUND_UI", {"0.9.99": ("ui", "serve")})
    cut(Stamps(tmp_path, monkeypatch))
    with pytest.raises(harness.StepFailed, match=refusal):
        bind_candidate_release(monkeypatch, tmp_path, "0.9.100")
    assert "0.9.100" not in harness.FOREGROUND_UI


def test_a_candidate_that_main_lists_needs_no_stamp(monkeypatch, tmp_path):
    monkeypatch.setattr(harness, "FOREGROUND_UI", {"0.9.99": ("ui", "serve")})
    monkeypatch.setattr(harness, "stamped_command", lambda _: pytest.fail("the reviewed row is on main"))
    bind_candidate_release(monkeypatch, tmp_path, "0.9.99")


def test_release_candidate_inputs_go_together_and_exclude_other_candidates(capsys):
    base = ["--expect-version", "1.2.3", "--expect-app-version", "1.2.3"]
    complete = ["--candidate-wheel-url", "u", "--candidate-wheel-sha256", "a" * 64, "--candidate-profile-url", "p"]
    args = harness.parse_args([*base, *complete])
    assert args.candidate_wheel_url == "u"
    assert harness.parse_args(base).candidate_wheel_url is None
    for incomplete in (complete[:2], complete[2:4], complete[:2] + complete[4:]):
        with pytest.raises(SystemExit):
            harness.parse_args([*base, *incomplete])
    for other in (["--bootstrap", "explicit"], ["--candidate-wheel", "x.whl"], ["--diagnostic-explicit-profile"]):
        with pytest.raises(SystemExit):
            harness.parse_args([*base, *complete, *other])
    with pytest.raises(SystemExit):
        harness.parse_args(["--expect-version", "published", "--expect-app-version", "1.2.3", *complete])
    capsys.readouterr()


def test_chrome_runs_without_its_sandbox_only_when_asked():
    base = ["--expect-version", "1.2.3", "--expect-app-version", "1.2.3"]
    assert harness.parse_args(base).chrome_no_sandbox is False
    assert harness.parse_args([*base, "--chrome-no-sandbox", "false"]).chrome_no_sandbox is False
    assert harness.parse_args([*base, "--chrome-no-sandbox", "true"]).chrome_no_sandbox is True


def test_nothing_refuses_merely_because_it_runs_in_ci(monkeypatch):
    """A hosted runner sets CI variables; none of them may make the harness refuse or change what it asserts."""
    source = (HARNESS / "run_acceptance.py").read_text(encoding="utf-8")
    for name in ("GITHUB_ACTIONS", '"CI"', "'CI'"):
        assert name not in source
    monkeypatch.setenv("GITHUB_RUN_ID", "42")
    monkeypatch.setenv("GITHUB_TOKEN", "not-recorded")
    record = harness.ci_record()
    assert record["run_id"] == "42"
    assert "not-recorded" not in json.dumps(record)


def test_the_public_exclusion_has_no_private_hosts_or_paths():
    for path in HARNESS.rglob("*"):
        if path.is_file() and path.suffix in {".py", ".md"}:
            text = path.read_text(encoding="utf-8")
            assert "/Users/" not in text, path
            assert "heinzel-hld" not in text, path


def test_the_summary_shows_the_verdict_and_every_case():
    result = {
        "verdict": "CANDIDATE_REJECTED",
        "mode": "candidate_release",
        "public_path_proof": False,
        "expectation_supplied": True,
        "host": {"os": "Linux", "machine": "x86_64"},
        "cases": {
            "2": {"name": "fresh_uvx", "status": "PASS", "seconds": 3.0, "first_failure": None},
            "10": {"name": "update", "status": "FAIL", "seconds": 4.0, "first_failure": {"step": "s", "failure": "x"}},
        },
    }
    text = summary.summarize(result)
    assert "CANDIDATE_REJECTED" in text
    assert text.index("| 2 fresh_uvx") < text.index("| 10 update")
    assert "s: x" in text


def test_only_the_named_dev_core_counts_and_public_runs_name_none(monkeypatch):
    assert harness.PRERELEASE is None
    assert not harness.is_accepted_core("1.2.4.dev5")
    monkeypatch.setattr(harness, "PRERELEASE", "1.2.4.dev5")
    assert harness.is_accepted_core("1.2.4.dev5")
    assert not harness.is_accepted_core("1.2.4.dev6")
    assert harness.is_accepted_core("1.2.3")


@pytest.mark.parametrize(
    "url",
    ["http://github.com/x", "https://example.org/x", "https://github.com.example.org/x", "file:///etc/passwd"],
)
def test_the_harness_fetches_only_from_official_release_hosts(url):
    with pytest.raises(BaseException, match="official release hosts"):
        harness.fetch(url)


class _Body:
    url = "https://pypi.org/pypi/heinzel/json"

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def read(self, _limit):
        return b"ok"


def _answers(monkeypatch, *outcomes):
    calls, pauses = [], []

    def urlopen(_request, timeout):
        outcome = outcomes[len(calls)]
        calls.append(timeout)
        if outcome is None:
            return _Body()
        raise outcome

    monkeypatch.setattr(harness.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(harness.time, "sleep", pauses.append)
    return calls, pauses


def _http_error(code):
    return urllib.error.HTTPError(_Body.url, code, "no", Message(), io.BytesIO())


@pytest.mark.parametrize("kind", ["handshake", "timeout", "server"])
def test_a_fetch_retries_network_and_server_failures(monkeypatch, kind):
    with contextlib.closing(_http_error(502)) as server:
        failures = {
            "handshake": urllib.error.URLError("The handshake operation timed out"),
            "timeout": TimeoutError(),
            "server": server,
        }
        calls, pauses = _answers(monkeypatch, failures[kind], None)
        assert harness.fetch(_Body.url) == b"ok"
    assert (len(calls), pauses) == (2, [5])


def test_a_fetch_gives_up_after_its_retries_and_never_retries_a_refusal(monkeypatch):
    calls, pauses = _answers(monkeypatch, *[TimeoutError()] * 4)
    with pytest.raises(TimeoutError):
        harness.fetch(_Body.url)
    assert (len(calls), pauses) == (4, [5, 20, 60])
    with contextlib.closing(_http_error(404)) as refusal:
        calls, pauses = _answers(monkeypatch, refusal)
        with pytest.raises(urllib.error.HTTPError):
            harness.fetch(_Body.url)
    assert (len(calls), pauses) == (1, [])


def test_a_result_holding_an_object_still_writes(tmp_path):
    path = tmp_path / "result.json"
    harness.write_result(path, {"cases": {"8": {"session": object()}}}, [])
    assert "object object" in path.read_text()


def test_the_injected_fixture_is_valid_python():
    compile(harness.FIXTURE, "fixture", "exec")


def test_a_public_preflight_never_accepts_a_dev_version(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "PRERELEASE", None)
    args = argparse.Namespace(expect_version="1.2.4.dev5", expect_app_version="1.2.4.dev5")
    with pytest.raises(harness.StepFailed, match="must be final"):
        harness.preflight(args, tmp_path)
    assert harness.PRERELEASE is None


FAKE_LIST = """
function el(tag, text, children = [], label = null) {
  const node = { tagName: tag, innerText: text, textContent: text, children, parentElement: null, label };
  node.firstElementChild = children[0] ?? null;
  for (const child of children) child.parentElement = node;
  node.closest = (tag) => node.tagName === tag.toUpperCase() ? node : node.parentElement?.closest(tag);
  node.querySelectorAll = (selector) => {
    const found = [];
    const walk = (n) => {
      for (const child of n.children) {
        if (selector === "span" ? child.tagName === "SPAN" : child.label?.startsWith("Remove ")) found.push(child);
        walk(child);
      }
    };
    walk(node);
    return found;
  };
  return node;
}
const row = (name, version, pending = "") =>
  el("LI", `${name} v${version} ${pending}`, [
    el("DIV", `${name} v${version}`, [el("SPAN", `v${version}`), el("BUTTON", "", [], `Remove ${name}`)]),
    el("DIV", pending, [el("SPAN", pending)])
  ]);
const clock = row("heinzel-clock", CLOCK_VERSION, PENDING_VERSION);
const tailscale = row("heinzel-tailscale", "0.9.2");
const rows = SINGLE_PLUGIN ? [clock] : [clock, tailscale];
const list = el("UL", rows.map(r => r.innerText).join(" "), rows);
el("DIV", list.innerText, [list]);
globalThis.document = {
  querySelector: (selector) => {
    const name = selector.match(/Remove ([^']+)'/)[1];
    return rows.find(r => r.children[0].children[1].label === `Remove ${name}`)?.children[0].children[1] ?? null;
  },
};
"""


def test_a_row_check_reads_only_the_installed_version_in_its_own_header():
    """Execute every real page expression in fresh JS contexts under one five-second process budget."""
    node = shutil.which("node")
    assert node, "node runs the page expression; the CI runner images have it"
    cases = [
        ("installed", "0.9.3", "", False, ("heinzel-clock", "0.9.3"), True),
        ("other-plugin", "0.9.3", "", False, ("heinzel-clock", "0.9.2"), False),
        ("version-prefix", "0.9.20", "", False, ("heinzel-clock", "0.9.2"), False),
        ("pending-only", "0.9.3", "v0.9.2", True, ("heinzel-clock", "0.9.2"), False),
        ("installed-with-pending", "0.9.3", "v0.9.2", True, ("heinzel-clock", "0.9.3"), True),
        ("missing-plugin", "0.9.3", "", False, ("heinzel-missing", "0.9.2"), False),
    ]
    expressions = []
    for case, installed, pending, single, lookup, _shown in cases:
        setup = (
            f"const CLOCK_VERSION={json.dumps(installed)}, PENDING_VERSION={json.dumps(pending)}, "
            f"SINGLE_PLUGIN={json.dumps(single)};"
        )
        expressions.append({"case": case, "source": setup + FAKE_LIST + harness.row_has(*lookup)})
    script = (
        'const vm = require("node:vm");'
        f"const cases = {json.dumps(expressions)};"
        "console.log(JSON.stringify(cases.map(({case: id, source}) => "
        "({case: id, shown: vm.runInNewContext(source, {}, {timeout: 5000})}))));"
    )
    out = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True, timeout=process_hang())
    for result, (case, *_inputs, shown) in zip(json.loads(out.stdout), cases, strict=True):
        assert result["case"] == case
        assert result["shown"] is shown, case


def test_plugin_navigation_cannot_restart_an_expired_change_budget(monkeypatch):
    monkeypatch.setattr(harness.time, "monotonic", lambda: 100)
    assert harness.ui_remaining(105, 60) == 5
    assert harness.ui_remaining(200, 30) == 30
    with pytest.raises(harness.StepFailed, match="deadline passed"):
        harness.ui_remaining(100, 60)


@pytest.mark.parametrize("field", ["accept_wheel_sha256", "accept_profile_sha256"])
def test_a_public_release_snapshot_rejects_replaced_bytes(field, tmp_path, monkeypatch):
    """A later release must not satisfy acceptance of the coordinator's pinned bytes."""
    version = "1.2.3"
    wheel = b"published wheel"
    wheel_hash = harness.sha256(wheel)
    profile = {"format": 2, "core_version": version, "artifacts": [{"name": "heinzel", "sha256": wheel_hash}]}
    profile_bytes = json.dumps(profile).encode()
    metadata = {
        "info": {"version": version},
        "urls": [{"packagetype": "bdist_wheel", "digests": {"sha256": wheel_hash}}],
    }
    monkeypatch.setattr(harness, "latest_app_version", lambda: version)
    responses = {
        "https://pypi.org/pypi/heinzel/json": json.dumps(metadata).encode(),
        f"{harness.COLLECTION}/releases/download/app-v{version}/standard.json": profile_bytes,
    }
    monkeypatch.setattr(harness, "fetch", lambda url, *a: responses[url])
    args = argparse.Namespace(
        expect_version=version,
        expect_app_version=version,
        accept_wheel_sha256=wheel_hash,
        accept_profile_sha256=harness.sha256(profile_bytes),
    )
    setattr(args, field, "0" * 64)
    with pytest.raises(harness.StepFailed, match="differs from the accepted hash"):
        harness.preflight(args, tmp_path)


@pytest.mark.parametrize(
    "defect",
    [
        None,
        "baseline-version",
        "baseline-hash",
        "target-hash",
        "same-version-hash",
        "extra-wheel",
        "old-target",
        "missing-clock",
    ],
)
def test_plugin_update_expectation_is_bound_independently_before_mutating(defect, monkeypatch, tmp_path):
    artifact = {"name": "heinzel-clock", "version": "0.9.5", "sha256": "c" * 64}
    payload = b"registry-selected wheel"
    digest = harness.sha256(payload)
    wheel_url = "https://files.pythonhosted.org/clock.whl"
    baseline = {
        "info": {"version": "0.9.5"},
        "urls": [{"packagetype": "bdist_wheel", "digests": {"sha256": "c" * 64}}],
    }
    index = {
        "info": {"version": "0.9.6"},
        "urls": [{"packagetype": "bdist_wheel", "digests": {"sha256": digest}, "url": wheel_url}],
    }
    case = SimpleNamespace(ctx={"profile": {"artifacts": [artifact]}}, notes={}, root=tmp_path)
    if defect == "baseline-version":
        baseline["info"]["version"] = "0.9.6"
    elif defect == "baseline-hash":
        baseline["urls"][0]["digests"]["sha256"] = "d" * 64
    elif defect == "target-hash":
        index["urls"][0]["digests"]["sha256"] = "d" * 64
    elif defect == "extra-wheel":
        index["urls"] *= 2
    elif defect in ("old-target", "same-version-hash"):
        index["info"]["version"] = {"old-target": "0.9.2", "same-version-hash": "0.9.5"}[defect]
    elif defect == "missing-clock":
        case.ctx["profile"]["artifacts"] = []

    def metadata(url, _limit=None):
        if url == wheel_url:
            return payload
        return json.dumps(
            {
                "https://pypi.org/pypi/heinzel-clock/0.9.5/json": baseline,
                "https://pypi.org/pypi/heinzel-clock/json": index,
            }[url]
        ).encode()

    monkeypatch.setattr(harness, "fetch", metadata)
    if defect:
        with pytest.raises(harness.StepFailed):
            harness.plugin_update_version(case)
        assert case.notes == {}
    else:
        assert harness.plugin_update_version(case) == "0.9.6"
        assert case.notes == {
            "clock_update_baseline": {"version": "0.9.5", "sha256": "c" * 64},
            "clock_update_target": {"version": "0.9.6", "sha256": digest},
        }
        assert (tmp_path / "clock-update-target.whl").read_bytes() == payload


@pytest.mark.parametrize(
    ("version", "defect"),
    [
        ("0.5.2", None),
        ("0.7.0", None),  # a newer example release needs no harness change
        ("0.7.0rc1", "prerelease"),
        (None, "no-version"),
        ("0.7.0", "no-wheel"),
        ("0.7.0", "extra-wheel"),
        ("0.7.0", "yanked-wheel"),
        ("0.7.0", "foreign-host"),
    ],
)
def test_example_install_target_is_bound_from_the_index_before_any_change(version, defect, monkeypatch):
    wheel = {
        "packagetype": "bdist_wheel",
        "digests": {"sha256": "e" * 64},
        "url": "https://files.pythonhosted.org/heinzel_example.whl",
    }
    index = {"info": {"version": version}, "urls": [wheel, {"packagetype": "sdist", "digests": {"sha256": "f" * 64}}]}
    if defect == "no-wheel":
        index["urls"] = index["urls"][1:]
    elif defect == "extra-wheel":
        index["urls"].append(dict(wheel))
    elif defect == "yanked-wheel":
        wheel["yanked"] = True
    elif defect == "foreign-host":
        wheel["url"] = "https://example.invalid/heinzel_example.whl"
    fetched = []

    def metadata(url, _limit=None):
        fetched.append(url)
        return json.dumps(index).encode()

    monkeypatch.setattr(harness, "fetch", metadata)
    case = SimpleNamespace(notes={})
    if defect:
        with pytest.raises(harness.StepFailed):
            harness.example_plugin_version(case)
        assert case.notes == {}
    else:
        assert harness.example_plugin_version(case) == version
        assert case.notes == {"example_install_target": {"version": version, "sha256": "e" * 64}}
    assert fetched == ["https://pypi.org/pypi/heinzel-example/json"]


@pytest.mark.parametrize(("listed", "passes"), [("0.7.0", True), ("0.5.2", False), (None, False)])
def test_installed_example_must_be_at_the_bound_version(listed, passes, monkeypatch):
    inventory = {"heinzel-resource": {"distribution": "heinzel-resource", "version": "1.0.0"}}
    if listed:
        inventory["heinzel-example"] = {"distribution": "heinzel-example", "version": listed}
    monkeypatch.setattr(harness, "plugin_map", lambda _case, label: inventory if label == "example-add-list" else {})
    case = SimpleNamespace(plugins_expected={}, notes={})
    if passes:
        harness.check_installed_version(case, "heinzel-example", "0.7.0", "example-add-list")
    else:
        with pytest.raises(harness.StepFailed, match=re.escape("not at the bound 0.7.0")):
            harness.check_installed_version(case, "heinzel-example", "0.7.0", "example-add-list")
    assert case.plugins_expected == {"heinzel-example": {"enabled": True, "version": "0.7.0"}}
    # The version found is recorded whether or not it matches, so a failure names it.
    assert case.notes == {
        "installed_versions": {"example-add-list": {"plugin": "heinzel-example", "bound": "0.7.0", "found": listed}}
    }


VERSION = re.compile(r"(?<![0-9.])[0-9]+\.[0-9]+\.[0-9]+(?![0-9.])")


@pytest.mark.parametrize(
    ("target", "versions", "updated", "error"),
    [
        (("published", "0.9.70"), ("0.9.66", "0.9.66", "0.9.70"), True, None),
        (("candidate", "0.9.70"), ("0.9.66", "0.9.66", "0.9.70"), True, None),
        (("published", "0.9.70"), (None, "0.9.66", "0.9.70"), True, None),
        # One update reaches the target: no intermediate release is accepted as its result.
        (("published", "0.9.70"), ("0.9.66", "0.9.66", "0.9.69"), True, "installed"),
        (("published", "0.9.70"), ("0.9.8", "0.9.8", "0.9.43"), True, "installed"),
        (("candidate", "0.9.70"), ("0.9.66", "0.9.66", "0.9.66"), True, "installed"),
        (("published", "0.9.70"), ("0.9.66", "0.9.67", "0.9.70"), True, "started"),
        (("published", "0.9.70"), ("0.9.66", "0.9.66", "0.9.66"), False, "updated=False"),
    ],
)
def test_update_must_reach_the_target_in_one_step(target, versions, updated, error):
    mode, target_version = target
    previous, before, after = versions
    calls = []

    def cli(args, label, _timeout):
        assert args == ["bin/hz", "system", "update", "--json"] + (
            ["--source", "candidate.whl"] if mode == "candidate" else []
        )
        calls.append(label)
        return 0, json.dumps({"before": before, "after": after, "updated": updated}), ""

    case = SimpleNamespace(
        ctx={"update_target": {"mode": mode, "version": target_version, "wheel": "candidate.whl"}},
        notes={},
        bin=Path("bin"),
        run=cli,
    )
    if error:
        with pytest.raises(harness.StepFailed, match=error):
            harness.run_update(case, "update", previous=previous)
    else:
        assert harness.run_update(case, "update", previous=previous)["after"] == after
    assert calls == ["update"]
    assert case.notes == {}


def test_update_case_runs_one_update_and_stops_when_it_misses_the_target(monkeypatch):
    calls = []

    def cli(args, label, _timeout):
        assert args == ["bin/hz", "system", "update", "--json"]
        calls.append(label)
        return 0, '{"updated": true, "before": "0.9.66", "after": "0.9.69"}', ""

    case = SimpleNamespace(
        ctx={
            "from_app": {"profile": "published profile", "accepted": {}, "version": "0.9.66", "url": "published URL"},
            "update_target": {"mode": "published", "version": "0.9.70"},
        },
        env={},
        bin=Path("bin"),
        root=Path("private-case"),
        notes={},
        plugins_expected={},
        provide_uv=lambda: None,
        step=lambda _name, action: action(),
        run=cli,
    )
    monkeypatch.setattr(harness, "install_published", lambda *_args: None)
    user_commands = []
    monkeypatch.setattr(harness, "hz", lambda _case, *args, **_kwargs: user_commands.append(args))
    monkeypatch.setattr(
        harness,
        "check_installed_version",
        lambda _case, name, version, label: calls.append((name, version, label)),
    )
    monkeypatch.setattr(harness, "expect_plugins", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(harness, "installed_interpreter", lambda _case: "/managed/bin/python3.15")
    monkeypatch.setattr(harness, "snapshot_files", lambda _path: {"config": b"preserved"})
    monkeypatch.setattr(harness, "verify_state", lambda *_args: None)
    monkeypatch.setattr(harness, "historical_plugin_target", lambda _case: {"version": "0.5.3"})
    monkeypatch.setattr(harness, "wait_for_release_lookup", lambda _case, version: calls.append(("quota", version)))
    monkeypatch.setattr(harness, "plugin_map", lambda *_args: {"heinzel-example": {"version": "0.5.2"}})
    with pytest.raises(harness.StepFailed, match=r"installed 0\.9\.69, expected 0\.9\.70"):
        harness.case_update(case)
    assert calls == [("heinzel-example", "0.5.2", "user-plugin-version"), ("quota", "0.9.66"), "hz-system-update"]
    assert user_commands == [
        ("system", "plugin", "add", "heinzel-example==0.5.2", "--confirm"),
        ("system", "plugin", "disable", "heinzel-resource"),
        ("system", "config", "set", "clock.zones", '["Europe/Berlin","Asia/Tokyo"]'),
    ]


@pytest.mark.parametrize("installed", ["0.5.2", "0.5.3"])
def test_update_fixture_checks_the_installed_pin_before_updating(monkeypatch, installed):
    case = SimpleNamespace(
        ctx={
            "from_app": {"profile": {}, "accepted": {}, "version": "0.9.66", "url": "published URL"},
            "update_target": {"version": "target"},
        },
        env={},
        root=Path("private-case"),
        notes={},
        plugins_expected={},
        provide_uv=lambda: None,
    )

    def stop_after_prepare(_name, action):
        action()
        raise StopIteration

    case.step = stop_after_prepare
    monkeypatch.setattr(harness, "install_published", lambda *_args: None)
    monkeypatch.setattr(harness, "hz", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(harness, "plugin_map", lambda *_args: {"heinzel-example": {"version": installed}})
    monkeypatch.setattr(harness, "installed_interpreter", lambda _case: "/managed/bin/python3.15")
    monkeypatch.setattr(harness, "snapshot_files", lambda _path: {"config": b"preserved"})
    if installed == "0.5.2":
        with pytest.raises(StopIteration):
            harness.case_update(case)
        assert case.plugins_expected["heinzel-example"] == {"enabled": True, "version": "0.5.2"}
        assert case.plugins_expected["heinzel-resource"]["enabled"] is False
    else:
        with pytest.raises(harness.StepFailed, match=r"not at the bound 0\.5\.2"):
            harness.case_update(case)
    assert case.notes["installed_versions"]["user-plugin-version"] == {
        "plugin": "heinzel-example",
        "bound": "0.5.2",
        "found": installed,
    }


@pytest.mark.parametrize(
    ("actual", "version", "supported", "error"),
    [
        ("python3.15", "3.15", "3.15", None),
        ("python3.15", "3.15", None, None),
        ("python3.14", "3.14", None, None),
        ("python3.14", "3.14", "3.15", "must run on managed Python 3.15"),
        ("python3.16", "3.15", "3.15", "changed the managed interpreter"),
        ("python3.16", "3.15", None, "changed the managed interpreter"),
        ("outside", "3.15", "3.15", "Not the case's managed Python"),
    ],
)
def test_update_keeps_the_private_managed_interpreter(tmp_path, actual, version, supported, error):
    managed = tmp_path / "uv-python"
    managed.mkdir()
    previous = managed / ("python3.14" if actual == "python3.14" else "python3.15")
    previous.touch()
    interpreter = tmp_path / "outside" if actual == "outside" else managed / actual
    interpreter.touch()
    prefix = tmp_path / "prefix"
    (prefix / "bin").mkdir(parents=True)
    (prefix / "bin/python").symlink_to(interpreter)
    case = SimpleNamespace(
        prefix=prefix,
        root=tmp_path,
        notes={"python_before": str(previous.resolve())},
        run=lambda *_args: (0, version, ""),
    )
    if error:
        with pytest.raises(harness.StepFailed, match=error):
            harness.verify_update_interpreter(case, supported=supported)
    else:
        assert harness.verify_update_interpreter(case, supported=supported) == str(interpreter.resolve())


@pytest.mark.parametrize(
    ("version", "limit"),
    [
        ("0.9.66", "typer<0.31"),
        ("0.9.98", "typer<0.31"),
        ("0.9.99rc93", "typer<0.31"),
        ("0.9.99rc94", None),
        ("0.9.99", None),
    ],
)
def test_only_a_release_from_before_the_new_typer_is_held_back(tmp_path, version, limit):
    case = SimpleNamespace(root=tmp_path, env={})
    assert harness.held_back(version) == limit
    assert harness.hold_back(case, version) == (limit and {"held_back": limit})
    assert ("UV_CONSTRAINT" in case.env) is bool(limit)


@pytest.mark.parametrize("installs", [True, False])
@pytest.mark.parametrize(("version", "held"), [("0.9.66", True), ("0.9.99rc94", False)])
def test_the_update_case_holds_typer_back_for_its_first_install_alone(tmp_path, monkeypatch, version, held, installs):
    """The old app installs under the limit; what follows, the update included, neither has it nor finds it."""
    seen, taken_back = {}, []
    old = {"version": version, "profile": {}, "accepted": {}, "url": "https://example.test/standard.json"}
    case = SimpleNamespace(
        ctx={"from_app": old, "update_target": {"mode": "published", "version": "1.0.0"}},
        env={"KEPT": "1"},
        root=tmp_path,
        provide_uv=lambda: None,
        step=lambda _name, action: action(),
    )

    def app_cycle(_case, _name, command):
        seen["install"] = (command, "UV_CONSTRAINT" in case.env, case.env["HZ_APP_PROFILE"])
        harness.check(installs, "no install")

    def plugin_add(_case, *_args, **_kwargs):
        seen["later"] = (list(taken_back), dict(case.env))
        raise StopIteration

    monkeypatch.setattr(harness, "app_cycle", app_cycle)
    monkeypatch.setattr(harness, "let_go", lambda _case, limited: taken_back.append(limited))
    monkeypatch.setattr(harness, "hz", plugin_add)
    with pytest.raises(StopIteration if installs else harness.StepFailed):
        harness.case_update(case)
    assert seen["install"] == (["uvx", f"heinzel@{version}"], held, old["url"])
    assert case.env == {"KEPT": "1"}
    assert seen.get("later") == (([version] if held else [], {"KEPT": "1"}) if installs else None)


def test_every_old_release_is_installed_by_the_one_function_that_holds_typer_back():
    """The release under test is never held back: only a story's old start is, and by one implementation."""
    users = {
        (path.name, node.name)
        for path in HARNESS.glob("*.py")
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.FunctionDef)
        for call in ast.walk(node)
        if isinstance(call, ast.Call)
        and (getattr(call.func, "id", None) or getattr(call.func, "attr", None)) == "install_published"
    }
    assert users == {("run_acceptance.py", "case_update"), ("scenario.py", "run_scenario"), ("channels.py", "run")}


def test_update_case_requires_managed_python_315_after_the_update():
    source = (Path(harness.__file__).read_text()).split("def case_update(case):")[1].split("\ndef ")[0]
    assert 'verify_update_interpreter(case, supported="3.15")' in source


def test_the_update_starts_from_the_oldest_supported_app_and_no_older_command_is_known():
    """ADR 0180: 0.9.66 is the oldest app that can update, so it is the default start and the table's floor."""
    args = harness.parse_args(["--expect-version", "published", "--expect-app-version", "published"])
    assert args.from_app_version == "0.9.66"
    assert min(harness.FOREGROUND_UI, key=harness.release_key) == "0.9.66"
    assert set(harness.FOREGROUND_UI.values()) == {("ui", "serve")}
    source = Path(harness.__file__).read_text()
    for removed in ("LEGACY_BRIDGE", "UPGRADES_PLUGINS_ON_ADD", "bridge"):
        assert removed not in source


VERSION_TABLES = {"FOREGROUND_UI", "STARTS_WITH_NEW_TYPER"}  # Core versions, never a plugin's
ALLOWED_VERSIONS = {"0.9.2", "heinzel-clock==0.9.2", "0.9.66"}  # the deliberate older clock pin; the default old app


def written_versions(source):
    """Every X.Y.Z string constant in the harness outside the Core version tables, docstrings and allowed pins."""
    tree = ast.parse(source)
    skip = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id in VERSION_TABLES for t in node.targets
        ):
            skip.update(id(n) for n in ast.walk(node))
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "UPDATE_FIXTURE_PLUGIN"
            and isinstance(node.value, ast.Constant)
            and node.value.value == "heinzel-example==0.5.2"
        ):
            skip.add(id(node.value))
        if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.Module)) and ast.get_docstring(node) is not None:
            skip.add(id(node.body[0].value))
    return [
        (n.lineno, n.value)
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant)
        and isinstance(n.value, str)
        and id(n) not in skip
        and VERSION.search(n.value)
        and n.value not in ALLOWED_VERSIONS
    ]


def test_no_plugin_version_is_written_except_deliberate_historical_fixtures():
    """A plugin the cases install unpinned is bound from the index in each run; a literal goes stale on release."""
    assert written_versions((HARNESS / "run_acceptance.py").read_text()) == []


def test_historical_plugin_pin_is_used_only_by_the_update_fixture():
    tree = ast.parse((HARNESS / "run_acceptance.py").read_text())
    users = [
        node.name
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and any(
            isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load) and child.id == "UPDATE_FIXTURE_PLUGIN"
            for child in ast.walk(node)
        )
    ]
    assert users == ["case_update"]


INSTALL = 'case.step("install a plugin (CLI)", lambda: add(EXAMPLE_PLUGIN, "example-add", example_version))'


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (INSTALL, 'case.step("install a plugin (CLI)", lambda: add(EXAMPLE_PLUGIN, "example-add", "0.5.2"))'),
        (
            INSTALL,
            (
                'case.step(\n        "install a plugin (CLI)",\n        lambda: add(\n            "heinzel-example",\n'
                '            "example-add",\n            "0.5.2",\n        ),\n    )'
            ),
        ),
        ('EXAMPLE_PLUGIN = "heinzel-example"', 'EXAMPLE_PLUGIN = "heinzel-example"\nEXAMPLE_VERSION = "0.5.2"'),
        (
            'ui_apply(browser, "the install", row_has(EXAMPLE_PLUGIN, example_version))',
            'ui_apply(browser, "the install", row_has(EXAMPLE_PLUGIN, "0.5.2"))',
        ),
    ],
    ids=["constant-and-literal", "separate-lines", "module-constant", "page-row"],
)
def test_the_version_guard_finds_a_written_back_example_version(old, new):
    source = (HARNESS / "run_acceptance.py").read_text()
    assert old in source
    assert "0.5.2" in {value for _, value in written_versions(source.replace(old, new))}


@pytest.mark.parametrize("defect", [None, "installed-bytes", "registry-advanced"])
def test_clock_update_verifies_installed_runtime_files(defect, tmp_path):
    prefix = tmp_path / "tool"
    site = prefix / "lib/python3.14/site-packages"
    metadata = site / "heinzel_clock-0.9.6.dist-info/METADATA"
    metadata.parent.mkdir(parents=True)
    version = "0.9.7" if defect == "registry-advanced" else "0.9.6"
    metadata.write_text(f"Version: {version}\n")
    module = site / "heinzel_clock/__init__.py"
    module.parent.mkdir()
    module.write_bytes(b"changed" if defect == "installed-bytes" else b"accepted")
    with zipfile.ZipFile(tmp_path / "clock-update-target.whl", "w") as wheel:
        wheel.writestr("heinzel_clock/__init__.py", b"accepted")

    case = SimpleNamespace(root=tmp_path.resolve(), prefix=prefix)
    if defect:
        match = "differs from the accepted wheel" if defect == "installed-bytes" else "expected 0.9.6"
        with pytest.raises(harness.StepFailed, match=match):
            harness.verify_clock_update(case, "0.9.6")
    else:
        assert harness.verify_clock_update(case, "0.9.6") == 1


class AccountBrowser:
    """A new account trigger has no obsolete Profile suffix and accepts only keyboard focus."""

    def __init__(self):
        self.tabs, self.opened, self.clicks = 0, False, []

    def locate(self, selector, name, exact):
        assert selector == "button[aria-haspopup='menu'][title^=\"Mira Example · \"]"
        assert name == "Mira"
        assert exact is False
        return "account"

    def present(self, *_args):
        return False

    def evaluate(self, expression):
        assert ".focus(" not in expression
        if "document.activeElement" in expression:
            return self.tabs == 2
        assert "aria-expanded" in expression
        assert "false" in expression
        return not self.opened

    def press(self, key, code, virtual):
        if key == "Tab":
            assert code == "Tab"
            assert virtual == 9
            self.tabs += 1
        else:
            assert (key, code, virtual) == ("Enter", "Enter", 13)
            assert self.tabs == 2
            self.opened = True

    def wait(self, expression, _message, _timeout):
        if "aria-expanded" in expression:
            assert self.opened
        else:
            assert "Installed on this machine" in expression
            assert self.clicks == [("[role=menuitem]", "Settings"), ("button", "Plugins")]

    def click(self, selector, name, *_args, **_kwargs):
        assert self.opened
        self.clicks.append((selector, name))


def test_account_navigation_requires_real_tab_enter_and_the_bound_menu_identity(monkeypatch):
    monkeypatch.setattr(harness.time, "sleep", lambda _seconds: None)
    browser = AccountBrowser()
    harness.ui_open_plugins(browser, None)
    assert browser.tabs == 2
    assert browser.opened


@pytest.mark.parametrize("action", ["add", "remove"])
def test_plugin_preview_requires_action_bound_consent_and_cancel_before_writing(action):
    title = "Install heinzel-example" if action == "add" else "Remove heinzel-example?"
    permission = (
        "Runs as code on this computer with your permissions."
        if action == "add"
        else "Its modules stop and its files are deleted."
    )
    text = f"{title}\n{permission}\nhz restarts and this page reloads itself.\nYour open work is preserved."
    selector = harness.plugin_dialog(action, "confirm")

    class Preview:
        def wait(self, expression, _what, timeout):
            assert json.dumps(selector) in expression
            assert timeout == 30
            return text

        def present(self, buttons, name):
            assert buttons == f"{selector} button"
            return name in ("Cancel", "Install" if action == "add" else "Remove")

    assert harness.plugin_preview(Preview(), action, "heinzel-example", 30) == text
    text = text.replace("hz restarts and this page reloads itself.", "")
    with pytest.raises(harness.StepFailed, match="preview lacks"):
        harness.plugin_preview(Preview(), action, "heinzel-example", 30)


@pytest.mark.parametrize("action", ["add", "remove"])
@pytest.mark.parametrize("failure", [None, "The exact installed plugin could not be verified"])
@pytest.mark.parametrize("settings_open", [True, False])
def test_plugin_apply_requires_one_confirmation_new_document_and_success(action, failure, settings_open, monkeypatch):
    monkeypatch.setattr(harness.time, "monotonic", lambda: 100)
    navigation = []
    monkeypatch.setattr(harness, "ui_open_plugins", lambda *_args, **kwargs: navigation.append(kwargs["deadline"]))

    class Change:
        locate = staticmethod(harness.Browser.locate)

        def __init__(self):
            self.clicks, self.waits, self.marker = [], [], False

        def evaluate(self, expression):
            if expression == "window.__hzAcceptancePluginRestart = true":
                self.marker = True
                return None
            if expression == "new URLSearchParams(location.search).has('settings')":
                return settings_open
            if expression == "document.body.innerText.includes('Installed on this machine')":
                return True
            selector = json.dumps(harness.plugin_dialog(action, "failed"))
            assert expression == f"document.querySelector({selector})?.innerText"
            return failure

        def click(self, selector, name, **kwargs):
            assert self.marker
            assert kwargs["timeout"] <= 60
            self.clicks.append((selector, name))

        def wait(self, expression, _what, timeout):
            assert timeout <= 360
            self.waits.append(expression)
            return True

    browser = Change()
    if failure:
        with pytest.raises(harness.StepFailed, match=failure):
            harness.ui_apply(browser, "the fixture change", "installed-row", action=action)
        assert navigation == ([] if settings_open else [460])
        assert len(browser.clicks) == 1
    else:
        harness.ui_apply(browser, "the fixture change", "installed-row", action=action)
        assert navigation == ([] if settings_open else [460])
        assert browser.clicks == [
            (f"{harness.plugin_dialog(action, 'confirm')} button", "Install" if action == "add" else "Remove"),
            (f"{harness.plugin_dialog(action, 'done')} button", "Done"),
        ]
        assert browser.waits[-1] == "installed-row"
    assert "window.__hzAcceptancePluginRestart === undefined" in browser.waits[0]
    assert 'data-stage=\\"done\\"' in browser.waits[1]
    assert 'data-stage=\\"failed\\"' in browser.waits[1]


def test_removed_bridge_quota_option_is_refused():
    with pytest.raises(SystemExit):
        harness.parse_args(
            ["--expect-version", "published", "--expect-app-version", "published", "--bridge-quota-wait-seconds", "120"]
        )


@pytest.mark.parametrize("work_seconds", [2400, 2401])
def test_case_deadline_counts_all_elapsed_time(monkeypatch, work_seconds):
    monkeypatch.setattr(harness.time, "monotonic", lambda: work_seconds)
    monkeypatch.setattr(harness, "manager_gate", lambda: None)
    case = SimpleNamespace(
        started=0, infrastructure_sleep=0.0, steps=[], first_failure=None, check_denied=lambda: None, notes={}
    )
    if work_seconds > harness.CASE_DEADLINE:
        with pytest.raises(harness.StepFailed, match="case deadline"):
            harness.Case.step(case, "original updater", lambda: pytest.fail("must not execute"))
    else:
        assert harness.Case.step(case, "original updater", lambda: "executed") == "executed"


def test_acceptance_dry_run_is_skipped_on_release_pull_requests_and_dispatch_still_runs():
    workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/acceptance.yml").read_text()
    assert "if: github.event_name != 'pull_request' || !startsWith(github.head_ref, 'release/')" in workflow
    assert "workflow_dispatch:" in workflow
    assert "workflow_call:" in workflow


def test_full_acceptance_quota_window_does_not_change_sharded_budget():
    workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/acceptance.yml").read_text()
    shard = (Path(__file__).resolve().parents[2] / ".github/workflows/acceptance-sharded.yml").read_text()
    assert "--bridge-quota-wait-seconds" not in workflow
    assert "--release-quota-wait-seconds 900" in workflow
    assert "--release-quota-wait-seconds 3900" not in workflow
    assert "timeout-minutes: 240" in workflow
    assert "--release-quota-wait-seconds" not in shard
    assert "timeout-minutes: 15" in shard


ENOUGH = 12
"""Anonymous requests left after the probe that let the updater ask: its lookups plus shared-address headroom."""


def test_release_quota_reserves_every_updater_lookup_plus_headroom_for_the_shared_address():
    # The published updater asks the release list in its plan and, when that found none, once more in the update.
    assert harness.RELEASE_REQUESTS == 2
    assert harness.RELEASE_QUOTA_HEADROOM >= 10
    assert harness.RELEASE_REQUESTS + harness.RELEASE_QUOTA_HEADROOM == ENOUGH


@pytest.mark.parametrize(
    ("responses", "delays", "refusal"),
    [
        ([(ENOUGH, 1010)], [], False),
        ([(0, 1010), (ENOUGH, 4610)], [11], False),
        # Run 47844955408: 4 left passed a one-request check, then the shared address ran dry before the updater asked.
        ([(4, 1010), (ENOUGH, 4610)], [11], False),
        ([(ENOUGH - 1, 1010), (ENOUGH, 4610)], [11], False),
        ([(0, 1120)], [], True),
        ([(0, 998)], [], True),
        ([(4, 1120)], [], True),
        ([(0, 1010), (0, 4610)], [11], True),
    ],
)
def test_release_quota_wait_is_bounded(monkeypatch, responses, delays, refusal):
    elapsed = 0
    waits = []
    results = iter(responses)

    def sleep(delay):
        nonlocal elapsed
        waits.append(delay)
        elapsed += delay

    def probe(timeout, version):
        assert 0 < timeout <= harness.RELEASE_PROBE_TIMEOUT
        assert version == "0.9.66"
        return next(results)

    clock = SimpleNamespace(monotonic=lambda: elapsed, time=lambda: 1000 + elapsed, sleep=sleep)
    monkeypatch.setattr(harness, "time", clock)
    monkeypatch.setattr(harness, "_release_quota", probe)
    evidence = {}
    if refusal:
        with pytest.raises(harness.Refused, match="insufficient anonymous GitHub quota"):
            harness.verify_release_lookup_readiness("0.9.66", evidence=evidence)
        assert evidence["remaining_after_probe"] == responses[-1][0]
        assert evidence["reset_epoch"] == responses[-1][1]
        assert evidence["sleep_seconds"] == sum(delays)
    else:
        result = harness.verify_release_lookup_readiness("0.9.66")
        assert result["required_remaining"] == result["remaining_after_probe"] == ENOUGH
        assert result["required_requests"] == harness.RELEASE_REQUESTS
        assert result["headroom_requests"] == harness.RELEASE_QUOTA_HEADROOM
        assert result["sleep_seconds"] == result["elapsed_seconds"] == sum(delays)
        assert result["reset_epoch"] == responses[-1][1]
    assert waits == delays
    assert next(results, None) is None


@pytest.mark.parametrize(
    ("status", "remaining", "content_type", "refusal"),
    [
        (200, "1", "application/json; charset=utf-8", None),
        (200, "0", "application/json", None),
        (200, "1", "application/vnd.github+json", None),
        (200, "9", "text/html", "unexpected GitHub rate limit response"),
        (200, "unknown", "application/json", "quota could not be verified"),
        (403, "0", "application/json", None),
        (429, "0", "application/json", None),
        (403, "9", "application/json", "rejected the anonymous probe"),
        (302, "9", "application/json", "rejected the anonymous probe"),
        (None, "9", "application/json", "endpoint unavailable"),
    ],
)
def test_release_quota_probes_only_the_free_anonymous_rate_limit_endpoint(
    monkeypatch, status, remaining, content_type, refusal
):
    headers = Message()
    headers["Content-Type"] = content_type
    headers["X-RateLimit-Remaining"] = remaining
    headers["X-RateLimit-Reset"] = "1010"
    headers["X-RateLimit-Resource"] = "core"

    def open_probe(request, *, timeout):
        assert request.full_url == "https://api.github.com/rate_limit"  # costs none of the quota it measures
        assert request.get_method() == "GET"
        assert dict(request.header_items()) == {
            "Accept": "application/vnd.github+json",
            "Cache-control": "no-cache",
            "User-agent": "heinzel/0.9.66",
        }
        assert timeout == 5
        if status is None:
            message = "private network diagnostic"
            raise TimeoutError(message)
        if status != 200:
            raise urllib.error.HTTPError(request.full_url, status, "private response", headers, None)
        return contextlib.nullcontext(SimpleNamespace(status=status, headers=headers))

    def build_opener(proxy, redirect):
        assert proxy.proxies == {}
        assert redirect.redirect_request(None) is None
        return SimpleNamespace(open=open_probe)

    monkeypatch.setattr(harness.urllib.request, "build_opener", build_opener)
    if refusal:
        with pytest.raises(harness.Refused, match=refusal) as failure:
            harness._release_quota(5, "0.9.66")
        assert "private" not in str(failure.value)
    else:
        assert harness._release_quota(5, "0.9.66") == (int(remaining), 1010)


@pytest.mark.parametrize("status", [200, 403, 429])
@pytest.mark.parametrize(
    ("resource", "counted"),
    [(None, False), ("", False), ("search", False), ("graphql", False), ("Core", False), ("core", True)],
)
def test_release_quota_counts_only_the_core_bucket_the_updater_spends(monkeypatch, status, resource, counted):
    """Another bucket (or none named) says nothing about the release lookup's quota: refuse, never trust it."""
    headers = Message()
    headers["Content-Type"] = "application/json"
    headers["X-RateLimit-Remaining"] = "0"
    headers["X-RateLimit-Reset"] = "1010"
    if resource is not None:
        headers["X-RateLimit-Resource"] = resource

    def open_probe(request, *, timeout):
        del timeout
        if status != 200:
            raise urllib.error.HTTPError(request.full_url, status, "rate limited", headers, None)
        return contextlib.nullcontext(SimpleNamespace(status=status, headers=headers))

    monkeypatch.setattr(harness.urllib.request, "build_opener", lambda *_handlers: SimpleNamespace(open=open_probe))
    if counted:
        assert harness._release_quota(5, "0.9.66") == (0, 1010)
        assert harness._release_quota_headers(headers) == (0, 1010)
    else:
        with pytest.raises(harness.Refused, match="anonymous core quota could not be verified"):
            harness._release_quota(5, "0.9.66")
        with pytest.raises(harness.Refused, match="anonymous core quota could not be verified"):
            harness._release_quota_headers(headers)


def test_release_quota_wait_is_announced_with_its_reset_and_length(monkeypatch, capsys):
    """A hung update shard names its cause: the wait says until when and how long, before it sleeps."""
    elapsed = 0
    results = iter([(3, 1299), (ENOUGH, 9999)])

    def sleep(delay):
        nonlocal elapsed
        assert "waiting for GitHub quota until 00:21:39Z (5 min)" in capsys.readouterr().err
        elapsed += delay

    clock = SimpleNamespace(monotonic=lambda: elapsed, time=lambda: 1000 + elapsed, sleep=sleep)
    monkeypatch.setattr(harness, "time", clock)
    monkeypatch.setattr(harness, "_release_quota", lambda _timeout, _version: next(results))
    assert harness.verify_release_lookup_readiness("0.9.66", 900)["sleep_seconds"] == 300


def test_release_quota_reset_beyond_the_15_minute_cap_refuses_at_once_naming_the_cause(monkeypatch, capsys):
    """Run 49599009264 sat 25+ minutes in this wait; a reset past the cap refuses now instead of sleeping."""
    assert harness.RELEASE_QUOTA_WAIT_MAX == 900
    monkeypatch.setattr(
        harness, "time", SimpleNamespace(monotonic=lambda: 0, time=lambda: 1000, sleep=lambda _s: pytest.fail("slept"))
    )
    monkeypatch.setattr(harness, "_release_quota", lambda _timeout, _version: (4, 1000 + 901))
    with pytest.raises(
        harness.Refused, match=r"insufficient anonymous GitHub quota.*4 left, 12 needed.*capped at 15 min"
    ):
        harness.verify_release_lookup_readiness("0.9.66", harness.RELEASE_QUOTA_WAIT_MAX)
    assert "waiting for GitHub quota" not in capsys.readouterr().err
    with pytest.raises(ValueError, match="between 1 and 900"):
        harness.verify_release_lookup_readiness("0.9.66", 901)


def test_acceptance_shards_get_no_secret_and_only_read_contents():
    """Who holds the job's own read-only token is in acceptance_github_test.py."""
    import yaml

    text = (Path(__file__).resolve().parents[2] / ".github/workflows/acceptance.yml").read_text()
    workflow = yaml.safe_load(text)
    assert "secrets." not in text
    assert "GITHUB_TOKEN" not in text  # hz would read it itself, and with hz each plugin
    for name in ("shard", "second-host", "fresh-machine"):
        assert workflow["jobs"][name]["permissions"] == {"contents": "read"}


@pytest.mark.parametrize(("mode", "waits"), [("published", True), ("candidate", False)])
def test_stopped_unit_update_names_a_drained_quota_before_the_published_update(monkeypatch, mode, waits):
    steps, quota = [], []

    def step(name, action):
        steps.append(name)
        if name == "anonymous GitHub quota for the updater's release lookup":
            return action()
        if name == "the user's update with a stopped unit present":
            message = "the update"
            raise harness.StepFailed(message)
        return {}

    case = SimpleNamespace(
        ctx={"update_target": {"mode": mode, "version": "0.9.70"}, "bootstrap": {"version": "0.9.69"}},
        root=Path("/nonexistent"),
        provide_uv=lambda: None,
        step=step,
    )
    monkeypatch.setattr(harness.sys, "platform", "darwin")
    monkeypatch.setattr(harness, "bootstrap", lambda *_args: None)
    monkeypatch.setattr(harness, "snapshot", lambda *_args: {})
    monkeypatch.setattr(harness, "wait_for_release_lookup", lambda _case, version: quota.append(version))
    with pytest.raises(harness.StepFailed, match="the update"):
        harness.case_stopped_unit_update(case)
    assert quota == (["0.9.69"] if waits else [])
    named = "anonymous GitHub quota for the updater's release lookup"
    assert (named in steps) is waits
    if waits:
        assert steps.index(named) == steps.index("the user's update with a stopped unit present") - 1


@pytest.mark.parametrize("value", ["0", "-1", "901", "3900", "1.5", "nan"])
def test_release_quota_cli_rejects_unbounded_wait(value):
    with pytest.raises(SystemExit):
        harness.parse_args(
            [
                "--expect-version",
                "published",
                "--expect-app-version",
                "published",
                "--release-quota-wait-seconds",
                value,
            ]
        )


@pytest.mark.parametrize("value", [None, "1", "900"])
def test_release_quota_cli_budget(value):
    argv = ["--expect-version", "published", "--expect-app-version", "published"]
    if value is not None:
        argv += ["--release-quota-wait-seconds", value]
    assert harness.parse_args(argv).release_quota_wait_seconds == (int(value) if value else 120)


@pytest.mark.parametrize("oversleep", [False, True])
def test_release_quota_long_window_records_only_bounded_sleep_credit(monkeypatch, oversleep):
    elapsed = 0.0
    calls = []

    def sleep(delay):
        nonlocal elapsed
        assert delay == 601
        elapsed += 5000 if oversleep else delay

    def probe(timeout, _version):
        nonlocal elapsed
        calls.append(timeout)
        elapsed += 2  # Network work must consume workload time, never sleep credit.
        return (0, 1602) if len(calls) == 1 else (ENOUGH, 5202)

    monkeypatch.setattr(
        harness, "time", SimpleNamespace(monotonic=lambda: elapsed, time=lambda: 1000 + elapsed, sleep=sleep)
    )
    monkeypatch.setattr(harness, "_release_quota", probe)
    case = SimpleNamespace(
        ctx={"args": SimpleNamespace(release_quota_wait_seconds=900)}, notes={}, infrastructure_sleep=0.0
    )
    if oversleep:
        with pytest.raises(harness.Refused):
            harness.wait_for_release_lookup(case, "0.9.66")
        assert case.infrastructure_sleep == 900
        assert len(calls) == 1
    else:
        result = harness.wait_for_release_lookup(case, "0.9.66")
        assert result["reset_epoch"] == 5202
        assert result["remaining_after_probe"] == ENOUGH
        assert result["elapsed_seconds"] == 605
        assert case.infrastructure_sleep == 601
        assert len(calls) == 2
    assert case.notes["release_lookup_quota"]["sleep_seconds"] == case.infrastructure_sleep
    assert elapsed - case.infrastructure_sleep >= 2


@pytest.mark.parametrize("work_seconds", [2400, 2401])
def test_release_quota_sleep_credit_keeps_original_workload_deadline(monkeypatch, work_seconds):
    monkeypatch.setattr(harness.time, "monotonic", lambda: 3601 + work_seconds)
    monkeypatch.setattr(harness, "manager_gate", lambda: None)
    case = SimpleNamespace(
        started=0,
        infrastructure_sleep=3601,
        steps=[],
        first_failure=None,
        check_denied=lambda: None,
        notes={"release_lookup_quota": {"sleep_seconds": 999999}},
    )
    if work_seconds > harness.CASE_DEADLINE:
        with pytest.raises(harness.StepFailed, match="case deadline"):
            harness.Case.step(case, "published updater", lambda: pytest.fail("must not execute"))
    else:
        assert harness.Case.step(case, "published updater", lambda: "executed") == "executed"


@pytest.mark.parametrize(("mode", "waits"), [("published", True), ("candidate", False)])
def test_release_quota_precedes_only_the_published_update_and_does_not_mask_its_failure(monkeypatch, mode, waits):
    steps = []

    def step(name, action):
        steps.append(name)
        if name == "anonymous GitHub quota for the updater's release lookup":
            return action()
        if name == "the update the user runs":
            message = "the update"
            raise harness.StepFailed(message)
        return {}

    case = SimpleNamespace(
        ctx={
            "from_app": {"version": "0.9.66", "profile": {}, "accepted": {}, "url": "public"},
            "update_target": {"mode": mode, "version": "0.9.70"},
        },
        env={},
        provide_uv=lambda: None,
        step=step,
    )
    quota = []
    monkeypatch.setattr(harness, "install_published", lambda *args: None)
    monkeypatch.setattr(harness, "wait_for_release_lookup", lambda _case, version: quota.append(version))
    with pytest.raises(harness.StepFailed, match="the update"):
        harness.case_update(case)
    assert quota == (["0.9.66"] if waits else [])
    named = "anonymous GitHub quota for the updater's release lookup"
    assert (named in steps) is waits
    if waits:
        assert steps.index(named) == steps.index("the update the user runs") - 1


def test_a_missed_core_target_names_the_release_the_updater_found():
    def cli(_args, _label, _timeout):
        return 0, json.dumps({"updated": True, "before": "0.9.66", "after": "0.9.66", "latest": None}), ""

    case = SimpleNamespace(ctx={"update_target": {"mode": "published", "version": "0.9.70"}}, bin=Path("bin"), run=cli)
    with pytest.raises(
        harness.StepFailed, match=r"installed 0\.9\.66, expected 0\.9\.70 \(newest release it found: None\)"
    ):
        harness.run_update(case, "update", previous="0.9.66")


def test_a_missed_core_target_says_why_the_updater_stayed():
    said = "hz 0.9.66 stays installed. The newest stable release could not be checked."

    def cli(_args, _label, _timeout):
        answer = {"updated": True, "before": "0.9.66", "after": "0.9.66", "latest": None, "message": said}
        return 0, json.dumps(answer), ""

    case = SimpleNamespace(ctx={"update_target": {"mode": "published", "version": "0.9.70"}}, bin=Path("bin"), run=cli)
    with pytest.raises(
        harness.StepFailed,
        match=r"installed 0\.9\.66, expected 0\.9\.70 \(newest release it found: None\): hz 0\.9\.66 stays installed\. "
        r"The newest stable release could not be checked\.",
    ):
        harness.run_update(case, "update", previous="0.9.66")


@pytest.mark.parametrize("current", [False, True])
def test_historical_reconciliation_only_moves_the_exact_stale_plugin(tmp_path, monkeypatch, current):
    before = {
        "heinzel-example": {"version": "0.5.3" if current else "0.5.2", "enabled": True},
        "heinzel-resource": {"version": "0.1.7", "enabled": False},
    }
    after = {**before, "heinzel-example": {"version": "0.5.3", "enabled": True}}
    calls = []
    case = SimpleNamespace(
        root=tmp_path, prefix=tmp_path, notes={}, plugins_expected={}, run=lambda *args: (0, "3.15\n", "")
    )
    monkeypatch.setattr(
        harness, "plugin_map", lambda _case, label: before if label == "plugins-before-reconciliation" else after
    )
    monkeypatch.setattr(
        harness,
        "installed_distribution_names",
        lambda prefix: {"heinzel", "heinzel-example", "heinzel-resource", "dependency"},
    )
    monkeypatch.setattr(harness, "unchanged_distribution_files", lambda prefix, names: {"files": "same"})
    monkeypatch.setattr(harness, "snapshot_files", lambda root: {"config": "same"})
    monkeypatch.setattr(harness, "installed_interpreter", lambda case: "private/python3.15")
    monkeypatch.setattr(harness, "site_packages", lambda prefix: prefix)
    verified = []
    monkeypatch.setattr(harness, "compare_wheel", lambda *args: verified.append(args) or 6)
    monkeypatch.setattr(harness, "verify_state", lambda *args: None)

    def update(_case, *args, **kwargs):
        calls.append(args)
        return {
            "updated": True,
            "before": "0.9.55",
            "after": "0.9.55",
            "plugins": [
                {
                    "distribution": name,
                    "before": old["version"],
                    "after": after[name]["version"],
                    "status": "upgraded" if name == "heinzel-example" else "unchanged",
                    "checked": True,
                    "pinned": None,
                    "disabled": False,
                    "reason": None,
                }
                for name, old in before.items()
            ],
        }

    monkeypatch.setattr(harness, "hz", update)
    result = harness.reconcile_historical_plugin(
        case, {"version": "0.9.55"}, {"version": "0.5.3", "sha256": "a" * 64, "wheel": str(tmp_path / "target.whl")}
    )
    assert result["changed"] is not current
    assert len(verified) == 1  # even an already current plugin must match the independently bound bytes
    assert calls == ([] if current else [("system", "update")])
    assert case.plugins_expected["heinzel-example"] == {"enabled": True, "version": "0.5.3"}


@pytest.mark.parametrize(
    "defect",
    [
        "core",
        "core-before",
        "other-plugin",
        "disabled",
        "plugin-target",
        "config",
        "files",
        "python",
        "not-updated",
        "unagreed",
        "unchecked",
        "disabled-row",
        "reason-row",
        "old-python",
        "ahead",
    ],
)
def test_historical_reconciliation_refuses_unrelated_or_incomplete_changes(tmp_path, monkeypatch, defect):
    before = {
        "heinzel-example": {"version": "0.5.2", "enabled": True},
        "heinzel-resource": {"version": "0.1.7", "enabled": False},
    }
    after = {
        "heinzel-example": {"version": "0.5.3", "enabled": True},
        "heinzel-resource": {"version": "0.1.7", "enabled": False},
    }
    if defect == "ahead":
        before["heinzel-example"]["version"] = "0.5.4"
    if defect == "other-plugin":
        after["heinzel-resource"]["version"] = "0.1.8"
    if defect == "disabled":
        after["heinzel-resource"]["enabled"] = True
    if defect == "plugin-target":
        after["heinzel-example"]["version"] = "0.5.4"
    case = SimpleNamespace(
        root=tmp_path,
        prefix=tmp_path,
        notes={},
        plugins_expected={},
        run=lambda *args: (0, "3.12\n" if defect == "old-python" else "3.15\n", ""),
    )
    monkeypatch.setattr(
        harness, "plugin_map", lambda _case, label: before if label == "plugins-before-reconciliation" else after
    )
    counts = {"files": 0, "config": 0, "python": 0}

    def observation(kind):
        counts[kind] += 1
        return "changed" if defect == kind and counts[kind] > 1 else "same"

    monkeypatch.setattr(
        harness,
        "installed_distribution_names",
        lambda prefix: {"heinzel", "heinzel-example", "heinzel-resource", "dependency"},
    )

    def observed_files(*_args):
        digest = harness.sha256(observation("files").encode())
        return {"dependency": {"lib/dependency.py": digest}}

    monkeypatch.setattr(harness, "unchanged_distribution_files", observed_files)
    monkeypatch.setattr(harness, "snapshot_files", lambda *args: observation("config"))
    monkeypatch.setattr(harness, "installed_interpreter", lambda *args: observation("python"))
    monkeypatch.setattr(
        harness,
        "hz",
        lambda *args, **kwargs: {
            "updated": defect != "not-updated",
            "before": "0.9.54" if defect == "core-before" else "0.9.55",
            "after": "0.9.56" if defect == "core" else "0.9.55",
            "plugins": [
                {
                    "distribution": name,
                    "before": old["version"],
                    "after": after[name]["version"],
                    "status": "upgraded" if name == "heinzel-example" else "unchanged",
                    "checked": defect != "unchecked",
                    "pinned": "==0.5.2" if defect == "unagreed" else None,
                    "disabled": defect == "disabled-row",
                    "reason": "failed" if defect == "reason-row" else None,
                }
                for name, old in before.items()
            ],
        },
    )
    expected = {
        "core": "changed Core",
        "core-before": "changed Core",
        "other-plugin": "Unexpected reconciliation result for heinzel-resource",
        "disabled": "unexpected plugin state: heinzel-resource",
        "plugin-target": "Unexpected reconciliation result for heinzel-example",
        "config": "user configuration",
        "files": "another package",
        "python": "managed interpreter",
        "not-updated": "not reconciled",
        "unagreed": "checked pin transition",
        "unchecked": "checked pin transition",
        "disabled-row": "failed or disabled",
        "reason-row": "failed or disabled",
        "old-python": "requires managed Python 3.15",
        "ahead": "newer than the bound stable release",
    }
    with pytest.raises(harness.StepFailed, match=re.escape(expected[defect])):
        harness.reconcile_historical_plugin(
            case, {"version": "0.9.55"}, {"version": "0.5.3", "sha256": "a" * 64, "wheel": str(tmp_path / "target.whl")}
        )

    if defect == "files":
        assert case.notes["reconciliation_file_differences"] == {
            "counts": {"added": 0, "removed": 0, "changed": 1},
            "sample": [
                {
                    "distribution": "dependency",
                    "path": "lib/dependency.py",
                    "change": "changed",
                    "before_sha256": harness.sha256(b"same"),
                    "after_sha256": harness.sha256(b"changed"),
                }
            ],
        }
    else:
        assert "reconciliation_file_differences" not in case.notes


def test_reconciliation_file_difference_sample_is_bounded_and_stable():
    digest = harness.sha256(b"fixture")
    before = {"lib-a": {"lib/old.py": digest}}
    new_files = {f"lib/new-{i:02}.py": digest for i in reversed(range(14))}
    after = {"lib-b": new_files}
    report = harness.distribution_file_differences(before, after)
    assert report["counts"] == {"added": 14, "changed": 0, "removed": 1}
    assert len(report["sample"]) == 12
    assert report["sample"][0] == {
        "distribution": "lib-a",
        "path": "lib/old.py",
        "change": "removed",
        "before_sha256": digest,
        "after_sha256": None,
    }
    assert report["sample"][-1] == {
        "distribution": "lib-b",
        "path": "lib/new-10.py",
        "change": "added",
        "before_sha256": None,
        "after_sha256": digest,
    }
    assert harness.distribution_file_differences(before, before) == {
        "counts": {"added": 0, "removed": 0, "changed": 0},
        "sample": [],
    }


@pytest.mark.parametrize(
    "path", ["/absolute/path", "../parent.py", "lib/" + "x" * 180, "lib/tab\tname", "lib/ghp_" + "x" * 15]
)
def test_reconciliation_file_difference_hides_unsafe_labels(path):
    digest = harness.sha256(b"content")
    report = harness.distribution_file_differences({}, {"unsafe/owner": {path: digest}})
    entry = report["sample"][0]
    assert entry["distribution"] == "sha256:" + harness.sha256(b"unsafe/owner")
    assert entry["path"] == "sha256:" + harness.sha256(path.encode())
    assert entry["after_sha256"] == digest


def test_distribution_fingerprints_detect_changed_bytes_and_refuse_escape(tmp_path):
    prefix = tmp_path / "tool"
    site = prefix / "lib/python3.15/site-packages"
    metadata = site / "example-1.0.dist-info"
    metadata.mkdir(parents=True)
    (metadata / "METADATA").write_text("Name: Example\nVersion: 1.0\n")
    assert harness.installed_distribution_names(prefix) == {"example"}
    runtime = site / "example.py"
    runtime.write_text("original")
    record = metadata / "RECORD"
    record.write_text("example.py,,\nexample-1.0.dist-info/RECORD,,\n")
    before = harness.unchanged_distribution_files(prefix, {"example"})
    runtime.write_text("changed")
    assert harness.unchanged_distribution_files(prefix, {"example"}) != before
    outside = tmp_path / "outside"
    outside.write_text("outside")
    record.write_text("../../../../outside,,\n")
    with pytest.raises(harness.StepFailed, match="outside this installation"):
        harness.unchanged_distribution_files(prefix, {"example"})


@pytest.mark.parametrize("updated", [False, True])
def test_final_ordinary_update_remains_strictly_noop(updated):
    def run(args, label, timeout):
        assert args == ["private/hz", "system", "update", "--json"]
        return 0, json.dumps({"updated": updated, "after": "0.9.55", "message": "plugin changed"}), ""

    case = SimpleNamespace(bin=Path("private"), run=run)
    if updated:
        with pytest.raises(harness.StepFailed, match="repeated update changed"):
            harness._second_update(case, {"version": "0.9.55"})
    else:
        assert harness._second_update(case, {"version": "0.9.55"}) == {"repeat": "plugin changed"}


@pytest.mark.parametrize("defect", [None, "metadata-version", "registry-hash", "payload", "host"])
def test_historical_plugin_target_is_bound_to_exact_public_wheel(tmp_path, monkeypatch, defect):
    payload = b"independently served wheel bytes"
    digest = harness.sha256(payload)
    case = SimpleNamespace(root=tmp_path, notes={})

    def latest(case):
        case.notes["example_install_target"] = {"version": "0.5.3", "sha256": digest}
        return "0.5.3"

    def fetch(url, *_args):
        if url.endswith("/json"):
            assert url == "https://pypi.org/pypi/heinzel-example/0.5.3/json"
            return json.dumps(
                {
                    "info": {"version": "0.5.4" if defect == "metadata-version" else "0.5.3"},
                    "urls": [
                        {
                            "packagetype": "bdist_wheel",
                            "yanked": False,
                            "url": "https://wrong.test/example.whl"
                            if defect == "host"
                            else "https://files.pythonhosted.org/example.whl",
                            "digests": {"sha256": "0" * 64 if defect == "registry-hash" else digest},
                        }
                    ],
                }
            ).encode()
        assert url == "https://files.pythonhosted.org/example.whl"
        return b"different bytes" if defect == "payload" else payload

    monkeypatch.setattr(harness, "example_plugin_version", latest)
    monkeypatch.setattr(harness, "fetch", fetch)
    if defect:
        with pytest.raises(harness.StepFailed):
            harness.historical_plugin_target(case)
        assert not (tmp_path / "historical-plugin-target.whl").exists()
    else:
        bound = harness.historical_plugin_target(case)
        assert bound == {"version": "0.5.3", "sha256": digest, "wheel": str(tmp_path / "historical-plugin-target.whl")}
        assert Path(bound["wheel"]).read_bytes() == payload


@pytest.mark.parametrize("spelling", ["jaraco.classes", "jaraco_classes", "jaraco-classes"])
def test_distribution_records_use_metadata_identity_not_directory_spelling(tmp_path, spelling):
    prefix = tmp_path / "tool"
    site = prefix / "lib/python3.15/site-packages"
    metadata = site / f"{spelling}-3.4.0.dist-info"
    metadata.mkdir(parents=True)
    (metadata / "METADATA").write_text("Name: jaraco.classes\nVersion: 3.4.0\n")
    (metadata / "RECORD").write_text(f"{spelling}-3.4.0.dist-info/METADATA,,\n")
    assert harness.installed_distribution_names(prefix) == {"jaraco-classes"}
    assert set(harness.unchanged_distribution_files(prefix, {"jaraco-classes"})) == {"jaraco-classes"}


def test_update_serves_and_runs_offline_before_reconciliation_and_strict_noop(monkeypatch):
    steps = []

    def step(name, action):
        steps.append(name)
        return {"after": "0.9.55"} if name == "the update the user runs" else {}

    case = SimpleNamespace(
        ctx={
            "from_app": {"version": "0.9.66", "profile": {}, "accepted": {}, "url": "public"},
            "update_target": {"mode": "published", "version": "0.9.55"},
        },
        env={},
        provide_uv=lambda: None,
        step=step,
    )
    monkeypatch.setattr(harness, "install_published", lambda *args: None)
    harness.case_update(case)
    expected = [
        "state before the update verified",
        "bind the current user-plugin release independently",
        "anonymous GitHub quota for the updater's release lookup",
        "the update the user runs",
        "installed Core bytes, interpreter, configuration and inventory after the update",
        "updated app serves the target Core's identity and frontend",
        "updated app runs offline without any profile",
        "the current CLI pins the user plugin to its historical version again",
        "the current updater reconciles the historical user plugin",
        "a repeated update is a no-op",
    ]
    assert steps[-len(expected) :] == expected


def _pin_move_result(**example):
    row = {
        "distribution": "heinzel-example",
        "status": "upgraded",
        "before": "0.5.2",
        "after": "0.5.3",
        "disabled": False,
        "reason": None,
        "pinned": None,
        "checked": True,
    }
    other = {
        "distribution": "heinzel-clock",
        "status": "upgraded",
        "before": "0.9.13",
        "after": "0.9.14",
        "disabled": False,
        "reason": None,
        "pinned": None,
        "checked": True,
    }
    return {"plugins": [{**row, **example}, other]}


@pytest.mark.parametrize(
    ("example", "error"),
    [
        ({}, None),
        (
            {"status": "unchanged", "after": "0.5.2"},
            r"moved heinzel-example 0\.5\.2 -> 0\.5\.2, expected 0\.5\.2 -> 0\.5\.3",
        ),
        ({"after": "0.5.4"}, r"expected 0\.5\.2 -> 0\.5\.3"),
        ({"pinned": "==0.5.3"}, "documented checked pin transition"),
        ({"checked": False}, "documented checked pin transition"),
        ({"disabled": True}, "failed or disabled heinzel-example"),
        ({"reason": "Not updated"}, "failed or disabled heinzel-example"),
    ],
)
def test_the_users_update_moves_the_fixture_pin_to_the_bound_release(example, error):
    """Pins move by default since 0.9.53: the update from 0.9.66 moves the user plugin to the bound release."""
    case = SimpleNamespace(plugins_expected={"heinzel-clock": {"enabled": True, "version": "0.9.13"}})
    before = {"heinzel-example": {"version": "0.5.2"}, "heinzel-clock": {"version": "0.9.13"}}
    args = (case, _pin_move_result(**example), before, "0.5.2", {"version": "0.5.3"})
    if error:
        with pytest.raises(harness.StepFailed, match=error):
            harness.verify_user_plugin_pin_move(*args)
    else:
        harness.verify_user_plugin_pin_move(*args)
        assert case.plugins_expected["heinzel-example"] == {"enabled": True, "version": "0.5.3"}


@pytest.mark.parametrize(
    ("example", "error"),
    [
        ({}, None),
        ({"status": "upgraded", "after": "0.5.3"}, r"moved heinzel-example 0\.5\.2 -> 0\.5\.3, expected it kept"),
        ({"pinned": None}, "dropped the user plugin's pin"),
        ({"disabled": True}, "failed or disabled heinzel-example"),
        ({"reason": "Not updated"}, "failed or disabled heinzel-example"),
    ],
)
def test_a_candidate_update_with_source_keeps_the_fixture_pin(example, error):
    """A release-candidate run updates with `--source WHEEL`, which moves no pin (0.9.99rc1 tail, case 6)."""
    case = SimpleNamespace(plugins_expected={"heinzel-clock": {"enabled": True, "version": "0.9.13"}})
    before = {"heinzel-example": {"version": "0.5.2"}, "heinzel-clock": {"version": "0.9.13"}}
    kept = {"status": "unchanged", "after": "0.5.2", "pinned": "0.5.2", "checked": False, **example}
    args = (case, _pin_move_result(**kept), before, "0.5.2")
    if error:
        with pytest.raises(harness.StepFailed, match=error):
            harness.verify_user_plugin_pin_kept(*args)
    else:
        harness.verify_user_plugin_pin_kept(*args)
        assert case.plugins_expected["heinzel-example"] == {"enabled": True, "version": "0.5.2"}


def _update_case(tmp_path, mode, run_steps):
    """A case_update case whose `step` runs only the named steps and records every name."""
    names = []

    def step(name, action):
        names.append(name)
        if name in run_steps:
            return action()
        return (
            {"version": "0.5.3", "wheel": str(tmp_path / "example.whl")} if name.startswith("bind the current") else {}
        )

    (tmp_path / "data_dir").mkdir(exist_ok=True)
    (tmp_path / "data_dir/standard-app.json").write_text(json.dumps({"core_version": "0.9.66"}))
    case = SimpleNamespace(
        ctx={
            "from_app": {"version": "0.9.66", "profile": {"artifacts": []}, "accepted": {}, "url": "public"},
            "update_target": {"mode": mode, "version": "0.9.99rc1", "wheel": tmp_path / "w.whl"},
        },
        env={},
        notes={"config_before": {}},
        root=tmp_path,
        prefix=tmp_path,
        plugins_expected={"heinzel-clock": {"enabled": True, "version": "0.9.13"}},
        provide_uv=lambda: None,
        step=step,
    )
    return case, names


@pytest.mark.parametrize("mode", ["candidate", "published"])
def test_the_update_step_checks_the_pin_contract_of_its_mode(monkeypatch, tmp_path, mode):
    """The `--source` candidate update keeps the pin and its first plain update moves it; the published one moves it."""
    called = []
    plain = "the candidate's first plain update moves the user plugin's pin"
    case, names = _update_case(tmp_path, mode, {"the update the user runs", plain})
    monkeypatch.setattr(harness, "install_published", lambda *args: None)
    monkeypatch.setattr(harness, "wait_for_release_lookup", lambda *args: None)
    monkeypatch.setattr(harness, "plugin_map", lambda *args: {})
    monkeypatch.setattr(harness, "run_update", lambda *args, **kwargs: {"before": "0.9.66", "after": "0.9.99rc1"})
    monkeypatch.setattr(harness, "verify_user_plugin_pin_kept", lambda *args: called.append("kept"))
    monkeypatch.setattr(harness, "verify_user_plugin_pin_move", lambda *args: called.append("moved"))
    monkeypatch.setattr(harness, "candidate_plain_update", lambda *args: called.append("plain moved"))
    harness.case_update(case)
    assert called == (["kept", "plain moved"] if mode == "candidate" else ["moved"])
    quota = "anonymous GitHub quota for the candidate CLI's release lookup"
    assert (plain in names, quota in names) == ((True, True) if mode == "candidate" else (False, False))
    if mode == "candidate":
        assert names.index("the update the user runs") + 1 == names.index(quota) == names.index(plain) - 1


@pytest.mark.parametrize("mode", ["candidate", "published"])
def test_after_the_update_every_mode_compares_the_user_plugin_wheel(monkeypatch, tmp_path, mode):
    """Both paths reach the bound example release before `after()`; it compares its wheel and frees PyPI's versions."""
    compared = []
    case, _names = _update_case(
        tmp_path, mode, {"installed Core bytes, interpreter, configuration and inventory after the update"}
    )
    monkeypatch.setattr(harness, "install_published", lambda *args: None)
    monkeypatch.setattr(harness, "wait_for_release_lookup", lambda *args: None)
    monkeypatch.setattr(harness, "verify_files", lambda *args, **kwargs: {"wheel_files_identical": {}})
    monkeypatch.setattr(harness, "file_sha256", lambda *args: "0" * 64)
    monkeypatch.setattr(harness, "verify_update_interpreter", lambda *args, **kwargs: "python")
    monkeypatch.setattr(harness, "snapshot_files", lambda *args: {})
    monkeypatch.setattr(harness, "verify_state", lambda *args: {})
    monkeypatch.setattr(harness, "plugin_map", lambda *args: {})
    monkeypatch.setattr(harness, "site_packages", lambda prefix: prefix)
    monkeypatch.setattr(harness, "compare_wheel", lambda *args: compared.append(args[2:4]) or 6)
    harness.case_update(case)
    assert compared == [("heinzel-example", "0.5.3")]
    assert case.plugins_expected["heinzel-clock"]["version"] is None


@pytest.mark.parametrize(
    ("result", "error"),
    [
        ({"updated": True, "before": "0.9.99rc1", "after": "0.9.99rc1"}, None),
        ({"updated": False, "before": "0.9.99rc1", "after": "0.9.99rc1"}, "reported updated=False"),
        ({"updated": True, "before": "0.9.99rc1", "after": "0.9.98"}, r"moved Core 0\.9\.99rc1 -> 0\.9\.98"),
    ],
)
def test_the_candidates_plain_update_keeps_core_and_moves_the_pin(monkeypatch, result, error):
    moved = []

    def run(args, label, timeout):
        assert args == ["private/hz", "system", "update", "--json"]
        return 0, json.dumps({**result, "plugins": []}), ""

    case = SimpleNamespace(bin=Path("private"), run=run)
    monkeypatch.setattr(harness, "plugin_map", lambda *args: {"heinzel-example": {"version": "0.5.2"}})
    monkeypatch.setattr(harness, "verify_user_plugin_pin_move", lambda *args: moved.append(args[3:]))
    target = {"version": "0.9.99rc1"}
    if error:
        with pytest.raises(harness.StepFailed, match=error):
            harness.candidate_plain_update(case, target, {"version": "0.5.4"}, "0.5.2")
        assert moved == []
    else:
        harness.candidate_plain_update(case, target, {"version": "0.5.4"}, "0.5.2")
        assert moved == [("0.5.2", {"version": "0.5.4"})]


@pytest.mark.parametrize(
    ("before", "latest", "error"),
    [
        ({"heinzel-example": {"version": "0.5.3"}, "heinzel-clock": {}}, "0.5.3", "was not at 0.5.2 before"),
        ({"heinzel-example": {"version": "0.5.2"}, "heinzel-clock": {}}, "0.5.2", "must be older than the bound"),
        ({"heinzel-example": {"version": "0.5.2"}}, "0.5.3", "changed the plugin set"),
    ],
)
def test_the_pin_move_refuses_a_fixture_it_cannot_prove(before, latest, error):
    case = SimpleNamespace(plugins_expected={})
    result = _pin_move_result(after=latest)
    with pytest.raises(harness.StepFailed, match=error):
        harness.verify_user_plugin_pin_move(case, result, before, "0.5.2", {"version": latest})


def test_duplicate_distribution_identity_and_blank_record_are_refused(tmp_path):
    site = tmp_path / "lib/python3.15/site-packages"
    first = site / "first-1.dist-info"
    first.mkdir(parents=True)
    (first / "METADATA").write_text("Name: same.package\n")
    (first / "RECORD").write_text("\n")
    with pytest.raises(harness.StepFailed, match="invalid installed file inventory row"):
        harness.unchanged_distribution_files(tmp_path, {"same-package"})
    other = site / "other-1.dist-info"
    other.mkdir()
    (other / "METADATA").write_text("Name: Same_Package\n")
    with pytest.raises(harness.StepFailed, match="duplicate installed distribution identity"):
        harness.installed_distribution_names(tmp_path)


def test_acceptance_fails_a_widget_whose_page_exists_without_an_open_button_or_with_a_dangling_one() -> None:
    """Bead mkzdb: every installed widget whose module has a page opens it; no Open button goes nowhere."""
    navigation = [
        {"module": "weather", "sidebar": {"kind": "navigate", "path": "/plugins/weather/forecast"}},
        {"module": "clock", "sidebar": {"kind": "navigate", "path": "/?panel=clock:world-clock"}},
    ]
    views = [
        {"id": "weather:forecast", "module": "weather", "slot": "page", "route": "/plugins/weather/forecast"},
        {"id": "clock:world-clock", "module": "clock", "slot": "panel", "route": None},
    ]
    good = [
        {"id": "weather:weather-today", "module": "weather", "detail": {"path": "/plugins/weather/forecast"}},
        {"id": "clock:zones", "module": "clock", "detail": {"path": "/?panel=clock:world-clock"}},
        {"id": "resource:machine", "module": "resource", "detail": {"path": "/doctor"}},
        {"id": "example:sample", "module": "example", "detail": None},
    ]
    assert harness.widget_detail_problems(good, navigation, views) == []
    bad = [
        {"id": "weather:weather-today", "module": "weather", "detail": None},
        {"id": "clock:zones", "module": "clock", "detail": {"path": "/?panel=clock:gone"}},
        {"id": "issues:today", "module": "issues", "detail": {"path": "/plugins/issues/gone"}},
    ]
    problems = harness.widget_detail_problems(bad, navigation, views)
    assert len(problems) == 3
    assert "weather:weather-today: its module has a page, but the card has no Open button" in problems


def test_a_published_core_without_detail_pages_is_not_held_to_the_rule() -> None:
    """Run 48254553024: the public cases serve 0.9.78, whose listing has no `detail`; only a Core that names it is."""
    old = [{"id": "weather:weather-today", "module": "weather", "kind": "widget"}]
    assert not harness.names_details(old)
    assert harness.names_details([{**old[0], "detail": None}])

    class Session:
        def http(self, path):
            answers = {
                "/api/system/ui/list": old,
                "/api/system/ui/navigation": [
                    {"module": "weather", "sidebar": {"kind": "navigate", "path": "/plugins/weather/forecast"}}
                ],
                "/api/system/ui/views": [],
            }
            return 200, json.dumps(answers[path]).encode()

    assert harness.verify_widget_details(Session()) == {"skipped": "this Core names no detail pages in its listing"}
    old[0]["detail"] = None
    with pytest.raises(harness.StepFailed, match="its module has a page, but the card has no Open button"):
        harness.verify_widget_details(Session())


@pytest.mark.parametrize(
    ("probe", "expected"),
    [
        ((ENOUGH, 5000), "second_host=false\nremaining=12\nreset_in=4000\n"),
        ((ENOUGH - 1, 5000), "second_host=true\nremaining=11\nreset_in=4000\n"),
        ((0, 1000 + 241), "second_host=true\nremaining=0\nreset_in=241\n"),
        ((0, 1000 + 240), "second_host=false\nremaining=0\nreset_in=240\n"),
        ((0, 900), "second_host=false\nremaining=0\nreset_in=0\n"),
        (harness.Refused("unavailable"), "second_host=false\n"),
        (http.client.IncompleteRead(b""), "second_host=false\n"),
        (ValueError("bad header"), "second_host=false\n"),
    ],
)
def test_update_shard_hands_over_only_on_a_long_quota_shortage(monkeypatch, capsys, tmp_path, probe, expected):
    """Run 49198549131 slept 1507 s on a drained shared address; a second host is cheaper than a long reset."""
    calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "3")

    def quota(timeout, version):
        calls.append((timeout, version))
        if isinstance(probe, Exception):
            raise probe
        return probe

    monkeypatch.setattr(harness, "_release_quota", quota)
    monkeypatch.setattr(harness, "require_isolated_python", lambda: None)
    monkeypatch.setattr(harness, "time", SimpleNamespace(time=lambda: 1000, sleep=lambda _s: pytest.fail("no wait")))
    assert harness.SECOND_HOST_AFTER_SECONDS == 240
    assert harness.release_quota_host() == 0
    assert capsys.readouterr().out == expected
    marker = tmp_path / "reports/second-host/quota.json"
    assert marker.is_file() == expected.startswith("second_host=true")  # the artifact the second host looks for
    if marker.is_file():
        assert json.loads(marker.read_text())["run_attempt"] == "3"
    assert calls == [(harness.RELEASE_PROBE_TIMEOUT, "0.9.66")]  # one probe, never a wait


def test_second_host_runs_the_unchanged_update_shard_once():
    import yaml

    workflow = yaml.safe_load((Path(__file__).resolve().parents[2] / ".github/workflows/acceptance.yml").read_text())
    shard, second = workflow["jobs"]["shard"], workflow["jobs"]["second-host"]
    steps = {step.get("name"): step for step in shard["steps"]}
    host = next(step for step in shard["steps"] if step.get("id") == "host")
    assert "matrix.shard == 'update'" in host["if"]
    assert "runner.os == 'Linux'" in host["if"]
    assert "--release-quota-host" in host["run"]
    for name in ("Run the acceptance harness", "Summarize the shard", "Upload the shard receipt"):
        assert "steps.host.outputs.second_host != 'true'" in steps[name]["if"]  # the first host runs nothing then
    marker = steps["Upload the hand-over marker"]["with"]["name"]
    assert marker == "acceptance-second-host-${{ runner.os }}-${{ matrix.shard }}-${{ github.run_attempt }}"
    assert not marker.startswith("acceptance-shard-")  # never read by the reducer as a receipt
    assert second["needs"] == ["pins", "shard"]
    assert second["runs-on"] == "ubuntu-24.04"
    assert second["env"]["SHARD"] == "update"
    assert second["env"]["NO_SANDBOX"] == "true"
    download, handed = second["steps"][0], second["steps"][1]
    assert "download-artifact@" in download["uses"]
    assert download["with"]["pattern"] == "acceptance-second-host-Linux-update-${{ github.run_attempt }}"
    assert handed["id"] == "handed"  # a re-run never finds an earlier attempt's marker
    first = next(s["run"] for s in shard["steps"] if s.get("name") == "Run the acceptance harness")
    again = next(s["run"] for s in second["steps"] if s.get("name") == "Run the acceptance harness")
    assert again == first  # same flags, same shard, same 900 s fallback wait; no second hand-over
    for step in second["steps"][2:]:
        assert "steps.handed.outputs.run == 'true'" in step["if"]
    upload = second["steps"][-1]
    assert upload["with"]["name"] == "acceptance-shard-Linux-update"
    assert workflow["jobs"]["acceptance"]["needs"] == ["pins", "shard", "second-host", "fresh-machine"]


def test_a_shard_refused_for_the_quota_alone_runs_once_more_and_no_more():
    """Run 51813319331: the second host had 32 requests left at its start, none 52 seconds later, and tested nothing."""
    import yaml

    workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/acceptance.yml").read_text()
    jobs = yaml.safe_load(workflow)["jobs"]
    shard, second, fresh = jobs["shard"], jobs["second-host"], jobs["fresh-machine"]
    assert shard["env"]["FRESH_MACHINE"] == (
        "${{ matrix.os == 'ubuntu-24.04' && matrix.shard == 'update' && 'true' || 'false' }}"
    )
    assert (second["env"]["FRESH_MACHINE"], fresh["env"]["FRESH_MACHINE"]) == ("true", "false")  # never a third time
    assert fresh["needs"] == ["pins", "shard", "second-host"]

    def named(job):
        return {step.get("name", step.get("id", str(place))): step for place, step in enumerate(job["steps"])}

    marker = "acceptance-fresh-machine-Linux-update-${{ github.run_attempt }}"  # never read as a shard's receipt
    refused = "hashFiles('reports/fresh-machine/result.json')"
    for job in (shard, second):
        steps = named(job)
        hand = steps["Hand the refused shard to a fresh machine"]
        assert hand["with"] == {
            "name": marker,
            "path": "reports/fresh-machine/result.json",
            "if-no-files-found": "error",
        }
        assert hand["if"].endswith(f"{refused} != ''")
        assert steps["Upload the shard receipt"]["if"].endswith(f"{refused} == ''")  # one receipt, from one machine
    assert fresh["steps"][0]["with"]["pattern"] == marker
    # Everything else is the second host's job, step for step: the same commands, and no hand-over.
    again, once = named(fresh), named(second)
    assert "Hand the refused shard to a fresh machine" not in again
    for name in ("Run the acceptance harness", "Summarize the shard"):
        assert again[name] == once[name]
    assert again["Upload the shard receipt"]["with"] == once["Upload the shard receipt"]["with"]
    assert {k: v for k, v in fresh["env"].items() if k != "FRESH_MACHINE"} == {
        k: v for k, v in second["env"].items() if k != "FRESH_MACHINE"
    }
    assert all("steps.handed.outputs.run == 'true'" in step["if"] for step in fresh["steps"][2:])


def _refused_run(monkeypatch, tmp_path, error):
    """One case that ends with ERROR, as the harness records it."""

    def runner(_case):
        raise error

    case = SimpleNamespace(
        name="update", root=tmp_path, hits=[], notes={}, steps=[], secrets=set(), started=0.0, first_failure=None
    )
    monkeypatch.setattr(harness, "Case", lambda *_: case)
    monkeypatch.setattr(harness, "limit_met", lambda _case: "")
    monkeypatch.setitem(harness.RUNNERS, "6", runner)
    return harness.run_case("6", tmp_path, {})[0]


def _finish(monkeypatch, tmp_path, cases, *, fresh=True, warnings=()):
    monkeypatch.setattr(harness, "RECEIPT", tmp_path / "receipt/result.json")
    monkeypatch.setattr(harness, "HANDED_ON", tmp_path / "on/result.json")
    args = SimpleNamespace(
        fresh_machine=fresh,
        candidate_wheel_url=None,
        diagnostic_explicit_profile=False,
        bootstrap="literal",
        candidate_wheel=None,
    )
    result = {"verdict": harness.verdict(args, cases), "cases": cases}
    if warnings:
        result["harness_warnings"] = list(warnings)
    code = harness.finish(args, tmp_path / "result.json", result, set())
    return code, json.loads(harness.RECEIPT.read_text()), harness.HANDED_ON.is_file()


NO_QUOTA = "Release lookup infrastructure: insufficient anonymous GitHub quota within the readiness deadline"


def test_a_refusal_for_the_quota_alone_is_handed_on_and_says_so(monkeypatch, tmp_path, capsys):
    refused = _refused_run(monkeypatch, tmp_path, harness.QuotaRefused(NO_QUOTA))
    assert (refused["status"], refused["first_failure"]) == ("REFUSED", {"refused": NO_QUOTA})
    passed = refused | {"status": "PASS", "notes": {}}
    code, receipt, handed = _finish(monkeypatch, tmp_path, {"6": refused, "10": passed})
    assert (code, handed, receipt["verdict"]) == (0, True, "REFUSED")  # the verdict stays what it was
    out = capsys.readouterr().out
    assert f"::warning title=Refused here, runs once more on a fresh machine::{NO_QUOTA}" in out
    assert json.loads(out.strip().splitlines()[-1])["verdict"] == "REFUSED"
    assert "runs once more on a fresh machine" in summary.summarize(receipt)


@pytest.mark.parametrize("why", ["another refusal", "a failure", "a warning", "the last machine", "both"])
def test_nothing_else_is_ever_handed_on(monkeypatch, tmp_path, why):
    refused = _refused_run(monkeypatch, tmp_path, harness.QuotaRefused(NO_QUOTA))
    other = _refused_run(monkeypatch, tmp_path, harness.Refused("GitHub rate limit endpoint unavailable"))
    cases = {
        "another refusal": {"6": other},
        "a failure": {"6": refused, "10": refused | {"status": "FAIL", "notes": {}}},
        "both": {"6": refused, "10": other},
    }.get(why, {"6": refused})
    code, receipt, handed = _finish(
        monkeypatch, tmp_path, cases, fresh=why != "the last machine", warnings=["live"] if why == "a warning" else ()
    )
    assert code == (1 if why == "a failure" else 3)
    assert not handed
    assert "fresh_machine" not in receipt


def test_only_a_measured_shortage_is_the_quota_refusal(monkeypatch):
    monkeypatch.setattr(harness, "_release_quota", lambda *_: (0, int(harness.time.time()) + 3000))
    with pytest.raises(harness.QuotaRefused):
        harness.verify_release_lookup_readiness("0.9.99", 120)

    def unavailable(*_):
        why = "GitHub rate limit endpoint unavailable"
        raise harness.Refused(why)

    monkeypatch.setattr(harness, "_release_quota", unavailable)
    with pytest.raises(harness.Refused) as caught:
        harness.verify_release_lookup_readiness("0.9.99", 120)
    assert not isinstance(caught.value, harness.QuotaRefused)


def test_the_fresh_machine_says_why_the_first_one_was_refused(tmp_path):
    assert harness.refused_before({}) == ""
    assert harness.refused_before({"RUNNER_TEMP": str(tmp_path)}) == ""
    (tmp_path / "refused").mkdir()
    first = {"cases": {"6": {"first_failure": {"refused": NO_QUOTA}}, "10": {"first_failure": None}}}
    (tmp_path / "refused/result.json").write_text(json.dumps(first))
    assert harness.refused_before({"RUNNER_TEMP": str(tmp_path)}) == NO_QUOTA
    for before in (NO_QUOTA, {"update": NO_QUOTA}):  # a shard's receipt, and the one of all shards
        shown = summary.summarize({"schema": 2, "verdict": "ACCEPTED", "refused_before": before})
        said = NO_QUOTA if isinstance(before, str) else f"update: {NO_QUOTA}"
        assert f"Second machine: the first one was refused. {said}" in shown


def test_called_acceptance_never_asks_for_more_than_its_callers_grant():
    """A called workflow cannot raise permissions: GitHub rejects the whole run (PR 1249 review, finding 1)."""
    import yaml

    root = Path(__file__).resolve().parents[2] / ".github/workflows"
    called = yaml.safe_load((root / "acceptance.yml").read_text())
    callers = 0
    for caller_path in sorted(root.glob("*.yml")):
        caller = yaml.safe_load(caller_path.read_text())
        for job in caller["jobs"].values():
            if job.get("uses") != "./.github/workflows/acceptance.yml":
                continue
            callers += 1
            granted = job.get("permissions", caller.get("permissions", {}))
            for name, nested in called["jobs"].items():
                for scope, level in nested.get("permissions", {}).items():
                    allowed = granted.get(scope, "none")
                    assert level == "none" or allowed in ("write", level), (
                        f"{caller_path.name} grants {scope}: {allowed}; acceptance.yml job {name} asks for {level}"
                    )
    assert callers >= 1  # release-tail.yml calls it


@pytest.mark.parametrize("latest", ["0.9.98", "0.9.97", "0.9.99rc9", None])
def test_candidate_on_drained_host_must_itself_find_the_real_latest(monkeypatch, tmp_path, latest):
    calls = []
    version = "0.9.99rc9"

    def run(command, label, timeout):
        calls.append(command)
        return 0, json.dumps({"before": version, "after": version, "latest": latest, "previewed": True}), ""

    case = SimpleNamespace(
        ctx={"args": SimpleNamespace(release_quota_wait_seconds=900)},
        notes={},
        bin=tmp_path,
        run=run,
        infrastructure_sleep=0.0,
    )
    monkeypatch.setattr(harness, "_release_quota", lambda *_: (0, 0))
    monkeypatch.setattr(harness, "latest_core_version", lambda: "0.9.98")
    if latest == "0.9.98":
        result = harness.wait_for_release_lookup(case, version, candidate=True)
        assert result["remaining_after_probe"] == 0
        assert result["verified_latest"] == latest
        assert result["sleep_seconds"] == 0
    else:
        with pytest.raises(harness.StepFailed):
            harness.wait_for_release_lookup(case, version, candidate=True)
    assert calls == [[str(tmp_path / "hz"), "system", "update", "--preview", "--json"]]
    with pytest.raises(harness.Refused):
        harness.wait_for_release_lookup(case, "0.9.66")
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("location", "expected"),
    [
        (harness.CORE_REPOSITORY + "/releases/tag/v0.9.98", "0.9.98"),
        (harness.CORE_REPOSITORY + "/releases/tag/v0.9.99rc9", None),
        (harness.COLLECTION + "/releases/tag/v0.9.98", None),
        ("https://example.invalid/releases/tag/v0.9.98", None),
    ],
)
def test_candidate_readiness_binds_only_the_official_latest_final(monkeypatch, location, expected):
    def redirect(request, timeout):
        assert request.full_url == harness.CORE_REPOSITORY + "/releases/latest"
        assert request.get_method() == "HEAD"
        headers = Message()
        headers["Location"] = location
        raise urllib.error.HTTPError(request.full_url, 302, "Found", headers, None)

    def direct(proxy, redirects):
        assert isinstance(proxy, harness.urllib.request.ProxyHandler)
        assert proxy.proxies == {}
        assert isinstance(redirects, harness._NoRedirect)
        return SimpleNamespace(open=redirect)

    monkeypatch.setattr(harness.urllib.request, "build_opener", direct)
    if expected is None:
        with pytest.raises(harness.StepFailed):
            harness.latest_core_version()
    else:
        assert harness.latest_core_version() == expected
