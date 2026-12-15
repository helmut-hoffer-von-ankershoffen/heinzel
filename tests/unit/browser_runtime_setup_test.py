"""Every browser-test host installs both engines before running the mounted journeys."""

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from heinzel.testing import scaled

pytestmark = pytest.mark.unit
REPO = Path(__file__).resolve().parents[2]


def _install(
    tmp_path, *, platform: str = "Linux", runner: str | None = "github-hosted", failures: int = 0
) -> tuple[subprocess.CompletedProcess, list[list[str]], list[str], list[list[str]]]:
    """Run `make test-browser-deps` with fake uname, sudo, timeout and installer; the first FAILURES installs fail.

    RUNNER is the runner's RUNNER_ENVIRONMENT (None: unset, as on a developer's machine); the caller's own value
    never leaks in, so hosted CI tests every branch too. Returns the result, the timeout calls, the sudo commands
    and the installer's arguments per call.
    """
    commands = tmp_path / "bin"
    commands.mkdir()
    log = tmp_path / "calls.jsonl"
    record = f"import json, os, sys\nwith open({str(log)!r}, 'a') as f: f.write(json.dumps(sys.argv) + '\\n')\n"
    (commands / "sudo").write_text(f"#!{sys.executable}\n{record}")
    # timeout records its limits, then runs its command as the real one does.
    (commands / "timeout").write_text(
        f"#!{sys.executable}\n{record}"
        "args = sys.argv[1:]\n"
        "args = args[2:] if args[0] == '-k' else args\n"
        "os.execvp(args[1], args[1:])\n"
    )
    (commands / "uname").write_text(f"#!/bin/sh\nprintf '%s\\n' {platform}\n")
    for script in commands.iterdir():
        script.chmod(0o700)
    tries = tmp_path / "tries.jsonl"
    web = tmp_path / "web.py"
    web.write_text(
        "import json, pathlib, sys\n"
        f"tries = pathlib.Path({str(tries)!r})\n"
        "with tries.open('a') as f: f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        f"sys.exit(1 if len(tries.read_text().splitlines()) <= {failures} else 0)\n"
    )
    environment = {key: value for key, value in os.environ.items() if key != "RUNNER_ENVIRONMENT"}
    environment["PATH"] = str(commands) + os.pathsep + os.environ["PATH"]
    if runner is not None:
        environment["RUNNER_ENVIRONMENT"] = runner
    result = subprocess.run(
        ["make", "--no-print-directory", "test-browser-deps", "WEB=" + shlex.join([sys.executable, str(web)])],
        cwd=REPO,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(20),
    )
    calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    limits = [call for call in calls if call[0].endswith("timeout")]
    sudo = [shlex.join(call[1:]) for call in calls if call[0].endswith("sudo")]
    installs = [json.loads(line) for line in tries.read_text().splitlines()] if tries.exists() else []
    return result, limits, sudo, installs


@pytest.mark.parametrize(
    ("platform", "runner"),
    [
        ("Linux", None),
        ("Linux", "self-hosted"),
        ("Darwin", None),
        ("Darwin", "self-hosted"),
        ("Darwin", "github-hosted"),
    ],
)
def test_browser_setup_installs_both_engines_and_only_linux_system_packages(tmp_path, platform, runner):
    """Anywhere but a GitHub-hosted Linux runner: one plain install, no time limit, nothing run through sudo here."""
    result, limits, sudo, installs = _install(tmp_path, platform=platform, runner=runner)
    assert result.returncode == 0, result.stderr
    expected = ["exec", "playwright-core", "install"]
    if platform == "Linux":
        expected.append("--with-deps")
    assert installs == [[*expected, "chromium", "webkit"]]
    # The retry's `sudo pkill -KILL apt-get/dpkg` must never reach a developer's or a self-hosted machine.
    assert sudo == []
    assert limits == []


def test_a_hosted_linux_install_that_succeeds_runs_once_within_five_minutes(tmp_path):
    result, limits, sudo, installs = _install(tmp_path)
    assert result.returncode == 0, result.stderr
    assert installs == [["exec", "playwright-core", "install", "--with-deps", "chromium", "webkit"]]
    # SIGTERM at 300 s, SIGKILL 15 s later: a child ignoring SIGTERM cannot bring the hang back.
    assert [call[1:4] for call in limits] == [["-k", "15", "300"]]
    assert sudo == []
    assert "::warning" not in result.stdout


def test_a_hosted_linux_install_is_retried_once_on_the_alternate_mirror(tmp_path):
    result, limits, sudo, installs = _install(tmp_path, failures=1)
    assert result.returncode == 0, result.stderr
    assert len(installs) == 2
    assert [call[1:4] for call in limits] == [["-k", "15", "300"]] * 2
    assert "::warning title=Browser install retry::" in result.stdout
    # The first try's orphaned apt-get is stopped, then the reviewed mirror selection runs and only the alternate
    # mirror stays, before the second try.
    assert sudo[:3] == ["pkill -KILL -x apt-get", "pkill -KILL -x dpkg", "dpkg --configure -a"]
    assert sudo[3] == "python3 -I scripts/ubuntu_browser_mirror.py"
    assert sudo[-1] == (
        "sed -i 's|^URIs: mirror+file:/etc/apt/heinzel-browser-mirrors.txt$|"
        "URIs: https://mirrors.edge.kernel.org/ubuntu|' /etc/apt/sources.list.d/ubuntu.sources"
    )


def test_a_hosted_linux_install_that_fails_twice_fails_with_the_reason(tmp_path):
    result, _, _, installs = _install(tmp_path, failures=2)
    assert result.returncode != 0
    assert len(installs) == 2  # exactly one retry
    assert "::error title=Browser install failed::" in result.stdout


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
            ["sed", command[3], str(fixture)], check=True, capture_output=True, text=True, timeout=scaled(5)
        )
        fixture.write_text(result.stdout)
    assert mirrors.read_text() == "https://archive.ubuntu.com/ubuntu/\nhttp://archive.ubuntu.com/ubuntu/\n"
    assert mirrored.read_text() == mirror_sources
    sources = tmp_path / "ubuntu.sources"
    sources.write_text(source)
    # Execute the actual workflow substitution against a private fixture, without sudo or host changes.
    result = subprocess.run(
        ["sed", command[3], str(sources)], check=True, capture_output=True, text=True, timeout=scaled(5)
    )
    sources.write_text(result.stdout)
    assert sources.read_text() == source.replace(
        "http://azure.archive.ubuntu.com/ubuntu", "https://archive.ubuntu.com/ubuntu"
    )
    result = subprocess.run(
        ["sed", command[3], str(sources)], check=True, capture_output=True, text=True, timeout=scaled(5)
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
