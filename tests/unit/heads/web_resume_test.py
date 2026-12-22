"""The restart handover: tokens go through an inherited pipe; what an older version wrote is still read (bead 7mweu)."""

import json
import os

import pytest

from heinzel.heads import web
from heinzel.heads.web import _resume, _serve

pytestmark = pytest.mark.unit
TOKEN = "s" * 43
BRIDGE = "b" * 43


def piped(content: bytes) -> int:
    reader, writer = os.pipe()
    os.write(writer, content)
    os.close(writer)
    return reader


def closed(descriptor: int) -> bool:
    try:
        os.fstat(descriptor)
    except OSError:
        return True
    return False


@pytest.mark.parametrize("bridge", [BRIDGE, None])
def test_the_variable_names_descriptors_only_and_the_pipe_is_read_once(bridge):
    value, reader = _resume.offer(7, TOKEN, bridge)
    assert value == f"7:pipe-{reader}"
    assert os.get_inheritable(reader)
    assert _resume.accept(value, None) == (f"7:{TOKEN}", bridge)
    assert closed(reader)  # nothing the server starts later can read it
    assert _resume.accept(value, None) == ("7:", None)


@pytest.mark.parametrize("bridge", [BRIDGE, None])
def test_what_an_older_running_version_hands_over_is_still_read(bridge):
    assert _resume.accept(f"7:{TOKEN}", bridge) == (f"7:{TOKEN}", bridge)
    assert _resume.accept(None, bridge) == (None, bridge)


@pytest.mark.parametrize("content", [b"", b"not json", b"[]", b'{"token": 1, "bridge": 2}'])
def test_a_pipe_without_a_handover_hands_over_only_the_socket(content):
    reader = piped(content)
    assert _resume.accept(f"7:pipe-{reader}", BRIDGE) == ("7:", None)  # no version writes a pipe and the variable
    assert closed(reader)


def test_an_open_empty_pipe_never_blocks_the_start():
    reader, writer = os.pipe()
    try:
        assert _resume.accept(f"7:pipe-{reader}", None) == ("7:", None)
    finally:
        os.close(writer)


def test_a_descriptor_that_is_no_handover_pipe_is_left_alone(tmp_path):
    path = tmp_path / "other"
    path.write_text(json.dumps({"token": TOKEN}))
    with path.open("rb") as other:
        assert _resume.accept(f"7:pipe-{other.fileno()}", None) == ("7:", None)
        assert not closed(other.fileno())
    assert _resume.accept("7:pipe-0", None) == ("7:", None)
    assert not closed(0)


def test_an_unusable_pipe_starts_a_fresh_session_on_the_port_at_once(monkeypatch):
    monkeypatch.setattr(web, "wait_for_port", lambda *_: pytest.fail("waited for its own port"))
    with web.free_socket() as listener:
        port = listener.getsockname()[1]
        resume, _ = _resume.accept(f"{os.dup(listener.fileno())}:pipe-{piped(b'not json')}", None)
        sock, token, resumed = web._session(resume, port)
        with sock:
            assert sock.getsockname()[1] == port
            assert web.TOKEN_PATTERN.match(token)
            assert not resumed


def test_a_failed_replacement_closes_the_pipe_and_names_no_token():
    offered = []

    def refuse(_executable, _command, environment):
        offered.append(int(environment["HEINZEL_UI_RESUME"].partition(":pipe-")[2]))
        msg = "exec refused"
        raise OSError(msg)

    handover = _serve._Handover(None, TOKEN, lambda: BRIDGE, refuse, pending=lambda: False)
    handover.fd = 7
    with pytest.raises(OSError, match=r"^exec refused$"):
        handover.take_over()
    assert closed(offered[0])


def test_an_oversized_handover_is_refused_before_a_pipe_is_made():
    with pytest.raises(ValueError, match="too large") as refused:
        _resume.offer(7, "t" * 5000, None)
    assert "ttt" not in str(refused.value)
