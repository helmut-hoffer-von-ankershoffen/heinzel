"""Every browser-test host installs both engines before running the mounted journeys."""

import importlib.util
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from heinzel.testing import process_hang

pytestmark = pytest.mark.unit
REPO = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("platform", ["Linux", "Darwin"])
def test_browser_setup_installs_both_engines_and_only_linux_system_packages(tmp_path, platform):
    commands = tmp_path / "bin"
    commands.mkdir()
    uname = commands / "uname"
    uname.write_text(f"#!/bin/sh\nprintf '%s\\n' {platform}\n")
    uname.chmod(0o700)
    output = tmp_path / "arguments.json"
    recorder = tmp_path / "record.py"
    recorder.write_text(
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "Path(os.environ['BROWSER_SETUP_RECORD']).write_text(json.dumps(sys.argv[1:]))\n"
    )
    environment = {
        **os.environ,
        "PATH": str(commands) + os.pathsep + os.environ["PATH"],
        "BROWSER_SETUP_RECORD": str(output),
    }
    subprocess.run(
        ["make", "--no-print-directory", "test-browser-deps", "WEB=" + shlex.join([sys.executable, str(recorder)])],
        cwd=REPO,
        env=environment,
        capture_output=True,
        text=True,
        check=True,
        timeout=process_hang(),
    )
    expected = ["exec", "playwright-core", "install"]
    if platform == "Linux":
        expected.append("--with-deps")
    assert json.loads(output.read_text()) == [*expected, "chromium", "webkit"]


def test_every_e2e_matrix_host_installs_its_engines_before_tests():
    workflow = yaml.safe_load((REPO / ".github/workflows/ci.yml").read_text())
    steps = workflow["jobs"]["e2e"]["steps"]
    setup = next(step for step in steps if step.get("run") == "make test-browser-deps")
    run = next(step for step in steps if step.get("run") == "make test-e2e SUITE=${{ matrix.suite }}")
    # Browser and supervised journeys need engines; the tool-install and CLI suite skips the install.
    assert setup["if"] == "env.SELECTED == 'true' && (matrix.suite == 'supervised' || startsWith(matrix.suite, 'web'))"
    assert steps.index(setup) < steps.index(run)
    assert "make test-browser-deps" not in (REPO / "template/.github/workflows/ci.yml.jinja").read_text()


def test_ci_browser_dependencies_use_the_verified_primary_archive_before_installing():
    workflow = yaml.safe_load((REPO / ".github/workflows/ci.yml").read_text())
    steps = workflow["jobs"]["e2e"]["steps"]
    [archive] = [step for step in steps if step.get("name") == "Use Ubuntu's primary archive for browser dependencies"]
    [install] = [step for step in steps if step.get("run") == "make test-browser-deps"]
    docs = yaml.safe_load((REPO / ".github/workflows/docs.yml").read_text())
    [verified] = [
        step
        for step in docs["jobs"]["site"]["steps"]
        if step.get("name") == "Use Ubuntu's primary archive for browser dependencies"
    ]
    assert archive["if"] == (
        "env.SELECTED == 'true' && "
        "(matrix.os == 'ubuntu-24.04' && (matrix.suite == 'supervised' || startsWith(matrix.suite, 'web')))"
        " && env.CI_BROWSER_IMAGE == ''"  # the browser image has the packages (bead 08jv0)
    )
    assert archive["run"] == verified["run"]
    assert "continue-on-error" not in archive
    assert steps.index(archive) < steps.index(install)
    # Linux 15, macOS 18 (ci_macos_budget_test)
    assert workflow["jobs"]["e2e"]["timeout-minutes"] == "${{ contains(matrix.os, 'macos') && 18 || 15 }}"


def test_candidate_ubuntu_browser_lanes_use_the_docs_verified_mirror():
    workflow = yaml.safe_load((REPO / ".github/workflows/ci.yml").read_text())
    docs = yaml.safe_load((REPO / ".github/workflows/docs.yml").read_text())
    steps = workflow["jobs"]["e2e"]["steps"]
    [primary] = [step for step in steps if step.get("name") == "Use Ubuntu's primary archive for browser dependencies"]
    [alternate] = [
        step
        for step in steps
        if step.get("name") == "Select the verified alternate mirror for Ubuntu browser dependencies"
    ]
    [installer] = [step for step in steps if step.get("run") == "make test-browser-deps"]
    [docs_alternate] = [
        step
        for step in docs["jobs"]["site"]["steps"]
        if step.get("name") == "Select the verified alternate mirror for Docs dependencies"
    ]
    assert alternate["run"] == docs_alternate["run"] == "make -f scripts/ubuntu_browser_mirror.mk"
    assert alternate["if"] == (
        "env.SELECTED == 'true' && (github.repository == 'helmut-hoffer-von-ankershoffen/heinzel' && "
        "matrix.os == 'ubuntu-24.04' && (matrix.suite == 'supervised' || startsWith(matrix.suite, 'web')))"
        " && env.CI_BROWSER_IMAGE == ''"
    )
    assert "continue-on-error" not in alternate
    assert steps.index(primary) < steps.index(alternate) < steps.index(installer)
    # Linux 15, macOS 18 (ci_macos_budget_test)
    assert workflow["jobs"]["e2e"]["timeout-minutes"] == "${{ contains(matrix.os, 'macos') && 18 || 15 }}"


def test_docs_browser_dependencies_use_primary_archive_without_changing_signed_package_sources(tmp_path):
    workflow = yaml.safe_load((REPO / ".github/workflows/docs.yml").read_text())
    site = workflow["jobs"]["site"]
    steps = site["steps"]
    [archive] = [step for step in steps if step.get("name") == "Use Ubuntu's primary archive for browser dependencies"]
    [build] = [
        step
        for step in steps
        if step.get("name") == "Build and verify the product site or a standalone documentation site"
    ]
    assert site["runs-on"] == "ubuntu-24.04"
    assert site["timeout-minutes"] == 15
    assert steps.index(archive) < steps.index(build)
    assert "if" not in archive
    assert "continue-on-error" not in archive
    command = shlex.split(archive["run"])
    assert command[:3] == ["sudo", "sed", "-i"]
    assert command[-2:] == ["/etc/apt/apt-mirrors.txt", "/etc/apt/sources.list.d/ubuntu.sources"]
    source = (
        "Types: deb\nURIs: http://azure.archive.ubuntu.com/ubuntu\n"
        "Suites: noble noble-updates noble-backports\nComponents: main universe restricted multiverse\n"
        "Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg\n\n"
        "Types: deb\nURIs: http://security.ubuntu.com/ubuntu\nSuites: noble-security\n"
        "Components: main universe restricted multiverse\nSigned-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg\n"
    )
    mirrors = tmp_path / "apt-mirrors.txt"
    mirrors.write_text("http://azure.archive.ubuntu.com/ubuntu/\nhttp://archive.ubuntu.com/ubuntu/\n")
    mirror_sources = (
        "URIs: mirror+file:/etc/apt/apt-mirrors.txt\nSigned-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg\n"
    )
    # The failed runner used mirror+file; both that list and direct Deb822 Azure URIs must be covered.
    mirrored = tmp_path / "mirrored.sources"
    mirrored.write_text(mirror_sources)
    for fixture in (mirrors, mirrored):
        result = subprocess.run(
            ["sed", command[3], str(fixture)], check=True, capture_output=True, text=True, timeout=process_hang()
        )
        fixture.write_text(result.stdout)
    assert mirrors.read_text() == "https://archive.ubuntu.com/ubuntu/\nhttp://archive.ubuntu.com/ubuntu/\n"
    assert mirrored.read_text() == mirror_sources
    sources = tmp_path / "ubuntu.sources"
    sources.write_text(source)
    # Execute the actual workflow substitution against a private fixture, without sudo or host changes.
    result = subprocess.run(
        ["sed", command[3], str(sources)], check=True, capture_output=True, text=True, timeout=process_hang()
    )
    sources.write_text(result.stdout)
    assert sources.read_text() == source.replace(
        "http://azure.archive.ubuntu.com/ubuntu", "https://archive.ubuntu.com/ubuntu"
    )
    result = subprocess.run(
        ["sed", command[3], str(sources)], check=True, capture_output=True, text=True, timeout=process_hang()
    )
    sources.write_text(result.stdout)
    assert sources.read_text().count("https://archive.ubuntu.com/ubuntu") == 1
    assert "--install $(if $(CI),--with-deps)" in (REPO / "Makefile").read_text()
    installer = (REPO / "scripts/site_check.py").read_text().partition('if __name__ == "__main__":')[2]
    assert '"chromium",' in installer
    assert '"webkit",' in installer
    assert '"--with-deps"' in installer
    assert "timeout=600" in installer


@pytest.mark.parametrize(
    ("workflow", "job"),
    [("ci.yml", "e2e"), ("ci.yml", "quarantine"), ("ci.yml", "focused-tests"), ("focused-job.yml", "focused")],
)
def test_the_browser_installer_finds_pnpm_fetched_with_a_step_scoped_read_only_token(workflow, job):
    """Hosted runners get HTTP 403 for the release asset; only the pinned download may hold the token."""
    parsed = yaml.safe_load((REPO / ".github/workflows" / workflow).read_text())
    steps = parsed["jobs"][job]["steps"]
    [install] = [step for step in steps if step.get("run") == "make test-browser-deps"]
    fetch = steps[steps.index(install) - 1]
    assert fetch["run"] == "make web-pnpm"
    assert fetch.get("if") == install.get("if")
    assert fetch["env"] == {"GH_TOKEN": "${{ github.token }}"}
    assert "env" not in install
    assert parsed["jobs"][job].get("permissions", parsed["permissions"]) in ({}, {"contents": "read"})  # never more
    makefile = (REPO / "Makefile").read_text()
    assert "\n\t@$(TOOLS) install pnpm\n" in makefile.split("\nweb-pnpm: ", 1)[1].split("\n\n", 1)[0] + "\n"
    assert "make web-pnpm" not in (REPO / "template/.github/workflows/ci.yml.jinja").read_text()


def test_ubuntu_browser_packages_come_from_main_s_cache_and_a_stuck_install_fails_its_own_step():
    """A trickling mirror once spent the whole 15-minute job on 221 MB of host packages (l0lck)."""
    workflow = yaml.safe_load((REPO / ".github/workflows/ci.yml").read_text())
    job = workflow["jobs"]["e2e"]
    steps = job["steps"]
    [configure] = [step for step in steps if step.get("id") == "apt-archives"]
    [restore] = [step for step in steps if step.get("id") == "apt-restore"]
    [recheck] = [
        step for step in steps if step.get("run") == "make -f scripts/ubuntu_browser_mirror.mk apt-archive-recheck"
    ]
    [install] = [step for step in steps if step.get("run") == "make test-browser-deps"]
    [save] = [step for step in steps if str(step.get("uses", "")).startswith("actions/cache/save@")]
    order = [steps.index(step) for step in (configure, restore, recheck, install, save)]
    assert order == sorted(order)
    assert configure["run"] == "make -f scripts/ubuntu_browser_mirror.mk apt-archive-cache"
    assert "matrix.os == 'ubuntu-24.04'" in configure["if"]
    assert str(restore["uses"]).startswith("actions/cache/restore@")
    assert restore["with"]["path"] == save["with"]["path"] == "~/.cache/heinzel-apt-archives/*.deb"
    complete = restore["with"]["key"]
    assert complete.startswith(restore["with"]["restore-keys"].removesuffix("-"))
    # A failed or timed-out install on main still saves what it finished, under a key that never takes the complete one.
    assert save["with"]["key"] == (
        complete + "${{ steps.browser-deps.outcome != 'success' && "
        "format('-partial-{0}-{1}', github.run_id, strategy.job-index) || '' }}"
    )
    assert install["id"] == "browser-deps"
    assert "!cancelled()" in save["if"]
    assert "steps.apt-restore.outputs.cache-hit != 'true'" in save["if"]
    # Pull requests read main's cache and never write one.
    assert "github.ref == 'refs/heads/main'" in save["if"]
    assert "github.event_name != 'pull_request'" in save["if"]
    assert "continue-on-error" not in install
    # Warm: 6 minutes; cold or partial: 11, inside the unchanged job limit, so a stuck install fails by name.
    assert install["timeout-minutes"] == (
        "${{ env.CI_BROWSER_IMAGE != '' && 3 || steps.apt-restore.outputs.cache-matched-key != '' && "
        "!contains(steps.apt-restore.outputs.cache-matched-key, '-partial-') && 6 || 11 }}"
    )
    assert job["timeout-minutes"] == "${{ contains(matrix.os, 'macos') && 18 || 15 }}"


def _browser_setup(tmp_path, *, fail_first, mirrors, hang_first=False, first_attempt=240):
    """Run test-browser-deps as Linux with a recording installer, a pass-through sudo and a no-op dpkg."""
    commands = tmp_path / "bin"
    commands.mkdir()
    for name, body in (
        ("uname", "printf '%s\\n' Linux"),
        ("sudo", 'exec "$@"'),
        ("dpkg", 'echo "dpkg $*" >> "$BROWSER_SETUP_CALLS"'),
    ):
        (commands / name).write_text(f"#!/bin/sh\n{body}\n")
        (commands / name).chmod(0o700)
    calls = tmp_path / "calls"
    recorder = tmp_path / "record.py"
    # The bounded first attempt runs scripts/bounded_attempt.py's fixed `uv run --quiet --script scripts/web_build.py
    # exec ...`; this uv hands what follows the script to the same recorder, or trickles until it is stopped.
    record = f'shift 4\nexec {shlex.quote(sys.executable)} {shlex.quote(str(recorder))} "$@"'
    (commands / "uv").write_text(f"#!/bin/sh\n{'exec sleep 600' if hang_first else record}\n")
    (commands / "uv").chmod(0o700)
    recorder.write_text(
        "import os, sys\n"
        "from pathlib import Path\n"
        "calls = Path(os.environ['BROWSER_SETUP_CALLS'])\n"
        "before = calls.read_text() if calls.exists() else ''\n"
        "count = len(before.splitlines())\n"
        "calls.write_text(before + ' '.join(sys.argv[1:]) + '\\n')\n"
        f"sys.exit(100 if count == 0 and {fail_first!r} else 0)\n"
    )
    return subprocess.run(
        [
            "make",
            "--no-print-directory",
            "test-browser-deps",
            "WEB=" + shlex.join([sys.executable, str(recorder)]),
            f"BROWSER_MIRRORS={mirrors}",
            f"BROWSER_FIRST_ATTEMPT={first_attempt}",
        ],
        cwd=REPO,
        env={**os.environ, "PATH": str(commands) + os.pathsep + os.environ["PATH"], "BROWSER_SETUP_CALLS": str(calls)},
        capture_output=True,
        text=True,
        check=False,
        timeout=process_hang(),
    ), calls


def test_a_failed_ci_install_tries_once_more_with_the_azure_mirror_first(tmp_path):
    mirrors = tmp_path / "mirrors.txt"
    mirrors.write_text("https://archive.ubuntu.com/ubuntu/\tpriority:1\n")
    result, calls = _browser_setup(tmp_path, fail_first=True, mirrors=mirrors)
    assert result.returncode == 0, result.stderr
    assert calls.read_text().splitlines() == [
        "exec playwright-core install --with-deps chromium webkit",
        "dpkg --configure -a",
        "exec playwright-core install --with-deps chromium webkit",
    ]
    assert mirrors.read_text().splitlines() == [
        "https://azure.archive.ubuntu.com/ubuntu/\tpriority:1",
        "https://archive.ubuntu.com/ubuntu/\tpriority:2",
        "https://mirrors.edge.kernel.org/ubuntu/\tpriority:3",
    ]


def test_a_failed_install_without_the_ci_mirror_list_fails_without_a_second_attempt(tmp_path):
    result, calls = _browser_setup(tmp_path, fail_first=True, mirrors=tmp_path / "absent.txt")
    assert result.returncode != 0
    assert len(calls.read_text().splitlines()) == 1


def test_a_ci_install_that_trickles_is_stopped_and_tried_again_with_the_azure_mirror_first(tmp_path):
    """APT has no minimum rate: main run 49886498431 spent its 11-minute step at 150 kB/s and never retried (l19jt)."""
    mirrors = tmp_path / "mirrors.txt"
    mirrors.write_text("https://archive.ubuntu.com/ubuntu/\tpriority:1\n")
    result, calls = _browser_setup(tmp_path, fail_first=False, hang_first=True, mirrors=mirrors, first_attempt=1)
    assert result.returncode == 0, result.stderr
    assert "no result after 1 s" in result.stderr  # the first attempt, the only one that goes through uv
    assert calls.read_text().splitlines() == [
        "dpkg --configure -a",
        "exec playwright-core install --with-deps chromium webkit",
    ]
    assert mirrors.read_text().splitlines()[0] == "https://azure.archive.ubuntu.com/ubuntu/\tpriority:1"


def test_the_ci_first_attempt_has_a_deadline_inside_the_warm_step_limit():
    makefile = (REPO / "Makefile").read_text()
    target = makefile.partition("\ntest-browser-deps:")[2].partition("\n\n")[0]
    assert "python3 -I scripts/bounded_attempt.py $(BROWSER_FIRST_ATTEMPT);" in target
    # The helper's fixed command is the one the Makefile runs without it.
    web = makefile.partition("\nWEB := ")[2].partition("\n")[0]
    spec = importlib.util.spec_from_file_location("bounded_attempt", REPO / "scripts/bounded_attempt.py")
    assert spec
    assert spec.loader
    bounded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bounded)
    assert " ".join(bounded.INSTALL) == web + " exec playwright-core install --with-deps chromium webkit"
    assert target.count("$(WEB) exec playwright-core install --with-deps chromium webkit") == 2
    first = int(makefile.partition("\nBROWSER_FIRST_ATTEMPT ?= ")[2].partition("\n")[0])
    # The warm step limit is 6 minutes: the first attempt, the stop (SIGTERM and SIGKILL steps of GRACE each, then the
    # lock wait) and the second attempt, which needs at least 2 minutes, all fit with that margin.
    stop = 2 * bounded.GRACE + bounded.LOCK_WAIT
    assert first >= 120
    assert first + stop + 120 <= 6 * 60
    assert stop <= 60
    # Only the first attempt is bounded; the second one runs to the step limit and its failure stands.
    assert target.count("bounded_attempt") == 1
