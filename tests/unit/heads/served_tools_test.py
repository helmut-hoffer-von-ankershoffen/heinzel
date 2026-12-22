"""The served tools are listed by building the whole MCP server: once per process, however many requests ask."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from heinzel.heads import mcp
from heinzel.heads._served_tools import McpServedTools
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


def test_requests_at_the_same_time_share_one_build(make_kernel, monkeypatch):
    builds = []
    together = threading.Barrier(4)

    async def list_tools():
        return []

    def build(kernel, transport):
        builds.append(transport)
        time.sleep(scaled(0.05))  # long enough for the other requests to arrive
        return SimpleNamespace(list_tools=list_tools)

    monkeypatch.setattr(mcp, "build", build)
    served = McpServedTools(make_kernel())

    def ask(_):
        together.wait(scaled(5))
        return served.tools()

    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(ask, range(4)))

    assert builds == ["stdio"]
    assert all(answer is answers[0] for answer in answers)
