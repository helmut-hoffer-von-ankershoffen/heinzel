"""A plugin view's declared write saves on click through the web head, as a confirmed one does (ADR 0186)."""

from typing import Annotated

import pytest
from fastapi.testclient import TestClient
from pydantic import Field

from heinzel import Module, RunOperation
from heinzel.heads import api, web
from heinzel.heads._exposure import exposed

pytestmark = pytest.mark.integration
TOKEN = "synthetic-save-on-click-test-session"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def notes(tmp_path) -> Module:
    module = Module("notes", "Notes.")
    saved: list[str] = []

    @module.operation
    def read() -> list[str]:
        """Read the notes."""
        return saved

    @module.operation(read_only=False, private=True, agents="never", reversible=True, consent="click")
    def keep(note: Annotated[str, Field(description="The note.")]) -> int:
        """Keep a note."""
        saved.append(note)
        return len(saved)

    bundle = tmp_path / "desk"
    bundle.mkdir()
    (bundle / "index.js").write_text("export default sdk => () => null;")
    module.view(
        bundle,
        abi=1,
        name="desk",
        source="read",
        title="Desk",
        fallback="Use the CLI.",
        actions={"keep": RunOperation(operation="keep", inputs=("note",))},
    )
    return module


def test_the_web_head_says_how_to_ask_and_records_the_person_s_choice(make_kernel, notes):
    kernel = make_kernel(builtins=True, notes=notes)
    client = TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url="http://127.0.0.1:8000")
    assert client.get("/api/system/ui/saves-on-click").status_code == 401
    call = client.get("/api/system/ui/views", headers=AUTH).json()[0]["actions"]["keep"]["call"]
    assert (call["consent"], call["consent_operation"]) == ("offer", "notes:keep")
    plugin = call["consent_plugin"]
    allowed = client.post(
        "/api/system/ui/save-on-click", headers=AUTH, json={"plugin": plugin, "state": "on", "operation": "notes:keep"}
    )
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()[0]["actions"][0]["saves"] is True
    call = client.get("/api/system/ui/views", headers=AUTH).json()[0]["actions"]["keep"]["call"]
    assert call["consent"] == "click"
    # The click runs the call the dialog would: the same stream endpoint, the same operation.
    answer = client.post(f"/api/stream{call['path']}", headers=AUTH, json={"note": "hi"})
    assert answer.status_code == 200
    assert "event: result" in answer.text
    assert client.get("/api/notes/read", headers=AUTH).json() == ["hi"]
    off = client.post("/api/system/ui/save-on-click", headers=AUTH, json={"plugin": plugin, "state": "off"})
    assert off.json()[0]["on"] is False
    assert client.get("/api/system/ui/views", headers=AUTH).json()[0]["actions"]["keep"]["call"]["consent"] is None


def test_neither_the_choice_nor_the_listing_is_on_the_unauthenticated_head(make_kernel, notes):
    kernel = make_kernel(builtins=True, notes=notes)
    rest = {item.name for item in exposed(kernel, api.HEAD)}
    assert not {"system_ui_saves_on_click", "system_ui_save_on_click", "notes_keep"} & rest
    assert {"system_ui_saves_on_click", "system_ui_save_on_click"} <= {item.name for item in exposed(kernel, web.HEAD)}
