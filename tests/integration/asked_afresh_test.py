"""A read the person asked for afresh (a pull at the page's top, Refresh) tells its operation so."""

import pytest
from fastapi.testclient import TestClient

from heinzel import Module
from heinzel.heads import api
from heinzel.services.core._afresh import HEADER, asked_afresh

pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    ("headers", "afresh"),
    [
        ({HEADER: "1"}, True),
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

    client = TestClient(api.build(make_kernel(diary=module), head="web", token="fixture"), base_url="http://localhost")
    answer = client.get("/diary/show", headers={"Authorization": "Bearer fixture", **headers})
    assert answer.json() == {"afresh": afresh}
    assert not asked_afresh()
