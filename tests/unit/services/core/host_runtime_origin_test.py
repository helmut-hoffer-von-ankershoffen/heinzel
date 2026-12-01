"""Loading a declared host runtime module on first use never executes an unverified origin (tkvaq)."""

import json
import sys

import pytest

from heinzel.services.core._host_runtime_origin import HostRuntimeOrigins, is_submodule
from heinzel.spec._errors import HeinzelError

pytestmark = pytest.mark.unit


def test_load_imports_an_unloaded_stdlib_module_from_the_host_stdlib(monkeypatch):
    monkeypatch.delitem(sys.modules, "webbrowser", raising=False)
    module = HostRuntimeOrigins.current().load("webbrowser")
    assert sys.modules["webbrowser"] is module


def test_load_refuses_a_missing_module_and_a_shadowing_file_without_running_it(tmp_path, monkeypatch):
    origins = HostRuntimeOrigins.current()
    with pytest.raises(HeinzelError, match="not available"):
        origins.load("tkvaq_missing_module")
    marker = tmp_path / "executed"
    (tmp_path / "mailbox.py").write_text(f"open({str(marker)!r}, 'w').close()\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "mailbox", raising=False)
    with pytest.raises(HeinzelError, match="origin is unverified"):
        origins.load("mailbox")
    assert not marker.exists()
    assert "mailbox" not in sys.modules


def test_is_submodule_only_for_packages_with_that_child():
    import email

    assert is_submodule(email, "email.quoprimime")
    assert not is_submodule(email, "email.tkvaq_missing")
    assert not is_submodule(json.decoder, "json.decoder.child")
