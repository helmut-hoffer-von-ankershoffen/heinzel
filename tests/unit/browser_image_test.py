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


def test_in_the_image_test_browser_deps_downloads_nothing(tmp_path):
    recorder = tmp_path / "record.sh"
    log = tmp_path / "calls"
    recorder.write_text(f'#!/bin/sh\necho "$@" >> {log}\n')
    recorder.chmod(0o755)
    home, baked = tmp_path / "home", tmp_path / "ms-playwright"
    home.mkdir()
    env = {**os.environ, "HOME": str(home), "PLAYWRIGHT_BROWSERS_PATH": str(baked)}
    subprocess.run(
        ["make", "--no-print-directory", "test-browser-deps", f"WEB={recorder}", "CI_BROWSER_IMAGE=ghcr.io/x@y"],
        cwd=REPO,
        env=env,
        check=True,
        capture_output=True,
        timeout=scaled(60),
    )
    assert log.read_text().split("\n")[0] == "exec playwright-core install chromium webkit"
    # Tests that pin the home's browser cache find the baked browsers there.
    assert (home / ".cache/ms-playwright").readlink() == baked
