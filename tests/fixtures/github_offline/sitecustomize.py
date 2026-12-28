"""Keeps an `hz` that a test starts, and its Python children, from asking GitHub, updates.heinzel.team or a map.

With this folder on PYTHONPATH, Python imports this file when it starts. All the machines behind one address share
GitHub's 60 anonymous requests an hour, and a browser test that opens every page used up to ten of them. In the test's
own process `_github_api_offline` in tests/conftest.py does the same.
"""

import socket

_lookup = socket.getaddrinfo


_NAMES = ("api.github.com", "updates.heinzel.team", "photon.komoot.io")
_REFUSED = {*_NAMES, *(name.encode() for name in _NAMES)}


def _offline(host, *args, **kwargs):
    if host in _REFUSED:
        msg = f"the suite stays offline: an hz started by a test asked {host}"
        raise OSError(msg)
    return _lookup(host, *args, **kwargs)


socket.getaddrinfo = _offline
