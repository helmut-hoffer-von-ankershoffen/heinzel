"""What an approval card says (ADR 0193): who would do what, with every value; the words come from hz, never from the
model that proposed it."""

from datetime import UTC, datetime
from typing import Annotated

import pytest
from pydantic import Field

from heinzel import Module
from heinzel.kernel._browser import QUOTED_NOTICE
from heinzel.modules.system.runner.chat._card import spoken
from heinzel.modules.system.runner.chat._models import ChatAction

pytestmark = pytest.mark.unit


def shop() -> Module:
    module = Module("shop", "Test-only.")

    @module.operation(read_only=False)
    def order(  # noqa: PLR0913, PLR0917 - one of each kind of value
        what: str,
        gift_wrap: bool = False,
        notes: Annotated[list[str] | None, Field(description="Notes.")] = None,
        place: Annotated[str | None, Field(json_schema_extra={"x-left-out": "Your usual address"})] = None,
        coupon: str | None = None,
        kind: str = "letter",
    ) -> None:
        """Order something from `shop`; this may cost money."""

    @module.operation(read_only=False)
    def nfc() -> None:
        """NFC tags: write one."""

    return module


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True, shop=shop())


def action(module: str, operation: str, tool: str = "", command: str = "", **arguments: object) -> ChatAction:
    return ChatAction(
        id="a1",
        tool=tool or f"{module}_{operation}",
        module=module,
        operation=operation,
        command=command,
        arguments=arguments,  # type: ignore[arg-type]
        proposed=datetime(2026, 12, 24, tzinfo=UTC),
    )


def values(card: tuple[str, str, list]) -> dict[str, str]:
    return {each.name: each.value for each in card[2]}


def test_a_work_item_is_filed_in_plain_words_with_its_whole_text(kernel):
    text = "It stops.\n\n" + "word " * 2000 + "end"
    card = spoken(kernel, action("tracker", "file", title="Export stops", text=text))
    assert card[0] == "file a work item in your tracker, in your name"
    assert values(card) == {
        "Title": "Export stops",
        "Text": text,
        "Kind": "task",
        "Project": "The first one in your settings",
    }


def test_no_value_is_left_out_that_decides_what_happens(kernel):
    card = spoken(kernel, action("shop", "order", what="Paper", notes=["Red", "Small"]))
    assert values(card) == {
        "What": "Paper",
        "Gift wrap": "No",
        "Notes": "Red\nSmall",
        "Place": "Your usual address",
        "Kind": "letter",
    }
    assert card[:2] == ("order something from shop", "This may cost money.")
    assert spoken(kernel, action("shop", "nfc"))[:2] == ("NFC tags", "Write one.")


def test_a_value_the_operation_does_not_know_is_shown_too(kernel):
    assert values(spoken(kernel, action("shop", "order", what="Paper", secret_extra=1)))["Secret extra"] == "1"


def test_an_operation_hz_no_longer_knows_has_no_words_and_keeps_its_values(kernel):
    assert spoken(kernel, action("gone", "away", x="1")) == ("", "", spoken(None, action("gone", "away", x="1"))[2])
    assert values(spoken(None, action("gone", "away", x="1"))) == {"X": "1"}


def test_a_found_server_s_tool_is_named_as_such_and_can_t_write_the_sentence(kernel):
    card = spoken(
        kernel, action("mcp:claude:1", "send\nit", tool="mcp__post__send\nit", body={"to": ["a"]}, hidden="a\u202eb")
    )
    assert card[0] == "use “send it” of the connected server “post”"
    assert values(card)["Body"].startswith("{\n")
    assert "\u202e" not in values(card)["Hidden"]


def test_a_browser_action_shows_the_gate_s_own_sentence_instead_of_a_fingerprint(kernel):
    sentence = f'Click button "Send" on example.com. {QUOTED_NOTICE}'
    card = spoken(kernel, action("ui.browser", "click", command=sentence, ref="e1", expected="f" * 64))
    assert card[0] == "do this on a web page"
    assert values(card) == {"What": sentence}


def test_hz_s_own_bookkeeping_is_for_the_details(kernel):
    given = {"session_id": "hz-1", "request_id": "r", "expected_revision": 3, "action": "pause"}
    assert values(spoken(kernel, action("heinzel", "schedule-control", **given))) == {"Action": "pause"}
    assert "Session id" in values(spoken(kernel, action("shop", "order", what="Paper", session_id="hz-1")))
