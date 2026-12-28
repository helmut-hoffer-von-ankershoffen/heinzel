"""Managing plugins from the web app (ADR 0047): behind the session token, never on the REST head, confirmed first."""

import asyncio
import json
import os
import subprocess
import sys
import threading
import tomllib

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from heinzel import Config, Module, Progress, Settings
from heinzel.heads import api, web
from heinzel.heads._exposure import exposed
from heinzel.heads.cli import build as cli_app
from heinzel.heads.web import _resume
from heinzel.kernel import Installation, user_config_dir
from heinzel.modules.system.plugin import PluginService, _sources
from heinzel.modules.system.plugin._looks import with_looks
from heinzel.modules.system.plugin._models import PluginInfo
from heinzel.spec._updater_looks import UNKNOWN, UpdaterLooks
from heinzel.testing import process_hang, scaled

pytestmark = pytest.mark.integration

TOKEN = "s3ssion-token-for-tests-that-is-long-enough"
BASE = "http://127.0.0.1:8000"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
CHANGES = {
    "system_plugin_add",
    "system_plugin_remove",
    "system_plugin_enable",
    "system_plugin_disable",
    "system_plugin_history",
}


def crm() -> Module:
    module = Module("crm", "A test plugin.")

    @module.operation
    def notes() -> str:
        """Show notes."""
        return "notes"

    return module


@pytest.fixture
def kernel(make_kernel, tmp_path, monkeypatch):
    """A kernel with one plugin (heinzel-test, module `crm`) and your configuration files."""
    kernel = make_kernel(builtins=True, config=Config.load(tmp_path), crm=crm())
    service = kernel.resolve(PluginService)
    service.feed = list
    runs: list[list[str]] = []
    installed = []

    def runner(command, environment=None):
        runs.append(command)
        installed.clear()
        if "install" in command:
            source = _sources.parse(command[-1])
            name = source.name or "heinzel-crm"
            installed.append(
                {
                    "distribution": name,
                    "version": "1.1.0",
                    "modules": ["crm"],
                    "name": "crm",
                    "source_kind": source.kind,
                    "revision": "a" * 40 if source.kind == "git" else None,
                    "source_url": _sources.installed_repository_url(source.url, "a" * 40, source.subdirectory),
                }
            )
        return subprocess.CompletedProcess(command, 0, "", "")

    service._installation = Installation(Progress(), prefix=tmp_path, uv="uv", runner=runner)
    monkeypatch.setattr(
        service._installation,
        "hz",
        lambda *args: json.dumps(installed) if args[:3] == ("system", "plugin", "list") else "[]",
    )
    monkeypatch.setattr(_sources.shutil, "which", lambda name, **_: None)
    monkeypatch.setattr(
        service, "_host_list", lambda **_kwargs: [PluginInfo.model_validate(item) for item in installed]
    )
    service.pypi = lambda url: {
        "info": {"version": "1.1.0", "summary": "CRM notes.", "author": "Ada Example"},
        "releases": {"1.1.0": [{}]},
    }
    # Each test owns its source metadata; discovery has no concrete-plugin allowlist.
    monkeypatch.setattr(PluginService, "_github_repositories", lambda *_args: [])
    service._settings = service._settings.model_copy(update={"catalog_sources": []})
    kernel.runs = runs  # type: ignore[attr-defined] - for the assertions
    return kernel


@pytest.fixture
def client(kernel):
    return TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url=BASE)


def test_the_web_head_manages_plugins_and_the_public_rest_head_only_lists(kernel):
    on_the_web = {item.name for item in exposed(kernel, web.HEAD)}
    on_rest = {item.name for item in exposed(kernel, api.HEAD)}
    assert {"system_plugin_list", "system_plugin_search", "system_plugin_operation", *CHANGES} <= on_the_web
    assert not on_rest & CHANGES
    assert "system_plugin_list" in on_rest
    assert "system_plugin_search" not in on_rest  # authenticated GitHub search can return private repositories
    assert not {"system_plugin_develop", "system_plugin_new"} & (on_the_web | on_rest)  # paths, terminals: CLI only
    rest = TestClient(api.build(kernel, port=8000), base_url=BASE)
    assert rest.post("/system/plugin/add", params={"spec": "heinzel-crm", "confirm": True}).status_code == 404
    assert kernel.runs == []


def test_adding_needs_the_token(client, kernel):
    assert client.post("/api/system/plugin/add", params={"spec": "heinzel-crm", "confirm": True}).status_code == 401
    assert client.get("/api/system/plugin/operation", params={"operation_id": "r" * 43}).status_code == 401
    assert kernel.runs == []


def test_public_rest_cannot_spawn_a_fresh_plugin_inventory_process(kernel, monkeypatch):
    calls = []
    service = kernel.resolve(PluginService)
    monkeypatch.setattr(service._installation, "hz", lambda *args: calls.append(args) or "[]")
    rest = TestClient(api.build(kernel, port=8000), base_url=BASE)
    response = rest.get("/system/plugin/list", params={"fresh": True})
    assert response.status_code >= 400
    assert calls == []
    assert kernel.runs == []


def test_web_inventory_refresh_is_authenticated_and_does_not_replace_loaded_kernel_state(client, kernel, monkeypatch):
    service = kernel.resolve(PluginService)
    cached = service.installed()
    looks = kernel.resolve(UpdaterLooks)
    assert "source checkout" in (looks.read().no_look or "")  # this server's own updater, not another one's
    fresh = [cached[0].model_dump(mode="json") | {"version": "9.8.7", "no_look": looks.read().no_look}]
    calls = []

    def current(*args):
        calls.append(args)
        return json.dumps(fresh)

    monkeypatch.setattr(service._installation, "hz", current)
    assert client.get("/api/system/plugin/list", params={"fresh": True}).status_code == 401
    listed = client.get("/api/system/plugin/list", headers=AUTH).json()
    assert listed == [p.model_dump(mode="json") for p in with_looks(cached, looks)]
    assert calls == []
    response = client.get("/api/system/plugin/list", params={"fresh": True}, headers=AUTH)
    assert response.status_code == 200
    assert response.json() == fresh
    assert calls == [("system", "plugin", "list", "--json")]
    assert service.installed() == cached
    assert kernel.runs == []


def test_only_the_person_and_their_agents_ask_the_updater_to_look(client, kernel):
    """The public REST head and MCP over HTTP reach any program of the computer: they never make hz ask the world."""
    assert client.post("/api/system/plugin/look").status_code == 401
    refused = client.post("/api/system/plugin/look", headers=AUTH)
    assert refused.status_code == 400
    assert "hz does not look for releases now" in refused.json()["error"]
    assert "system_plugin_look" not in {item.name for item in exposed(kernel, api.HEAD)}


def test_cli_inventory_refresh_uses_the_same_explicit_read_only_contract(kernel, monkeypatch):
    service = kernel.resolve(PluginService)
    fresh = [service.installed()[0].model_dump(mode="json") | {"version": "9.8.7", "no_look": UNKNOWN}]
    calls = []

    def current(*args):
        calls.append(args)
        return json.dumps(fresh)

    monkeypatch.setattr(service._installation, "hz", current)
    response = CliRunner().invoke(cli_app(kernel), ["system", "plugin", "list", "--fresh", "--json"])
    assert response.exit_code == 0, response.output
    assert json.loads(response.output) == fresh
    assert calls == [("system", "plugin", "list", "--json")]
    assert kernel.runs == []


def test_inventory_schema_declares_optional_fresh_boolean_without_a_mutation_route(kernel):
    paths = api.build(kernel, port=8000).openapi()["paths"]
    endpoint = paths["/system/plugin/list"]
    assert set(endpoint) == {"get"}
    parameter = next(value for value in endpoint["get"]["parameters"] if value["name"] == "fresh")
    assert parameter["in"] == "query"
    assert parameter["required"] is False
    assert parameter["schema"]["type"] == "boolean"
    assert parameter["schema"]["default"] is False


def test_without_confirm_the_web_app_gets_what_to_show_and_nothing_is_installed(client, kernel):
    answer = client.post("/api/system/plugin/add", params={"spec": "heinzel-crm"}, headers=AUTH)
    assert answer.status_code == 200
    change = answer.json()
    assert (change["done"], change["restart_required"]) == (False, False)
    candidate = change["candidate"]
    assert (candidate["requirement"], candidate["version"], candidate["publisher"], candidate["source"]) == (
        "heinzel-crm==1.1.0",
        "1.1.0",
        "Ada Example",
        "pypi",
    )
    assert kernel.runs == []


def test_confirmed_the_shown_requirement_is_installed_recorded_and_a_restart_asked_for(client, kernel):
    shown = client.post("/api/system/plugin/add", params={"spec": "heinzel-crm"}, headers=AUTH).json()
    params = {
        "spec": shown["candidate"]["requirement"],
        "confirm": True,
        "operation_id": shown["operation_id"],
    }
    change = client.post("/api/system/plugin/add", params=params, headers=AUTH).json()
    assert (change["done"], change["restart_required"]) == (True, True)
    assert kernel.runs[0][-1] == "heinzel-crm==1.1.0"
    replay = client.post("/api/system/plugin/add", params=params, headers=AUTH).json()
    assert replay == change
    assert len(kernel.runs) == 1
    receipt = client.get(
        "/api/system/plugin/operation", params={"operation_id": shown["operation_id"]}, headers=AUTH
    ).json()
    assert receipt["status"] == "completed"
    assert receipt["result"] == change
    history = client.get("/api/system/plugin/history", headers=AUTH).json()
    assert [(e["action"], e["requirement"]) for e in history] == [("add", "heinzel-crm==1.1.0")]


def test_an_installer_noop_is_an_error_in_the_web_app_and_never_records_success(client, kernel, monkeypatch):
    service = kernel.resolve(PluginService)
    monkeypatch.setattr(service, "_host_list", lambda **_kwargs: [])
    shown = client.post("/api/system/plugin/add", params={"spec": "heinzel-crm"}, headers=AUTH).json()
    response = client.post(
        "/api/system/plugin/add",
        params={"spec": "heinzel-crm==1.1.0", "confirm": True, "operation_id": shown["operation_id"]},
        headers=AUTH,
    )
    assert response.status_code == 400
    assert "not present after installation" in response.json()["error"]
    assert service.history() == []
    assert service.operation(shown["operation_id"]).status == "unknown"


def test_a_confirmed_plugin_install_streams_progress_and_its_result(client, kernel):
    """The UI's long-running install path uses the authenticated operation stream, not a timed REST request."""
    # The fixture constructs PluginService before the web head replaces Progress with its request-scoped stream sink.
    kernel.resolve(PluginService)._installation._progress = kernel.resolve(Progress)
    shown = client.post("/api/system/plugin/add", params={"spec": "heinzel-crm"}, headers=AUTH).json()
    response = client.post(
        "/api/stream/system/plugin/add",
        params={
            "spec": shown["candidate"]["requirement"],
            "confirm": True,
            "operation_id": shown["operation_id"],
        },
        headers=AUTH,
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert 'event: task\ndata: {"text": "Adding plugin heinzel-crm"}' in response.text
    assert 'event: result\ndata: {"data": {"action": "add", "done": true' in response.text
    assert kernel.runs[0][-1] == "heinzel-crm==1.1.0"
    receipt = client.get(
        "/api/system/plugin/operation", params={"operation_id": shown["operation_id"]}, headers=AUTH
    ).json()
    assert receipt["status"] == "completed"


def test_a_new_catalog_entry_installs_through_the_add_endpoint_without_a_name_registry(client, kernel):
    service = kernel.resolve(PluginService)
    repository = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins"
    service._github_repositories = lambda _text: [{"full_name": "example/catalog", "html_url": repository}]
    service._monorepo_plugins = lambda _repository: [("heinzel-unforeseen", "plugins/unforeseen", "A new provider.")]

    def offline(_path):
        msg = "offline fixture"
        raise OSError(msg)

    service.github_api = offline
    [entry] = service.search("unforeseen").plugins
    assert entry.source == "first-party"
    shown = client.post("/api/system/plugin/add", params={"spec": entry.install_spec}, headers=AUTH).json()
    assert not shown["done"]
    assert shown["candidate"]["first_party"]
    assert kernel.runs == []
    params = {"spec": shown["candidate"]["spec"], "confirm": True, "operation_id": shown["operation_id"]}
    answer = client.post("/api/system/plugin/add", params=params, headers=AUTH)
    assert answer.status_code == 200, answer.text
    assert answer.json()["done"]
    assert any("heinzel-unforeseen" in part for part in kernel.runs[0])


@pytest.mark.parametrize(
    "spec",
    [
        "/home/ada/heinzel-crm",
        "git+ssh://git@github.com/acme-example/heinzel-crm",
        "http://example.org/heinzel-crm",
        "https://ada:t0ken@github.com/acme-example/heinzel-crm",
        "https://example.org/heinzel_crm-1.0-py3-none-any.whl",
        "requests",
    ],
)
def test_sources_other_than_pypi_and_https_git_are_refused(client, kernel, spec):
    answer = client.post("/api/system/plugin/add", params={"spec": spec, "confirm": True}, headers=AUTH)
    assert answer.status_code == 400
    assert "takes a catalog short name" in answer.json()["error"]
    assert kernel.runs == []


def test_disabling_and_enabling_a_plugin_writes_your_user_file(client, kernel, make_kernel, tmp_path):
    change = client.post("/api/system/plugin/disable", params={"distribution": "heinzel-test"}, headers=AUTH).json()
    assert (change["done"], change["restart_required"], change["next"]) == (
        True,
        True,
        ["hz system plugin enable heinzel-test"],
    )
    user_file = user_config_dir() / "config.toml"
    assert tomllib.loads(user_file.read_text(encoding="utf-8"))["hz"]["disabled_modules"] == ["crm"]

    config = Config.load(tmp_path)
    restarted = make_kernel(builtins=True, config=config, settings_=config.settings(Settings, "hz"), crm=crm())
    [plugin] = [p for p in restarted.resolve(PluginService).installed() if p.distribution == "heinzel-test"]
    assert (plugin.enabled, plugin.modules) == (False, ["crm"])

    restarted.resolve(PluginService)._installation.hz = lambda *args: "[]"  # type: ignore[method-assign]
    restarted.resolve(PluginService).enable("heinzel-test")
    assert "disabled_modules" not in tomllib.loads(user_file.read_text(encoding="utf-8")).get("hz", {})


def test_a_plugin_disabled_elsewhere_says_where_to_look(make_kernel, tmp_path, monkeypatch):
    settings = Settings(disabled_modules=frozenset({"crm"}))
    kernel = make_kernel(builtins=True, config=Config.load(tmp_path), settings_=settings, crm=crm())
    with pytest.raises(Exception, match="hz system config show"):
        kernel.resolve(PluginService).enable("heinzel-test")


def test_restart_answers_202_and_restarts_only_behind_the_token(kernel):
    restarts = []
    client = TestClient(
        web.build(kernel, port=8000, token=TOKEN, static=None, restart=lambda: restarts.append(1)), base_url=BASE
    )
    assert client.post("/api/restart").status_code == 401
    answer = client.post("/api/restart", headers=AUTH)
    assert (answer.status_code, answer.json()["restarting"], restarts) == (202, True, [1])
    assert "/restart" in client.get("/api/openapi.json", headers=AUTH).json()["paths"]


def test_a_server_that_cannot_restart_says_so(client):
    answer = client.post("/api/restart", headers=AUTH)
    assert answer.status_code == 400
    assert "can't restart itself" in answer.json()["error"]


@pytest.mark.parametrize("names_holders", [True, False], ids=["this-version", "an-older-one"])
def test_a_restart_hands_the_port_and_the_token_to_the_process_it_becomes(make_kernel, monkeypatch, names_holders):
    executed: list[tuple[str, list[str], dict[str, str]]] = []
    urls: list[str] = []
    started = threading.Event()
    servers: list[uvicorn.Server] = []

    class Recorded(uvicorn.Server):
        def __init__(self, config: uvicorn.Config) -> None:
            super().__init__(config)
            servers.append(self)

    def announce(url: str) -> None:
        urls.append(url)
        started.set()

    monkeypatch.setattr(uvicorn, "Server", Recorded)
    monkeypatch.setattr(web.sys, "argv", ["hz", "ui", "serve", "--port", "0"])
    kernel = make_kernel(builtins=True)
    # A version from before the pipe handed the bridge token on in the environment: still read, once.
    monkeypatch.setenv(web.BROWSER_BRIDGE, "b" * 43)
    first = threading.Thread(
        target=web.serve,
        args=(kernel,),
        kwargs={"announce": announce, "static": None, "browser": False, "execute": lambda *a: executed.append(a)},
    )
    first.start()
    assert started.wait(scaled(10))
    token = urls[0].rsplit("#token=", 1)[1]
    port = int(urls[0].split(":")[2].split("/")[0])
    auth = {"Authorization": f"Bearer {token}"}
    paired = httpx.post(
        f"http://127.0.0.1:{port}/api/_web/device", headers=auth, json={"name": "Chrome on macOS"}, timeout=scaled(10)
    ).json()["token"]
    assert httpx.post(f"http://127.0.0.1:{port}/api/restart", headers=auth, timeout=scaled(10)).status_code == 202
    first.join(scaled(10))
    assert web.BROWSER_BRIDGE not in os.environ  # read and removed: nothing the service starts inherits it
    [(executable, command, environment)] = executed
    assert command == [executable, "-m", "heinzel", "ui", "serve", "--port", "0"]
    # The tokens travel through the pipe the variable names; `ps` shows this environment to every program of the user.
    assert not any(secret in value for value in environment.values() for secret in (token, "b" * 43))
    assert web.BROWSER_BRIDGE not in environment

    # The process it becomes: the same port, no new browser tab, and the same token when it learns who holds it. An
    # older hz doesn't say: its token is refused, a paired page goes on with its own key, this Mac asks for the link.
    started.clear()
    resume = environment[web.RESUME]
    monkeypatch.setenv(web.RESUME, resume if names_holders else str(_resume.accept(resume, None)[0]))
    opened = []
    monkeypatch.setattr(web.webbrowser, "open", opened.append)
    second = threading.Thread(target=web.serve, args=(kernel,), kwargs={"announce": announce, "static": None})
    second.start()
    try:
        assert started.wait(scaled(10))
        assert (urls[1] == urls[0]) is names_holders
        assert urls[1].split("#")[0] == urls[0].split("#")[0]
        assert web.RESUME not in os.environ
        answers = [
            httpx.get(
                f"http://127.0.0.1:{port}/api/system/plugin/list",
                headers={"Authorization": f"Bearer {key}"},
                timeout=scaled(10),
            ).status_code
            for key in (token, paired, urls[1].rsplit("#token=", 1)[1])
        ]
        assert answers == [200 if names_holders else 401, 200, 200]
        assert opened == []
    finally:
        servers[-1].should_exit = True
        second.join(scaled(10))


SUCCESSOR = """
import json, os, subprocess, sys
from pathlib import Path
from heinzel.heads import web
from heinzel.heads.web._resume import accept
resume, bridge = accept(os.environ.pop(web.RESUME, None), os.environ.pop(web.BROWSER_BRIDGE, None))
sock, token, resumed = web._session(resume, 0)
if sys.platform == "linux":
    seen = Path("/proc/self/environ").read_text() + Path("/proc/self/cmdline").read_text()
else:
    seen = subprocess.run(["/bin/ps", "eww", "-p", str(os.getpid())], capture_output=True, text=True).stdout
print(json.dumps({"port": sock.getsockname()[1], "token": token, "resumed": resumed, "bridge": bridge, "seen": seen}))
"""
PREDECESSOR = """
import json, os, sys
from heinzel.heads import web
from heinzel.heads.web import _serve
session, bridge, successor = json.loads(sys.stdin.read())
sock = web.free_socket("127.0.0.1", 0)
print(sock.getsockname()[1], flush=True)
become = lambda executable, _command, environment: os.execve(executable, [executable, "-c", successor], environment)
handover = _serve._Handover(sock, session, lambda: bridge, become, pending=lambda: False)
handover.fd = os.dup(sock.fileno())
os.set_inheritable(handover.fd, True)
handover.take_over()
"""


@pytest.mark.skipif(sys.platform == "win32", reason="the service restarts by exec on macOS and Linux")
def test_a_restarted_process_shows_no_token_to_other_programs_of_the_user():
    """A real exec, seen as another program sees it: `ps eww` on macOS, `/proc` on Linux (bead 7mweu)."""
    bridge = "b" * 43
    done = subprocess.run(
        [sys.executable, "-c", PREDECESSOR],
        input=json.dumps([TOKEN, bridge, SUCCESSOR]),
        env={**os.environ, "HZ_TEST_CANARY": "the-environment-is-visible"},
        capture_output=True,
        text=True,
        timeout=process_hang(),
        check=True,
    )
    port, answer = done.stdout.splitlines()
    became = json.loads(answer)
    assert (became["port"], became["token"], became["resumed"]) == (int(port), TOKEN, True)
    assert became["bridge"] == bridge
    assert "the-environment-is-visible" in became["seen"]  # else this test would prove nothing
    assert TOKEN not in became["seen"]
    assert bridge not in became["seen"]
    assert TOKEN not in done.stderr
    assert bridge not in done.stderr


@pytest.mark.skipif(sys.platform == "win32", reason="the service restarts by exec on macOS and Linux")
def test_a_restart_into_a_version_that_reads_no_pipe_frees_the_port_for_it(tmp_path):
    """An update put back, or a downgrade: that version took its own port for busy and gave up after 30 s."""
    older = (
        "import os, socket, sys\nwith socket.socket() as s:"
        "\n    print(s.connect_ex(('127.0.0.1', int(os.environ['PORT']))) != 0, 'HEINZEL_UI_RESUME' in os.environ)"
    )
    absent = f"import pathlib\n_serve.SUCCESSOR = pathlib.Path({str(tmp_path / '_resume.py')!r})\n"
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            PREDECESSOR.replace("become =", f"{absent}os.environ['PORT'] = str(sock.getsockname()[1])\nbecome ="),
        ],
        input=json.dumps([TOKEN, None, older]),
        capture_output=True,
        text=True,
        timeout=process_hang(),
        check=True,
    )
    assert done.stdout.splitlines()[1] == "True False"


def test_the_cli_shows_what_it_would_install_and_how_to_confirm(kernel):
    from typer.testing import CliRunner

    from heinzel.heads.cli import build

    app = build(kernel)
    shown = CliRunner().invoke(app, ["system", "plugin", "add", "heinzel-crm"])
    assert shown.exit_code == 0, shown.output
    assert "Ada Example" in shown.output
    assert "hz system plugin add heinzel-crm==1.1.0 --confirm" in shown.output
    assert kernel.runs == []
    done = CliRunner().invoke(app, ["system", "plugin", "add", "heinzel-crm==1.1.0", "--confirm"])
    assert done.exit_code == 0, done.output
    assert "Installed heinzel-crm 1.1.0." in done.output
    listed = CliRunner().invoke(app, ["system", "plugin", "list"])
    assert "heinzel-test" in listed.output
    assert "enabled" in listed.output


def test_on_a_terminal_the_preview_asks_and_installs_on_yes_and_json_stays_two_step(kernel, monkeypatch):
    from typer.testing import CliRunner

    from heinzel.heads.cli import _command, build

    monkeypatch.setattr(_command, "has_terminal", lambda: True)
    app = build(kernel)
    declined = CliRunner().invoke(app, ["system", "plugin", "add", "heinzel-crm"], input="n\n")
    assert declined.exit_code == 0, declined.output
    assert "Install heinzel-crm 1.1.0 now? [y/N]" in declined.output
    assert "Not installed." in declined.output
    assert "hz system plugin add heinzel-crm==1.1.0 --confirm" in declined.output
    assert kernel.runs == []
    accepted = CliRunner().invoke(app, ["system", "plugin", "add", "heinzel-crm"], input="y\nn\n")
    assert accepted.exit_code == 0, accepted.output
    assert "Restart hz ui now to load it? [Y/n]" in accepted.output
    assert "✓ Installed heinzel-crm 1.1.0." in accepted.output
    assert "click Restart now in the footer, or restart hz ui" in accepted.output
    assert len(kernel.runs) == 1
    scripted = CliRunner().invoke(app, ["system", "plugin", "add", "heinzel-crm", "--json"], input="y\n")
    assert '"done": false' in scripted.output
    assert len(kernel.runs) == 1


def test_off_a_terminal_the_preview_says_it_installed_nothing(kernel):
    from typer.testing import CliRunner

    from heinzel.heads.cli import build

    shown = CliRunner().invoke(build(kernel), ["system", "plugin", "add", "heinzel-crm"])
    assert "Not installed yet: this was a preview." in shown.output
    assert (
        "To install: hz system plugin add heinzel-crm==1.1.0 --confirm"
        in shown.output.replace("\n", " ").replace("  ", " ")
        or "--confirm" in shown.output
    )


def test_mcp_over_stdio_manages_plugins_and_unauthenticated_http_mcp_cannot(kernel):
    from heinzel.heads import mcp

    stdio = {tool.name for tool in asyncio.run(mcp.build(kernel, "stdio").list_tools())}
    http = {tool.name for tool in asyncio.run(mcp.build(kernel, "streamable-http").list_tools())}
    assert stdio >= CHANGES
    assert not CHANGES & http
    assert {"system_plugin_list", "heinzel_wake"} <= http
    assert "system_plugin_search" not in http


def test_a_handed_over_socket_that_isnt_a_loopback_listener_starts_a_fresh_session(monkeypatch):
    import socket

    other = socket.socket(socket.AF_INET, socket.SOCK_STREAM)  # bound nowhere, not listening
    try:
        sock, token, resumed = web._session(f"{other.fileno()}:{TOKEN}", 0)
        try:
            assert (resumed, token == TOKEN) == (False, False)
            assert sock.fileno() != other.fileno()
        finally:
            sock.close()
        assert other.fileno() != -1  # left to whoever handed it over
    finally:
        other.close()
    sock, token, resumed = web._session(f"999999:{TOKEN}", 0)
    sock.close()
    assert not resumed


def test_handover_socket_fallback_accepts_listener_but_rejects_connected_or_closed_socket(monkeypatch):
    """A platform without SO_ACCEPTCONN must not resume from an established connection."""
    import socket

    original = socket.socket.getsockopt

    def unsupported(sock, level, option, *args):
        if (level, option) == (socket.SOL_SOCKET, socket.SO_ACCEPTCONN):
            msg = "SO_ACCEPTCONN unavailable"
            raise OSError(msg)
        return original(sock, level, option, *args)

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
            client.connect(listener.getsockname())
            with listener.accept()[0]:
                monkeypatch.setattr(socket.socket, "getsockopt", unsupported)
                assert web._listening_on_loopback(listener)
                assert not web._listening_on_loopback(client)
        closed = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        closed.close()
        assert not web._listening_on_loopback(closed)


@pytest.mark.parametrize("provider", [None, "https://attacker.invalid", "youtube"])
def test_page_csp_only_admits_the_fixed_known_stream_provider(provider):
    from unittest.mock import Mock

    kernel = Mock()
    kernel.provides.return_value = True
    kernel.resolve.return_value.stream_provider.return_value = provider
    policy = web.page_csp(kernel)
    if provider == "youtube":
        frames = "'self' https://www.youtube-nocookie.com https://www.youtube.com"
        assert policy == f"{web.STRICT}; frame-src {frames}; {web.MEDIA_SELF}"
    else:
        assert policy == f"{web.STRICT}; frame-src 'self'; {web.MEDIA_SELF}"


def test_page_csp_remains_strict_when_the_sound_provider_fails():
    from unittest.mock import Mock

    kernel = Mock()
    kernel.provides.return_value = True
    kernel.resolve.return_value.stream_provider.side_effect = RuntimeError("fixture provider failure")
    assert web.page_csp(kernel) == f"{web.STRICT}; frame-src 'self'; {web.MEDIA_SELF}"


def test_public_gallery_is_lazy_authenticated_metadata_without_running_plugin_code(kernel, client):
    project = b"""[project]
name="heinzel-harbor"
[[tool.heinzel.catalog.screenshots]]
path="docs/ui.png"
surface="ui"
caption="Harbor in the app"
"""
    revision, blob = "a" * 40, "b" * 40
    calls = []

    def github(path):
        calls.append(path)
        if path == "repos/fictional-lab/harbor":
            return {"private": False, "visibility": "public", "default_branch": "main"}
        if "/commits/" in path:
            return {"sha": revision}
        if "/git/trees/" in path:
            return {
                "tree": [
                    {"path": "pyproject.toml", "type": "blob", "mode": "100644", "size": len(project), "sha": blob},
                    {"path": "docs/ui.png", "type": "blob", "mode": "100644", "size": 500},
                ]
            }
        assert path.endswith("/git/blobs/" + blob)
        import base64

        return {"content": base64.b64encode(project).decode()}

    kernel.resolve(PluginService).github_api = github
    spec = "heinzel-harbor @ git+https://github.com/fictional-lab/harbor"
    assert client.get("/api/system/plugin/showcase", params={"spec": spec}).status_code == 401
    assert calls == []
    response = client.get("/api/system/plugin/showcase", params={"spec": spec}, headers=AUTH)
    assert response.status_code == 200
    assert response.json()["screenshots"] == [
        {
            "url": f"https://raw.githubusercontent.com/fictional-lab/harbor/{revision}/docs/ui.png",
            "surface": "ui",
            "caption": "Harbor in the app",
        }
    ]
    assert kernel.runs == []
    assert "system_plugin_showcase" not in {operation.name for operation in exposed(kernel, "api")}
    assert "system_plugin_showcase" not in {operation.name for operation in exposed(kernel, "mcp-http")}
    shown = CliRunner().invoke(cli_app(kernel), ["system", "plugin", "showcase", spec, "--json"])
    assert shown.exit_code == 0, shown.output
    assert json.loads(shown.output)["screenshots"] == response.json()["screenshots"]
    assert kernel.runs == []


def test_views_sharing_a_bundle_share_one_address_per_file(make_kernel, tmp_path):
    # The address follows the content: a module loaded by two routes is fetched and evaluated once (ADR 0094).
    bundle = tmp_path / "views"
    bundle.mkdir()
    (bundle / "index.js").write_text("export default sdk => () => null;")
    (bundle / "style.css").write_text(".wall { color: inherit; }")
    module = Module("gallery", "A picture-rich plugin.")

    @module.operation
    def read() -> int:
        """Read the gallery's value."""
        return 7

    module.view(bundle, abi=1, name="grid", source="read", title="Grid", fallback="Use the CLI.")
    module.view(bundle, abi=1, name="wall", source="read", title="Wall", fallback="Use the CLI.")
    kernel = make_kernel(builtins=True, gallery=module)
    client = TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url=BASE)
    grid, wall = sorted(
        (e for e in client.get("/api/system/ui/views", headers=AUTH).json() if e["module"] == "gallery"),
        key=lambda e: e["id"],
    )
    assert grid["bundle"] == wall["bundle"]  # one module address, not one per view
    assert grid["styles"] == wall["styles"]
    for url in (grid["bundle"], grid["styles"][0]):
        assert client.get(url).status_code == 200
    other = grid["bundle"].replace("/gallery/", "/system/")
    assert client.get(other).status_code == 404  # the owner is still part of the address
    fingerprint = grid["bundle"].split("/")[-2]
    # The former per-view address still answers for one release; a wrong view name or fingerprint does not.
    legacy = client.get(f"/plugin-assets/gallery/grid/{fingerprint}/index.js")
    assert legacy.status_code == 200
    assert legacy.headers["cache-control"] == "private, max-age=31536000, immutable"  # it names the fingerprint too
    assert legacy.headers["content-type"].startswith("text/javascript")  # typed after the rebind
    assert client.get(f"/plugin-assets/gallery/nope/{fingerprint}/index.js").status_code == 404
    for refused in (
        grid["bundle"].replace(fingerprint, "0" * 64),
        "/plugin-assets/gallery//index.js",
        f"/plugin-assets/gallery/{fingerprint}/..%2F..%2Fpyproject.toml",
        f"/plugin-assets/gallery/{fingerprint}/missing.js",
    ):
        assert client.get(refused).status_code == 404


def test_a_shared_address_never_serves_a_file_of_another_bundle(make_kernel, tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    for bundle in (first, second):
        bundle.mkdir()
        (bundle / "index.js").write_text("export default sdk => () => null;")
    (second / "only-second.js").write_text("export const x = 1;")
    module = Module("gallery", "A picture-rich plugin.")

    @module.operation
    def read() -> int:
        """Read the gallery's value."""
        return 7

    module.view(first, abi=1, name="grid", source="read", title="Grid", fallback="Use the CLI.")
    module.view(second, abi=1, name="wall", source="read", title="Wall", fallback="Use the CLI.")
    client = TestClient(
        web.build(make_kernel(builtins=True, gallery=module), port=8000, token=TOKEN, static=None), base_url=BASE
    )
    views = {e["id"]: e for e in client.get("/api/system/ui/views", headers=AUTH).json()}
    grid, wall = views["gallery:grid"]["bundle"], views["gallery:wall"]["bundle"]
    assert grid != wall
    assert client.get(wall.replace("index.js", "only-second.js")).status_code == 200
    assert client.get(grid.replace("index.js", "only-second.js")).status_code == 404
