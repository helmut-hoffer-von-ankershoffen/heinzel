"""The Updates pane's authenticated endpoint tells whether a plugin can be updated from its checkout, and why not."""

import pytest

from heinzel.kernel import Installation
from heinzel.modules.system.plugin._service import PluginService
from heinzel.testing.heads import operate
from tests.unit.modules.plugin_refresh_test import (
    checkout_install,
    commit,
    isolated_python,
    pair,
    run,
    service,
    tool_env,
)

__all__ = ["isolated_python", "pair", "service", "tool_env"]
pytestmark = pytest.mark.integration
NAME = "heinzel-sample"


def test_the_web_head_previews_and_refuses_a_refresh_with_reason_and_fix(make_kernel, service, tool_env, pair):
    made, calls = service
    remote, checkout = pair
    head = run("rev-parse", "HEAD", cwd=checkout)
    checkout_install(tool_env, checkout, head)
    commit(remote, "two")
    kernel = make_kernel(builtins=True)
    kernel.bind(Installation, made._installation)
    kernel.bind(PluginService, made)
    ready = operate("web", kernel, "system.plugin.refresh", distribution=NAME, preview=True)
    assert ready.status == 200, ready.detail
    assert (ready.payload["state"], ready.payload["source"]) == ("ready", "git")
    (checkout / "one").write_text("changed")
    blocked = operate("web", kernel, "system.plugin.refresh", distribution=NAME, preview=True)
    assert blocked.payload["state"] == "blocked"
    assert "uncommitted changes" in blocked.payload["reason"]
    assert blocked.payload["fix"]
    refused = operate("web", kernel, "system.plugin.refresh", distribution=NAME)
    assert refused.status == 400
    assert "uncommitted changes" in refused.detail
    assert not calls
    assert run("rev-parse", "HEAD", cwd=checkout) == head
