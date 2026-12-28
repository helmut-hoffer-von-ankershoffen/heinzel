"""A person can update a plugin installed from a checkout on this machine; automatic updates never do (ADR 0116)."""

import json
import shutil
import subprocess
import types
from contextlib import contextmanager
from pathlib import Path

import pytest
import tomlkit
from fastapi.testclient import TestClient

from heinzel import HeinzelError, Progress
from heinzel.heads import api
from heinzel.kernel import ENTRY_POINT_GROUP, Installation
from heinzel.modules.system.plugin import _refresh
from heinzel.modules.system.plugin._models import PluginSettings
from heinzel.modules.system.plugin._service import PluginService
from heinzel.testing import scaled
from tests.unit.modules.plugin_service_test import isolated_python, tool_env

__all__ = ["isolated_python", "tool_env"]
pytestmark = pytest.mark.unit
NAME = "heinzel-sample"


def run(*args: str, cwd: Path) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        timeout=scaled(60),
    )
    return done.stdout.strip()


def commit(repository: Path, name: str) -> str:
    (repository / name).write_text(name)
    run("add", name, cwd=repository)
    run("commit", "-m", name, cwd=repository)
    return run("rev-parse", "HEAD", cwd=repository)


@pytest.fixture
def pair(tmp_path):
    """A remote and a clone of it on `main`, tracking `origin/main`, with one commit."""
    remote = tmp_path / "remote"
    remote.mkdir()
    run("init", "-b", "main", cwd=remote)
    commit(remote, "one")
    checkout = tmp_path / "checkout"
    run("clone", str(remote), str(checkout), cwd=tmp_path)
    return remote, checkout


def test_a_clean_tracking_checkout_is_ready_and_a_fetch_brings_it_up(pair):
    remote, checkout = pair
    ready = _refresh.inspect(checkout)
    assert isinstance(ready, _refresh.Ready)
    assert (ready.branch, ready.upstream, ready.remote) == ("main", "origin/main", "origin")
    newest = commit(remote, "two")
    assert _refresh.advance(checkout, ready, {}) == newest
    assert run("rev-parse", "HEAD", cwd=checkout) == newest


def test_uncommitted_changes_block_with_a_fix(pair):
    _, checkout = pair
    (checkout / "one").write_text("changed")
    blocked = _refresh.inspect(checkout)
    assert isinstance(blocked, _refresh.Blocked)
    assert "uncommitted changes" in blocked.reason
    assert "stash" in blocked.fix


def test_a_detached_head_blocks_with_a_fix(pair):
    _, checkout = pair
    run("checkout", "--detach", cwd=checkout)
    blocked = _refresh.inspect(checkout)
    assert isinstance(blocked, _refresh.Blocked)
    assert "detached HEAD" in blocked.reason
    assert "switch" in blocked.fix


def test_a_branch_without_a_remote_branch_blocks_with_a_fix(pair):
    _, checkout = pair
    run("checkout", "-b", "local-only", cwd=checkout)
    blocked = _refresh.inspect(checkout)
    assert isinstance(blocked, _refresh.Blocked)
    assert "tracks no remote branch" in blocked.reason
    assert "--set-upstream-to" in blocked.fix


def test_a_repository_without_any_remote_blocks(tmp_path):
    lone = tmp_path / "lone"
    lone.mkdir()
    run("init", "-b", "main", cwd=lone)
    commit(lone, "one")
    blocked = _refresh.inspect(lone)
    assert isinstance(blocked, _refresh.Blocked)
    assert "tracks no remote branch" in blocked.reason


def test_a_missing_checkout_or_non_repository_blocks(tmp_path):
    assert isinstance(_refresh.inspect(tmp_path / "gone"), _refresh.Blocked)
    plain = tmp_path / "plain"
    plain.mkdir()
    blocked = _refresh.inspect(plain)
    assert isinstance(blocked, _refresh.Blocked)
    assert "git checkout" in blocked.reason


def test_a_diverged_branch_is_not_merged(pair):
    remote, checkout = pair
    ready = _refresh.inspect(checkout)
    assert isinstance(ready, _refresh.Ready)
    commit(remote, "remote-two")
    mine = commit(checkout, "local-two")
    blocked = _refresh.advance(checkout, ready, {})
    assert isinstance(blocked, _refresh.Blocked)
    assert "diverged" in blocked.reason
    assert run("rev-parse", "HEAD", cwd=checkout) == mine


def test_a_failed_fetch_says_so(pair):
    remote, checkout = pair
    ready = _refresh.inspect(checkout)
    assert isinstance(ready, _refresh.Ready)
    shutil.rmtree(remote)
    blocked = _refresh.advance(checkout, ready, {})
    assert isinstance(blocked, _refresh.Blocked)
    assert "Fetching origin failed" in blocked.reason


def installed_from(tool_env, entry: dict, *, revision: str | None = None, editable: bool = False):
    """The tool env with one plugin recorded in the receipt and installed as `revision` or a folder."""
    receipt = tool_env / "uv-receipt.toml"
    document = tomlkit.parse(receipt.read_text())
    document["tool"]["requirements"] = [{"name": "heinzel"}, {"name": NAME, **entry}]
    receipt.write_text(tomlkit.dumps(document))
    metadata = tool_env / f"lib/python3.12/site-packages/{NAME}-1.0.0.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {NAME}\nVersion: 1.0.0\n")
    (metadata / "entry_points.txt").write_text(f"[{ENTRY_POINT_GROUP}]\n{NAME} = never_imported:module\n")
    direct = (
        {"url": "file:///x", "vcs_info": {"vcs": "git", "commit_id": revision}}
        if revision
        else {"url": "file:///x", "dir_info": {"editable": editable}}
    )
    (metadata / "direct_url.json").write_text(json.dumps(direct))


@pytest.fixture
def service(make_kernel, tool_env, monkeypatch):
    installation = Installation(Progress(), prefix=tool_env, uv="never-run")

    @contextmanager
    def mutation(checkpoint, _identity):
        yield types.SimpleNamespace(
            checkpoint_matched=checkpoint(),
            capture=object,
            record_added=lambda *_: None,
            verified_complete=lambda _g: None,
            request=lambda _p: None,
            abort_unchanged=lambda: None,
        )

    made = PluginService(
        make_kernel(), installation, PluginSettings(), lifecycle=types.SimpleNamespace(mutation=mutation)
    )
    calls = []
    monkeypatch.setattr(made, "add", lambda spec, **kwargs: calls.append(("add", spec, kwargs)))
    monkeypatch.setattr(made, "develop", lambda path: calls.append(("develop", path)))
    monkeypatch.setattr(made, "_git_environment", dict)
    return made, calls


def checkout_install(tool_env, checkout, revision):
    installed_from(tool_env, {"git": f"{checkout.as_uri()}?rev={revision}"}, revision=revision)


def test_refresh_fast_forwards_a_checkout_and_installs_it_again_from_the_new_commit(service, tool_env, pair):
    made, calls = service
    remote, checkout = pair
    old = run("rev-parse", "HEAD", cwd=checkout)
    checkout_install(tool_env, checkout, old)
    newest = commit(remote, "two")
    preview = made.refresh(NAME, preview=True)
    assert (preview.state, preview.source, preview.installed) == ("ready", "git", old[:12])
    assert not calls
    assert run("rev-parse", "HEAD", cwd=checkout) == old  # a preview never moves the checkout
    done = made.refresh(NAME)
    assert (done.state, done.available, done.restart_required) == ("updated", newest[:12], True)
    assert calls == [("add", f"git+{checkout.as_uri()}@{newest}", {"confirm": True, "with_recommended": False})]


def test_refresh_installs_nothing_when_the_checkout_has_nothing_newer(service, tool_env, pair):
    made, calls = service
    _, checkout = pair
    head = run("rev-parse", "HEAD", cwd=checkout)
    checkout_install(tool_env, checkout, head)
    assert made.refresh(NAME).state == "current"
    assert not calls


def test_refresh_refuses_a_dirty_checkout_with_reason_and_fix_and_changes_nothing(service, tool_env, pair):
    made, calls = service
    remote, checkout = pair
    head = run("rev-parse", "HEAD", cwd=checkout)
    checkout_install(tool_env, checkout, head)
    commit(remote, "two")
    (checkout / "one").write_text("changed")
    preview = made.refresh(NAME, preview=True)
    assert preview.state == "blocked"
    assert "uncommitted changes" in (preview.reason or "")
    assert preview.fix
    with pytest.raises(HeinzelError, match="uncommitted changes"):
        made.refresh(NAME)
    assert not calls
    assert run("rev-parse", "HEAD", cwd=checkout) == head


def test_refresh_installs_a_folder_again_as_it_is(service, tool_env, tmp_path):
    made, calls = service
    folder = tmp_path / "plugin"
    folder.mkdir()
    (folder / "pyproject.toml").write_text("[project]\nname='x'\n")
    installed_from(tool_env, {"directory": str(folder)})
    assert made.refresh(NAME, preview=True).state == "ready"
    assert made.refresh(NAME).source == "folder"
    assert calls == [("develop", folder.resolve())]


def test_refresh_leaves_an_editable_folder_alone(service, tool_env, tmp_path):
    made, calls = service
    folder = tmp_path / "plugin"
    folder.mkdir()
    (folder / "pyproject.toml").write_text("[project]\nname='x'\n")
    installed_from(tool_env, {"directory": str(folder)}, editable=True)
    assert "editable" in (made.refresh(NAME, preview=True).reason or "")
    with pytest.raises(HeinzelError, match="editable"):
        made.refresh(NAME)
    assert not calls


@pytest.mark.parametrize(
    ("entry", "words"),
    [
        ({"specifier": ">=1"}, "package index"),
        ({"git": "https://example.com/org/repo?rev=" + "a" * 40}, "network"),
        ({"url": "https://example.com/x.whl"}, "link"),
    ],
)
def test_refresh_says_why_other_sources_are_not_updated_here(service, tool_env, entry, words):
    made, calls = service
    installed_from(tool_env, entry)
    blocked = made.refresh(NAME, preview=True)
    assert blocked.state == "blocked"
    assert words in (blocked.reason or "")
    with pytest.raises(HeinzelError, match=words):
        made.refresh(NAME)
    assert not calls


def test_refresh_of_an_unknown_plugin_is_refused(service, tool_env):
    made, _ = service
    installed_from(tool_env, {"specifier": ">=1"})
    with pytest.raises(HeinzelError, match="not installed"):
        made.refresh("heinzel-nothing")


def test_the_web_look_at_a_commit_of_a_monorepo_plugin_is_an_answer(service, tool_env, make_kernel):
    made, calls = service
    commit_id = "a" * 40
    source = f"https://github.com/org/plugins?subdirectory=plugins%2F{NAME}&rev={commit_id}"
    installed_from(tool_env, {"git": source}, revision=commit_id)
    kernel = make_kernel(builtins=True)
    kernel.resolve(PluginService)._installation = made._installation
    with TestClient(api.build(kernel, head="web", token="t"), base_url="http://127.0.0.1") as client:
        answer = client.post(
            f"/system/plugin/refresh?distribution={NAME}&preview=true", headers={"Authorization": "Bearer t"}
        )
    assert (answer.status_code, answer.json()["state"]) == (200, "blocked")
    assert not calls
