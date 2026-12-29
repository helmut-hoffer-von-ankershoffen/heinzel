"""Moved head entry points still resolve their historical facade hooks at call time (refactor K6, K7)."""

import contextlib
import gc
import inspect
import os
import runpy
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel.heads import api, cli
from heinzel.heads.api import _serve as api_serve
from heinzel.heads.cli import _main as cli_main
from heinzel.kernel import Config

pytestmark = pytest.mark.unit


class _Kernel:
    """Just enough of a booted kernel for the serve paths: settings and a recording resolver."""

    def __init__(self, directory: Path) -> None:
        self.config = Config.empty()
        self.settings = SimpleNamespace(
            api_allowed_hosts=("fixture.host",), state_dir=directory / "state", activity_sampling=False
        )
        self.resolved: list[object] = []
        self._user = SimpleNamespace(owner=lambda: "owner", directory=directory / "identity")

    def resolve(self, key: object) -> object:
        self.resolved.append(key)
        return self._user

    def children(self, parent: object) -> list[object]:
        del parent
        return []


def test_facades_keep_their_entry_signatures():
    assert inspect.signature(api.serve) == inspect.signature(api_serve.serve)
    assert api.serve.__module__ == "heinzel.heads.api"
    assert cli.main.__module__ == "heinzel.heads.cli"
    assert inspect.signature(cli.main) == inspect.signature(cli_main.main)


def test_public_api_serve_resolves_boot_build_and_uvicorn_per_call(monkeypatch, tmp_path):
    kernel = _Kernel(tmp_path)
    kernel.settings.api_allowed_hosts = ("localhost",)  # a public server answers loopback names only (bfd7)
    built, ran = [], []
    monkeypatch.setattr(api, "boot", lambda: kernel)
    monkeypatch.setattr(api, "build", lambda actual, **kwargs: built.append((actual, kwargs)) or "app")
    monkeypatch.setattr("uvicorn.run", lambda app, **kwargs: ran.append((app, kwargs)))
    api.serve("127.0.0.2", 8123)
    assert built == [(kernel, {"port": 8123, "allowed_hosts": ("localhost",)})]
    assert ran == [("app", {"host": "127.0.0.2", "port": 8123})]


def test_private_api_serve_resolves_bearer_and_current_user_per_call(monkeypatch, tmp_path):
    kernel = _Kernel(tmp_path)
    issued, written, built, announced = [], [], [], []
    user_key = object()

    class Bearer:
        credential_id = "fixture-id"
        expires_at = datetime(2030, 1, 1, tzinfo=UTC)

        @classmethod
        def issue(cls, owner, audience):
            issued.append((owner, audience))
            return cls()

        def write(self, destination):
            written.append(destination)

    monkeypatch.setattr(api, "boot", lambda: kernel)
    monkeypatch.setattr(api, "ApiBearer", Bearer)
    monkeypatch.setattr(api, "CurrentUser", user_key)
    monkeypatch.setattr(api, "build", lambda actual, **kwargs: built.append(kwargs) or "private-app")
    monkeypatch.setattr("uvicorn.run", lambda app, **kwargs: None)
    api.serve(private=True, announce=announced.append)
    assert kernel.resolved == [user_key, user_key]
    assert issued[0][0] == "owner"
    assert issued[0][1].startswith("hz-private-api:")
    assert written == [tmp_path / "api" / "fixture-id.json"]
    assert isinstance(built[0]["credentials"], Bearer)
    assert built[0]["audience"] == issued[0][1]
    assert announced == [f"Private API credential saved to {written[0]}; expires 2030-01-01T00:00:00+00:00"]


def _argv(monkeypatch, *argv, tty=False):
    terminal = SimpleNamespace(isatty=lambda: tty)
    exits = []

    def leave(code):
        exits.append(code)
        raise SystemExit(code)

    fake = SimpleNamespace(argv=["hz", *argv], stdout=terminal, stdin=terminal, exit=leave)
    monkeypatch.setattr(cli, "sys", fake)
    return exits


def test_cli_main_reports_configuration_errors_through_facade_hooks(monkeypatch):
    exits = _argv(monkeypatch, "system", "doctor")
    printed = []

    def broken():
        message = "fixture config"
        raise cli.HeinzelError(message)

    monkeypatch.setattr(cli, "boot", broken)
    monkeypatch.setattr(cli, "err_console", SimpleNamespace(print=lambda text, **_: printed.append(text)))
    monkeypatch.setattr(cli, "message", lambda title, text: f"{title}|{text}")
    monkeypatch.setattr(cli, "EX_CONFIG", 99)
    with pytest.raises(SystemExit):
        cli.main()
    assert exits == [99]
    assert printed[0] == "Configuration error:|fixture config"


def test_cli_main_interactive_start_uses_banner_show_console_and_build(monkeypatch):
    _argv(monkeypatch, tty=True)
    kernel = _Kernel(Path("/nonexistent"))
    seen = []
    console = object()
    monkeypatch.setattr(cli, "boot", lambda: kernel)
    monkeypatch.setattr(cli, "start_check", lambda actual: pytest.fail("interactive status stays offline"))
    monkeypatch.setattr(cli, "_banner", lambda actual: seen.append(("banner", actual)))
    monkeypatch.setattr(cli, "console", console)
    monkeypatch.setattr(cli, "show", lambda actual, output: seen.append(("show", actual, output)))
    monkeypatch.setattr(
        cli, "build", lambda actual, **kwargs: lambda **call: seen.append(("build", actual, kwargs, call))
    )
    cli.main()
    assert seen == [
        ("banner", kernel),
        ("show", kernel, console),
        ("build", kernel, {}, {"args": ["--help"], "standalone_mode": False}),
    ]


def test_cli_main_dispatch_waits_for_the_patched_update_check(monkeypatch):
    _argv(monkeypatch, "system", "doctor")
    kernel = _Kernel(Path("/nonexistent"))
    seen = []
    monkeypatch.setattr(cli, "boot", lambda: kernel)
    monkeypatch.setattr(cli, "start_check", lambda actual: SimpleNamespace(wait=lambda: seen.append("waited")))
    monkeypatch.setattr(cli, "_banner", lambda actual: pytest.fail("only a bare run shows the banner"))
    monkeypatch.setattr(cli, "build", lambda actual, **kwargs: lambda: seen.append(("ran", kwargs)))
    cli.main(loaded=lambda: seen.append("loaded"))
    assert seen == ["loaded", ("ran", {}), "waited"]


def test_the_program_sets_aside_what_the_start_loaded(monkeypatch):
    """Not `cli.main` itself: tests call that, and would never give their memory back."""
    asked = []
    monkeypatch.setattr(cli, "main", lambda **options: asked.append(options))
    runpy.run_module("heinzel", run_name="__main__")
    assert asked == [{"loaded": gc.freeze}]


def test_cli_main_uninstall_parses_before_boot(monkeypatch):
    exits = _argv(monkeypatch, "system", "uninstall", "--fixture")
    from heinzel.heads.cli import _uninstall

    monkeypatch.setattr(cli, "boot", lambda: pytest.fail("maintenance parses before discovery"))
    monkeypatch.setattr(_uninstall, "main", lambda arguments: 7 if arguments == ["--fixture"] else 1)
    with pytest.raises(SystemExit):
        cli.main()
    assert exits == [7]
    assert cli.sys is not sys


# K7a: MCP bearer check and schedule approval


def test_mcp_verifier_resolves_the_patched_token_verifier(monkeypatch):
    from heinzel.heads import mcp

    class Verifier:
        def __init__(self, tokens):
            self.tokens = tokens

    monkeypatch.setattr(mcp, "TokenVerifier", Verifier)
    assert mcp.verifier_for("stdio", None) is None
    made = mcp.verifier_for("streamable-http", "tokens")
    assert isinstance(made, Verifier)
    assert made.tokens == "tokens"


def test_mcp_token_refusal_uses_the_patched_audit_hooks(monkeypatch):
    import anyio

    from heinzel.heads import mcp

    logged = []
    monkeypatch.setattr(mcp, "audit", "fixture-audit")
    monkeypatch.setattr(mcp, "log_event", lambda logger, event, **fields: logged.append((logger, event, fields)))
    assert anyio.run(mcp.TokenVerifier(None).verify_token, "hzmcp_fixture") is None
    assert logged == [("fixture-audit", "mcp.http.auth", {"level": 30, "outcome": "refused", "reason": "no-tokens"})]


def test_mcp_token_acceptance_uses_the_patched_scopes_and_access_type(monkeypatch):
    import anyio

    from heinzel.heads import mcp

    record = SimpleNamespace(id="t1", actor="agent", scope="read", expires=datetime(2030, 1, 1, tzinfo=UTC))
    tokens = SimpleNamespace(verify=lambda token: (record, None))
    monkeypatch.setattr(mcp, "SCOPES", {"read": ("fixture-scope",)})
    monkeypatch.setattr(mcp, "AccessToken", lambda **fields: fields)
    access = anyio.run(mcp.TokenVerifier(tokens).verify_token, "secret")
    assert access["scopes"] == ["fixture-scope"]
    assert access["client_id"] == "t1"


def _schedule_item():
    return SimpleNamespace(
        record=SimpleNamespace(qualname="heinzel"), operation=SimpleNamespace(name="schedule-control")
    )


def test_mcp_schedule_authorization_calls_the_patched_terminal_challenge(monkeypatch):
    from heinzel.heads import mcp

    reviewed = []
    key = object()

    class Issuer:
        def applied(self, *args):
            return False

        def review(self, *args):
            return {"state": "paused"}

        def issue(self, qualname, operation, arguments, reason):
            return f"proof:{reason}"

    kernel = SimpleNamespace(resolve=lambda wanted: Issuer() if wanted is key else pytest.fail("wrong key"))
    monkeypatch.setattr(mcp, "ApprovalIssuer", key)
    monkeypatch.setattr(mcp, "_confirm_schedule_on_tty", reviewed.append)
    arguments = {"action": "activate", "session_id": "s1"}
    assert mcp._is_schedule_approval(_schedule_item(), arguments)
    result = mcp._authorize_mcp_schedule(kernel, _schedule_item(), arguments, local=True)
    assert result["approval_proof"] == "proof:human-mcp-terminal-confirmation"
    assert reviewed == [
        {"requested_control": {"session_id": "s1", "action": "activate"}, "current_schedule": {"state": "paused"}}
    ]
    with pytest.raises(mcp.HeinzelError, match="trusted local stdio"):
        mcp._authorize_mcp_schedule(kernel, _schedule_item(), arguments, local=False)


def test_mcp_terminal_challenge_resolves_its_helpers_and_timeout_per_call(monkeypatch):
    from heinzel.heads import mcp

    read_end, write_end = os.pipe()
    os.close(write_end)
    seen = []
    monkeypatch.setattr(mcp.os, "open", lambda *args, **kwargs: read_end)
    monkeypatch.setattr(mcp, "_SCHEDULE_APPROVAL_TIMEOUT_SECONDS", 5)
    monkeypatch.setattr(mcp, "_require_controlling_tty", lambda descriptor: seen.append(("tty", descriptor)))
    monkeypatch.setattr(mcp, "_write_tty_text", lambda descriptor, text, deadline: seen.append("prompt") or True)
    monkeypatch.setattr(mcp, "_read_tty_challenge", lambda descriptor, challenge, deadline: seen.append("read") or True)
    mcp._confirm_schedule_on_tty({"action": "activate"})
    assert seen == [("tty", read_end), "prompt", "read"]
    assert mcp._SCHEDULE_APPROVAL_LOCK.acquire(blocking=False)
    mcp._SCHEDULE_APPROVAL_LOCK.release()
    monkeypatch.setattr(mcp, "_read_tty_challenge", lambda descriptor, challenge, deadline: False)
    read_end, write_end = os.pipe()
    os.close(write_end)
    with pytest.raises(mcp.HeinzelError, match="was not confirmed"):
        mcp._confirm_schedule_on_tty({"action": "activate"})


def test_mcp_challenge_reader_honours_the_patched_input_limit(monkeypatch):
    import time

    from heinzel.heads import mcp

    read_end, write_end = os.pipe()
    try:
        os.write(write_end, b"approve schedule abcdef\n")
        monkeypatch.setattr(mcp, "_SCHEDULE_APPROVAL_INPUT_LIMIT", 4)
        assert not mcp._read_tty_challenge(read_end, "approve schedule abcdef", time.monotonic() + 5)
    finally:
        os.close(read_end)
        os.close(write_end)


def test_moved_mcp_hooks_keep_their_published_identity():
    import pickle

    from heinzel.heads import mcp

    for value in (mcp._confirm_schedule_on_tty, mcp.TokenVerifier):
        assert value.__module__ == "heinzel.heads.mcp"
        assert pickle.loads(pickle.dumps(value)) is value  # noqa: S301 - locally serialized


# K7b: MCP tools and transport


def _tool_item(*, read_only=True, qualname="fixture"):
    def operation():
        """Fixture operation."""

    return SimpleNamespace(
        name="fixture_tool",
        returns=str,
        parameters=[],
        record=SimpleNamespace(qualname=qualname),
        operation=SimpleNamespace(name="fixture", read_only=read_only, func=operation),
    )


class _ToolKernel:
    def __init__(self):
        from contextlib import nullcontext

        self.invoked = []
        self.user = SimpleNamespace(local=lambda via: nullcontext(), using=lambda value: nullcontext())

    def resolve(self, key):
        return self.user

    def invoke(self, operation, **arguments):
        self.invoked.append(arguments)
        return "ran"


def test_mcp_local_tool_resolves_every_runner_hook_per_call(monkeypatch):
    from contextlib import nullcontext

    from heinzel.heads import mcp

    kernel, item, seen = _ToolKernel(), _tool_item(), []
    monkeypatch.setattr(mcp, "_returns", lambda actual: seen.append("returns") or int)
    monkeypatch.setattr(mcp, "_signed", lambda run, actual, returns: seen.append(("signed", returns)) or run)
    run = mcp.tool(kernel, item)
    monkeypatch.setattr(mcp, "Caller", lambda kind, via: f"{kind}/{via}")
    monkeypatch.setattr(mcp, "calling", lambda caller: seen.append(("calling", caller)) or nullcontext())
    monkeypatch.setattr(mcp, "_browser_actor", lambda actual, actor: seen.append(("actor", actor)) or nullcontext())
    monkeypatch.setattr(mcp, "mark_authenticated_presence", lambda actual, qualname: seen.append("presence"))
    monkeypatch.setattr(mcp, "_is_schedule_approval", lambda actual, arguments: True)
    monkeypatch.setattr(mcp, "_authorize_mcp_schedule", lambda k, i, arguments, local: arguments | {"proof": local})
    monkeypatch.setattr(
        mcp, "_run_for_agent", lambda k, i, arguments, caller, challenged: (arguments, caller, challenged)
    )
    monkeypatch.setattr(mcp, "_content", lambda result: ("content", result))
    assert run(value=1) == ("content", ({"value": 1, "proof": True}, "local-agent/mcp-stdio", True))
    assert seen == [
        "returns",
        ("signed", int),
        ("calling", "local-agent/mcp-stdio"),
        ("actor", "local"),
        "presence",
    ]
    monkeypatch.setattr(mcp, "_run_for_agent", lambda *args, **kwargs: (_ for _ in ()).throw(mcp.HeinzelError("no")))
    monkeypatch.setattr(mcp, "ToolError", type("FixtureToolError", (Exception,), {}))
    with pytest.raises(mcp.ToolError, match="no"):
        run(value=1)


def test_mcp_remote_tool_resolves_the_http_call_hook(monkeypatch):
    from heinzel.heads import mcp

    kernel, item = _ToolKernel(), _tool_item()
    run = mcp.tool(kernel, item, local=False)
    monkeypatch.setattr(mcp, "_authorized_http_call", lambda k, i, arguments: ("http", arguments))
    assert run(value=2) == ("http", {"value": 2})


def test_mcp_http_call_resolves_token_audit_and_runner_hooks(monkeypatch):
    from contextlib import nullcontext

    from heinzel.heads import mcp

    kernel, item, seen = _ToolKernel(), _tool_item(read_only=False), []
    access = SimpleNamespace(subject="agent", client_id="t1", scopes=["fixture-write"])
    monkeypatch.setattr(mcp, "get_access_token", lambda: access)
    monkeypatch.setattr(mcp, "WRITE", "fixture-write")
    monkeypatch.setattr(
        mcp, "step", lambda logger, event, **fields: seen.append((event, fields["scope"])) or nullcontext()
    )
    monkeypatch.setattr(mcp, "_browser_actor", lambda actual, actor: seen.append(actor) or nullcontext())
    monkeypatch.setattr(mcp, "mark_authenticated_presence", lambda actual, qualname: None)
    monkeypatch.setattr(mcp, "_run_for_agent", lambda k, i, arguments, caller: ("ran", caller.kind))
    monkeypatch.setattr(mcp, "_content", lambda result: result)
    assert mcp._authorized_http_call(kernel, item, {}) == ("ran", "token")
    assert seen == [("mcp.http.call", "write"), "token:agent"]
    monkeypatch.setattr(mcp, "get_access_token", lambda: None)
    with pytest.raises(mcp.ToolError, match="needs a bearer token"):
        mcp._authorized_http_call(kernel, item, {})


def test_mcp_agent_runner_resolves_invoke_write_policy_and_relay(monkeypatch):
    from heinzel.heads import mcp

    kernel, seen = _ToolKernel(), []
    monkeypatch.setattr(mcp, "agent_write", lambda k, i, arguments, caller: seen.append("policy") or "allow")
    monkeypatch.setattr(mcp, "note_write", lambda *args, policy, outcome, **kwargs: seen.append((policy, outcome)))
    monkeypatch.setattr(mcp, "_invoke", lambda k, i, arguments: "invoked")
    assert mcp._run_for_agent(kernel, _tool_item(read_only=False), {}, "caller") == "invoked"
    assert seen == ["policy", ("allow", "ran")]
    monkeypatch.setattr(mcp, "_relayed_browser_call", lambda k, i, arguments: "relayed")
    assert mcp._tools.invoke(kernel, _tool_item(), {}) == "relayed"
    monkeypatch.setattr(mcp, "_relayed_browser_call", lambda k, i, arguments: None)
    assert mcp._tools.invoke(kernel, _tool_item(), {"x": 1}) == "ran"
    assert kernel.invoked == [{"x": 1}]


def test_mcp_browser_relay_resolves_the_relay_hook(monkeypatch):
    from heinzel.heads import mcp

    kernel = _ToolKernel()
    kernel.user = SimpleNamespace(available=False)
    kernel.settings = SimpleNamespace(state_dir=Path("/nonexistent"))
    monkeypatch.setattr(mcp, "BROWSER_MODULE", "fixture")
    monkeypatch.setattr(mcp, "relay", lambda state, kind, token, name, arguments: {"result": "relayed"})
    assert mcp._relayed_browser_call(kernel, _tool_item(), {}) == "relayed"


def test_mcp_chat_tool_resolves_content_and_signature_hooks(monkeypatch):
    from heinzel.heads import mcp

    seen = []
    chat_item = SimpleNamespace(kind="read", item=_tool_item(), call=lambda arguments: ("called", arguments))
    monkeypatch.setattr(mcp, "_signed", lambda run, actual, returns: seen.append(returns) or run)
    run = mcp.chat_tool(chat_item)
    monkeypatch.setattr(mcp, "_content", lambda result: ("content", result))
    assert run(a=1) == ("content", ("called", {"a": 1}))
    assert seen == [str]


def test_mcp_serve_resolves_boot_build_and_http_server(monkeypatch, tmp_path):
    from heinzel.heads import mcp

    kernel, ran = SimpleNamespace(settings=SimpleNamespace(state_dir=tmp_path, activity_sampling=False)), []
    monkeypatch.setattr(mcp, "boot", lambda: kernel)
    monkeypatch.setattr(
        mcp,
        "build",
        lambda actual, transport, **kwargs: SimpleNamespace(
            run=lambda how: ran.append((how, actual is kernel, kwargs))
        ),
    )
    mcp.serve(chat="s1", chat_tools="all")
    assert ran == [("stdio", True, {"chat": "s1", "chat_tools": "all"})]
    server = SimpleNamespace(run=lambda how, **kwargs: ran.append((how, kwargs)))
    monkeypatch.setattr(
        mcp, "http_server", lambda actual, host, **kwargs: (server, f"security:{host}:{actual is kernel}:{kwargs}")
    )
    mcp.serve("streamable-http", "127.0.0.1", 9999, allowed_hosts=("h",))
    assert ran[1] == (
        "streamable-http",
        {
            "host": "127.0.0.1",
            "port": 9999,
            "transport_security": "security:127.0.0.1:True:{'expose': False, 'allowed_hosts': ('h',), 'tokens': None}",
        },
    )
    with pytest.raises(mcp.HeinzelError, match="stdio only"):
        mcp.serve("streamable-http", chat="s1")


def test_mcp_http_server_resolves_reachability_tokens_security_and_build(monkeypatch):
    from heinzel.heads import mcp

    seen = []
    tokens = SimpleNamespace(active=lambda: True)
    monkeypatch.setattr(mcp, "require_reachable_only_as_asked", lambda host, **kwargs: seen.append(("reach", host)))
    monkeypatch.setattr(mcp, "tokens_for_user", lambda: tokens)
    monkeypatch.setattr(mcp, "http_security", lambda settings, hosts: ("security", hosts))
    monkeypatch.setattr(mcp, "build", lambda kernel, transport, tokens: ("server", transport, tokens))
    assert mcp.http_server("kernel", "127.0.0.1", allowed_hosts=("h",)) == (
        ("server", "streamable-http", tokens),
        ("security", ("h",)),
    )
    assert seen == [("reach", "127.0.0.1")]
    monkeypatch.setattr(mcp, "tokens_for_user", lambda: SimpleNamespace(active=lambda: False))
    with pytest.raises(mcp.HeinzelError, match="needs a token"):
        mcp.http_server("kernel", "127.0.0.1")


# K7d: web factory and response policy


def test_web_api_app_resolves_rest_build_and_route_hooks(monkeypatch):
    from heinzel.heads import web

    seen = []
    app = SimpleNamespace(state=SimpleNamespace())

    class SignIn:
        def __init__(self, kernel, port):
            seen.append(("sign-in", port))

        def add_start(self, actual):
            seen.append("start")

    monkeypatch.setattr(web.api, "build", lambda kernel, **kwargs: seen.append(("build", kwargs["head"])) or app)
    monkeypatch.setattr(web, "HEAD", "fixture-head")
    monkeypatch.setattr(web, "add_lifecycle", lambda actual, kernel, restart: seen.append(("lifecycle", restart)))
    monkeypatch.setattr(web, "add_workspace_version", lambda actual, kernel: seen.append("version"))
    monkeypatch.setattr(web, "ChatGptSignIn", SignIn)
    assert web.api_app("kernel", port=8123, token="t", restart="restart") is app
    assert seen == [("build", "fixture-head"), ("lifecycle", "restart"), "version", ("sign-in", 8123), "start"]
    assert isinstance(app.state.chatgpt_sign_in, SignIn)


def test_web_views_resolve_view_lets_per_request(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from heinzel.heads import web

    view = SimpleNamespace(name="v", fingerprint="f1")
    declaration = SimpleNamespace(name="v", prepared=lambda: view)
    kernel = SimpleNamespace(
        lets=lambda kind: [(SimpleNamespace(qualname="owner"), declaration)] if kind == "L" else []
    )
    app = FastAPI()
    web.add_views(app, kernel)
    client = TestClient(app)
    assert client.get("/plugin-assets/owner/f1/a.js").status_code == 404
    monkeypatch.setattr(web, "ViewLet", "L")
    monkeypatch.setattr(web, "read_view_asset", lambda actual, asset: b"export {}")
    answer = client.get("/plugin-assets/owner/f1/a.js")
    assert answer.status_code == 200
    assert answer.headers["content-type"].startswith("text/javascript")


def test_web_page_csp_resolves_policy_and_sound_hooks(monkeypatch):
    from heinzel.heads import web

    class Sound:
        def stream_provider(self):
            return "fixture"

    kernel = SimpleNamespace(
        provides=lambda key: key == "S", resolve=lambda key: Sound(), resolve_builtin_service=lambda *args: 1 / 0
    )
    monkeypatch.setattr(web, "CSP", "default-src 'none'")
    monkeypatch.setattr(web, "SoundAssets", "S")
    monkeypatch.setattr(
        web, "STREAM_PROVIDERS", {"fixture": SimpleNamespace(frame_origin="https://a", additional_frame_origins=[])}
    )
    assert web.page_csp(kernel) == "default-src 'none'; frame-src 'self' https://a; media-src 'self'"


def test_web_secure_resolves_header_policy_per_response(monkeypatch):
    from fastapi import Response

    from heinzel.heads import web

    monkeypatch.setattr(web, "SECURITY_HEADERS", {"X-Fixture": "1"})
    monkeypatch.setattr(web, "IMMUTABLE", "fixture-immutable")
    response = Response()
    web.secure(response, "/assets/app.js")
    assert response.headers["x-fixture"] == "1"
    assert response.headers["cache-control"] == "fixture-immutable"
    monkeypatch.setattr(web, "OK", 299)
    later = Response()
    web.secure(later, "/assets/app.js")
    assert "cache-control" not in later.headers


def test_web_build_resolves_the_moved_facade_hooks(make_kernel, monkeypatch):
    from heinzel.heads import web
    from heinzel.testing.transports import WebHarness

    seen = []
    api_app, add_views, secure = web.api_app, web.add_views, web.secure
    monkeypatch.setattr(web, "api_app", lambda *args, **kwargs: seen.append("api") or api_app(*args, **kwargs))
    monkeypatch.setattr(web, "add_views", lambda *args: seen.append("views") or add_views(*args))
    monkeypatch.setattr(web, "secure", lambda *args: seen.append("secure") or secure(*args))
    harness = WebHarness(make_kernel(), port=8000, token="session-token", static=None)
    assert seen == ["api", "views"]
    with harness.client() as client:
        client.get("/api/openapi.json", headers={"Authorization": "Bearer session-token"})
    assert "secure" in seen


# K7c: web serve and its listener and session helpers


def test_web_serve_resolves_every_lifecycle_hook_and_hands_over_on_restart(monkeypatch, tmp_path):
    import socket

    from heinzel.heads import web
    from heinzel.kernel import FoundMcpServers

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    seen, executed = [], []
    restart_hook = []

    class Updater:
        def start(self):
            seen.append("updater-start")

        def stop(self):
            seen.append("updater-stop")

        def holding(self, begins, _what):
            return begins

    app = SimpleNamespace(
        state=SimpleNamespace(lifecycle=SimpleNamespace(instance="i", version="v"), auto_update=Updater())
    )

    class Server:
        started = True
        should_exit = False

        def run(self, sockets):
            seen.append(("run", sockets == [listener]))
            restart_hook[0]()

    class Publication:
        def __init__(self, state, *args, check_schedule, new_url, **others):
            assert set(others) == {"register_bridge", "web_origins", "verbs"}
            seen.append(("publication", state.name, args[4](), new_url()))
            self.check_schedule = check_schedule  # read only when the control socket is asked

        def publish(self, announce, *, browser):
            seen.append(("publish", browser))

        def close(self):
            seen.append("publication-close")

    monkeypatch.setenv(web.RESUME, "7:")  # a handover whose socket can't be used
    monkeypatch.setenv(web.BROWSER_BRIDGE, f"{'d' * 43} {'c' * 43}")  # the desktop app's token and the Mac app's
    monkeypatch.setattr(web, "_session", lambda handed, port, waiting: (listener, "t" * 32, False))
    monkeypatch.setattr(
        web, "restart_when_settled", lambda restart, **kwargs: restart_hook.append(restart) or "restart-server"
    )
    monkeypatch.setattr(web, "build", lambda kernel, **kwargs: seen.append(("build", kwargs["restart"])) or app)
    monkeypatch.setattr(web, "stopping_server", lambda config, stopping: Server())
    monkeypatch.setattr(
        web, "ending_unused", lambda kernel, access, sessions: contextlib.nullcontext()
    )  # it looks every hour
    monkeypatch.setattr(web, "telling_widgets", lambda kernel: contextlib.nullcontext())  # it looks every minute
    monkeypatch.setattr(web, "session_url", lambda port, token, base: f"fixture-url:{base}")
    monkeypatch.setattr(
        web,
        "Config",
        SimpleNamespace(load=lambda home: SimpleNamespace(settings=lambda *a: SimpleNamespace(state_dir=tmp_path))),
    )
    monkeypatch.setattr(web, "WebPublication", Publication)
    # The restart deadline is a `threading.Timer`, which the patched `Thread` below would leave half built.
    deadlines: list[tuple] = []
    monkeypatch.setattr(web._serve, "restart_deadline", lambda *args: deadlines.append(args))
    monkeypatch.setattr(
        web.threading, "Thread", lambda target, **_: SimpleNamespace(start=target, join=lambda *_, **__: None)
    )
    monkeypatch.setattr(sys, "argv", ["hz", "ui", "serve"])
    servers = SimpleNamespace(
        share=lambda: seen.append("servers-share"),
        look_beside=lambda: seen.append("servers-look"),
        stop_all=lambda: seen.append("servers-stop"),
    )
    kernel = SimpleNamespace(
        settings=SimpleNamespace(state_dir=tmp_path, activity_sampling=False),
        provides=lambda port: port is FoundMcpServers,
        resolve=lambda _port: servers,
    )
    web.serve(kernel, static=None, base="b", execute=lambda *args: executed.append(args))
    assert seen == [
        ("build", "restart-server"),
        ("publication", "ui", "fixture-url:b", "fixture-url:b"),
        ("publish", True),
        "servers-share",
        "servers-look",
        "updater-start",
        ("run", True),
        "updater-stop",
        "publication-close",
        "servers-stop",  # before the next hz takes over, for it would not know them
    ]
    assert len(deadlines) == 1
    ((executable, command, environment),) = executed
    assert executable == sys.executable
    assert command == [sys.executable, "-m", "heinzel", "ui", "serve"]
    resume, bridge = web._serve.accept(environment[web.RESUME], None)
    listening, _, token = (resume or "").partition(":")
    assert token == "t" * 32
    assert bridge == "d" * 43, "the socket was not handed over, so the Mac app's token does not move to the new one"
    os.close(int(listening))


def test_web_serve_refuses_an_unbuilt_app_through_the_facade_error(monkeypatch, tmp_path):
    from heinzel.heads import web

    monkeypatch.setattr(web, "NOT_BUILT", "fixture not built")
    monkeypatch.setattr(web, "_session", lambda *args: pytest.fail("no port is bound for an unbuilt app"))
    with pytest.raises(web.HeinzelError, match="fixture not built"):
        web.serve(SimpleNamespace(), static=tmp_path)


def test_web_free_socket_and_session_resolve_their_helpers(monkeypatch):
    import socket

    from heinzel.heads import web

    probed = []
    monkeypatch.setattr(web, "_listener_on", lambda host, port: probed.append(port) or True)
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        port = taken.getsockname()[1]
    with web.free_socket("127.0.0.1", port) as sock:
        assert sock.getsockname()[1] == port
    assert probed == [port]
    made = []
    monkeypatch.setattr(web, "wait_for_port", lambda bind, port, waiting: made.append(port) or "fresh-socket")
    sock, token, resumed = web._session(None, 4242)
    assert (sock, resumed, made) == ("fresh-socket", False, [4242])
    assert web.TOKEN_PATTERN.match(token)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        duplicate = os.dup(listener.fileno())
        monkeypatch.setattr(web, "_listening_on_loopback", lambda actual: False)
        sock, _, resumed = web._session(f"{duplicate}:{'t' * 32}", 0)
        assert (sock, resumed) == ("fresh-socket", False)
        os.close(duplicate)


def test_web_session_url_resolves_the_host(monkeypatch):
    from heinzel.heads import web

    monkeypatch.setattr(web, "HOST", "fixture.host")
    assert web.session_url(1, "t") == "http://fixture.host:1/#token=t"
