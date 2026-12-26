"""The scene of a proof finds a port that is free twice, also when another program holds the first number it gets."""

import errno
import socket

import pytest

from heinzel.modules.work import _adapter_scene as scene

pytestmark = pytest.mark.unit


def test_a_port_taken_for_datagrams_is_passed_over(monkeypatch: pytest.MonkeyPatch) -> None:
    real = socket.create_server
    taken = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    taken.bind(("127.0.0.1", 0))
    asked: list[int] = []

    def first_the_taken_one(address: tuple[str, int]) -> socket.socket:
        asked.append(address[1])
        return real(taken.getsockname() if len(asked) == 1 else address)

    monkeypatch.setattr(socket, "create_server", first_the_taken_one)
    tcp, udp = scene.one_port_twice()
    with taken, tcp, udp:
        assert len(asked) > 1
        assert tcp.getsockname() == udp.getsockname() != taken.getsockname()


def test_another_fault_is_not_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    class Refusing(socket.socket):
        def bind(self, address: object) -> None:
            if self.type == socket.SOCK_DGRAM:
                raise PermissionError(errno.EPERM, "not allowed")
            super().bind(address)  # type: ignore[arg-type]

    monkeypatch.setattr(socket, "socket", Refusing)
    with pytest.raises(PermissionError):
        scene.one_port_twice()


def test_it_gives_up_when_no_port_is_free_for_both(monkeypatch: pytest.MonkeyPatch) -> None:
    class Taken(socket.socket):
        def bind(self, address: object) -> None:
            if self.type == socket.SOCK_DGRAM:
                raise OSError(errno.EADDRINUSE, "taken")
            super().bind(address)  # type: ignore[arg-type]

    monkeypatch.setattr(socket, "socket", Taken)
    with pytest.raises(OSError, match="No port is free for both"):
        scene.one_port_twice()
