"""Native transports over kernels with explicit, isolated test settings.

No driver boots a kernel or loads user settings. Raw clients carry no credentials
so rejection remains testable; credentials must be supplied explicitly.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from fastapi.testclient import TestClient
    from mcp import Client
    from typer.testing import Result

    from heinzel.heads.mcp import TokenStore
    from heinzel.heads.web import Devices
    from heinzel.heads.web._browser_bridge import BridgeSlots
    from heinzel.heads.web._sign_ins import SignIns
    from heinzel.kernel._head_view import HeadKernel
    from heinzel.kernel.ai._agents import ChatToolSet


class RestHarness:
    """Keep the real REST assembly accessible across requests and facade patches."""

    def __init__(
        self,
        kernel: HeadKernel,
        *,
        head: str = "api",
        token: str | None = None,
        accept: Callable[[str], str | None] | None = None,
    ) -> None:
        """Build the REST app with the selected acceptance callback."""
        from heinzel.heads import api  # noqa: PLC0415 - selected transport only

        self.app = api.build(kernel, head=head, token=token, accept=accept)

    def client(self) -> TestClient:
        """Return a raw localhost client; enter it to own the app lifespan."""
        from fastapi.testclient import TestClient  # noqa: PLC0415 - selected transport only

        return TestClient(self.app, base_url="http://localhost")

    def authenticated_client(self, token: str) -> TestClient:
        """Return a client carrying an explicit session or device credential."""
        client = self.client()
        client.headers["Authorization"] = f"Bearer {token}"
        return client


class WebHarness(RestHarness):
    """Use the real web factory with stores rooted in the supplied kernel settings."""

    def __init__(  # noqa: PLR0913 - the web factory's own parts, each by name
        self,
        kernel: HeadKernel,
        *,
        token: str,
        static: Path | None = None,
        port: int | None = None,
        sign_ins: Callable[[Devices], SignIns] | None = None,
        bridge_token: BridgeSlots | None = None,
    ) -> None:
        """Build with explicitly supplied isolated stores without global patches; `sign_ins` makes one-time links.

        `bridge_token`: what an app's browser must present; without it every such socket is refused.
        """
        from heinzel.heads import web  # noqa: PLC0415 - selected transport only
        from heinzel.modules.system.client import Devices, McpTokens  # noqa: PLC0415 - web storage

        directory = kernel.settings.state_dir / "web"
        self.devices = Devices(directory)
        self.mcp_tokens = McpTokens(directory)
        self.sign_ins = sign_ins(self.devices) if sign_ins else None
        self.port = port
        self.app = web.build(
            kernel,
            port=port,
            token=token,
            static=static,
            devices=self.devices,
            mcp_tokens=self.mcp_tokens,
            sign_ins=self.sign_ins,
            bridge_token=bridge_token,
        )

    def client(self) -> TestClient:
        """Use the explicit port so requests exercise the real origin check."""
        from fastapi.testclient import TestClient  # noqa: PLC0415 - selected transport only

        base_url = "http://localhost" if self.port is None else f"http://127.0.0.1:{self.port}"
        return TestClient(self.app, base_url=base_url)


class McpHarness:
    """Construct once and exercise native SDK sessions against the real server."""

    def __init__(
        self,
        kernel: HeadKernel,
        transport: Literal["stdio", "streamable-http"] = "stdio",
        *,
        chat: str | None = None,
        chat_tools: ChatToolSet = "everyday",
        tokens: TokenStore | None = None,
    ) -> None:
        """Expose the supplied operation registry over the selected MCP transport."""
        from heinzel.heads import mcp  # noqa: PLC0415 - preserve live public patchpoints

        self.server = mcp.build(kernel, transport, chat=chat, chat_tools=chat_tools, tokens=tokens)

    def client(self) -> Client:
        """Return an async context-managed in-process SDK client.

        HTTP bearer acceptance needs the HTTP application middleware; this local
        session deliberately makes no claim to exercise network authentication.
        """
        from mcp import Client  # noqa: PLC0415 - selected transport only

        return Client(self.server)


class CliHarness:
    """Reuse one real CLI tree with native parsing, results and exceptions."""

    def __init__(self, kernel: HeadKernel, *, plain: bool = False, ui_only: bool = False) -> None:
        """Prepare a reusable command tree and native CLI runner."""
        from typer.testing import CliRunner  # noqa: PLC0415 - selected transport only

        from heinzel.heads import cli  # noqa: PLC0415 - selected transport only

        self.app = cli.build(kernel, plain=plain, ui_only=ui_only)
        self.runner = CliRunner()

    def invoke(self, arguments: Sequence[str], *, stdin: str | None = None) -> Result:
        """Run explicit words, retaining native output, exit status and exception."""
        return self.runner.invoke(self.app, list(arguments), input=stdin)
