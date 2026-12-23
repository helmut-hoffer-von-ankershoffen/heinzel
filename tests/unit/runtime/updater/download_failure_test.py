"""Only a download that failed is retried soon; anything after uv changed the tool keeps the long wait (6m5cb)."""

import urllib.error
from dataclasses import replace

import pytest

from heinzel import HeinzelError
from heinzel.modules.system.updater import _plugin_releases
from heinzel.modules.system.updater._download import DownloadFailedError, server_away
from heinzel.services.install._startup_adoption import AdoptionDeferredError
from tests.unit.runtime.updater.system_announced_test import SITE, contents, news, service

pytestmark = pytest.mark.unit

# As real uv words them behind a dead proxy, without DNS, for a missing file and for a conflict.
REFUSED = """error: Request failed after 1 retry in 1.8s
  cause: Failed to fetch: https://pypi.org/simple/heinzel/
  cause: error sending request for url (https://pypi.org/simple/heinzel/)
  cause: client error (Connect)
  cause: Connection refused (os error 61)"""
NO_DNS = """error: Failed to fetch: https://pypi.org/simple/heinzel/
  cause: error sending request for url (https://pypi.org/simple/heinzel/)
  cause: dns error
  cause: failed to lookup address information: nodename nor servname provided, or not known"""
NOT_THERE = """error: Failed to download `heinzel @ https://example.test/heinzel-9.9.9-py3-none-any.whl`
  cause: HTTP status client error (404 Not Found) for url (https://example.test/heinzel-9.9.9-py3-none-any.whl)"""
CONFLICT = """error: No solution found when resolving dependencies:
  cause: Because heinzel-clock==2.0.0 depends on heinzel>=10, we can conclude that they are incompatible."""


@pytest.mark.parametrize(
    ("words", "away"),
    [
        (REFUSED, True),
        (NO_DNS, True),
        ("HTTP status server error (503 Service Unavailable) for url (https://pypi.org/simple/x/)", True),
        ("fatal: unable to access 'https://github.com/x/y/': Could not resolve host: github.com", True),
        (NOT_THERE, False),
        (CONFLICT, False),
        ("hz came from commit aaaaaaaaaaaa, not bbbbbbbbbbbb", False),
    ],
)
def test_a_server_that_did_not_answer_is_told_from_every_other_failure(words, away):
    assert server_away(words) is away
    assert server_away(HeinzelError(words)) is away


def test_a_wrapped_network_error_counts_and_an_answer_does_not():
    wrapped = HeinzelError("the release could not be read")
    wrapped.__cause__ = ConnectionResetError(54, "peer")
    assert server_away(wrapped)
    assert server_away(urllib.error.URLError("[Errno 8] nodename nor servname provided, or not known"))
    with urllib.error.HTTPError("https://pypi.org/x", 404, "Not Found", None, None) as missing:
        assert not server_away(missing)


def _failing(tool, monkeypatch, words, *, touched=False):
    def run(*_args, **_kwargs):
        if touched:
            (tool.prefix / SITE / "half-installed.py").write_text("VALUE = 1\n")
        raise HeinzelError(words)

    monkeypatch.setattr(tool, "run", run)


@pytest.mark.parametrize("words", [REFUSED, NO_DNS])
def test_uv_without_a_network_is_a_failed_download_and_leaves_the_tool_as_it_was(tmp_path, monkeypatch, words):
    update, tool, lifecycle, _ = service(tmp_path, monkeypatch)
    before = contents(tool.prefix)
    _failing(tool, monkeypatch, words)
    with pytest.raises(DownloadFailedError, match="couldn't be downloaded") as failed:
        update.apply_announced(news(), current="1.0.0", folder=tmp_path / "state", trial=lambda _: True)
    assert str(failed.value.__cause__) == words
    assert contents(tool.prefix) == before
    assert tool.startup_state_matches()
    assert not lifecycle.pending


@pytest.mark.parametrize(("words", "touched"), [(REFUSED, True), (NOT_THERE, False), (CONFLICT, False)])
def test_a_failed_or_half_done_installation_is_an_ordinary_failure(tmp_path, monkeypatch, words, touched):
    update, tool, _, _ = service(tmp_path, monkeypatch)
    before = contents(tool.prefix)
    _failing(tool, monkeypatch, words, touched=touched)
    result = update.apply_announced(news(), current="1.0.0", folder=tmp_path / "state", trial=lambda _: True)
    assert (result.updated, result.restored, result.refused) == (False, True, False)
    assert contents(tool.prefix) == before


def test_a_release_wheel_that_cannot_be_reached_is_a_failed_download(tmp_path, monkeypatch):
    update, _, _, runs = service(tmp_path, monkeypatch)

    def away(_version, _digest):
        msg = "the release server could not be reached, or did not answer in time"
        raise AdoptionDeferredError(msg)

    monkeypatch.setattr(update, "_read_release_wheel", away)
    edge = replace(news("9.9.10rc1"), digest="d" * 64)
    with pytest.raises(DownloadFailedError):
        update.apply_announced(edge, current="1.0.0", folder=tmp_path / "state", trial=lambda _: True)
    assert runs == []


def test_a_plugins_files_that_cannot_be_asked_are_not_called_changed(monkeypatch):
    def fetch(_url, _timeout):
        msg = "[Errno 8] nodename nor servname provided, or not known"
        raise urllib.error.URLError(msg)

    releases = object.__new__(_plugin_releases.PyPIPluginReleases)
    monkeypatch.setattr(releases, "_fetch", fetch, raising=False)
    with pytest.raises(OSError, match="nodename"):
        releases.released_until("heinzel-clock", "2.0.0", 1.0)
