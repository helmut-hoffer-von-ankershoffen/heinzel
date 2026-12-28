"""The web app's service holds the person's MCP servers, from the moment it answers (ADR 0197)."""

from types import SimpleNamespace

import pytest

from heinzel.heads.web import _serve
from heinzel.kernel import FoundMcpServers, Kernel

pytestmark = pytest.mark.unit


class Servers(FoundMcpServers):
    def __init__(self, steps: list[str]) -> None:
        self.steps = steps

    def share(self) -> None:
        self.steps.append("holds the servers")


def test_the_service_holds_the_servers_once_it_answers():
    steps: list[str] = []
    kernel = Kernel()
    kernel.bind(FoundMcpServers, Servers(steps))
    publication = SimpleNamespace(control=None, publish=lambda _announce, *, browser: steps.append("answers"))
    _serve._publish(publication, kernel, None, announce=lambda _line: None, browser=False)
    assert steps == ["answers", "holds the servers"]


def test_an_hz_without_mcp_servers_is_published_as_well():
    published: list[bool] = []
    publication = SimpleNamespace(control=None, publish=lambda _announce, *, browser: published.append(browser))
    _serve._publish(publication, Kernel(), None, announce=lambda _line: None, browser=True)
    assert published == [True]
