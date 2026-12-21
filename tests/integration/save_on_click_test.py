"""A plugin view's declared write saves on click through the web head, as a confirmed one does (ADR 0186)."""

from datetime import UTC, datetime
from typing import Annotated

import pytest
from pydantic import BaseModel, Field

from heinzel import Module, RunOperation
from heinzel.heads import api, web
from heinzel.heads._exposure import exposed
from heinzel.testing.heads import operate

pytestmark = pytest.mark.integration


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

    class Kept(BaseModel):
        note: str
        at: datetime

    @module.operation(read_only=False, private=True, agents="never", reversible=True, consent="click")
    def stow(note: Annotated[str, Field(description="The note.")]) -> Kept:
        """Keep a note and say when."""
        return Kept(note=note, at=datetime(2026, 1, 1, tzinfo=UTC))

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


def _keep_call(kernel) -> dict:
    views = operate("web", kernel, "system.ui.views")
    assert views.status == 200, views.detail
    return views.payload[0]["actions"]["keep"]["call"]


def test_the_web_head_says_how_to_ask_and_records_the_person_s_choice(make_kernel, notes):
    kernel = make_kernel(builtins=True, notes=notes)
    call = _keep_call(kernel)
    assert (call["consent"], call["consent_operation"]) == ("offer", "notes:keep")
    plugin = call["consent_plugin"]
    allowed = operate("web", kernel, "system.ui.save-on-click", plugin=plugin, state="on", operation="notes:keep")
    assert allowed.status == 200, allowed.detail
    assert allowed.payload[0]["actions"][0]["saves"] is True
    call = _keep_call(kernel)
    assert call["consent"] == "click"
    # The click runs the operation the dialog would, on the same web path.
    assert call["path"] == "/notes/keep"
    assert operate("web", kernel, "notes.keep", note="hi").status == 200
    assert operate("web", kernel, "notes.read").payload == ["hi"]
    off = operate("web", kernel, "system.ui.save-on-click", plugin=plugin, state="off")
    assert off.payload[0]["on"] is False
    assert _keep_call(kernel)["consent"] is None


def test_a_click_operation_s_model_result_reaches_the_web_head_as_plain_data(make_kernel, notes):
    kernel = make_kernel(builtins=True, notes=notes)
    stowed = operate("web", kernel, "notes.stow", note="hi")
    assert stowed.status == 200, stowed.detail
    assert stowed.payload == {"note": "hi", "at": "2026-01-01T00:00:00Z"}


def test_neither_the_choice_nor_the_listing_is_on_the_unauthenticated_head(make_kernel, notes):
    kernel = make_kernel(builtins=True, notes=notes)
    rest = {item.name for item in exposed(kernel, api.HEAD)}
    assert not {"system_ui_saves_on_click", "system_ui_save_on_click", "notes_keep"} & rest
    assert {"system_ui_saves_on_click", "system_ui_save_on_click"} <= {item.name for item in exposed(kernel, web.HEAD)}


def test_an_agent_can_neither_switch_saving_on_click_nor_run_a_click_write(make_kernel, notes):
    kernel = make_kernel(builtins=True, notes=notes)
    plugin = _keep_call(kernel)["consent_plugin"]
    switched = operate("mcp", kernel, "system.ui.save-on-click", plugin=plugin, state="on")
    kept = operate("mcp", kernel, "notes.keep", note="hi")
    assert (switched.status, kept.status) == (1, 1), (switched.detail, kept.detail)
    assert _keep_call(kernel)["consent"] == "offer"
    assert operate("web", kernel, "notes.read").payload == []
