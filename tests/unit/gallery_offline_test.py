"""The offline gallery's guard counts every way out; hz's question to its own table of routes is the one exception."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.unit

GUARD = Path(__file__).resolve().parents[1] / "fixtures" / "gallery_offline"
UDP = "s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)"
UDP6 = "s = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)"
TCP = "s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)"


def _asked(tmp_path: Path, way: str, call: str) -> tuple[str, int]:
    """The error a call ends with under the guard, and how many requests the guard counted."""
    log = tmp_path / "denied"
    script = f"import socket\n{way}\ntry:\n    {call}\nexcept OSError as error:\n    print(type(error).__name__)"
    ran = subprocess.run(
        [sys.executable, "-c", script],
        env=os.environ
        | {"PYTHONPATH": str(GUARD), "HZ_GALLERY_DENIAL_LOG": str(log), "HZ_GALLERY_INITIALIZED": str(tmp_path / "on")},
        capture_output=True,
        text=True,
        check=True,
        timeout=scaled(30),
    )
    return ran.stdout.strip(), len(log.read_text(encoding="utf-8").splitlines()) if log.exists() else 0


@pytest.mark.parametrize(("way", "address"), [(UDP, ("192.0.2.1", 9)), (UDP6, ("2001:db8::1", 9))])
def test_the_question_to_the_table_of_routes_is_refused_and_not_counted(tmp_path, way, address):
    assert _asked(tmp_path, way, f"s.connect({address!r})") == ("OSError", 0)


@pytest.mark.parametrize(
    ("way", "call"),
    [
        (TCP, "s.connect(('192.0.2.1', 9))"),
        (UDP, "s.connect(('192.0.2.1', 53))"),
        (UDP, "s.connect(('192.0.2.2', 9))"),
        (UDP, "s.connect_ex(('192.0.2.1', 9))"),
        (UDP, "s.sendto(b'x', ('192.0.2.1', 9))"),
        (UDP, "s.sendmsg([b'x'], [], 0, ('192.0.2.1', 9))"),
        (UDP6, "s.sendto(b'x', ('2001:db8::1', 9))"),
    ],
)
def test_every_other_way_out_is_refused_and_counted(tmp_path, way, call):
    assert _asked(tmp_path, way, call) == ("PermissionError", 1)
