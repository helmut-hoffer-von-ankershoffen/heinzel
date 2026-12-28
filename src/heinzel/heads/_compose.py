"""`hz system serve` and `hz ui`: the one file that composes the other heads (the heads contract allows it)."""

import json
import os
import sys
import webbrowser
from collections.abc import Callable
from enum import StrEnum
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, TypedDict

import typer
from pydantic import BaseModel
from rich.console import Console
from typer.core import TyperGroup

from heinzel.kernel import (
    KERNEL_SECTION,
    ConfigEditor,
    CurrentUser,
    HeinzelError,
    Notifications,
    PersistentWeb,
    Settings,
    parse_duration,
)
from heinzel.services.core._error_kind import broke
from heinzel.services.core._service_log import service_log
from heinzel.services.install._bytecode import keep_out_of_tool
from heinzel.spec._place import Places

if TYPE_CHECKING:
    from heinzel.kernel import _head_view
    from heinzel.spec import _kernel_view


if TYPE_CHECKING:
    from rich.console import RenderableType

    from heinzel.modules.system.client import DeviceAccess, McpToken, McpTokens


def message(label: str, text: str) -> "RenderableType":
    """The CLI's error line; loaded on use, as the CLI package imports this file while it initialises."""
    from heinzel.heads.cli._render import message as line  # noqa: PLC0415 - the CLI package imports this file

    return line(label, text)


class Transport(StrEnum):
    """How the MCP head talks to its client."""

    STDIO = "stdio"
    HTTP = "streamable-http"


class ChatToolSet(StrEnum):
    """Which operations a chat's agent gets as tools."""

    EVERYDAY = "everyday"
    ALL = "all"
    PERSONAL_CHECK_IN = "personal-check-in"


class ProjectMcpClient(StrEnum):
    """Clients supporting ordinary project MCP configuration."""

    CLAUDE = "claude"
    CODEX = "codex"
    CURSOR = "cursor"


def _serve_crew_if(asked: bool, name: str, err_console: Console, *, alone: bool) -> None:
    """Serve the small server for outside agents if that is `asked`; it needs no kernel of its own.

    Raises:
        typer.Exit: Once it is over, with 2 when it is asked for beside something else.
    """
    if not asked:
        return
    from heinzel.heads._crew_server import serve  # noqa: PLC0415 - heavy import, only when serving

    if not alone:
        err_console.print(message("Can't serve:", "--crew is a server of its own over stdio, without --chat."))
        raise typer.Exit(2)
    _refused_or_served(lambda: serve(name), err_console)
    raise typer.Exit


def serve_group(
    group_cls: type[TyperGroup],
    footer: str | None,
    kernel: "_head_view.HeadKernel",
    out_console: Console,
    err_console: Console,
) -> typer.Typer:
    """The `serve` command group; the heads are imported only when started, so `hz` itself stays fast."""
    serve = typer.Typer(
        name="serve",
        help="Serve every operation to coding agents (MCP) or over HTTP (REST), or run the daemon in the foreground.",
        epilog=footer,
        cls=group_cls,
        no_args_is_help=True,
    )

    @serve.command(epilog=footer)
    def mcp(  # noqa: PLR0913, PLR0917 - one parameter per command-line option
        transport: Annotated[
            Transport,
            typer.Option(help="stdio for agents that start hz; streamable-http to share, with a token per agent."),
        ] = Transport.STDIO,
        host: Annotated[
            str, typer.Option(help="Interface for streamable-http; loopback unless --expose.")
        ] = "127.0.0.1",
        port: Annotated[int, typer.Option(help="Port for streamable-http.")] = 8765,
        expose: Annotated[
            bool,
            typer.Option(
                "--expose",
                help="Allow a --host other devices reach, with --allowed-host; Tailscale Serve needs neither.",
            ),
        ] = False,
        allowed_host: Annotated[
            list[str] | None,
            typer.Option(
                help="Also accept this Host: a Tailscale Serve name (port 443 implied), or name-or-ip:PORT or "
                "name-or-ip:* with --expose; repeatable."
            ),
        ] = None,
        chat: Annotated[
            str | None,
            typer.Option(
                help="Serve the tools of this chat session: reads run, everything else waits for your confirmation "
                "in the chat. Started by `hz chat` for its agent, over stdio only.",
                metavar="SESSION",
            ),
        ] = None,
        project: Annotated[
            Path | None,
            typer.Option(
                help="Read the configuration as if started in this directory (its hz.toml), as the chat does."
            ),
        ] = None,
        chat_tools: Annotated[
            ChatToolSet,
            typer.Option(help="With --chat: the everyday operations as tools (cheaper messages), or all of them."),
        ] = ChatToolSet.EVERYDAY,
        crew: Annotated[
            bool,
            typer.Option(
                "--crew", help="Only the tools to find Heinzels and give them tasks, over stdio; hz must run here."
            ),
        ] = False,
        named: Annotated[
            str, typer.Option("--as", help="With --crew: what the agent is called, e.g. `Claude on the Pro`.")
        ] = "An agent",
        exit_with_stdin: Annotated[bool, typer.Option("--exit-with-stdin", hidden=True)] = False,
    ) -> None:
        """Serve every operation as an MCP tool, e.g. `claude mcp add hz -- hz system serve mcp`.

        \f

        Raises:
            typer.Exit: With 2 when --chat is given with another transport than stdio, 1 when serving is refused.
        """  # noqa: D301 - Typer ends the help at a real form feed
        _serve_crew_if(crew, named, err_console, alone=chat is None and transport is Transport.STDIO)
        from heinzel.heads import mcp as head  # noqa: PLC0415 - heavy import, only when serving

        if chat is not None and transport is not Transport.STDIO:
            err_console.print(message("Can't serve:", "--chat serves one chat's agent over stdio only, never a port."))
            raise typer.Exit(2)
        from heinzel.heads._compose_owned import watch_parent_when  # noqa: PLC0415 - it imports this module

        watch_parent_when(exit_with_stdin)
        if project is not None:
            os.chdir(project)  # before the head boots its kernel, so it finds the same project file
        serving = partial(head.serve, transport.value, host, port, chat=chat, chat_tools=chat_tools.value)
        _refused_or_served(lambda: serving(expose=expose, allowed_hosts=tuple(allowed_host or ())), err_console)

    _add_mcp_switch(serve, footer, kernel, err_console)
    _add_mcp_check(serve, footer, err_console)
    from heinzel.heads._compose_harness import add_harness_commands  # noqa: PLC0415 - it imports this module

    add_harness_commands(serve, footer, err_console)
    from heinzel.heads._compose_owned import add_owned_commands  # noqa: PLC0415 - it imports this module

    add_owned_commands(serve, footer, err_console)

    serve.add_typer(_mcp_token_group(group_cls, footer, err_console))

    @serve.command(epilog=footer)
    def api(
        host: Annotated[str, typer.Option(help="Interface to listen on.")] = "127.0.0.1",
        port: Annotated[int, typer.Option(help="Port to listen on.")] = 8000,
        private: Annotated[
            bool, typer.Option("--private", help="Require a server-scoped bearer for private operations.")
        ] = False,
        credential_file: Annotated[
            Path | None,
            typer.Option(help="New owner-only file for the private API credential; never put the token in arguments."),
        ] = None,
    ) -> None:
        """Serve every operation as a REST endpoint on this computer; OpenAPI docs at /docs."""
        _serve_api(host, port, private, credential_file, err_console)

    @serve.command(epilog=footer)
    def daemon(
        interval: Annotated[
            str, typer.Option(help="Time between ticks, e.g. 30s, 5m or 1h.", parser=_duration, metavar="DURATION")
        ] = "5m",
    ) -> None:
        """Run the daemon's tick in the foreground every interval, printing each result as a JSON line."""
        from heinzel.heads import daemon as head  # noqa: PLC0415 - only when serving

        def report(result: object) -> None:
            if isinstance(result, HeinzelError):
                err_console.print(message("Tick failed:", str(result)))
            elif isinstance(result, Exception):
                err_console.print(message("Tick failed with a bug:", broke(result)))
            elif isinstance(result, BaseModel):
                out_console.print(result.model_dump_json(), soft_wrap=True, highlight=False, markup=False)

        keep_out_of_tool(kernel)
        with kernel.resolve(CurrentUser).local("daemon"), service_log():
            head.serve(kernel, parse_duration(interval), report)

    return serve


UI_HELP = "Serve the web workspace explicitly, or manage its optional service after login."
UI_STOPPED = "Heinzel stopped. Run `hz ui serve` to start it again."
"""Ctrl-C is a normal web-server stop (exit 0), unlike an interrupted setup (130)."""


def ui_command(
    kernel: "_head_view.HeadKernel", err_console: Console, *, open_existing: bool = False
) -> Callable[..., None]:
    """`hz ui serve`: the web head on its fixed localhost port, with a token for this session and paired devices."""

    def ui(  # noqa: PLR0913, PLR0917 - one CLI option per supported foreground and service control
        ctx: typer.Context,
        port: Annotated[
            int | None, typer.Option(help="Port on 127.0.0.1; [hz] ui_port by default, 0 picks a free one.")
        ] = None,
        browser: Annotated[
            bool,
            typer.Option(
                "--browser/--no-browser", help="Open the default browser at the app; --no-browser prints only its URL."
            ),
        ] = True,
        supervised: Annotated[
            str | None, typer.Option(hidden=True, help="Owned service generation; never a credential.")
        ] = None,
        devices: Annotated[
            bool, typer.Option("--devices", help="List the browsers and installed apps paired with hz, then stop.")
        ] = False,
        revoke: Annotated[
            str | None,
            typer.Option(
                help="Unpair a device by its id from --devices, or `all`, with everything it holds, then stop. At a "
                "terminal it first says what ends and asks."
            ),
        ] = None,
        yes: Annotated[bool, typer.Option("--yes", help="With --revoke: don't ask first.")] = False,
    ) -> None:
        """Open the web app in your browser, served on localhost; Ctrl-C stops it.

        It listens on one port (`[hz] ui_port`), so an installed app keeps its address and, once paired, reopens
        without a new link; `--devices` lists the paired ones and `--revoke` unpairs them.

        Ctrl-C stops it; that is its normal end, so it exits 0.

        \f

        Raises:
            typer.Exit: With 1 when the app isn't built, the port is taken or there is no such device.
        """  # noqa: D301 - Typer ends the help at a real form feed
        from heinzel.heads import web  # noqa: PLC0415 - heavy import, only when serving

        if ctx.invoked_subcommand is not None:
            return

        if devices or revoke is not None:
            _devices(kernel, revoke, err_console, yes=yes)
            return

        announce = _ui_announcement(err_console, browser=browser)
        if supervised is not None:
            from heinzel.heads.web._supervision import redirect_supervised_stderr  # noqa: PLC0415 - service only

            redirect_supervised_stderr(kernel.settings.log_dir)

        try:
            if (
                open_existing
                and supervised is None
                and port is None
                and web.RESUME not in os.environ
                and _open_persistent(kernel, browser=browser)
            ):
                return
            with service_log():
                web.serve(
                    kernel,
                    port=kernel.settings.ui_port if port is None else port,
                    browser=browser,
                    announce=announce,
                    supervised=supervised,
                    waiting=lambda text: err_console.print(text, highlight=False, markup=False),
                )
        except KeyboardInterrupt:  # Ctrl-C before the server took it over: stopped all the same
            pass
        except HeinzelError as exc:
            err_console.print(message("Can't start the web app:", str(exc)))
            raise typer.Exit(1) from exc
        except OSError as exc:
            err_console.print(
                message(
                    "Can't listen:", f"{exc}; is `hz ui serve` running already? Or try another --port, 0 for a free one"
                )
            )
            raise typer.Exit(1) from exc
        if err_console.is_terminal:
            err_console.print()  # past the ^C the terminal echoed
        err_console.print(UI_STOPPED, highlight=False, markup=False)

    return ui


_BRIDGE_TOKEN_LIMIT = 256
_COOKIE_BRIDGE = "cookies:"
"""Before the Mac app's token: the service keeps it in the slot of the cookie import (`BridgeSlots`, ADR 0189)."""
_APP_TABS = "app-tabs:"
"""Before its second one, for the tabs of agents: a desktop app that has that place keeps it (ADR 0162)."""
_TABS_KEPT = "The desktop app keeps the browser agents use."
"""The one line of an attach whose second token was not taken; the Mac app looks for it (`LocalService.tabsKept`)."""


def _bridge_offers(*, desktop: bool, cookies: bool, tabs: bool) -> list[str | None]:
    """What `hz ui attach` registers with the service, one attach each: the tokens on standard input, marked by kind."""

    def line() -> str:
        return sys.stdin.readline(_BRIDGE_TOKEN_LIMIT + 2).rstrip("\r\n")

    if desktop:
        token = line()
        # A second line `proven`: the app never sends the token over the port. An older hz reads only the first.
        return [f"proven:{token}" if token and line() == "proven" else token or None]
    # An hz from before one of these options refuses it as unknown, so the Mac app never takes the bridge there.
    marks = [mark for mark, given in ((_COOKIE_BRIDGE, cookies), (_APP_TABS, tabs)) if given]
    return [f"{mark}{token}" for mark in marks if (token := line())] or [None]


def attach_command(kernel: "_head_view.HeadKernel", err_console: Console) -> Callable[..., None]:
    """`hz ui attach`: what the desktop apps run at launch instead of starting a server of their own."""

    def attach(
        json_output: JsonOption = False,
        bridge_token_stdin: Annotated[
            bool,
            typer.Option(
                "--bridge-token-stdin",
                help="Read the desktop app's browser-bridge token from standard input and register it.",
            ),
        ] = False,
        cookie_bridge_token_stdin: Annotated[
            bool,
            typer.Option(
                "--cookie-bridge-token-stdin",
                help="Read the Mac app's bridge token from standard input and register it for the import of Chrome "
                "sign-ins alone; the desktop app keeps the built-in browser.",
            ),
        ] = False,
        tabs_bridge_token_stdin: Annotated[
            bool,
            typer.Option(
                "--tabs-bridge-token-stdin",
                help="Read one more token of the Mac app from standard input, on a line of its own after the other, "
                "and register it for the tabs of agents; a desktop app that has them keeps them.",
            ),
        ] = False,
    ) -> None:
        """Print a session link to this computer's one web service, installing or starting it first if needed.

        It never serves itself: no second server, no fallback. On failure it prints one reason and exits non-zero.
        When another program holds the browser bridge it still prints the link, with one line saying so.

        \f

        Raises:
            typer.Exit: With 1 when the service can't be installed, started or reached.
        """  # noqa: D301 - Typer ends the help at a real form feed
        offers = _bridge_offers(
            desktop=bridge_token_stdin, cookies=cookie_bridge_token_stdin, tabs=tabs_bridge_token_stdin
        )
        if not kernel.provides(PersistentWeb):
            err_console.print(message("Can't attach:", "the ui module is not loaded."))
            raise typer.Exit(1)
        web = kernel.resolve(PersistentWeb)
        if web.attach is None:
            err_console.print(message("Can't attach:", "this installation has no owned web service."))
            raise typer.Exit(1)
        url = ""
        for offer in offers:
            try:
                url = web.attach(kernel.settings.ui_port, offer)
            except (HeinzelError, OSError) as exc:
                if not isinstance(link := getattr(exc, "url", None), str):
                    err_console.print(message("Can't attach:", str(exc)))
                    raise typer.Exit(1) from None
                # Not fatal (a refused browser bridge): the workspace opens, one line says what is missing.
                said = _TABS_KEPT if (offer or "").startswith(_APP_TABS) else str(exc)
                err_console.print(said, highlight=False, markup=False, soft_wrap=True)
                url = link
        if json_output:
            typer.echo(json.dumps({"url": url}))
        else:
            typer.echo(url)

    return attach


def _ui_announcement(err_console: Console, *, browser: bool) -> Callable[[str], None]:
    def announce(url: str) -> None:
        # The URL belongs only to this explicit terminal request, never to service-manager logs.
        if not browser:
            typer.echo(url)
            return
        err_console.print(f"Heinzel runs at {url}", soft_wrap=True, highlight=False, markup=False)
        err_console.print("Press Ctrl-C to stop it.", highlight=False, markup=False)

    return announce


def _open_persistent(kernel: "_kernel_view.KernelView", *, browser: bool) -> bool:
    if not kernel.provides(PersistentWeb):
        return False
    url = kernel.resolve(PersistentWeb).open_local()
    if url is None:
        return False
    if browser:
        webbrowser.open(url)
    else:
        typer.echo(url)
        typer.echo("Open it within an hour. A device that opens it stays signed in.", err=True)
    return True


def _devices(kernel: "_kernel_view.KernelView", revoke: str | None, err_console: Console, *, yes: bool) -> None:
    """List the paired devices, or unpair one (or `all`); at a terminal it asks first unless `yes`.

    Raises:
        typer.Exit: With 1 when the list can't be read, or as `_unpair`.
    """
    from heinzel.heads import web  # noqa: PLC0415 - heavy import, only when it is asked for
    from heinzel.heads.cli._command import has_terminal  # noqa: PLC0415 - the CLI package imports this file

    if revoke is not None:
        access = web.device_access(web.devices_for_user(), web.tokens_for_user())
        _unpair(access, revoke, err_console, kernel, ask=has_terminal() and not yes)
        return
    try:
        listed = web.devices_for_user().listed()
    except HeinzelError as failed:  # "none" would tell whoever lost a phone that it is gone
        err_console.print(message("Not known:", str(failed)))
        raise typer.Exit(1) from failed
    if not listed:
        typer.echo("No devices are paired; opening the link `hz ui open` prints pairs the browser it opens in.")
        return
    for device in listed:
        typer.echo(
            f"{device.id}  {device.name}  paired {device.created:%Y-%m-%d}, last used {device.last_used:%Y-%m-%d}"
        )


LINKS_ENDED = "Every sign-in link made so far has ended too, opened or not."


def _unpair(
    access: "DeviceAccess", which: str, err_console: Console, kernel: "_kernel_view.KernelView", *, ask: bool
) -> None:
    """Unpair the device `which` (or `all`) with everything it holds; with `ask`, say what ends and ask first.

    Raises:
        typer.Exit: With 1 when no device has that id, or nothing could be removed.
    """
    try:
        _unpair_now(access, which, err_console, kernel, ask=ask)
    except HeinzelError as failed:
        err_console.print(message("Not done:", str(failed)))
        raise typer.Exit(1) from failed


def _unpair_now(
    access: "DeviceAccess", which: str, err_console: Console, kernel: "_kernel_view.KernelView", *, ask: bool
) -> None:
    plan = access.plan(which)
    if which == "all" and not plan.devices:
        access.remove(which)
        typer.echo(f"No devices are paired. {LINKS_ENDED}")
        return
    if not plan.devices:
        err_console.print(message("No such device:", f"{which}; `hz ui serve --devices` lists them"))
        raise typer.Exit(1)
    if ask:
        names = ", ".join(device.name for device in plan.devices)
        said = [f"Removing {names} signs it out at once and ends what it has open, its sign-in link and its pushes."]
        typer.echo("\n".join([*said, *plan.words()]))
        typer.confirm("Remove it?", abort=True)
    removed = access.remove(which)
    for device in removed.devices:
        typer.echo(f"Unpaired {device.id} ({device.name}); it needs a new link from `hz ui open` to open the app.")
        if kernel.provides(Places):  # where it was is forgotten with it (ADR 0251)
            kernel.resolve(Places).unpaired(f"device:{device.id}")
    if which == "all":
        typer.echo(LINKS_ENDED)
    if not ask:
        typer.echo("\n".join(removed.words()), nl=bool(removed.words()))
    if kernel.provides(Notifications):  # its pushes end with it (ADR 0176)
        unlinked = kernel.resolve(Notifications).device_unpaired(last=access.devices.nobody())
        if unlinked:
            typer.echo(
                f"Still getting push notices, not known to which paired device they belong: {', '.join(unlinked)}. "
                "If it was this one, remove it: `hz system notify push` lists the ids for `push-unregister`."
            )


_MAX_MCP_TOKEN_LENGTH = 4096


def _add_mcp_check(serve: typer.Typer, footer: str | None, err_console: Console) -> None:
    """Register a bounded authenticated observation of the ordinary loopback MCP head."""

    @serve.command(name="mcp-check", epilog=footer)
    def mcp_check(
        url: Annotated[str, typer.Option(help="Loopback HTTP MCP endpoint, including /mcp.")],
        token_stdin: Annotated[
            bool,
            typer.Option(
                "--token-stdin",
                help="Read the bearer from standard input; the network timeout starts after input arrives.",
            ),
        ] = False,
    ) -> None:
        """Authenticate and initialize a loopback MCP endpoint; this does not prove worker ownership.

        Input waits for a line or EOF; the network check then has a ten-second limit.

        \f

        Raises:
            typer.Exit: If the token, endpoint or MCP initialization is unavailable.
        """  # noqa: D301 - Typer ends the help at a real form feed
        if not token_stdin or sys.stdin.isatty():
            err_console.print(message("Can't check:", "Provide the token on standard input with --token-stdin."))
            raise typer.Exit(2)
        token = sys.stdin.readline(_MAX_MCP_TOKEN_LENGTH + 1).rstrip("\r\n")
        if len(token) > _MAX_MCP_TOKEN_LENGTH:
            err_console.print(message("Can't check:", "The token is invalid."))
            raise typer.Exit(1)
        from heinzel.heads.mcp._http_check import check_http  # noqa: PLC0415 - imported only for this command

        try:
            count = check_http(url, token)
        except HeinzelError:
            err_console.print(message("Can't check:", "The MCP endpoint could not be authenticated and initialized."))
            raise typer.Exit(1) from None
        typer.echo(json.dumps({"mcp_readiness": "initialized", "tools": count, "worker_ownership": "unverified"}))


class McpState(TypedDict):
    """What `mcp-start`, `mcp-stop` and `mcp-status` report."""

    enabled: bool
    url: str
    shared_urls: list[str]
    serving: bool


def _mcp_state(kernel: "_head_view.HeadKernel") -> McpState:
    """The `[hz] mcp_http` switch as the files hold it now, where it is served, and whether the web app answers."""
    settings = kernel.config.reread().settings(Settings, KERNEL_SECTION)
    url = f"http://127.0.0.1:{settings.ui_port}/mcp"
    shared = sorted(f"{origin}/mcp" for origin in settings.ui_allowed_origins)
    return {
        "enabled": settings.mcp_http,
        "url": url,
        "shared_urls": shared,
        "serving": _mcp_serving(settings.ui_port) if settings.mcp_http else False,
    }


def _mcp_serving(port: int) -> bool:
    """Whether the web app answers `/mcp` (401 without a token) on its port; False when it isn't running or it's off."""
    import http.client  # noqa: PLC0415 - only for this check

    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", "/mcp")
        return connection.getresponse().status in {http.client.UNAUTHORIZED, http.client.BAD_REQUEST}
    except OSError:
        return False
    finally:
        connection.close()


def _print_mcp_state(state: McpState, *, json_output: bool) -> None:
    """The switch, as JSON or as lines saying what to do next."""
    if json_output:
        typer.echo(json.dumps(state))
        return
    if not state["enabled"]:
        typer.echo("MCP for other agents is off. `hz system serve mcp-start` turns it on (or Settings, MCP).")
        return
    if state["serving"]:
        typer.echo(f"MCP for other agents is on at {state['url']}")
    else:
        typer.echo(f"MCP for other agents is on, and `hz ui serve` serves it at {state['url']} once it runs.")
    for url in state["shared_urls"]:
        typer.echo(f"Shared: {url}")
    typer.echo("Every agent needs a token: `hz system serve mcp-token create --actor NAME`.")


def _add_mcp_switch(
    serve: typer.Typer, footer: str | None, kernel: "_head_view.HeadKernel", err_console: Console
) -> None:
    """Register `mcp-start`, `mcp-stop` and `mcp-status`: the one setting that serves MCP at `/mcp` on the web app."""

    def change(*, on: bool, json_output: bool) -> None:
        try:
            kernel.resolve(ConfigEditor).write("hz.mcp_http", on)
        except HeinzelError as exc:
            err_console.print(message("Can't change it:", str(exc)))
            raise typer.Exit(1) from None
        state = _mcp_state(kernel)
        if state["enabled"] is not on:
            err_console.print(message("Not in effect:", "the environment (HZ_MCP_HTTP) overrides the configuration."))
            raise typer.Exit(1)
        _print_mcp_state(state, json_output=json_output)

    @serve.command(name="mcp-start", epilog=footer)
    def mcp_start(json_output: JsonOption = False) -> None:
        """Serve MCP to other agents at /mcp on the web app's address; the running web app follows at once.

        It sets `[hz] mcp_http`, the switch Settings, MCP shows too. Nothing else has to run beyond `hz ui serve`.
        """
        change(on=True, json_output=json_output)

    @serve.command(name="mcp-stop", epilog=footer)
    def mcp_stop(json_output: JsonOption = False) -> None:
        """Stop serving MCP at /mcp; open agent sessions end, the tokens stay."""
        change(on=False, json_output=json_output)

    @serve.command(name="mcp-status", epilog=footer)
    def mcp_status(json_output: JsonOption = False) -> None:
        """Say whether MCP is on, where it is served and whether the web app answers it."""
        _print_mcp_state(_mcp_state(kernel), json_output=json_output)


class TokenScope(StrEnum):
    """What an MCP token may do."""

    READ = "read"
    WRITE = "write"


def _refused_or_served(serving: Callable[[], None], err_console: Console) -> None:
    """Serve until stopped, or name why serving was refused (no token, a shared interface without --expose).

    Raises:
        typer.Exit: With 1 when serving is refused.
    """
    try:
        serving()
    except HeinzelError as exc:
        err_console.print(message("Can't serve:", str(exc)))
        raise typer.Exit(1) from None


def _mcp_token_group(group_cls: type[TyperGroup], footer: str | None, err_console: Console) -> typer.Typer:
    """`hz system serve mcp-token`: the agents' tokens for MCP over HTTP; never an MCP tool or REST endpoint."""
    group = typer.Typer(
        name="mcp-token",
        help="Make, list and revoke the tokens agents send to `hz system serve mcp --transport streamable-http`.",
        epilog=footer,
        cls=group_cls,
        no_args_is_help=True,
    )

    @group.command(epilog=footer)
    def create(
        actor: Annotated[str, typer.Option(help="Which agent it is for, e.g. codex-desktop; logged with each call.")],
        scope: Annotated[
            TokenScope, typer.Option(help="read: read-only tools only; write: every tool the head serves.")
        ] = TokenScope.READ,
        expires: Annotated[
            str, typer.Option(help="How long it works, e.g. 30d.", parser=_duration, metavar="DURATION")
        ] = "90d",
        json_output: JsonOption = False,
    ) -> None:
        """Make a token for one agent and print it once; only its SHA-256 is kept.

        \f

        Raises:
            typer.Exit: With 1 when the actor name is invalid or too many tokens exist.
        """  # noqa: D301 - Typer ends the help at a real form feed
        try:
            record, token = _tokens().create(actor, scope.value, parse_duration(expires), made_on="cli")
        except HeinzelError as exc:
            err_console.print(message("Can't make the token:", str(exc)))
            raise typer.Exit(1) from None
        if json_output:
            typer.echo(json.dumps({**_public(record), "token": token}))
            return
        err_console.print(
            message(
                f"Token {record.id} for {record.actor} ({record.scope}), until {record.expires:%Y-%m-%d}:",
                "shown this once; send it as `Authorization: Bearer <token>`.",
            )
        )
        typer.echo(token)

    @group.command(name="list", epilog=footer)
    def list_tokens(json_output: JsonOption = False) -> None:
        """List the tokens: id, actor, scope, expiry and last use; never the tokens themselves."""
        _print_tokens(_tokens().tokens(), json_output=json_output)

    @group.command(epilog=footer)
    def revoke(
        which: Annotated[str, typer.Argument(help="A token id from `list`, or `all`.")],
        json_output: JsonOption = False,
    ) -> None:
        """Revoke a token (or `all`); the agent's next request is refused.

        \f

        Raises:
            typer.Exit: With 1 when no token has that id, or the list can't be read now.
        """  # noqa: D301 - Typer ends the help at a real form feed
        try:
            gone = _tokens().revoke(which)
        except HeinzelError as exc:
            err_console.print(message("Not revoked:", str(exc)))
            raise typer.Exit(1) from None
        if not gone:
            err_console.print(message("No such token:", f"{which}; `hz system serve mcp-token list` lists them"))
            raise typer.Exit(1)
        _print_revoked(gone, json_output=json_output)

    return group


JsonOption = Annotated[bool, typer.Option("--json", help="Print JSON.")]


def _public(record: "McpToken") -> dict[str, object]:
    """A token's record as JSON without its digest."""
    return record.model_dump(mode="json", exclude={"sha256"})


def _print_tokens(records: "list[McpToken]", *, json_output: bool) -> None:
    """`mcp-token list`: one line per token, or a JSON list; never a token or its digest."""
    if json_output:
        typer.echo(json.dumps([_public(record) for record in records]))
        return
    if not records:
        typer.echo("No MCP tokens; `hz system serve mcp-token create --actor NAME` makes one.")
        return
    for record in records:
        used = "never" if record.last_used is None else f"{record.last_used:%Y-%m-%d}"
        typer.echo(f"{record.id}  {record.actor}  {record.scope}  expires {record.expires:%Y-%m-%d}, last used {used}")


def _print_revoked(gone: "list[McpToken]", *, json_output: bool) -> None:
    """`mcp-token revoke`: what was revoked, as lines or JSON."""
    if json_output:
        typer.echo(json.dumps({"revoked": [_public(record) for record in gone]}))
        return
    for record in gone:
        typer.echo(f"Revoked {record.id} ({record.actor}).")


def _tokens() -> "McpTokens":
    from heinzel.modules.system.client import tokens_for_user  # noqa: PLC0415 - only when managing tokens

    return tokens_for_user()


def _duration(value: str) -> str:
    try:
        parse_duration(value)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    return value


def _serve_api(host: str, port: int, private: bool, credential_file: Path | None, err_console: Console) -> None:
    from heinzel.heads import api as head  # noqa: PLC0415 - heavy import, only when serving

    if not private and credential_file is not None:
        err_console.print(message("Can't serve:", "--credential-file requires --private."))
        raise typer.Exit(2)
    if private:
        with service_log():
            head.serve(host, port, private=True, credential_file=credential_file, announce=err_console.print)
    else:
        with service_log():
            _refused_or_served(lambda: head.serve(host, port), err_console)
