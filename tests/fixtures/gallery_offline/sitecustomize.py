"""Deny Python network clients in the synthetic gallery backend and its Python children.

This is a test fixture, not an OS security boundary. The backend does not need
outbound IP connections; the browser connects to it from a separate process.
"""

import errno
import os
import pathlib
import socket


def denied(*_args, **_kwargs):
    with pathlib.Path(os.environ["HZ_GALLERY_DENIAL_LOG"]).open("a", encoding="utf-8") as log:
        log.write("blocked outbound request\n")
    msg = "gallery fixture denies outbound network"
    raise PermissionError(msg)


_connect = socket.socket.connect
_connect_ex = socket.socket.connect_ex
_sendto = socket.socket.sendto
_sendmsg = socket.socket.sendmsg


# hz asks its own table of routes whether there is a way out: a datagram socket "connected" to one of these addresses,
# which belong to nobody (RFC 5737, RFC 3849), sends nothing. It is refused like all else, but it is no request. Only
# this one call is meant: a stream, any other address or port, and every send to these two are logged as requests.
ROUTE_QUESTIONS = {("192.0.2.1", 9), ("2001:db8::1", 9)}


def connect(sock, address):
    if sock.type == socket.SOCK_DGRAM and address in ROUTE_QUESTIONS:
        raise OSError(errno.ENETUNREACH, "gallery fixture has no network")
    return denied() if sock.family in (socket.AF_INET, socket.AF_INET6) else _connect(sock, address)


def connect_ex(sock, address):
    return denied() if sock.family in (socket.AF_INET, socket.AF_INET6) else _connect_ex(sock, address)


def sendto(sock, *args):
    return denied() if sock.family in (socket.AF_INET, socket.AF_INET6) else _sendto(sock, *args)


def sendmsg(sock, buffers, ancdata=(), flags=0, address=None):
    if address is not None and sock.family in (socket.AF_INET, socket.AF_INET6):
        return denied()
    return _sendmsg(sock, buffers, ancdata, flags, *(() if address is None else (address,)))


socket.socket.connect = connect
socket.socket.connect_ex = connect_ex
socket.socket.sendto = sendto
socket.socket.sendmsg = sendmsg
socket.getaddrinfo = denied

with pathlib.Path(os.environ["HZ_GALLERY_INITIALIZED"]).open("w", encoding="utf-8") as marker:
    marker.write("gallery network denial active\n")
