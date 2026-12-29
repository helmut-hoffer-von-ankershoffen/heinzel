"""`hz ui attach`: the desktop apps' one way in. It reaches the owned service over its real control socket, installs
the service when absent, and never starts a server of its own; isolated files and a fake service manager only."""

import json

import pytest
from typer.testing import CliRunner

from heinzel import HeinzelError
from heinzel.heads import web
from heinzel.heads.cli import build
from heinzel.heads.web._browser_bridge import BridgeSlot
from heinzel.heads.web._supervision import SupervisedWeb
from heinzel.kernel import PersistentWeb, private_read
from heinzel.modules.system.lifecycle._web_support import BRIDGE_REFUSED, BridgeRefusedError
from tests.integration.ui_service_test import INSTANCE, TOKEN, service, service_factory, start_control

pytestmark = pytest.mark.integration
__all__ = ["service", "service_factory"]  # the fixtures, for pytest
BRIDGE = "b" * 40


def test_two_attaches_return_the_same_instance_and_start_no_server(service):
    service, manager, port = service
    service.install(port)
    control = start_control(service, port)
    try:
        first, second = service.attach(port), service.attach(port)
        assert first == second == f"http://127.0.0.1:{port}/#token={TOKEN}"
        assert service.status().instance == INSTANCE
        loads = [call for call in manager.calls if call[1:2] in (["bootstrap"], ["enable"], ["--user"])]
        assert len([call for call in loads if "bootstrap" in call or "enable" in call]) == 1  # the install only
    finally:
        control.close()


def test_first_launch_installs_the_service_and_waits_until_it_is_ready(service):
    service, _manager, port = service
    controls = []
    service._sleep = lambda _seconds: controls or controls.append(start_control(service, port))
    try:
        assert service.attach(port) == f"http://127.0.0.1:{port}/#token={TOKEN}"
        assert service.status().installed
    finally:
        for control in controls:
            control.close()


def test_attach_registers_the_desktop_bridge_token_with_the_live_server(service):
    service, _manager, port = service
    service.install(port)
    slot = BridgeSlot(TOKEN, None)
    record = json.loads(private_read(service.marker))
    control = SupervisedWeb(
        service.directory,
        generation=record["generation"],
        port=port,
        instance=INSTANCE,
        version="1.2.3",
        url=lambda: f"http://127.0.0.1:{port}/#token={TOKEN}",
        restart=lambda: None,
        register_bridge=slot.register,
    )
    try:
        assert slot.current() is None  # a service no desktop app started refuses every bridge socket
        service.attach(port, bridge=BRIDGE)
        assert slot.current() == BRIDGE
        with pytest.raises(HeinzelError, match="browser bridge"):
            service.attach(port, bridge=TOKEN)  # the session token itself is never a bridge token
        assert slot.current() == BRIDGE
    finally:
        control.close()


def test_cli_attach_prints_one_link_and_never_serves(make_kernel, monkeypatch):
    kernel = make_kernel(builtins=True)
    calls = []
    kernel.bind(
        PersistentWeb,
        PersistentWeb(
            open_local=lambda: pytest.fail("attach uses attach, not open"),
            attach=lambda port, bridge: calls.append(("attach", port, bridge)) or "http://127.0.0.1:8737/#token=x",
        ),
    )
    monkeypatch.setattr(web, "serve", lambda *_args, **_kwargs: pytest.fail("attach started a server"))
    result = CliRunner().invoke(build(kernel), ["ui", "attach", "--bridge-token-stdin", "--json"], input=BRIDGE + "\n")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {"url": "http://127.0.0.1:8737/#token=x"}
    assert calls == [("attach", kernel.settings.ui_port, BRIDGE)]


@pytest.mark.parametrize(
    ("option", "given", "registered"),
    [
        ("--cookie-bridge-token-stdin", f"{BRIDGE}\n", f"cookies:{BRIDGE}"),
        ("--bridge-token-stdin", f"{BRIDGE}\nproven\n", f"proven:{BRIDGE}"),
        ("--bridge-token-stdin", f"{BRIDGE}\n", BRIDGE),  # an app from before the proof
        ("--bridge-token-stdin", "\nproven\n", None),
        ("--tabs-bridge-token-stdin", "\n", None),
    ],
    ids=["Mac app", "desktop app", "older desktop app", "no token", "no token for tabs"],
)
def test_cli_attach_registers_each_apps_token_for_its_own_slot(make_kernel, monkeypatch, option, given, registered):
    # The Mac app's bridge serves the person's cookie import alone (ADR 0189), so the desktop app keeps the browser. The
    # option is its own: an hz from before it refuses the Mac app's attach as a usage error and registers nothing.
    kernel = make_kernel(builtins=True)
    calls = []
    kernel.bind(
        PersistentWeb,
        PersistentWeb(
            open_local=lambda: pytest.fail("attach uses attach, not open"),
            attach=lambda _port, bridge: calls.append(bridge) or "http://127.0.0.1:8737/#token=x",
        ),
    )
    monkeypatch.setenv("HZ_CALLER", "desktop-app")
    result = CliRunner().invoke(build(kernel), ["ui", "attach", option], input=given)
    assert result.exit_code == 0, result.output
    assert calls == [registered]


@pytest.mark.parametrize("kept", [False, True], ids=["free", "the desktop app has the tabs"])
def test_cli_attach_registers_the_mac_apps_two_tokens_and_says_when_the_tabs_stay_with_the_desktop_app(
    make_kernel, monkeypatch, kept
):
    kernel = make_kernel(builtins=True)
    calls, link, tabs = [], "http://127.0.0.1:8737/#token=x", "t" * 43

    def attach(_port, bridge):
        calls.append(bridge)
        if kept and bridge.startswith("app-tabs:"):
            raise BridgeRefusedError(link)
        return link

    kernel.bind(PersistentWeb, PersistentWeb(open_local=lambda: None, attach=attach))
    options = ["--cookie-bridge-token-stdin", "--tabs-bridge-token-stdin"]
    result = CliRunner().invoke(build(kernel), ["ui", "attach", *options], input=f"{BRIDGE}\n{tabs}\n")
    assert result.exit_code == 0, result.output
    assert calls == [f"cookies:{BRIDGE}", f"app-tabs:{tabs}"]
    assert result.stdout == link + "\n"
    # Not the words the Mac app takes for a refused import, or it would not connect that one either.
    assert result.stderr == ("The desktop app keeps the browser agents use.\n" if kept else "")
    assert "holds the browser bridge" in BRIDGE_REFUSED


def test_an_unknown_attach_option_is_a_usage_error_the_mac_app_can_tell(make_kernel):
    # What an older hz answers to `--cookie-bridge-token-stdin`: status 2 and these words; the app then attaches plain.
    result = CliRunner().invoke(build(make_kernel(builtins=True)), ["ui", "attach", "--no-such-option"], input="x\n")
    assert result.exit_code == 2
    assert "No such option" in result.output


def test_cli_attach_fails_with_one_reason_and_no_fallback_server(make_kernel, monkeypatch):
    kernel = make_kernel(builtins=True)

    def refuse(_port, _bridge):
        msg = "The web service did not become ready. Inspect `hz ui status`."
        raise HeinzelError(msg)

    kernel.bind(PersistentWeb, PersistentWeb(open_local=lambda: None, attach=refuse))
    monkeypatch.setattr(web, "serve", lambda *_args, **_kwargs: pytest.fail("attach fell back to a server"))
    result = CliRunner().invoke(build(kernel), ["ui", "attach"])
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "did not become ready" in result.stderr


def test_cli_attach_with_a_kept_bridge_still_prints_the_link_and_one_short_line(make_kernel, monkeypatch):
    # The desktop app opens on exit 0 and the link; the browser bridge stays with the other program (bead ei58y).
    kernel = make_kernel(builtins=True)

    def kept(_port, _bridge):
        link = "http://127.0.0.1:8737/#token=x"
        raise BridgeRefusedError(link)

    kernel.bind(PersistentWeb, PersistentWeb(open_local=lambda: None, attach=kept))
    monkeypatch.setattr(web, "serve", lambda *_args, **_kwargs: pytest.fail("attach fell back to a server"))
    result = CliRunner().invoke(build(kernel), ["ui", "attach", "--bridge-token-stdin"], input=BRIDGE + "\n")
    assert result.exit_code == 0, result.output
    assert result.stdout == "http://127.0.0.1:8737/#token=x\n"
    assert result.stderr == BRIDGE_REFUSED + "\n"  # one line, so the app's last-line reason is all of it
    assert len(BRIDGE_REFUSED) < 80


def test_doctor_reports_the_runtime_check(make_kernel):
    result = CliRunner().invoke(build(make_kernel(builtins=True)), ["system", "doctor", "--json"])
    report = json.loads(result.stdout)
    names = [check["name"] for check in report["checks"]["ui"]]
    assert names[0] == "runtime: one backend", result.output
