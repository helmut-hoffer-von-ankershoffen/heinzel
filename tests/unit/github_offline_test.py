"""No test spends the anonymous GitHub requests of the address it runs behind."""

import pytest

from heinzel.heads import _desktop_release
from heinzel.modules.system import _github

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _direct(monkeypatch):
    for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):  # a proxy looks the name up itself
        monkeypatch.delenv(name, raising=False)


def test_a_test_that_asks_github_for_real_is_refused_and_named():
    with pytest.raises(OSError, match=r"is_refused_and_named asked api\.github\.com"):
        _github.get_json(f"{_github.GITHUB_API}/rate_limit", None, 1.0)


def test_the_mac_apps_own_reader_is_refused_too(monkeypatch):
    monkeypatch.setattr(_desktop_release.time, "sleep", lambda _seconds: None)
    with pytest.raises(Exception, match="GitHub") as refused:
        _desktop_release._api("branches/main")
    assert "the suite stays offline" in str(refused.value.__cause__ or refused.value.__context__)
