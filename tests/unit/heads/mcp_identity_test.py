"""Historical MCP imports remain the authoritative callable identities."""

import pickle

import anyio
import pytest
from mcp.server import MCPServer

from heinzel.heads import mcp
from heinzel.testing.transports import McpHarness

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "name",
    ["tool", "chat_tool", "TokenVerifier", "_signed", "_confirm_schedule_on_tty", "build", "http_server", "serve"],
)
def test_historical_function_pickle_identity(name):
    value = getattr(mcp, name)
    assert value.__module__ == "heinzel.heads.mcp"
    assert pickle.loads(pickle.dumps(value)) is value  # noqa: S301 - locally serialized, named fixture


def test_build_uses_public_runtime_server_factory(make_kernel, monkeypatch):
    class PatchedServer(MCPServer):
        pass

    monkeypatch.setattr(mcp, "MCPServer", PatchedServer)
    harness = McpHarness(make_kernel())
    assert isinstance(harness.server, PatchedServer)

    async def listed():
        async with harness.client() as client:
            return (await client.list_tools()).tools

    assert anyio.run(listed) == []
