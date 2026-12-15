"""The Linux web e2e lanes' browser image (bead 5bxj5): pinned, built by its own workflow, never used stale."""

import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from heinzel.testing import scaled

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts/browser_image.py"
CI = REPO / ".github/workflows/ci.yml"
BUILD = REPO / ".github/workflows/browser-image.yml"
DOCKERFILE = REPO / ".github/browser-image.Dockerfile"
IMAGE = "ghcr.io/helmut-hoffer-von-ankershoffen/heinzel-ci-browsers"


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _browser_image():
    sys.path.insert(0, str(REPO / "scripts"))
    try:
        import browser_image
    finally:
        sys.path.remove(str(REPO / "scripts"))
    return browser_image


def test_the_build_arguments_are_the_lockfiles_playwright_core_and_its_integrity():
    out = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "args"], capture_output=True, text=True, check=True, timeout=scaled(30)
    ).stdout
    fields = dict(line.split("=", 1) for line in out.splitlines())
    package = (REPO / "web/package.json").read_text(encoding="utf-8")
    lock = (REPO / "web/pnpm-lock.yaml").read_text(encoding="utf-8")
    assert f'"playwright-core": "{fields["core"]}"' in package
    assert f"playwright-core@{fields['core']}:\n    resolution: {{integrity: {fields['integrity']}}}" in lock
    assert fields["integrity"].startswith("sha512-")


@pytest.mark.parametrize(
    ("marker", "fresh"),
    [("1.65.2\n", True), ("1.64.0\n", False), (None, False)],
)
def test_only_an_image_of_the_pinned_playwright_core_is_fresh(tmp_path, capsys, marker, fresh):
    module = _browser_image()
    (tmp_path / "web").mkdir()
    (tmp_path / "web/package.json").write_text('{\n  "devDependencies": {\n    "playwright-core": "1.65.2",\n  }\n}\n')
    path = tmp_path / "playwright-core"
    if marker is not None:
        path.write_text(marker)
    assert module.main(["check"], root=tmp_path, marker=path) == 0
    captured = capsys.readouterr()
    assert captured.out == f"fresh={'true' if fresh else 'false'}\n"
    # A stale image is never used silently: the job log says what it falls back to.
    assert ("::warning title=Stale browser image::" in captured.err) is not fresh


def test_an_unpinned_or_unlocked_playwright_core_refuses_to_build():
    module = _browser_image()
    with pytest.raises(ValueError, match="no exact"):
        module.pinned('"playwright-core": "^1.65.2",\n')
    with pytest.raises(ValueError, match="no integrity"):
        module.integrity("lockfileVersion: '9.0'\n", "1.65.2")


def _e2e():
    job = _load(CI)["jobs"]["e2e"]
    return job, {step.get("name") or step.get("run"): step for step in job["steps"]}


def test_the_pinned_image_is_one_digest_in_both_places_or_none():
    job, _ = _e2e()
    pin = job["env"]["BROWSER_IMAGE"]
    if pin == "":
        assert "container" not in job  # not built yet: every lane installs on the host, as before
        return
    # Only the web lanes run in it; the supervised and CLI lanes stay on the host.
    match = re.fullmatch(
        rf"\$\{{\{{ startsWith\(matrix\.suite, 'web'\) && '({re.escape(IMAGE)}@sha256:[0-9a-f]{{64}})' \|\| '' \}}\}}",
        pin,
    )
    assert match, pin
    image = match.group(1)
    assert job["container"] == (
        "${{ startsWith(matrix.suite, 'web') && "
        f'fromJSON(\'{{"image":"{image}","options":"--user 1001"}}\') || \'\' }}}}'
    )


def test_the_host_install_runs_only_without_the_image_and_the_image_is_checked_first():
    job, steps = _e2e()
    host = [
        "Reuse the browsers this lockfile's Playwright installs",
        "Use Ubuntu's primary archive for browser dependencies",
        "Select the verified alternate mirror for Ubuntu browser dependencies",
        "Fetch the pinned pnpm for the browser installer",
        "Install browser runtimes and host dependencies",
    ]
    for name in host:
        assert steps[name]["if"].endswith(" && env.BROWSER_IMAGE == ''"), name
    names = list(steps)
    fetch = names.index("Fetch the pinned pnpm for Playwright in the browser image")
    use = names.index("Use the browser image's browsers, or install them when it is stale")
    assert fetch < use < names.index("make test-e2e SUITE=${{ matrix.suite }}")
    assert steps["Fetch the pinned pnpm for Playwright in the browser image"]["env"] == {
        "GH_TOKEN": "${{ github.token }}"
    }
    step = steps["Use the browser image's browsers, or install them when it is stale"]
    assert step["if"] == "env.SELECTED == 'true' && env.BROWSER_IMAGE != ''"
    assert step["run"] == "make test-browser-image"
    assert step["timeout-minutes"] == 11  # two installs of at most 5 minutes when the image is stale
    assert "continue-on-error" not in step
    # The job's own limits stay as they were.
    assert job["timeout-minutes"] == "${{ contains(matrix.os, 'macos') && 18 || 15 }}"
    assert job.get("permissions", _load(CI)["permissions"]) == {}


def _target(name: str) -> str:
    makefile = (REPO / "Makefile").read_text(encoding="utf-8")
    return makefile.split(f"\n{name}: ", 1)[1].split("\n\n", 1)[0]


def test_a_fresh_image_fails_when_playwright_downloads_anything():
    fresh = _target("test-browser-image").split("\telse \\", 1)[0]
    assert '"$$(python3 -I scripts/browser_image.py check)" = fresh=true' in fresh
    assert "playwright-core install chromium webkit" in fresh
    assert "--with-deps" not in fresh
    assert '-newer "$$stamp"' in fresh
    assert "exit 1" in fresh


def test_a_stale_image_installs_twice_at_most_then_fails_with_the_reason():
    stale = _target("test-browser-image").split("\telse \\", 1)[1]
    assert stale.count("timeout 300 $(MAKE) test-browser-deps") == 2
    first, retry = stale.split("::warning title=Browser install retry::", 1)
    assert "$(MAKE) -f scripts/ubuntu_browser_mirror.mk" in first
    assert "&& exit 0" in first
    assert "sudo sed -i '$(KERNEL_MIRROR_SOURCE)' /etc/apt/sources.list.d/ubuntu.sources" in retry
    # sudo's apt-get outlives the first try's timeout and holds the locks: the retry stops it first.
    assert (
        retry.index("sudo pkill -KILL -x apt-get")
        < retry.index("sudo dpkg --configure -a")
        < retry.index("timeout 300")
    )
    # ... which is safe only in the job's throwaway container: the target refuses to run anywhere else.
    assert _target("test-browser-image").split("\n")[1].startswith("\t@test -f /opt/heinzel/playwright-core || {")
    assert "::error title=Browser install failed::" in retry
    assert "exit 1" in retry
    makefile = (REPO / "Makefile").read_text(encoding="utf-8")
    assert (
        "KERNEL_MIRROR_SOURCE := s|^URIs: mirror+file:/etc/apt/heinzel-browser-mirrors.txt$$|"
        "URIs: https://mirrors.edge.kernel.org/ubuntu|\n"
    ) in makefile


def test_no_macos_job_uses_the_image():
    jobs = _load(CI)["jobs"]
    for name, job in jobs.items():
        if name != "e2e":
            assert "container" not in job, name
            assert "BROWSER_IMAGE" not in str(job), name


def test_only_the_main_publish_job_may_write_packages_with_the_job_token():
    workflow = _load(BUILD)
    assert workflow["permissions"] == {}
    jobs = workflow["jobs"]
    assert jobs["build"]["permissions"] == {"contents": "read"}
    assert jobs["build"]["if"] == "github.event_name == 'pull_request'"
    publish = jobs["publish"]
    assert publish["permissions"] == {"contents": "read", "packages": "write"}
    assert "github.ref == 'refs/heads/main'" in publish["if"]
    assert "github.event_name != 'pull_request'" in publish["if"]
    text = BUILD.read_text(encoding="utf-8")
    assert "secrets." not in text  # the job's own GITHUB_TOKEN only
    assert workflow["env"]["IMAGE"] == IMAGE
    for job in jobs.values():
        checkout = job["steps"][0]
        assert checkout["with"]["persist-credentials"] is False
    workflows = REPO / ".github/workflows"
    writers = [p.name for p in workflows.glob("*.yml") if "packages: write" in p.read_text(encoding="utf-8")]
    assert writers == ["browser-image.yml"]


def test_the_image_is_built_from_pinned_and_verified_inputs():
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert re.search(r"^FROM ubuntu@sha256:[0-9a-f]{64}$", text, re.MULTILINE)
    assert re.search(r"^ARG NODE_SHA256_AMD64=[0-9a-f]{64}$", text, re.MULTILINE)
    assert "sha256sum -c -" in text
    assert '= "$PLAYWRIGHT_INTEGRITY"' in text
    assert "install --with-deps chromium webkit" in text
    assert "/opt/heinzel/playwright-core" in text
    assert "--uid 1001" in text
