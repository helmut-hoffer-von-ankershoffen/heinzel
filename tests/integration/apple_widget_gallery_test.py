"""Every chat widget draws in every size and state, its taps land in the right chat, and a locked phone says no word."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="The widgets are compiled with Xcode's toolchain"),
    pytest.mark.timeout(300),
]
ROOT = Path(__file__).resolve().parents[2]
SCOPE = "a" * 64


def chat(index: int) -> str:
    return f"heinzel://app/chat/{SCOPE}/hz-{index:026d}"


def write(index: int) -> str:
    return f"heinzel://app/write/{SCOPE}/hz-{index:026d}"


def check_write_speech(tmp_path: Path, opens: dict[str, list[str]]) -> None:
    speech = json.loads((tmp_path / "speech.json").read_text(encoding="utf-8"))
    question = "Shall I book the train at 9:12, or do you want to sleep in?"
    primary = {"Read conversation with Mika", "Reply to Mika", question}
    for name, first in (("write-M-c-five", "Nora"), ("write-reordered-M", "Sam")):
        assert primary.issubset(speech[name])
        alternates = [line for line in speech[name] if line.startswith("Write to")]
        assert alternates[0] == f"Write to {first}"
        recipients = ["Mika", "Nora", "Sam", "Lea", "Kai"]
        assert opens[name][3:] == [write(recipients.index(line.removeprefix("Write to "))) for line in alternates]
        assert len(alternates) == 4
    assert any(line.startswith("As of ") and question in line for line in speech["write-M-g-hour-old"])
    assert "Write to Otto" in speech["write-wake-M"]
    assert any(line.startswith("Scheduled ") and any(c.isdigit() for c in line) for line in speech["write-wake-M"])
    for private in ("write-redacted-S", "write-redacted-M", "write-dimmed-M", "lock-write-c-five", "write-standby-S"):
        assert speech[private] == ["Write to a Heinzel"]


def test_every_chat_widget_draws_and_each_tap_lands_in_its_chat(tmp_path: Path) -> None:
    command = [sys.executable, str(ROOT / "tests/apple_widget_gallery.py"), str(tmp_path)]
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False, timeout=scaled(280))
    assert done.returncode == 0, done.stdout[-1500:] + done.stderr[:4500]
    assert "PASS: no words of a chat on the Lock Screen or in StandBy" in done.stdout
    assert "PASS: no state without its age" in done.stdout
    opens = json.loads((tmp_path / "links.json").read_text(encoding="utf-8"))
    check_write_speech(tmp_path, opens)
    picker, prompt, workspace = (f"heinzel://app/{place}" for place in ("choose-heinzel", "write-prompt", "workspace"))
    # Who waits is first: Mika (0) asks, Lea (3) wants a yes, Bruno (7) is stuck, then who is at work.
    assert opens["list-M-c-five"] == [picker, chat(0), chat(3), picker]
    assert opens["list-L-c-five"] == [picker, prompt, *map(chat, (0, 3, 1, 4, 2))]
    assert opens["list-XL-d-fifteen"][:5] == [picker, prompt, chat(0), chat(3), chat(7)]
    assert opens["list-XL-d-fifteen"][-1] == picker
    assert len(opens["list-XL-d-fifteen"]) == 2 + 10 + 1
    # The last one written to gets the message; a tap on another face writes to that one.
    assert opens["write-M-c-five"] == [write(0), chat(0), *map(write, range(5))]
    for size in ("S", "M"):
        assert opens[f"write-selected-{size}"] == [write(2), chat(2), write(2)]
        assert opens[f"write-redacted-{size}"] == opens[f"write-dimmed-{size}"] == [write(2)]
        choices = [] if size == "S" else list(map(write, range(1, 6)))
        assert opens[f"write-large-type-{size}"] == [write(0), chat(0), write(0), *choices]
        assert opens[f"write-foreign-{size}"] == ["heinzel://app/workspaces"]
    assert opens["write-wake-M"] == [write(5), chat(5), write(5)]
    for case in ("removed", "retired", "invalid-scope"):
        assert opens[f"write-{case}"] == ["heinzel://app/workspaces"]
    assert opens["one-M-c-five"] == [chat(2), write(2)]
    # The attention card reserves the body for the first request. Its second link opens the next waiting chat.
    assert opens["attention-S-c-five"] == [chat(0)]
    assert opens["attention-M-c-five"] == [chat(0), chat(3)]
    assert opens["attention-M-f-nobody-waits"] == [chat(1)]
    assert opens["attention-M-partial"] == opens["lock-wide-partial"] == [picker]
    for family in ("circle", "wide", "line"):
        assert opens[f"lock-{family}-private"] == [picker]
    for state in ("b-one", "c-five", "d-fifteen", "e-long-names", "g-hour-old", "h-no-faces-yet"):
        # A card with one tap is in the chat of the Heinzel it shows, on the Lock Screen and in StandBy too.
        for card in ("list-S", "lock-circle", "lock-wide", "lock-line", "standby"):
            assert opens[f"{card}-{state}"] == [chat(0)], (card, state)
        assert opens[f"write-S-{state}"] == [write(0), chat(0), write(0)]
        assert opens[f"lock-write-{state}"] == [write(0)]
    # Nobody waits: the small card shows who is at work, the Lock Screen names nobody.
    assert opens["list-S-f-nobody-waits"] == [chat(1)]
    assert opens["lock-wide-f-nobody-waits"] == [picker]
    for state in ("a-nobody", "i-never-set-up"):
        assert opens[f"list-S-{state}"] == opens[f"one-M-{state}"] == [workspace]
        assert opens[f"write-S-{state}"] == [prompt]
    # Nothing known yet: no link names a Heinzel.
    for name, links in opens.items():
        if name.endswith(("a-nobody", "i-never-set-up", "j-loading")):
            assert not [link for link in links if SCOPE in link], name


def test_a_mac_widget_that_asks_no_hz_keeps_a_state_for_a_day_at_most(tmp_path: Path) -> None:
    probe = "import sys; from pathlib import Path; from tests.apple_widget_gallery import GALLERY, build; "
    probe += "print(build(Path(sys.argv[1]), GALLERY / 'oldest.swift', mac=True, seconds=float(sys.argv[2])))"
    command = [sys.executable, "-c", probe, str(tmp_path), str(scaled(200))]
    made = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False, timeout=scaled(220))
    assert made.returncode == 0, made.stdout[-3000:] + made.stderr[-3000:]
    program = made.stdout.strip().splitlines()[-1]
    done = subprocess.run([program], capture_output=True, text=True, check=False, timeout=scaled(60))
    assert done.returncode == 0, done.stderr[-3000:]
    assert "PASS: no widget keeps a state longer than a day" in done.stdout
