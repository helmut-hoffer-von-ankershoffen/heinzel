"""A web service change refused for an unverified installation names the part that failed and its fix."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules.system.lifecycle import _installation_check
from heinzel.modules.system.lifecycle._installation_check import unverified_part
from heinzel.modules.system.lifecycle._web_support import require_verified

pytestmark = pytest.mark.unit


@pytest.fixture
def tool(tmp_path, monkeypatch):
    prefix = tmp_path / "tool"
    (prefix / "bin").mkdir(parents=True)
    (prefix / "bin/hz").write_text("hz")
    (prefix / "bin/uv").write_text("uv")
    entry = tmp_path / "bin/hz"
    entry.parent.mkdir()
    entry.symlink_to(prefix / "bin/hz")
    monkeypatch.setattr(_installation_check, "__version__", "0.9.75")  # a final release, whose advice is the latest
    monkeypatch.setattr(_installation_check, "verified_installed_path", lambda found: found / "bin/uv")
    installation = SimpleNamespace(prefix=prefix, is_tool=True, startup_state_matches=lambda: True)
    return installation, entry, prefix / "bin/uv"


def test_a_verified_installation_has_no_failing_part(tool):
    assert unverified_part(*tool) is None


def test_a_non_tool_installation_names_the_reinstall(tool):
    installation, entry, uv = tool
    installation.is_tool = False
    assert "no uv receipt" in unverified_part(installation, entry, uv)
    assert "uvx heinzel@latest" in unverified_part(installation, entry, uv)


def test_an_unfinished_change_names_the_update(tool):
    installation, entry, uv = tool
    installation.startup_state_matches = lambda: False
    (installation.prefix / ".heinzel-startup-pending").write_text("")
    assert "unfinished. Run `hz system update`" in unverified_part(installation, entry, uv)


def test_a_tool_changed_outside_hz_says_so(tool):
    installation, entry, uv = tool
    installation.startup_state_matches = lambda: False
    assert "differs from the state hz last verified" in unverified_part(installation, entry, uv)


def test_a_foreign_entry_point_names_both_paths(tool, tmp_path):
    installation, _entry, uv = tool
    other = tmp_path / "other-hz"
    other.write_text("hz")
    assert f"{other} is not this installation's hz" in unverified_part(installation, other, uv)
    assert "is not this installation's hz" in unverified_part(installation, tmp_path / "missing", uv)


def test_an_unverifiable_or_other_uv_is_named(tool, monkeypatch):
    installation, entry, _uv = tool
    assert "uv is" in unverified_part(installation, entry, Path("/fixture/uv"))

    def broken(_prefix):
        msg = "fixture metadata mismatch"
        raise HeinzelError(msg)

    monkeypatch.setattr(_installation_check, "verified_installed_path", broken)
    assert "could not be verified (fixture metadata mismatch)" in unverified_part(installation, entry, _uv)


def test_the_refusal_carries_the_failing_part(tmp_path):
    service = SimpleNamespace(executable=tmp_path / "hz", verify=lambda: False, explain=lambda: "fixture part. Fix")
    with pytest.raises(HeinzelError, match=r"^Verify it: fixture part\. Fix\.$"):
        require_verified(service, "Verify it")
    service.explain = None
    with pytest.raises(HeinzelError, match=r"^Verify it: .*hz is missing\.$"):
        require_verified(service, "Verify it")
    (tmp_path / "hz").write_text("hz")
    with pytest.raises(HeinzelError, match=r"^Verify it\.$"):
        require_verified(service, "Verify it")
    service.verify = lambda: True
    require_verified(service, "Verify it")
