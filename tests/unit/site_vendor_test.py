"""Docs builds vendor catalog screenshots from pinned checkouts: the privacy plugin fetches nothing (c4mc)."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from heinzel.testing import scaled
from tests._git import TEMPLATE

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


vendor = load("site_vendor")
load("site_catalog")  # site_pages imports both by name
load("site_house")
pages = load("site_pages")
PNG = b"\x89PNG\r\n\x1a\nfictional"


def git(folder, *args):
    environment = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    environment |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", **TEMPLATE}
    return subprocess.run(
        ["git", "-c", "user.name=Ada Example", "-c", "user.email=ada@example.invalid", *args],
        cwd=folder,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
        timeout=scaled(60),
    ).stdout.strip()


@pytest.fixture
def checkout(tmp_path):
    folder = tmp_path / "plugins"
    folder.mkdir()
    git(folder, "init", "-q", "-b", "main")
    shot = folder / "plugins/heinzel-x/docs/assets/screenshots/ui.png"
    shot.parent.mkdir(parents=True)
    shot.write_bytes(PNG)
    git(folder, "add", ".")
    git(folder, "commit", "-q", "-m", "feat: shots")
    revision = git(folder, "rev-parse", "HEAD")
    shot.write_bytes(b"\x89PNG\r\n\x1a\nnewer")  # the working tree moved on: only the pinned revision counts
    return folder, revision


def catalog(tmp_path, revision, repository="fictional-lab/plugins"):
    url = f"https://raw.githubusercontent.com/{repository}/{revision}/plugins/heinzel-x/docs/assets/screenshots/ui.png"
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps({"projects": [{"screenshots": [{"url": url, "surface": "ui"}]}]}))
    return path, url


def test_screenshots_are_copied_from_the_pinned_revision_into_assets_external(tmp_path, checkout):
    folder, revision = checkout
    data, url = catalog(tmp_path, revision)
    docs = tmp_path / "docs"
    written = vendor.vendor(data, docs, {"fictional-lab/plugins": folder})
    target = docs / "assets/external" / url.removeprefix("https://")
    assert written == [target]
    assert target.read_bytes() == PNG


def test_a_repository_is_fetched_once_whatever_the_number_of_screenshots(tmp_path, checkout, monkeypatch):
    folder, revision = checkout
    host = tmp_path / "host"
    (host / "fictional-lab").mkdir(parents=True)
    folder.rename(host / "fictional-lab/plugins")
    data, url = catalog(tmp_path, revision)
    found = json.loads(data.read_text())
    found["projects"].append({"screenshots": [{"url": url, "surface": "cli"}]})
    data.write_text(json.dumps(found))
    asked = []
    real = vendor._git
    monkeypatch.setattr(vendor, "_git", lambda *args, **kwargs: asked.append(args[1]) or real(*args, **kwargs))
    checkouts = vendor.fetch(data, tmp_path / "fetched", {}, host.as_uri())
    assert asked == ["init", "config", "fetch"]
    docs = tmp_path / "docs"
    vendor.vendor(data, docs, checkouts)
    assert (docs / "assets/external" / url.removeprefix("https://")).read_bytes() == PNG


def test_a_busy_host_is_asked_again_after_a_pause_and_named_at_the_end(tmp_path, checkout, monkeypatch, capsys):
    _, revision = checkout
    data, _ = catalog(tmp_path, revision)
    slept = []
    monkeypatch.setattr(vendor, "time", SimpleNamespace(sleep=slept.append))  # never time.sleep itself: threads use it
    with pytest.raises(vendor.VendorError, match="fictional-lab/plugins could not be fetched: "):
        vendor.fetch(data, tmp_path / "fetched", {}, (tmp_path / "nobody").as_uri())
    assert slept == list(vendor.PAUSES)
    assert capsys.readouterr().err.count("fictional-lab/plugins did not answer, again in") == len(vendor.PAUSES)


def test_a_job_that_builds_the_site_copies_the_pictures_first():
    """Else MkDocs asks for each picture by itself, once: a busy GitHub made a pull request red that way."""
    builds = {}
    for workflow in sorted((ROOT / ".github/workflows").glob("*.yml")):
        for name, job in yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"].items():
            runs = [step.get("run", "") for step in job.get("steps", ())]
            if any("make docs-site" in run for run in runs):
                builds[f"{workflow.name}:{name}"] = runs
    assert "ci.yml:site-tests" in builds
    for name, runs in builds.items():
        first = next(i for i, run in enumerate(runs) if "make docs-site" in run)
        assert any("make docs-vendor" in run for run in runs[:first]), name


def test_a_checkout_that_is_already_there_is_not_fetched(tmp_path, checkout):
    folder, revision = checkout
    data, _ = catalog(tmp_path, revision)
    known = {"fictional-lab/plugins": folder}
    assert vendor.fetch(data, tmp_path / "fetched", known, (tmp_path / "nobody").as_uri()) == known


def test_a_missing_checkout_or_revision_fails_with_a_clear_message(tmp_path, checkout):
    folder, revision = checkout
    data, _ = catalog(tmp_path, revision)
    with pytest.raises(vendor.VendorError, match="no checkout for fictional-lab/plugins: pass --source"):
        vendor.vendor(data, tmp_path / "docs", {})
    data, _ = catalog(tmp_path, "b" * 40)
    with pytest.raises(vendor.VendorError, match="does not have"):
        vendor.vendor(data, tmp_path / "docs", {"fictional-lab/plugins": folder})


def test_only_immutable_raster_assets_are_vendored(tmp_path, checkout):
    folder, _ = checkout
    for url in (
        "https://raw.githubusercontent.com/fictional-lab/plugins/main/a.png",  # a branch, not a revision
        f"https://raw.githubusercontent.com/fictional-lab/plugins/{'a' * 40}/../escape.png",
        f"https://raw.githubusercontent.com/fictional-lab/plugins/{'a' * 40}/page.html",
    ):
        path = tmp_path / "bad.json"
        path.write_text(json.dumps({"url": url}))
        with pytest.raises(vendor.VendorError):
            vendor.vendor(path, tmp_path / "docs", {"fictional-lab/plugins": folder})


def test_pages_point_at_the_vendored_copy_and_keep_the_remote_url_otherwise(tmp_path, monkeypatch):
    url = f"https://raw.githubusercontent.com/fictional-lab/plugins/{'c' * 40}/plugins/x/shot.png"
    other = f"https://raw.githubusercontent.com/fictional-lab/plugins/{'d' * 40}/plugins/x/shot.png"
    docs = tmp_path / "docs"
    local = docs / "assets/external" / url.removeprefix("https://")
    local.parent.mkdir(parents=True)
    local.write_bytes(PNG)
    monkeypatch.setattr(pages, "DOCS", docs)
    output = pages.vendored(f'<a href="{url}"><img src="{url}"></a><img src="{other}">', "plugins/heinzel-x/")
    relative = f"../../assets/external/{url.removeprefix('https://')}"
    assert output == f'<a href="{relative}"><img src="{relative}"></a><img src="{other}">'


def test_the_cli_names_its_sources_and_refuses_a_bad_one(tmp_path, checkout, capsys):
    folder, revision = checkout
    data, url = catalog(tmp_path, revision)
    docs = tmp_path / "docs"
    assert (
        vendor.main(["--catalog", str(data), "--docs", str(docs), "--source", f"fictional-lab/plugins={folder}"]) == 0
    )
    assert (docs / "assets/external" / url.removeprefix("https://")).is_file()
    assert vendor.main(["--catalog", str(data), "--docs", str(docs)]) == 1
    assert "no checkout for fictional-lab/plugins" in capsys.readouterr().err
    assert vendor.main(["--source", "nonsense"]) == 2
