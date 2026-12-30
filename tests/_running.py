"""Which tests of a session run now, kept in a file for scripts/steps.py."""

from __future__ import annotations

import json
import os

import pytest


class Running:
    """Keep in a file which tests run now: scripts/steps.py says it at the end, also of a run that was killed."""

    def __init__(self, path: str) -> None:
        self._file = os.open(path, os.O_WRONLY)
        self._running: list[str] = []
        self._wrong: list[str] = []
        self._done = self._total = 0
        self._last = self._stopped = ""

    def _write(self) -> None:
        names = {"running": self._running, "wrong": self._wrong[:5]}
        said = {key: [name.split("[", 1)[0] for name in found] for key, found in names.items()}
        said |= {"done": self._done, "total": self._total, "last": self._last, "stopped": self._stopped}
        text = json.dumps(said).encode()
        os.pwrite(self._file, text, 0)
        os.ftruncate(self._file, len(text))

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        self._total = self._total or len(session.items)

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, node: object, ids: list[str]) -> None:
        del node
        self._total = len(ids)

    def pytest_runtest_logstart(self, nodeid: str, location: object) -> None:
        del location
        if not self._stopped:
            self._running.append(nodeid)
            self._write()

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.failed and report.nodeid not in self._wrong:
            self._wrong.append(report.nodeid)

    def pytest_runtest_logfinish(self, nodeid: str, location: object) -> None:
        del location
        if not self._stopped and nodeid in self._running:
            self._running.remove(nodeid)
            self._done, self._last = self._done + 1, nodeid.split("[", 1)[0]
            self._write()

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node: object, error: object) -> None:
        """The first worker that stops at the session limit: the others are still at their tests."""
        del error
        output = getattr(node, "workeroutput", {})
        self._stop(output.get("shouldfail") or output.get("shouldstop"))

    def pytest_keyboard_interrupt(self, excinfo: pytest.ExceptionInfo[BaseException]) -> None:
        self._stop(str(excinfo.value) or excinfo.typename)

    @pytest.hookimpl(tryfirst=True)
    def pytest_sessionfinish(self, session: pytest.Session) -> None:
        self._stop(session.shouldfail or session.shouldstop)

    def _stop(self, reason: object) -> None:
        self._stopped = self._stopped or str(reason or "")
        self._write()
