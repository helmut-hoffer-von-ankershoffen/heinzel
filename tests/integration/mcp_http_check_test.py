"""The ordinary HTTP check proves MCP initialization without claiming process ownership."""

import importlib
import io
import json
import logging
import socket
import subprocess
import threading
import time

import anyio
import pytest
import uvicorn
from typer.testing import CliRunner

from heinzel import HeinzelError
from heinzel.heads import mcp
from heinzel.heads.cli import build
from heinzel.heads.mcp._http_check import _PROBE, check_http
from heinzel.kernel._logging import record_fields
from heinzel.modules.system.client._mcp_tokens import McpTokens
from heinzel.services.install._own_python import isolated
from tests.fixtures.local_http import LoopbackThreadingHTTPServer

pytestmark = pytest.mark.integration


@pytest.fixture
def endpoint(make_kernel, tmp_path):
    kernel = make_kernel(builtins=True)
    tokens = McpTokens(tmp_path / "tokens")
    _, token = tokens.create("fictional-check", "read")
    head, security = mcp.http_server(kernel, "127.0.0.1", tokens=tokens)
    app = head.streamable_http_app(transport_security=security)
    statuses = []

    async def observed_app(scope, receive, send):
        async def observe(message):
            await send(message)
            if message["type"] == "http.response.start":
                statuses.append(message["status"])

        await app(scope, receive, observe)

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(128)
    port = listener.getsockname()[1]
    runner = uvicorn.Server(uvicorn.Config(observed_app, log_level="critical", access_log=False))
    thread = threading.Thread(target=runner.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 5
    while not runner.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert runner.started
    try:
        yield kernel, f"http://127.0.0.1:{port}/mcp", token, statuses
    finally:
        runner.should_exit = True
        thread.join(5)
        listener.close()
        assert not thread.is_alive()


@pytest.fixture
def probe_exit_codes(monkeypatch):
    """Observe probe completion without retaining credentials or child output."""
    original_run = subprocess.run
    codes = []

    def tracked_run(*args, **kwargs):
        result = original_run(*args, **kwargs)
        command = args[0]
        if isinstance(command, (tuple, list)) and command[1:-1] == [*isolated(), _PROBE]:
            codes.append(result.returncode)
        return result

    monkeypatch.setattr(subprocess, "run", tracked_run)
    return codes


@pytest.mark.parametrize("valid", [True, False])
def test_check_initializes_and_lists_actual_authenticated_server(endpoint, caplog, valid, probe_exit_codes):
    _, url, token, statuses = endpoint
    caplog.set_level(logging.INFO, logger="heinzel.mcp.http.check")
    if valid:
        assert check_http(url, token) > 0
    else:
        with pytest.raises(HeinzelError, match="could not be authenticated"):
            check_http(url, "hzmcp_wrong")
    if valid:
        assert probe_exit_codes == [0]
    else:
        assert 401 in statuses
        assert probe_exit_codes == [1]  # A timeout or launch failure cannot masquerade as a rejection.
    events = [record_fields(record) for record in caplog.records if record.getMessage() == "mcp.http.check"]
    assert [(event["phase"], event.get("outcome")) for event in events] == [
        ("start", None),
        ("end", "ok" if valid else "error"),
    ]
    assert token not in str(events)
    assert "hzmcp_wrong" not in str(events)


def test_probe_initializes_the_actual_server_without_relating_diagnostics(endpoint, monkeypatch, capsys):
    # Importing the child module disables logging inside its dedicated process. Keep that
    # process-only side effect out of the shared pytest process while testing its protocol.
    monkeypatch.setattr(logging, "disable", lambda *_: None)
    probe = importlib.import_module("heinzel.heads.mcp._http_probe")
    _, url, token, statuses = endpoint
    assert anyio.run(probe._observe, url, token) > 0
    monkeypatch.setattr(probe.sys, "argv", ["probe", url])
    monkeypatch.setattr(probe.sys, "stdin", io.StringIO(token + "\n"))
    probe.main()
    assert int(capsys.readouterr().out) > 0
    monkeypatch.setattr(probe.sys, "argv", ["probe", url])
    monkeypatch.setattr(probe.sys, "stdin", io.StringIO("hzmcp_wrong\n"))
    with pytest.raises(SystemExit) as error:
        probe.main()
    assert error.value.code == 1
    assert 401 in statuses
    assert "hzmcp_wrong" not in capsys.readouterr().out


def test_cli_reads_token_only_from_stdin_and_reports_ownership_unverified(endpoint, monkeypatch):
    kernel, url, token, _ = endpoint
    runner = CliRunner()
    result = runner.invoke(build(kernel), ["system", "serve", "mcp-check", "--url", url, "--token-stdin"], input=token)
    assert result.exit_code == 0, result.output
    assert token not in result.output
    output = json.loads(result.stdout)
    assert output["mcp_readiness"] == "initialized"
    assert output["worker_ownership"] == "unverified"
    monkeypatch.setattr(logging, "disable", lambda *_: None)
    probe = importlib.import_module("heinzel.heads.mcp._http_probe")
    assert output["tools"] == anyio.run(probe._observe, url, token) > 0


def test_cli_refuses_missing_or_wrong_token_without_disclosure(endpoint, probe_exit_codes):
    kernel, url, token, statuses = endpoint
    runner = CliRunner()
    refused = runner.invoke(build(kernel), ["system", "serve", "mcp-check", "--url", url], input=token)
    assert refused.exit_code != 0
    assert token not in refused.output
    bad = runner.invoke(
        build(kernel), ["system", "serve", "mcp-check", "--url", url, "--token-stdin"], input="hzmcp_wrong"
    )
    assert bad.exit_code != 0
    assert 401 in statuses
    assert probe_exit_codes == [1]
    assert "hzmcp_wrong" not in bad.output


@pytest.mark.parametrize("mode", ["redirect", "redirect-path", "invalid-json"])
def test_reflected_token_never_reaches_cli_or_sdk_logs(make_kernel, caplog, capfd, mode):
    from http.server import BaseHTTPRequestHandler

    secret = "hzmcp_fictional_reflection_test"
    requests: list[str] = []

    class Reflect(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(self.path)
            if mode == "redirect-path" and self.path == "/mcp":
                self.send_response(307)
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/{secret}")
                body = b""
            elif mode == "redirect-path":
                self.send_response(400)
                body = b""
            elif mode == "redirect":
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/mcp?reflected={secret}")
                body = b""
            else:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                body = secret.encode()
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):  # noqa: A002 - standard library callback signature
            pass

    server = LoopbackThreadingHTTPServer(("127.0.0.1", 0), Reflect)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    caplog.set_level(logging.DEBUG)
    try:
        url = f"http://127.0.0.1:{server.server_port}/mcp"
        result = CliRunner().invoke(
            build(make_kernel(builtins=True)),
            ["system", "serve", "mcp-check", "--url", url, "--token-stdin"],
            input=secret,
        )
        assert result.exit_code != 0
        assert requests
        if mode == "redirect-path":
            assert f"/{secret}" in requests  # The SDK followed the same-origin redirect before failing.
        assert secret not in result.output
        assert secret not in caplog.text
        captured = capfd.readouterr()
        assert secret not in captured.out + captured.err
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
        assert not thread.is_alive()
