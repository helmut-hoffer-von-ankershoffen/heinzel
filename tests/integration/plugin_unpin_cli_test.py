"""The real CLI preview binds the confirmed plugin unpin without reinstalling it."""

import pytest

from heinzel.modules.system.plugin._service import PluginService
from heinzel.testing.heads import operate
from tests.unit.modules.plugin_service_test import isolated_python, tool_env
from tests.unit.modules.plugin_unpin_test import NAME, pinned

__all__ = ["isolated_python", "pinned", "tool_env"]
pytestmark = pytest.mark.integration


def test_cli_shows_copyable_exact_confirmation_and_keeps_installed_version(make_kernel, pinned):
    service, installation, receipt, _, _ = pinned
    kernel = make_kernel(builtins=True)
    kernel._instances[PluginService] = service
    before = receipt.read_bytes()
    preview = operate("cli", kernel, "system.plugin.unpin", distribution=NAME)
    assert preview.status == 0, preview.detail
    displayed = preview.payload
    assert isinstance(displayed, dict), preview.detail
    assert not displayed["done"]
    assert displayed["version"] == "1.0.0"
    assert receipt.read_bytes() == before
    assert displayed["next"] == [f"hz system plugin unpin {NAME} --confirm {displayed['confirmation']}"]
    result = operate("cli", kernel, "system.plugin.unpin", distribution=NAME, confirm=displayed["confirmation"])
    assert result.status == 0, result.detail
    assert isinstance(result.payload, dict), result.detail
    assert result.payload["done"]
    assert installation.installed_versions([NAME]) == {NAME: "1.0.0"}
    assert NAME in installation.requirements()
