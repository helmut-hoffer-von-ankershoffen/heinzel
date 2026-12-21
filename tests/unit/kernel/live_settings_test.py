"""A long-running head's doctor sees what `hz system config set` wrote after it started, without a restart.

The web service, the daemon and the MCP server boot one kernel and run for days. A module's settings, every service and
adapter that read them, the hosts its settings decide and the `[hz]` settings doctor reports must follow the files
(`Kernel.refresh_live_bindings`). Real configuration files in an isolated folder, no live hz.
"""

import logging
import os
import sys
import threading
from pathlib import Path

import pytest

from heinzel import Check, Config, Kernel, Module, ModuleSettings, Status
from heinzel.kernel import CapabilityView, Document
from heinzel.kernel._config import ConfigFile
from heinzel.modules.system import doctor as doctor_module
from heinzel.services.core._live_settings import LiveSettings
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


class ChatSettings(ModuleSettings):
    owner: str = ""
    team: str = ""


class Quiet(ModuleSettings):
    level: int = 1


class Client:
    """Captures the settings at construction, as plugin services do."""

    def __init__(self, settings: ChatSettings) -> None:
        self.settings = settings


class Checker:
    """Reads the settings only through another service: rebuilt because what it reads changed."""

    def __init__(self, client: Client) -> None:
        self.client = client

    def checks(self) -> list[Check]:
        settings = self.client.settings
        return [
            Check(name=name, status=Status.UP if value else Status.DEGRADED, detail=value or "missing")
            for name, value in (("owner", settings.owner), ("workspace", settings.team))
        ]


class Indirect:
    """Resolves its settings through the kernel inside its factory, as `DaemonService.for_user` does."""

    def __init__(self, owner: str) -> None:
        self.owner = owner

    @classmethod
    def build(cls, kernel: Kernel) -> "Indirect":
        return cls(kernel.resolve(ChatSettings).owner)


class Unrelated:
    def __init__(self, quiet: Quiet) -> None:
        self.quiet = quiet


class Reader:
    """A documents adapter built from the settings."""

    def __init__(self, settings: ChatSettings) -> None:
        self.owner = settings.owner

    def read(self, ref: str) -> Document:
        return Document(ref=ref, title=self.owner, text="")


def workspace_host(settings: ChatSettings) -> list[str]:
    return [f"{settings.team}.chat.invalid"] if settings.team else []


def chat() -> Module:
    module = Module("chat", "A chat plugin whose setup is finished after start.", requires=["documents:read"])
    module.settings(ChatSettings)
    module.service(Client)
    module.service(Checker)
    module.service(Indirect, Indirect.build)
    module.provides("documents", modes={"read"}, hosts=workspace_host)(Reader)

    @module.health
    def ready(checker: Checker) -> list[Check]:
        return checker.checks()

    return module


def quiet() -> Module:
    module = Module("quiet", "Settings nobody changes.")
    module.settings(Quiet)
    module.service(Unrelated)
    return module


def write(path: Path, text: str) -> None:
    path.write_text(text)
    # A second write within the clock's resolution still differs in size or time: make the time differ for sure.
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))


@pytest.fixture
def setup(make_kernel, tmp_path) -> tuple[Kernel, Path]:
    path = tmp_path / "config.toml"
    write(path, '[capabilities]\ndocuments = "chat"\n')
    config = Config._read((ConfigFile("user", path),))
    return make_kernel(chat=chat(), quiet=quiet(), config=config), path


def health(kernel: Kernel) -> dict[str, tuple[Status, str]]:
    report = doctor_module.doctor(kernel)
    return {check.name: (check.status, check.detail) for check in report.checks["chat"]}


def set_up_chat(path: Path) -> None:
    write(path, '[capabilities]\ndocuments = "chat"\n\n[chat]\nowner = "U0OWNER"\nteam = "T0TEAM"\n')


def test_doctor_sees_settings_written_after_start_without_a_restart(setup, caplog):
    kernel, path = setup
    assert health(kernel) == {
        "owner": (Status.DEGRADED, "missing"),
        "workspace": (Status.DEGRADED, "missing"),
    }
    set_up_chat(path)
    with caplog.at_level(logging.INFO, logger="heinzel.kernel._kernel"):
        assert health(kernel) == {"owner": (Status.UP, "U0OWNER"), "workspace": (Status.UP, "T0TEAM")}
    events = [r for r in caplog.records if getattr(r, "event", "") == "kernel.settings.refresh"]
    assert [(r.outcome, r.sections) for r in events] == [("ok", "chat")]


def test_every_service_that_read_changed_settings_is_rebuilt_and_the_rest_is_kept(setup):
    kernel, path = setup
    client, checker, indirect = (kernel.resolve(kind) for kind in (Client, Checker, Indirect))
    unrelated = kernel.resolve(Unrelated)
    set_up_chat(path)
    kernel.refresh_live_bindings()
    assert kernel.resolve(Client) is not client
    assert kernel.resolve(Checker).client is kernel.resolve(Client)
    assert kernel.resolve(Checker) is not checker
    assert kernel.resolve(Indirect).owner == "U0OWNER"
    assert indirect.owner == ""
    assert kernel.resolve(Unrelated) is unrelated


def test_hosts_and_adapters_that_settings_decide_follow_the_files(setup):
    kernel, path = setup
    view = kernel.resolve(CapabilityView)
    adapter = view.adapters[0]
    assert view.hosts(adapter) == ((), "the hosts of chat:documents come from its settings, which name no host")
    assert kernel._capabilities.instance("documents", "chat")[1].owner == ""
    set_up_chat(path)
    kernel.refresh_live_bindings()
    assert view.hosts(adapter) == (("t0team.chat.invalid",), None)
    assert kernel._capabilities.instance("documents", "chat")[1].owner == "U0OWNER"


def test_an_invalid_value_keeps_the_settings_and_logs_why(setup, caplog):
    kernel, path = setup
    set_up_chat(path)
    assert health(kernel)["owner"] == (Status.UP, "U0OWNER")
    write(path, '[capabilities]\ndocuments = "chat"\n\n[chat]\nowner = ["not", "text"]\n')
    with caplog.at_level(logging.WARNING, logger="heinzel.kernel._kernel"):
        assert health(kernel)["owner"] == (Status.UP, "U0OWNER")
    events = [r for r in caplog.records if getattr(r, "event", "") == "kernel.settings.refresh"]
    assert [(r.outcome, r.section, r.error_type) for r in events] == [("error", "chat", "ValidationError")]


def test_settings_a_head_bound_are_not_replaced(setup):
    kernel, path = setup
    kernel.bind(ChatSettings, ChatSettings(owner="bound"))
    set_up_chat(path)
    kernel.refresh_live_bindings()
    assert kernel.resolve(ChatSettings).owner == "bound"


def test_unchanged_settings_rebuild_nothing(setup):
    kernel, path = setup
    client = kernel.resolve(Client)
    write(path, '[capabilities]\ndocuments = "chat"\n\n[other]\nkey = 1\n')
    kernel.refresh_live_bindings()
    assert kernel.resolve(Client) is client


def test_doctor_reports_the_hz_settings_the_files_hold_now(setup, monkeypatch):
    monkeypatch.delenv("HZ_UPDATE_CHECK", raising=False)  # the tests' own switch; here the file decides
    kernel, path = setup
    assert "the hourly check is off" not in release_detail(kernel)
    write(path, '[capabilities]\ndocuments = "chat"\n\n[hz]\nupdate_check = false\n')
    assert "the hourly check is off" in release_detail(kernel)


def release_detail(kernel: Kernel) -> str:
    return next(check.detail for check in doctor_module.core(kernel) if check.name == "release")


class Later:
    pass


class Writer:
    """Writes the files while a service that already read the settings is still being built."""

    path: Path

    def __init__(self) -> None:
        set_up_chat(Writer.path)


class Outer:
    def __init__(self, settings: ChatSettings, writer: Writer, later: Later) -> None:
        self.owner = settings.owner


def racing() -> Module:
    module = Module("race", "A service whose build sees the files change half-way.")
    module.service(Writer)
    module.service(Later)
    module.service(Outer)
    return module


def test_a_service_built_while_its_settings_change_is_built_again(make_kernel, tmp_path):
    path = tmp_path / "config.toml"
    write(path, '[capabilities]\ndocuments = "chat"\n')
    Writer.path = path
    kernel = make_kernel(chat=chat(), race=racing(), config=Config._read((ConfigFile("user", path),)))
    assert kernel.resolve(ChatSettings).owner == ""
    assert kernel.resolve(Outer).owner == "U0OWNER"
    kernel.refresh_live_bindings()
    assert kernel.resolve(Outer).owner == "U0OWNER"


def test_recording_a_build_while_the_files_are_taken_up_never_breaks_the_take_up():
    live = LiveSettings(Config.empty())
    failures: list[BaseException] = []
    stop = threading.Event()

    def build() -> None:
        number = 0
        while not stop.is_set():
            number += 1
            with live.building(f"service {number}"):
                live.used(ChatSettings)
                live.used(Quiet)

    def take_up() -> None:
        while not stop.is_set():
            try:
                with live.lock:
                    live._readers({ChatSettings})
            except RuntimeError as exc:  # dictionary or set changed size during iteration
                failures.append(exc)
                stop.set()

    interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        threads = [threading.Thread(target=build), threading.Thread(target=take_up)]
        for thread in threads:
            thread.start()
        stop.wait(scaled(1))
        stop.set()
        for thread in threads:
            thread.join()
    finally:
        sys.setswitchinterval(interval)
    assert failures == []


def test_a_take_up_that_fails_half_way_is_tried_again_and_forgets_the_readers(setup, monkeypatch, caplog):
    kernel, path = setup
    client = kernel.resolve(Client)
    readers = LiveSettings._readers
    calls = []

    def fail_once(self: LiveSettings, changed: set[object]) -> set[object]:
        calls.append(changed)
        if len(calls) == 1:
            msg = "dictionary changed size during iteration"
            raise RuntimeError(msg)
        return readers(self, changed)

    monkeypatch.setattr(LiveSettings, "_readers", fail_once)
    set_up_chat(path)
    with caplog.at_level(logging.WARNING, logger="heinzel.kernel._kernel"):
        kernel.refresh_live_bindings()
    assert kernel.resolve(Client) is client
    kernel.refresh_live_bindings()
    assert kernel.resolve(Client).settings.owner == "U0OWNER"
    events = [r for r in caplog.records if getattr(r, "event", "") == "kernel.settings.refresh"]
    assert [(r.outcome, getattr(r, "error_type", None)) for r in events] == [("error", "RuntimeError"), ("ok", None)]
