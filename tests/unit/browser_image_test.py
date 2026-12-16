"""The Linux browser lanes start from the pinned browser image only when it is usable; a wrong one fails closed."""

import importlib.util
import json
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from heinzel.testing import scaled

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts/browser_image.py"
spec = importlib.util.spec_from_file_location("browser_image", SCRIPT)
assert spec
assert spec.loader
browser_image = importlib.util.module_from_spec(spec)
spec.loader.exec_module(browser_image)

DIGEST = "sha256:" + "a" * 64
IMAGE = f"ghcr.io/example-owner/heinzel-ci-browsers@{DIGEST}"
PIN = browser_image.Pin(IMAGE, "1.65.2")


def _never(*_args):
    pytest.fail("must not be called")


def test_an_empty_pin_keeps_the_runner_install():
    pin = browser_image.read_pin("# comment\nimage=\nplaywright=\n")
    assert browser_image.decide(pin, "1.65.2", "o/r", _never, _never)[0] == ""


def test_the_checked_in_pin_parses_and_names_a_digest_or_nothing():
    pin = browser_image.read_pin((REPO / ".github/browser-image/pin").read_text())
    assert pin.image == "" or browser_image.REFERENCE.match(pin.image)


@pytest.mark.parametrize(
    "text",
    [
        "image=ghcr.io/example-owner/heinzel-ci-browsers:latest\nplaywright=1.65.2\n",  # a tag, not a digest
        "image=docker.io/library/ubuntu@" + DIGEST + "\nplaywright=1.65.2\n",  # another registry
        f"image={IMAGE}\nplaywright=\n",  # half a pin
        "tag=x\n",
        f"image={IMAGE}x\nplaywright=1.65.2\n",  # anything after the digest
    ],
)
def test_a_malformed_pin_fails_closed(text):
    with pytest.raises(browser_image.PinError):
        browser_image.read_pin(text)


def test_another_playwright_falls_back_without_touching_the_registry():
    image, reason = browser_image.decide(PIN, "1.66.0", "o/r", _never, _never)
    assert image == ""
    assert "1.66.0" in reason


def test_an_image_nobody_can_pull_falls_back():
    image, _ = browser_image.decide(PIN, "1.65.2", "o/r", lambda _image: False, _never)
    assert image == ""


def test_a_pullable_image_whose_provenance_fails_fails_closed():
    with pytest.raises(browser_image.PinError):
        browser_image.decide(PIN, "1.65.2", "o/r", lambda _image: True, lambda _image, _repo: False)


def test_a_pullable_verified_image_is_used():
    seen = []
    image, _ = browser_image.decide(PIN, "1.65.2", "o/r", lambda _image: True, lambda i, r: seen.append((i, r)) or True)
    assert image == IMAGE
    assert seen == [(IMAGE, "o/r")]


def test_pullability_asks_anonymously_for_the_exact_digest():
    calls = []

    def fetch(url, headers=None):
        calls.append((url, headers))
        return json.dumps({"token": "anon"}).encode() if headers is None else DIGEST

    assert browser_image.anonymously_pullable(IMAGE, fetch)
    assert calls[0] == ("https://ghcr.io/token?scope=repository:example-owner/heinzel-ci-browsers:pull", None)
    assert calls[1][0] == f"https://ghcr.io/v2/example-owner/heinzel-ci-browsers/manifests/{DIGEST}"
    assert calls[1][1]["Authorization"] == "Bearer anon"


def test_a_registry_error_is_an_outage_not_a_verdict():
    def fetch(url, headers=None):
        raise OSError(url)

    assert browser_image.anonymously_pullable(IMAGE, fetch) is False


def test_another_served_digest_fails_closed():
    def fetch(url, headers=None):
        return json.dumps({"token": "anon"}).encode() if headers is None else "sha256:" + "b" * 64

    with pytest.raises(browser_image.PinError):
        browser_image.anonymously_pullable(IMAGE, fetch)


def test_the_fetcher_refuses_any_other_host():
    with pytest.raises(browser_image.PinError):
        browser_image._open("https://example.invalid/v2/")


def test_provenance_names_main_of_the_image_workflow_on_a_hosted_runner():
    seen = []

    def run(command, **_kwargs):
        seen.append(command)
        return subprocess.CompletedProcess(command, 1, "", "no attestation")

    assert browser_image.provenance_verifies(IMAGE, "o/r", run) is False
    command = seen[0]
    assert command[:4] == ["gh", "attestation", "verify", f"oci://{IMAGE}"]
    assert command[command.index("--repo") + 1] == "o/r"
    assert command[command.index("--signer-workflow") + 1] == "o/r/.github/workflows/browser-image.yml"
    assert command[command.index("--source-ref") + 1] == "refs/heads/main"
    assert "--deny-self-hosted-runners" in command


def test_the_image_installs_the_lockfiles_playwright_from_pinned_inputs():
    dockerfile = (REPO / ".github/browser-image/Dockerfile").read_text()
    assert re.search(
        r"^FROM public\.ecr\.aws/docker/library/ubuntu:24\.04@sha256:[0-9a-f]{64}$", dockerfile, re.MULTILINE
    )
    assert "playwright-core install --with-deps chromium webkit" in dockerfile
    assert "sha256sum -c" in dockerfile
    assert "USER runner" in dockerfile
    makefile = (REPO / "Makefile").read_text()
    assert 'PLAYWRIGHT_VERSION="$(PLAYWRIGHT_PIN)"' in makefile


def test_only_main_pushes_and_attests_the_image():
    workflow = yaml.safe_load((REPO / ".github/workflows/browser-image.yml").read_text())
    assert workflow["permissions"] == {}
    [job] = workflow["jobs"].values()
    assert "github.ref == 'refs/heads/main'" in job["if"]
    assert job["permissions"]["packages"] == "write"
    assert any(str(step.get("uses", "")).startswith("actions/attest-build-provenance@") for step in job["steps"])
    triggers = workflow[True] if True in workflow else workflow["on"]  # YAML 1.1 reads `on` as True
    assert triggers["push"]["branches"] == ["main"]
    assert "web/package.json" in triggers["push"]["paths"]
    assert "schedule" in triggers
    assert "pull_request" not in triggers


def test_the_browser_lanes_and_only_they_use_the_image_and_skip_the_runner_install_in_it():
    ci = yaml.safe_load((REPO / ".github/workflows/ci.yml").read_text())
    e2e = ci["jobs"]["e2e"]
    assert "browser-image" in e2e["needs"]
    assert "browser-image" in ci["jobs"]["ci-ok"]["needs"]
    lane = "(matrix.suite == 'supervised' || startsWith(matrix.suite, 'web'))"
    assert lane in e2e["container"]
    assert e2e["container"].endswith("needs.browser-image.outputs.image || '' }}")
    assert e2e["env"]["CI_BROWSER_IMAGE"] == e2e["container"]
    host_only = {
        "Reuse the browsers this lockfile's Playwright installs",
        "Use Ubuntu's primary archive for browser dependencies",
        "Select the verified alternate mirror for Ubuntu browser dependencies",
        "Keep the Ubuntu packages of the browser dependencies for the cache",
    }
    steps = {step.get("name"): step for step in e2e["steps"]}
    for name in host_only:
        assert steps[name]["if"].endswith("&& env.CI_BROWSER_IMAGE == ''"), name
    assert steps["Install browser runtimes and host dependencies"]["run"] == "make test-browser-deps"


def _image_mode(tmp_path, *, complete):
    """Run test-browser-deps as in the image, with a WEB that answers the dry run for two baked browsers."""
    baked = tmp_path / "ms-playwright"
    for name in ("chromium-1", "webkit-2"):
        (baked / name).mkdir(parents=True)
        if complete:
            (baked / name / "INSTALLATION_COMPLETE").touch()
    log = tmp_path / "calls"
    web = tmp_path / "web.sh"
    web.write_text(
        f'#!/bin/sh\necho "$@" >> {log}\n'
        f'printf "Chromium\\n  Install location:    {baked}/chromium-1\\n\\n"\n'
        f'printf "WebKit\\n  Install location:    {baked}/webkit-2\\n"\n'
    )
    web.chmod(0o755)
    home = tmp_path / "home"
    home.mkdir()
    env = {**os.environ, "HOME": str(home), "PLAYWRIGHT_BROWSERS_PATH": str(baked)}
    result = subprocess.run(
        ["make", "--no-print-directory", "test-browser-deps", f"WEB={web}", "CI_BROWSER_IMAGE=ghcr.io/x@y"],
        cwd=REPO,
        env=env,
        check=False,
        capture_output=True,
        text=True,
        timeout=scaled(60),
    )
    return result, log.read_text().splitlines(), home, baked


def test_in_the_image_test_browser_deps_only_checks_the_baked_browsers(tmp_path):
    result, calls, home, baked = _image_mode(tmp_path, complete=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls == ["exec playwright-core install --dry-run chromium webkit"]  # nothing is downloaded
    # Tests that pin the home's browser cache find the baked browsers there.
    assert (home / ".cache/ms-playwright").readlink() == baked


def test_an_image_without_this_playwrights_browsers_fails_instead_of_downloading(tmp_path):
    result, calls, _home, _baked = _image_mode(tmp_path, complete=False)
    assert result.returncode != 0
    assert "lacks the browsers" in result.stdout
    assert all("--dry-run" in call for call in calls)


def test_main_fails_closed_and_writes_no_image(tmp_path, monkeypatch):
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setattr(browser_image, "PIN", tmp_path / "pin")
    (tmp_path / "pin").write_text("image=ghcr.io/x/y:latest\nplaywright=1\n")
    assert browser_image.main() == 1
    assert not output.exists()


def test_main_writes_the_chosen_image(tmp_path, monkeypatch):
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setattr(browser_image, "PIN", tmp_path / "pin")
    monkeypatch.setattr(browser_image, "PACKAGE", tmp_path / "package.json")
    (tmp_path / "pin").write_text(f"image={IMAGE}\nplaywright=1.65.2\n")
    (tmp_path / "package.json").write_text(json.dumps({"devDependencies": {"playwright-core": "1.65.2"}}))
    monkeypatch.setattr(browser_image, "anonymously_pullable", lambda _image: True)
    monkeypatch.setattr(browser_image, "provenance_verifies", lambda _image, _repo, _run: True)
    assert browser_image.main() == 0
    assert output.read_text() == f"image={IMAGE}\n"


def test_main_fails_closed_when_provenance_fails(tmp_path, monkeypatch):
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setattr(browser_image, "PIN", tmp_path / "pin")
    monkeypatch.setattr(browser_image, "PACKAGE", tmp_path / "package.json")
    (tmp_path / "pin").write_text(f"image={IMAGE}\nplaywright=1.65.2\n")
    (tmp_path / "package.json").write_text(json.dumps({"devDependencies": {"playwright-core": "1.65.2"}}))
    monkeypatch.setattr(browser_image, "anonymously_pullable", lambda _image: True)
    monkeypatch.setattr(browser_image, "provenance_verifies", lambda _image, _repo, _run: False)
    assert browser_image.main() == 1
    assert not output.exists()


def test_the_attestation_needs_no_registry_login():
    workflow = yaml.safe_load((REPO / ".github/workflows/browser-image.yml").read_text())
    [job] = workflow["jobs"].values()
    [attest] = [
        step for step in job["steps"] if str(step.get("uses", "")).startswith("actions/attest-build-provenance@")
    ]
    # browser-image-push logs out of ghcr.io; pushing the attestation there would fail every run.
    assert attest["with"]["push-to-registry"] is False


def test_the_guard_is_a_gate_path():
    review = (REPO / ".github/workflows/claude-review.yml").read_text()
    [line] = [line for line in review.splitlines() if "gate_paths='" in line]
    pattern = re.compile(line.split("gate_paths='", 1)[1].rsplit("'", 1)[0])
    for path in (
        ".github/browser-image/pin",
        ".github/browser-image/Dockerfile",
        "scripts/browser_image.py",
        "tests/unit/browser_image_test.py",
    ):
        assert pattern.search(path), path
