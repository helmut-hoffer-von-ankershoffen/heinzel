"""MCP tools: an operation or a chat tool as a signed callable the SDK registers, and how one call runs.

A local (stdio) call runs as the outside agent that started hz; an HTTP call runs for the verified token's actor
within its scope (ADR 0142, 0162). Every collaborator resolves through the `heinzel.heads.mcp` facade at call
time, so historical patches of `mcp._run_for_agent`, `mcp._content`, `mcp.relay`, `mcp.get_access_token` and the
other names keep their effect.
"""

from __future__ import annotations

import base64
import contextlib
import functools
import inspect
import json
import sys
from typing import TYPE_CHECKING, Any

from heinzel.services.core import _activity_recorder as activity

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

    from heinzel.heads._exposure import Exposed
    from heinzel.kernel._browser import PageImage
    from heinzel.kernel._head_view import HeadKernel
    from heinzel.kernel.ai._agent_writes import AgentWrites, Caller
    from heinzel.kernel.session._chat_tools import ChatTool
else:
    # Runtime names keep the annotations resolvable, as they were on the facade.
    from heinzel.heads import _exposure
    from heinzel.kernel import _kernel
    from heinzel.kernel.ai import _agent_writes
    from heinzel.kernel.session import _chat_tools

    Exposed = _exposure.Exposed
    HeadKernel = getattr(_kernel, "HeadKernel", _kernel.Kernel)
    Caller = _agent_writes.Caller
    ChatTool = _chat_tools.ChatTool


def _head() -> ModuleType:
    """The MCP facade, whose current bindings are the historical patch seams."""
    return sys.modules[__package__ or "heinzel.heads.mcp"]


def tool(kernel: HeadKernel, item: Exposed, *, local: bool = True) -> Callable[..., Any]:
    """A function with the operation's public signature that runs it through the kernel."""
    mcp = _head()
    # Resolve once at server construction, before concurrent tool calls can race lazy service creation.
    user = kernel.resolve(mcp.CurrentUser)

    def run(**kwargs: Any) -> Any:  # noqa: ANN401 - whatever the operation returns
        mcp = _head()
        if not local:
            return mcp._authorized_http_call(kernel, item, kwargs)  # noqa: SLF001 - historical hook
        # An outside agent the person started: never "the person" in what it writes or in the audit (ADR 0162).
        caller = mcp.Caller("local-agent", "mcp-stdio")
        try:
            # A browser tool runs for the agent that started hz over stdio: `local`, an outside agent (ADR 0162).
            with (
                activity.head("mcp"),
                user.local("mcp-stdio"),
                mcp.calling(caller),
                mcp._browser_actor(item, "local"),  # noqa: SLF001 - historical hook
            ):
                mcp.mark_authenticated_presence(kernel, item.record.qualname)
                challenged = mcp._is_schedule_approval(item, kwargs)  # noqa: SLF001 - historical hook
                if challenged:
                    kwargs = mcp._authorize_mcp_schedule(kernel, item, kwargs, local=local)  # noqa: SLF001
                return mcp._content(mcp._run_for_agent(kernel, item, kwargs, caller, challenged=challenged))  # noqa: SLF001
        except mcp.HeinzelError as exc:
            raise mcp.ToolError(str(exc)) from exc

    signed: Callable[..., Any] = mcp._signed(run, item, mcp._returns(item))  # noqa: SLF001 - historical hooks
    return signed


def relayed_browser_call(kernel: HeadKernel, item: Exposed, arguments: dict[str, Any]) -> object | None:
    """Run a browser tool where the desktop is connected, when it is not here (ADR 0162); None to run it here.

    `hz system serve mcp` over stdio is its own process; the desktop's bridge is in the web server. The call goes
    there as `local` with the tool's name and arguments, and that process gates, limits and logs it.

    Raises:
        HeinzelError: If the other process refused the call.
    """
    mcp = _head()
    if item.record.qualname != mcp.BROWSER_MODULE or kernel.resolve(mcp.BrowserBridge).available:
        return None
    jsonable = mcp.to_jsonable_python(arguments, fallback=str)
    answer = mcp.relay(kernel.settings.state_dir, "external", "", item.name, jsonable)
    if answer is None:
        return None
    if "result" not in answer:
        error = answer.get("error")
        raise mcp.HeinzelError(error if isinstance(error, str) else "The browser call failed in hz.")
    result: object = mcp.TypeAdapter(item.returns).validate_python(answer["result"])
    return result


def browser_actor(item: Exposed, actor: str) -> contextlib.AbstractContextManager[None]:
    """Name the outside agent a browser tool runs for; every other tool runs as before."""
    mcp = _head()
    if item.record.qualname != mcp.BROWSER_MODULE:
        return contextlib.nullcontext()
    context: contextlib.AbstractContextManager[None] = mcp.browser_caller(
        mcp.BrowserCaller(actor=actor, kind="external")
    )
    return context


def returns(item: Exposed) -> object:
    """The tool's return annotation; a picture has none, so the SDK takes the image content as it is."""
    return inspect.Signature.empty if item.returns is _head().PageImage else item.returns


def content(result: object) -> object:
    """A picture of a browser tab as MCP image content beside its caption; anything else unchanged."""
    mcp = _head()
    picture: type[PageImage] = mcp.PageImage
    if not isinstance(result, picture):
        return result
    caption = json.dumps(result.caption(), ensure_ascii=False)
    return [caption, mcp.Image(data=base64.b64decode(result.data), format="png")]


def run_for_agent(
    kernel: HeadKernel, item: Exposed, arguments: dict[str, Any], caller: Caller, *, challenged: bool = False
) -> Any:  # noqa: ANN401 - whatever the operation returns
    """Run one MCP call; a write first passes the operation's own marker and the budget, and leaves an audit line.

    `challenged`: the person answered the terminal challenge for exactly this call, which is their approval.
    """
    mcp = _head()
    operation = item.operation
    if operation.read_only:
        return mcp._invoke(kernel, item, arguments)  # noqa: SLF001 - historical hook
    policy: AgentWrites = "approve" if challenged else mcp.agent_write(kernel, item, arguments, caller)
    note = functools.partial(mcp.note_write, kernel, caller, item, arguments, policy=policy)
    try:
        result = mcp._invoke(kernel, item, arguments)  # noqa: SLF001 - historical hook
    except Exception as exc:
        note(outcome="failed", error=type(exc).__name__)
        raise
    note(outcome="ran")
    return result


def invoke(kernel: HeadKernel, item: Exposed, arguments: dict[str, Any]) -> Any:  # noqa: ANN401 - the operation's result
    """Run the operation here, or a browser tool where the desktop is connected when it is not here."""
    relayed = _head()._relayed_browser_call(kernel, item, arguments)  # noqa: SLF001 - historical hook
    return kernel.invoke(item.operation, **arguments) if relayed is None else relayed


def authorized_http_call(kernel: HeadKernel, item: Exposed, arguments: dict[str, Any]) -> Any:  # noqa: ANN401
    """Run one HTTP tool call for the token's actor if its scope allows it; one audited step per call.

    Raises:
        ToolError: If no verified token is present, a read token calls a tool that changes state, or it fails.
    """
    mcp = _head()
    access = mcp.get_access_token()
    if access is None:  # the SDK refuses unauthenticated requests; this keeps a server built without tokens shut
        msg = "MCP over HTTP needs a bearer token; make one with `hz system serve mcp-token create --actor NAME`"
        raise mcp.ToolError(msg)
    read_only = item.operation.read_only
    with mcp.step(
        mcp.audit,
        "mcp.http.call",
        actor=access.subject,
        key_id=access.client_id,
        tool=item.name,
        scope="write" if mcp.WRITE in access.scopes else "read",
        read_only=read_only,
        words=False,
    ):
        if not read_only and mcp.WRITE not in access.scopes:
            msg = f"`{item.name}` changes things and this token may only read; make a write token if this agent should"
            raise mcp.ToolError(msg)
        try:
            caller = mcp.Caller("token", access.client_id)
            with (
                activity.head("mcp"),
                kernel.resolve(mcp.CurrentUser).using(None),
                mcp.calling(caller),
                mcp._browser_actor(item, f"token:{access.subject or access.client_id}"),  # noqa: SLF001
            ):
                mcp.mark_authenticated_presence(kernel, item.record.qualname)
                if mcp._is_schedule_approval(item, arguments):  # noqa: SLF001 - historical hook
                    arguments = mcp._authorize_mcp_schedule(kernel, item, arguments, local=False)  # noqa: SLF001
                return mcp._content(mcp._run_for_agent(kernel, item, arguments, caller))  # noqa: SLF001
        except mcp.HeinzelError as exc:
            raise mcp.ToolError(str(exc)) from exc


def chat_tool(chat_item: ChatTool) -> Callable[..., Any]:
    """One chat tool over MCP: the kernel's policy decides, this only turns a refusal into a tool error (ADR 0162)."""

    def run(**kwargs: Any) -> Any:  # noqa: ANN401 - the operation's own parameters
        mcp = _head()
        try:
            with activity.head("mcp"):
                return mcp._content(chat_item.call(kwargs))  # noqa: SLF001 - historical hook
        except mcp.ChatToolError as exc:
            raise mcp.ToolError(str(exc)) from exc

    mcp = _head()
    annotation = (
        chat_item.item.returns
        if chat_item.kind == "confirm-authorized"
        else inspect.Signature.empty
        if chat_item.item.returns is mcp.PageImage
        else str
    )
    signed: Callable[..., Any] = mcp._signed(run, chat_item.item, annotation)  # noqa: SLF001 - historical hook
    return signed


def signed[F: Callable[..., Any]](run: F, item: Exposed, returns: object, *, name: str | None = None) -> F:
    """Give `run` the operation's keyword-only signature, docstring and tool name."""
    run.__signature__ = inspect.Signature(  # type: ignore[attr-defined]
        [p.replace(kind=inspect.Parameter.KEYWORD_ONLY) for p in item.parameters], return_annotation=returns
    )
    run.__doc__ = inspect.getdoc(item.operation.func)
    run.__name__ = name or item.name
    return run
