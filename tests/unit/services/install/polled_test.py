"""A polled view verifies the installed tool once per change, not once per poll."""

import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel.services.install._installation import Installation
from heinzel.services.install._polled import Polled, signature
from heinzel.spec._errors import HeinzelError
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


def tool(folder: Path) -> Path:
    (folder / "lib/python3.15/site-packages/heinzel-1.0.0.dist-info").mkdir(parents=True)
    (folder / "uv-receipt.toml").write_text("[tool]\n")
    return folder


class Asked:
    """Counts the costly questions; `answer` may be a refusal."""

    def __init__(self, answer: str | Exception = "1.0.0") -> None:
        self.answer, self.times = answer, 0

    def __call__(self) -> str:
        self.times += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.mark.parametrize(
    "change",
    [
        lambda prefix: (prefix / "uv-receipt.toml").write_text("[tool]\nrequirements = []\n"),
        lambda prefix: (prefix / "lib/python3.15/site-packages/heinzel-1.0.0.dist-info").rename(
            prefix / "lib/python3.15/site-packages/heinzel-1.1.0.dist-info"
        ),
        lambda prefix: (prefix / "lib/python3.15/site-packages/dependency").mkdir(),
    ],
    ids=["receipt", "upgrade", "new-package"],
)
def test_it_is_asked_again_only_after_the_tool_changed(tmp_path: Path, change):
    prefix, asked, polled = tool(tmp_path), Asked(), Polled[str](lifetime=300)
    assert [polled.get(prefix, asked) for _ in range(20)] == ["1.0.0"] * 20
    assert asked.times == 1

    change(prefix)
    asked.answer = "1.1.0"
    assert [polled.get(prefix, asked) for _ in range(3)] == ["1.1.0"] * 3
    assert asked.times == 2


def test_an_edit_no_signature_sees_is_found_after_the_lifetime(tmp_path: Path):
    now = [0.0]
    asked, polled = Asked(), Polled[str](lifetime=60, clock=lambda: now[0])
    polled.get(tool(tmp_path), asked)
    now[0] = 59.0
    polled.get(tmp_path, asked)
    assert asked.times == 1
    now[0] = 60.0
    polled.get(tmp_path, asked)
    assert asked.times == 2


@pytest.mark.parametrize(
    "refusal", [HeinzelError("The installed tool changed during version inspection"), OSError(5, "io")]
)
def test_a_refusal_is_never_kept_and_the_next_call_asks_again(tmp_path: Path, refusal):
    now = [0.0]
    asked, polled = Asked(refusal), Polled[str](lifetime=300, clock=lambda: now[0])
    prefix = tool(tmp_path)
    with pytest.raises(type(refusal)):
        polled.get(prefix, asked)
    now[0] = 3.0  # the next poll, same signature: the doubt has passed
    asked.answer = "1.0.0"
    assert polled.get(prefix, asked) == "1.0.0"
    assert asked.times == 2
    assert polled.get(prefix, asked) == "1.0.0"
    assert asked.times == 2  # the answer is kept


def test_a_refusal_after_an_answer_drops_the_kept_answer(tmp_path: Path):
    now = [0.0]
    asked, polled = Asked(), Polled[str](lifetime=60, clock=lambda: now[0])
    prefix = tool(tmp_path)
    polled.get(prefix, asked)
    now[0] = 60.0
    asked.answer = HeinzelError("not verified")
    for _ in range(2):
        with pytest.raises(HeinzelError):
            polled.get(prefix, asked)
    assert asked.times == 3


def test_each_refused_caller_gets_its_own_error(tmp_path: Path):
    prefix, polled = tool(tmp_path), Polled[str](lifetime=300)
    errors = []
    for _ in range(2):
        try:
            polled.get(prefix, Asked(HeinzelError("not verified")))
        except HeinzelError as exc:
            errors.append(exc)
    assert errors[0] is not errors[1]


def test_a_clock_set_back_expires_the_answer(tmp_path: Path):
    now = [100.0]
    asked, polled = Asked(), Polled[str](lifetime=300, clock=lambda: now[0])
    prefix = tool(tmp_path)
    polled.get(prefix, asked)
    now[0] = 50.0
    polled.get(prefix, asked)
    assert asked.times == 2


def test_two_threads_verify_once_and_a_refusal_reaches_each_asker(tmp_path: Path):
    prefix, polled = tool(tmp_path), Polled[str](lifetime=300)
    inside, release = threading.Event(), threading.Event()
    asked = [0]

    def slow() -> str:
        asked[0] += 1
        inside.set()
        release.wait(scaled(5))
        return "1.0.0"

    results: list[str] = []
    first = threading.Thread(target=lambda: results.append(polled.get(prefix, slow)))
    first.start()
    inside.wait(scaled(5))
    second = threading.Thread(target=lambda: results.append(polled.get(prefix, slow)))
    second.start()
    release.set()
    first.join(scaled(5))
    second.join(scaled(5))
    assert results == ["1.0.0", "1.0.0"]
    assert asked[0] == 1

    refused = Polled[str](lifetime=300)
    refusals = Asked(HeinzelError("not verified"))
    failures: list[BaseException] = []

    def ask_refused() -> None:
        try:
            refused.get(prefix, refusals)
        except HeinzelError as exc:
            failures.append(exc)

    threads = [threading.Thread(target=ask_refused) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(scaled(5))
    assert len(failures) == 2
    assert refusals.times == 2  # a refusal is not handed on: each caller asked itself


@pytest.mark.parametrize(
    "change",
    [
        lambda prefix: (prefix / "pyvenv.cfg").write_text("home = /elsewhere/bin\nversion = 3.15.1\n"),
        lambda prefix: ((prefix / "bin/python").unlink(), (prefix / "bin/python").symlink_to("/usr/bin/true")),
        lambda prefix: (prefix / "bin/hz").write_text("#!/bin/sh\nexec other\n"),
        lambda prefix: (prefix / "lib/python3.15/site-packages/plugin.pth").write_text("/elsewhere\n"),
    ],
    ids=["pyvenv", "interpreter-link", "entry-point", "pth"],
)
def test_the_signature_sees_the_interpreter_entry_points_and_path_files(tmp_path: Path, change):
    prefix = tool(tmp_path)
    (prefix / "pyvenv.cfg").write_text("home = /usr/bin\nversion = 3.15.0\n")
    (prefix / "bin").mkdir()
    (prefix / "bin/python").symlink_to("/usr/bin/false")
    (prefix / "bin/hz").write_text("#!/bin/sh\n")
    (prefix / "lib/python3.15/site-packages/plugin.pth").write_text("/somewhere\n")
    before = signature(prefix)
    change(prefix)
    assert signature(prefix) != before


@pytest.mark.parametrize(
    ("polled", "verifies"),
    [("polled_core_version", "installed_core_version"), ("polled_fingerprint", "startup_fingerprint")],
)
def test_the_installation_polls_without_verifying_every_time(tmp_path: Path, monkeypatch, polled, verifies):
    installation = Installation(None, prefix=tool(tmp_path), uv="uv")  # pyright: ignore[reportArgumentType]
    asked = Asked()
    monkeypatch.setattr(installation, verifies, asked)
    assert {getattr(installation, polled)() for _ in range(10)} == {"1.0.0"}
    assert asked.times == 1


@pytest.fixture
def installation(tmp_path: Path, monkeypatch) -> tuple[Installation, Asked]:
    """A real installation whose costly version verification is counted."""
    installed = Installation(None, prefix=tool(tmp_path), uv="uv")  # pyright: ignore[reportArgumentType]
    asked = Asked("0.0.1")
    monkeypatch.setattr(installed, "installed_core_version", asked)
    return installed, asked


def test_the_web_update_view_sees_an_update_on_the_next_poll(installation):
    from heinzel.heads.web._updates import _installed_core

    installed, asked = installation
    assert [_installed_core(installed) for _ in range(5)] == ["0.0.1"] * 5
    assert asked.times == 1
    site = installed.prefix / "lib/python3.15/site-packages"
    (site / "heinzel-1.0.0.dist-info").rename(site / "heinzel-99.0.0.dist-info")
    asked.answer = "99.0.0"
    assert _installed_core(installed) == "99.0.0"
    assert asked.times == 2


def test_the_web_views_recover_on_the_next_poll_after_a_refusal(installation):
    from heinzel.heads.web._updates import _installed_core
    from heinzel.modules.system.client._workspace_version import _installed

    installed, asked = installation
    kernel = SimpleNamespace(resolve=lambda _type: installed)
    asked.answer = HeinzelError("The installed tool changed during version inspection")
    assert _installed_core(installed) is None
    assert _installed(kernel).version is None
    asked.answer = "99.0.0"  # the tool settled; nothing the signature sees changed
    assert _installed_core(installed) == "99.0.0"
    assert _installed(kernel).version == "99.0.0"
    assert asked.times == 3
