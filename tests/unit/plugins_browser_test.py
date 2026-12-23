"""CI runs the browser tests of the standard app's plugins on a pull request's own wheel (rc38, rc39)."""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from heinzel.testing import scaled

pytestmark = pytest.mark.unit
REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts/plugins_browser.py"
CI = yaml.safe_load((REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]


@pytest.fixture
def checkout(tmp_path):
    """A plugins checkout: two of the standard app with browser tests, one without, one outside the app."""
    root = tmp_path / "plugins-checkout"
    for name, profiles, browser in (
        ("clock", ["standard"], True),
        ("tailscale", ["standard"], True),
        ("theme", ["standard"], False),
        ("google", [], True),
    ):
        plugin = root / "plugins" / name
        (plugin / ("tests/browser" if browser else "tests/unit")).mkdir(parents=True)
        (plugin / "pyproject.toml").write_text(
            f'[project]\nname = "acme-{name}"\n[tool.heinzel.plugin]\nprofiles = {profiles}\n'
        )
    return root


def _run(checkout, tmp_path, *, failing=""):
    """The script with a `make` of ours, which notes its arguments and fails for one plugin."""
    tools = tmp_path / "bin"
    tools.mkdir()
    make = tools / "make"
    make.write_text(
        f'#!/bin/sh\necho "$@" >> "{tmp_path}/calls"\ncase "$*" in *NAME={failing or "none"}\\ *) exit 1;; esac\n'
    )
    make.chmod(0o755)
    core = tmp_path / "heinzel-1.0-py3-none-any.whl"
    done = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), str(checkout), str(core)],
        env={"PATH": f"{tools}{os.pathsep}/usr/bin{os.pathsep}/bin"},
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(30),
    )
    calls = tmp_path / "calls"
    return done, calls.read_text().splitlines() if calls.exists() else []


def test_it_accepts_every_standard_plugin_with_browser_tests_on_that_wheel(checkout, tmp_path):
    done, calls = _run(checkout, tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    core = tmp_path / "heinzel-1.0-py3-none-any.whl"
    assert calls == [f"--no-print-directory acceptance NAME=acme-{name} CORE={core}" for name in ("clock", "tailscale")]
    assert "acme-clock, acme-tailscale pass" in done.stdout


def test_a_failure_names_the_plugin_says_what_to_do_and_does_not_hide_the_next(checkout, tmp_path):
    done, calls = _run(checkout, tmp_path, failing="acme-clock")
    assert done.returncode == 1
    assert len(calls) == 2
    (error,) = [line for line in done.stdout.splitlines() if line.startswith("::error::")]
    assert "acme-clock" in error
    assert "ship that test in heinzel-plugins first, then move the heinzel-plugins pin" in error
    assert ".github/workflows/ci.yml" in error


def test_a_checkout_without_such_plugins_fails_instead_of_testing_nothing(tmp_path):
    done, calls = _run(tmp_path / "empty", tmp_path)
    assert (done.returncode, calls) == (1, [])
    assert "check the pin" in done.stdout


def test_ci_has_one_linux_job_for_it_on_the_pull_requests_wheel_and_ci_ok_needs_it():
    job = CI["plugins-browser"]
    assert job["runs-on"] == "ubuntu-24.04"
    assert "strategy" not in job
    assert "plugins-browser" in CI["ci-ok"]["needs"]
    assert CI["core-wheel"]["steps"][-1]["with"]["name"] == "plugin-core"
    assert {"name": "plugin-core", "path": "candidate"} in [step.get("with") for step in job["steps"]]
    assert job["steps"][-1]["run"] == 'make test-plugins-browser PLUGINS=.plugins CORE="$(realpath candidate/*.whl)"'


def test_every_job_uses_the_one_pinned_plugins_commit():
    """Moving the pin means one commit everywhere, checked against the Consumer matrix."""
    spec = importlib.util.spec_from_file_location("plugins_browser_candidate", REPO / "scripts/release_candidate.py")
    assert spec is not None
    assert spec.loader is not None
    candidate = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = candidate
    spec.loader.exec_module(candidate)
    pins = {
        name: step["with"]["ref"]
        for name in ("consumer-plan", "consumer-check", "plugins-browser")
        for step in CI[name]["steps"]
        if step.get("with", {}).get("repository", "").endswith("/heinzel-plugins")
    }
    assert pins == dict.fromkeys(
        ("consumer-plan", "consumer-check", "plugins-browser"), candidate.CONSUMERS_PLUGINS_REF
    )
