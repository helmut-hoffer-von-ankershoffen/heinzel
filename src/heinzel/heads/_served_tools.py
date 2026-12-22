"""The tools the stdio MCP server lists, for modules that document them without importing this head."""

import asyncio
import threading
from typing import TYPE_CHECKING

from heinzel.kernel import ServedTool, ServedTools

if TYPE_CHECKING:
    from heinzel.kernel import _head_view


class McpServedTools(ServedTools):
    """What `build(kernel, "stdio")` registers, read once and kept."""

    def __init__(self, kernel: "_head_view.HeadKernel") -> None:
        self._kernel = kernel
        self._tools: dict[str, ServedTool] | None = None
        self._building = threading.Lock()

    def tools(self) -> dict[str, ServedTool]:
        """The served tools by name, in the server's order.

        Built once, however many requests ask at the same time: each build of the whole server leaves about 50 MB in
        the web server's process, which the allocator does not give back.
        """
        with self._building:
            if self._tools is None:
                self._tools = self._listed()
            return self._tools

    def _listed(self) -> dict[str, ServedTool]:
        from heinzel.heads.mcp import build  # noqa: PLC0415 - the server is built only when a reference asks

        listed = asyncio.run(build(self._kernel, "stdio").list_tools())
        return {
            tool.name: ServedTool(
                name=tool.name,
                description=tool.description or "",
                input_schema=dict(tool.input_schema),
                read_only=bool(tool.annotations and tool.annotations.read_only_hint),
            )
            for tool in listed
        }


def bind_served_tools(kernel: "_head_view.HeadKernel") -> None:
    """Let modules read the served tools through the kernel; every head that builds an app calls it."""
    if not kernel.provides(ServedTools):
        kernel.bind(ServedTools, McpServedTools(kernel))
