"""A polled view verifies the installed tool once per change, not once per poll."""

from pathlib import Path

import pytest

from heinzel.services.install._installation import Installation
from heinzel.services.install._polled import Polled
from heinzel.spec._errors import HeinzelError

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


def test_a_refusal_is_kept_like_an_answer(tmp_path: Path):
    asked, polled = Asked(HeinzelError("not verified")), Polled[str](lifetime=300)
    for _ in range(3):
        with pytest.raises(HeinzelError, match="not verified"):
            polled.get(tool(tmp_path) if not asked.times else tmp_path, asked)
    assert asked.times == 1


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
