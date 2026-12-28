"""What an approval card says (ADR 0193): who would do what, with every value; the words come from hz, never from the
model that proposed it."""

from datetime import UTC, datetime
from typing import Annotated

import pytest
from pydantic import Field

from heinzel import Module
from heinzel.kernel import exposed
from heinzel.kernel._browser import QUOTED_NOTICE
from heinzel.modules.system.runner.chat._card import spoken
from heinzel.modules.system.runner.chat._models import ChatAction
from heinzel.modules.system.runner.chat._policy import NEVER, canonical
from heinzel.modules.tracker._service import LABEL

pytestmark = pytest.mark.unit

SYNC = "Show what the shop recommends; with --yes, buy it."


def shop() -> Module:
    module = Module("shop", "Test-only.")

    @module.operation(read_only=False)
    def order(  # noqa: PLR0913, PLR0917 - one of each kind of value
        what: str,
        gift_wrap: bool = False,
        notes: Annotated[list[str] | None, Field(description="Notes.")] = None,
        place: str | None = None,
        coupon: str | None = None,
        kind: str = "letter",
        colours: tuple[str, ...] = (),
    ) -> None:
        """Order something from `shop`; this may cost money."""

    @module.operation(read_only=False)
    def nfc() -> None:
        """NFC tags: write one."""

    @module.operation(read_only=False)
    def sync() -> None:
        """Show what the shop recommends; with --yes, buy it."""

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
    card = spoken(kernel, action("tracker", "file", title="Export stops", text=text, project="App"))
    assert card[0] == "file a work item in your tracker, in your name"
    assert card[1] == f"It gets the label {LABEL} and its kind."
    assert values(card) == {"Title": "Export stops", "Text": text, "Kind": "task", "Project": "App"}


def test_no_value_is_left_out_that_decides_what_happens(kernel):
    card = spoken(kernel, action("shop", "order", what="Paper", notes=["Red", "Small"], place=None, coupon=""))
    assert values(card) == {
        "What": "Paper",
        "Gift wrap": "No",
        "Notes (2)": "Red\nSmall",
        "Coupon": "empty",
        "Kind": "letter",
    }
    # Without a place it does the same, so nobody has to read of it; an empty coupon is not what it takes by itself.
    assert {each.name for each in card[2] if each.own} == {"Coupon"}  # a coupon called "empty" is not that
    assert card[:2] == ("order something from shop", "This may cost money.")
    assert spoken(kernel, action("shop", "nfc"))[:2] == ("NFC tags", "Write one.")


def test_an_empty_value_is_only_left_out_where_it_changes_nothing(kernel):
    """What clears something, or has to be there, is on the card also when it is empty."""
    card = spoken(kernel, action("shop", "order", what="", notes=[], kind="", gift_wrap=None))
    assert {each.name: each.value for each in card[2] if each.own} == {
        "What": "empty",
        "Gift wrap": "nothing",
        "Notes": "empty",
        "Kind": "empty",
    }


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        (" ", '" "'),
        (["a", ""], '[\n  "a",\n  ""\n]'),
        (["a\nb", "c"], '[\n  "a\\nb",\n  "c"\n]'),
        (["a", None], '[\n  "a",\n  null\n]'),
        ([1, True], "1\nYes"),
    ],
    ids=["blank", "empty line", "two lines in one", "null", "plain"],
)
def test_a_value_that_could_be_taken_for_another_is_shown_as_what_it_is(kernel, value, shown):
    name = f"It ({len(value)})" if isinstance(value, list) else "It"
    assert values(spoken(kernel, action("mcp:claude:1", "send", tool="mcp__post__send", it=value))) == {name: shown}


def test_a_list_is_told_from_a_text_with_as_many_lines(kernel):
    card = spoken(kernel, action("mcp:claude:1", "send", tool="mcp__post__send", to=["ada", "bo"], cc="ada\nbo"))
    assert values(card) == {"To (2)": "ada\nbo", "Cc": "ada\nbo"}


def test_two_arguments_that_read_alike_go_by_their_exact_names(kernel):
    card = spoken(kernel, action("mcp:claude:1", "send", tool="mcp__post__send", to="ada", To="bo", cc="cy"))
    assert [(each.name, each.value) for each in card[2]] == [("to", "ada"), ("To", "bo"), ("Cc", "cy")]


def proposable(kernel) -> list[tuple[str, str, str]]:
    """Every operation an agent of a chat may propose, with its first words."""
    found = {}
    for head in ("mcp", "mcp-stdio"):
        for item in exposed(kernel, head):
            module, let = item.record.qualname, item.operation
            if not let.read_only and (canonical(module), canonical(let.name)) not in NEVER:
                found[module, let.name] = let.summary
    return [(module, name, summary) for (module, name), summary in found.items()]


def test_every_sentence_on_a_card_says_what_the_press_would_do(kernel):
    all_of_them = proposable(kernel)
    assert len(all_of_them) > 30
    unclear = [
        (module, name, summary)
        for module, name, summary in all_of_them
        if summary.startswith("Show")
        or "--" in summary
        or spoken(kernel, action(module, name))[0].startswith("run “hz")
    ]
    assert unclear == [("shop", "sync", SYNC)]  # Core's own say it; a plugin's that doesn't is helped out
    does, more, _ = spoken(kernel, action("shop", "sync"))
    assert does == "run “hz shop sync”"
    assert more == f"This changes something. The command says about itself: {SYNC}"


def test_an_operation_hz_no_longer_knows_has_no_words_and_keeps_its_values(kernel):
    assert spoken(kernel, action("gone", "away", x="1")) == ("", "", spoken(None, action("gone", "away", x="1"))[2])
    assert values(spoken(None, action("gone", "away", x="1"))) == {"X": "1"}


def test_a_found_server_s_tool_is_named_as_such_and_can_t_write_the_sentence(kernel):
    card = spoken(
        kernel, action("mcp:claude:1", "send\nit", tool="mcp__post__send\nit", body={"to": ["a"]}, hidden="a\u202eb")
    )
    assert card[0] == "use “send it” of the connected server “Post”"
    assert values(card)["Body"].startswith("{\n")
    assert values(card)["Hidden"] == "a⟨U+202E⟩b"


def test_a_browser_action_shows_the_gate_s_own_sentence_instead_of_a_fingerprint(kernel):
    sentence = f'Click button "Send" on example.com. {QUOTED_NOTICE}'
    card = spoken(kernel, action("ui.browser", "click", command=sentence, ref="e1", expected="f" * 64))
    assert card[0] == "do this on a web page"
    assert values(card) == {"What": sentence}
    whole = "Dear Ada,\n" + "words " * 50 + "\u202eend"
    card = spoken(kernel, action("ui.browser", "type", command=sentence, ref="e1", expected="f" * 64, text=whole))
    assert values(card) == {"What": sentence, "Text": whole.replace("\u202e", "⟨U+202E⟩")}


def test_hz_s_own_bookkeeping_is_for_the_details(kernel):
    given = {"session_id": "hz-1", "request_id": "r", "expected_revision": 3, "action": "pause"}
    assert values(spoken(kernel, action("heinzel", "schedule-control", **given))) == {"Action": "pause"}
    assert "Session id" in values(spoken(kernel, action("shop", "order", what="Paper", session_id="hz-1")))
