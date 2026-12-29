"""Capability specs and requirement strings (ADR 0028)."""

import inspect
from datetime import UTC, datetime
from typing import get_type_hints

import pytest
from pydantic import ValidationError

from heinzel.kernel import CAPABILITIES, Requirement
from heinzel.kernel._protocols import (
    Attachment,
    Calendar,
    Chat,
    Directory,
    Documents,
    Event,
    Issue,
    Mail,
    MailContent,
    MailMessage,
    MailQuery,
    Meeting,
    Meetings,
    Message,
    Participant,
    Person,
    PostedMessage,
    Relation,
    Tracker,
    Transcript,
    TranscriptSegment,
    Window,
    free_busy_people,
)
from heinzel.kernel.ai._capabilities import capability_of, parse_requirements

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("name", sorted(CAPABILITIES))
def test_every_protocol_method_has_a_mode_and_a_docstring(name):
    spec = CAPABILITIES[name]
    methods = {n for n, _ in inspect.getmembers(spec.protocol, inspect.isfunction) if not n.startswith("_")}
    assert set(spec.methods) == methods
    assert all(inspect.getdoc(getattr(spec.protocol, method)) for method in methods)
    assert spec.summary


def test_issues_are_the_trackers_not_the_code_hosts():
    assert CAPABILITIES["code-host"].methods == {"merged_pull_requests": "read"}


def test_only_calendar_chat_documents_files_mail_and_the_tracker_can_write():
    assert {name for name, spec in CAPABILITIES.items() if "write" in spec.modes} == {
        "calendar",
        "chat",
        "documents",
        "files",
        "local-model",  # writes nothing of a person's: after their press it fetches or removes its own files here
        "mail",
        "tracker",
    }


def test_the_tracker_reads_what_changed_and_writes_every_step_of_an_issue_naming_its_actor():
    """ADR 0141: create, claim, transition, note, attach and close are writes; each says who does it."""
    assert CAPABILITIES["tracker"].methods == {
        "issues_updated": "read",
        "create": "write",
        "claim": "write",
        "transition": "write",
        "note": "write",
        "attach": "write",
        "close": "write",
    }
    assert CAPABILITIES["tracker"].protocol is Tracker
    for method in ("claim", "transition", "note", "attach", "close"):
        assert "actor" in inspect.signature(getattr(Tracker, method)).parameters, f"tracker.{method} names no actor"
    assert "reporter" in inspect.signature(Tracker.create).parameters, "create's actor is its reporter"
    assert get_type_hints(Tracker.attach)["return"] is Attachment
    assert not any("delete" in method for method in CAPABILITIES["tracker"].methods)


def test_an_issue_without_the_new_fields_still_validates_and_has_no_release_yet():
    issue = Issue(key="APP-1", title="t", url="https://track.invalid/1", state="open", updated_at=datetime.now(UTC))
    assert (issue.created_at, issue.closed_at, issue.reporter, issue.released_in, issue.released_at) == (None,) * 5
    assert issue.attachments == []
    assert issue.outcome is None


def test_an_attachment_has_a_size_that_is_never_negative():
    assert Attachment(name="a.png", media_type="image/png", size=0, ref="issues/1/a.png").size == 0
    with pytest.raises(ValidationError):
        Attachment(name="a.png", media_type="image/png", size=-1, ref="issues/1/a.png")


def test_chat_meetings_and_calendar_read_in_windows_and_meetings_only_read():
    assert CAPABILITIES["chat"].methods == {
        "messages": "read",
        "post": "write",
        "notify_self": "write",
        "ask_self": "write",
        "message_person": "write",
    }
    assert CAPABILITIES["meetings"].methods == {"ended": "read", "transcripts": "read", "transcript": "read"}
    assert CAPABILITIES["calendar"].methods == {
        "events": "read",
        "free_busy": "read",
        "create_event": "write",
        "update_event": "write",
        "cancel_event": "write",
        "respond": "write",
        "set_working_location": "write",
        "restore_event": "write",
    }
    assert CAPABILITIES["calendar"].optional == {"set_working_location", "restore_event"}
    assert CAPABILITIES["chat"].protocol is Chat
    assert CAPABILITIES["meetings"].protocol is Meetings
    calendar = CAPABILITIES["calendar"]
    assert calendar.protocol is Calendar
    assert calendar.handle_methods == {
        **calendar.methods,
        "calendars": "read",
        "events_for": "read",
        "event": "read",
        "has_working_locations": "read",
    }


@pytest.mark.parametrize("name", sorted(set(CAPABILITIES) - {"agent-runner", "local-model"}))
def test_read_methods_take_only_required_json_shaped_arguments_so_contracts_can_name_them(name):
    """A contract input passes fixed `args` once (ADR 0021): no optional parameter, every one a string or a window.

    Or a count: `Documents.search` takes its `limit` as a whole number (ADR 0161), which contract `args` hold as JSON.
    A model on this computer is no source of a contract, as the runner is none: only hz's own code asks it.
    """
    spec = CAPABILITIES[name]
    for method, mode in spec.methods.items():
        if mode != "read":
            continue
        hints = get_type_hints(getattr(spec.protocol, method))
        for parameter in inspect.signature(getattr(spec.protocol, method)).parameters.values():
            if parameter.name == "self":
                continue
            assert parameter.default is inspect.Parameter.empty, f"{name}.{method}: {parameter.name} is optional"
            assert hints[parameter.name] in {str, int, Window}, f"{name}.{method}: {parameter.name} isn't str or Window"
        windows = [p for p, hint in hints.items() if hint is Window]
        assert len(windows) <= 1, f"{name}.{method} takes {len(windows)} windows; a contract input sets one"


def test_contract_shaped_reads_take_a_window_and_id_reads_serve_operations():
    """Only window reads are contract-shaped; a contract can't know a document or meeting id (ADR 0028)."""
    by_window = {
        (name, method)
        for name, spec in CAPABILITIES.items()
        for method, mode in spec.methods.items()
        if mode == "read" and Window in get_type_hints(getattr(spec.protocol, method)).values()
    }
    assert by_window == {
        ("calendar", "events"),
        ("calendar", "free_busy"),
        ("chat", "messages"),
        ("code-host", "merged_pull_requests"),
        ("mail", "messages"),
        ("meetings", "ended"),
        ("meetings", "transcripts"),
        ("tracker", "issues_updated"),
    }


def test_protocol_results_are_models_with_described_fields():
    for model in (
        Issue,
        Attachment,
        Message,
        PostedMessage,
        Meeting,
        Transcript,
        TranscriptSegment,
        Event,
        Participant,
        MailMessage,
        MailContent,
        MailQuery,
        Person,
        Relation,
    ):
        for field_name, info in model.model_fields.items():
            assert info.description, f"{model.__name__}.{field_name} has no description"


def test_new_datetimes_and_windows_must_be_timezone_aware():
    naive = datetime(2026, 10, 1)  # noqa: DTZ001 - the point of the test
    with pytest.raises(ValidationError):
        Window(since=naive, until=naive)
    with pytest.raises(ValidationError):
        Event(id="e", title="t", start=naive, end=naive)


def test_argument_checks_name_a_str_argument_of_a_read_method():
    for name, spec in CAPABILITIES.items():
        for (method, argument), check in spec.checks.items():
            assert spec.methods.get(method) == "read", f"{name}.{method}"
            assert get_type_hints(getattr(spec.protocol, method))[argument] is str, f"{name}.{method}({argument})"
            assert callable(check)
    assert CAPABILITIES["mail"].checks["messages", "query"] == MailQuery.parse
    assert CAPABILITIES["calendar"].checks["free_busy", "people"] == free_busy_people


def test_the_directory_only_reads_and_names_people_as_participants():
    """The prompt-privacy rule (ADR 0028): the packet builder drops a `Participant`'s email, so people are those."""
    assert CAPABILITIES["directory"].methods == {"person": "read", "reports": "read"}
    assert CAPABILITIES["directory"].protocol is Directory
    assert get_type_hints(Person)["who"] is Participant
    assert get_type_hints(Relation)["who"] is Participant
    assert "email" not in Person.model_fields
    assert "email" not in Relation.model_fields


def test_mail_reads_and_writes_drafts_sends_them_and_files_but_never_deletes():
    assert CAPABILITIES["mail"].methods == {
        "messages": "read",
        "read": "read",
        "thread": "read",
        "draft": "read",
        "create_draft": "write",
        "send_draft": "write",
        "relabel": "write",
    }
    assert CAPABILITIES["mail"].protocol is Mail
    assert not any("delete" in method or "trash" in method for method in CAPABILITIES["mail"].methods)


def test_mail_senders_and_recipients_are_participants_so_packets_drop_their_addresses():
    hints = get_type_hints(MailMessage)
    assert hints["sender"] is Participant
    assert hints["recipients"] == list[Participant]
    with pytest.raises(ValidationError):
        MailMessage(id="m", sender=Participant(), subject="s", received_at=datetime(2026, 10, 1))  # noqa: DTZ001


def test_people_are_names_and_emails_only():
    """ADR 0024: no judgement, count or rank about a person; the email is the directory's join key."""
    assert set(Participant.model_fields) == {"name", "email"}


def test_finds_the_capability_of_a_protocol():
    assert capability_of(Tracker) is CAPABILITIES["tracker"]
    assert capability_of(int) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("tracker:read", Requirement("tracker", frozenset({"read"}))),
        ("documents:read,write", Requirement("documents", frozenset({"read", "write"}))),
        (" documents:write ", Requirement("documents", frozenset({"write"}))),
        ("acme-docs:documents:read", Requirement("documents", frozenset({"read"}), "acme-docs")),
    ],
)
def test_parses_requirements(text, expected):
    assert Requirement.parse(text) == expected


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("tracker", "must read"),
        ("a:b:c:d", "must read"),
        ("spreadsheets:read", "unknown capability 'spreadsheets'"),
        ("tracker:", "modes must be"),
        ("tracker:delete", "modes must be"),
        ("meetings:write", "meetings has no write mode"),
        ("Acme:tracker:read", "adapter 'Acme'"),
    ],
)
def test_refuses_malformed_requirements(text, problem):
    with pytest.raises(ValueError, match=problem):
        Requirement.parse(text)


def test_requirements_print_as_written():
    assert str(Requirement.parse("documents:write,read")) == "documents:read,write"
    assert str(Requirement.parse("acme-docs:documents:read")) == "acme-docs:documents:read"


def test_repeated_capabilities_merge_their_modes():
    assert parse_requirements(["documents:read", "tracker:read", "documents:write"]) == (
        Requirement("documents", frozenset({"read", "write"})),
        Requirement("tracker", frozenset({"read"})),
    )


def test_one_capability_cannot_be_pinned_to_two_adapters():
    with pytest.raises(ValueError, match="one adapter per capability"):
        parse_requirements(["documents:read", "acme-docs:documents:write"])


def test_documents_write_method_is_marked_write():
    assert CAPABILITIES["documents"].methods == {"read": "read", "replace_section": "write", "search": "read"}
    assert CAPABILITIES["documents"].protocol is Documents


def test_the_tracker_create_grew_by_fields_and_nothing_else_grew():
    from heinzel.spec._capability_types import grown_keywords

    assert grown_keywords(CAPABILITIES["tracker"], "create") == {"fields"}
    calendar = CAPABILITIES["calendar"]  # ADR 0248: series and whole days came later
    assert {
        method: grown_keywords(calendar, method) for method in calendar.methods if grown_keywords(calendar, method)
    } == {
        "create_event": {"repeat"},
        "update_event": {"series", "all_day", "notes_end"},
        "cancel_event": {"series"},
    }
    assert all(
        grown_keywords(capability, method) == frozenset()
        for capability in CAPABILITIES.values()
        for method in capability.methods
        if capability.name != "calendar" and (capability.name, method) != ("tracker", "create")
    )


@pytest.mark.parametrize(
    "grown",
    [
        {"create": frozenset()},
        {"create": frozenset({"labels"})},
        {"create": frozenset({"nope"})},
        {"claim": frozenset({"fields"})},
        {"delete": frozenset({"fields"})},
    ],
)
def test_a_method_grows_only_by_keyword_only_parameters_with_a_default(grown):
    from heinzel.kernel.ai._capabilities import Capability

    methods = {"create": "write", "claim": "write"}
    with pytest.raises(ValueError, match="grew by keyword-only parameters with a default only"):
        Capability(name="x", protocol=Tracker, summary="", methods=methods, grown=grown)  # type: ignore[arg-type]
