"""A read the person asked for afresh (a pull at the page's top, Refresh) tells its operation so."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from heinzel import Module, asked_afresh
from heinzel.heads import api
from heinzel.services.core._afresh import HEADER

pytestmark = pytest.mark.integration
ASKED = {HEADER: "1"}


def _reader(make_kernel, module):
    """Read one address of `module` as the web app does, with these headers more."""
    app = api.build(make_kernel(**{module.name: module}), head="web", token="fixture")
    client = TestClient(app, base_url="http://localhost")
    return lambda path, headers: client.get(path, headers={"Authorization": "Bearer fixture", **headers}).json()


@pytest.mark.parametrize(
    ("headers", "afresh"),
    [
        (ASKED, True),
        ({}, False),
        # A browser adds this to every read it keeps nothing of, such as each poll of the calendar.
        ({"Cache-Control": "no-cache", "Pragma": "no-cache"}, False),
    ],
)
def test_an_operation_knows_that_a_person_asked_afresh(make_kernel, headers, afresh):
    module = Module("diary", "A fixture source.")

    @module.operation(private=True)
    def show() -> dict[str, bool]:
        """What the call was."""
        return {"afresh": asked_afresh()}

    assert _reader(make_kernel, module)("/diary/show", headers) == {"afresh": afresh}
    assert not asked_afresh()


def test_a_plugin_that_keeps_its_answer_reads_once_however_many_pull(make_kernel):
    """The rule of docs/PLUGIN_AUTHORING.md in a made-up plugin that keeps an answer for 240 seconds."""
    module = Module("cards", "A fixture source that keeps its answer.")
    pulls = 5
    lock, reads, here = threading.Lock(), [], threading.Semaphore(0)
    kept: dict[str, float] = {}

    @module.operation(private=True)
    def show() -> dict[str, int]:
        """The kept answer, or a new one."""
        here.release()
        with lock:
            if not kept or time.monotonic() - kept["at"] >= 240 or asked_afresh(since=kept["at"]):
                if reads:  # the read after the pulls: it ends when all of them wait for it
                    assert all(here.acquire(timeout=10) for _ in range(pulls))
                reads.append(asked_afresh())
                kept["at"] = time.monotonic()
            return {"read": len(reads)}

    read = _reader(make_kernel, module)
    assert [read("/cards/show", {}) for _ in range(3)] == [{"read": 1}] * 3
    while here.acquire(blocking=False):
        pass
    with ThreadPoolExecutor(pulls) as fingers:
        answers = list(fingers.map(lambda _: read("/cards/show", ASKED), range(pulls)))
    assert answers == [{"read": 2}] * pulls
    assert read("/cards/show", {}) == {"read": 2}
    assert reads == [False, True]
