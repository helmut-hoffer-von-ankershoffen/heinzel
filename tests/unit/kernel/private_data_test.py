"""How an operation says which kind of the person's data it reads, and what Core's own operations say (ADR 0193)."""

import inspect

import pytest

from heinzel import Module
from heinzel.kernel import discover
from heinzel.kernel._lets import OperationLet, RequirementLet
from heinzel.spec._head_exposure import restricts
from heinzel.spec._private_data import DATA_KINDS, KIND_OF_CAPABILITY, contained, data_of

pytestmark = pytest.mark.unit

CONTAINED = {
    "graph graph",
    "heinzel calendar-beside",
    "heinzel calendar-named",
    "heinzel drafts",
    "heinzel list",
    "heinzel show",
    "mail new",
    "mail show",
    "mail whom",
    "org agenda",
    "org calendar",
    "org coming",
    "org show",
    "system.doctor doctor",
    "system.expert expert",
    "team show",
    "tracker list",
    "tracker show",
    "ui.browser close",
    "ui.browser read",
    "ui.browser screenshot",
    "ui.browser tabs",
    "ui.browser text",
}
"""Every Core operation that says no text of its arguments leaves hz. A new one is read for that before it goes here:
an unwatched turn may still call it after it has read the person's data."""


def core() -> list[tuple[str, Module, OperationLet]]:
    return [
        (record.qualname, record.module, let)
        for record in discover(plugins=False)[0]
        for let in record.module.lets
        if isinstance(let, OperationLet)
    ]


def declare(into: Module | None = None, **options: object) -> OperationLet:
    module = into or Module("errands", "Test-only.")

    @module.operation(private=True, **options)  # type: ignore[call-overload]
    def items() -> str:
        """List something."""
        return ""

    let = module.lets[-1]
    assert isinstance(let, OperationLet)
    return let


def test_an_operation_without_a_kind_names_none_and_counts_as_sending():
    let = declare()
    assert (data_of(let), contained(let)) == (None, False)
    assert (data_of(object()), contained(object())) == (None, False)  # a class from before the fields


@pytest.mark.parametrize("kind", DATA_KINDS)
def test_an_operation_names_its_kind(kind):
    assert data_of(declare(data=kind)) == kind


def test_chat_messages_are_a_kind_of_their_own_that_no_capability_stands_in_for():
    """A yes to mail is no yes to what people write in chats, and `chat` alone asks for nothing new."""
    assert "messages" in DATA_KINDS
    assert "messages" not in KIND_OF_CAPABILITY.values()
    assert "chat" not in KIND_OF_CAPABILITY


@pytest.mark.parametrize(
    ("options", "problem"),
    [
        ({"data": "everything"}, "use one of work-items, mail, calendar, documents"),
        ({"data": "documents", "requires": ["mail:read"]}, "asked about that as 'mail'"),
        ({"data": "calendar", "requires": ["calendar:read", "tracker:read"]}, "asked about that as 'work-items'"),
    ],
)
def test_a_kind_can_t_hide_what_is_read(options, problem):
    with pytest.raises(ValueError, match=problem):
        declare(**options)


def test_a_kind_can_t_hide_what_the_whole_module_reads():
    reads_mail = Module("errands", "Test-only.", requires=["mail:read"])
    [need] = reads_mail.lets
    with pytest.raises(ValueError, match="its module requires mail, and the person is asked about that as 'mail'"):
        declare(reads_mail, data="documents")
    assert data_of(declare(reads_mail, data="mail")) == "mail"
    module = Module("errands", "Test-only.")
    declare(module, data="documents")
    with pytest.raises(ValueError, match="asked about that as 'mail'"):
        module.add(need)


def test_every_core_operation_an_agent_may_read_such_data_with_names_the_kind():
    unnamed = []
    for name, module, let in core():
        own = [other.requirement for other in module.lets if isinstance(other, RequirementLet)]
        kinds = {KIND_OF_CAPABILITY.get(need.capability) for need in (*let.requires, *own)} - {None}
        if kinds and not restricts(let.heads, "mcp") and data_of(let) not in kinds:
            unnamed.append(f"{name} {let.name}")
    assert unnamed == []


def test_what_core_calls_contained_was_read_for_it():
    assert {f"{name} {let.name}" for name, _, let in core() if contained(let)} == CONTAINED


def test_no_contained_core_operation_takes_an_address():
    for name, _, let in core():
        if contained(let):
            assert not {"url", "query", "text", "to"} & set(inspect.signature(let.func).parameters), name
