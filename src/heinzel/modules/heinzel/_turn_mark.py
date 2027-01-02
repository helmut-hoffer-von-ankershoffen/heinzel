"""The one place that says whose words a tool's answer is (ADR 0193).

Every answer of a tool passes through `TurnToolbox.pydantic_tools` or `TurnDispatch.dispatch`, and both ask here. A
tool is named below: either its answer is in hz's own words, or the tool marks the turn itself when somebody else's are
in it. A tool that is not named counts as a stranger's words. So a new way that nobody thought about costs a card and
never lets a page, a plugin or a file give orders. A tool that looks into the person's files
is named, too, and always counts as a stranger's words: what stands there may come from anybody (ADR 0248).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import TYPE_CHECKING, Final

from heinzel.services.session._data_heard import note_stranger

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_protocol import SessionRepository

_OPERATIONS: Final = "mcp__hz__"
"""How hz's own operations are named; one of a plugin marks the turn where it is called (`_chat_policy`)."""

_OWN_OPERATIONS: Final = (
    "document_read document_search graph heinzel_drafts mail_new mail_show org_agenda org_calendar org_coming "
    "org_show org_sync report_approved report_drafted report_fell_back report_heartbeat report_published report_read "
    "stop_reading system_channel system_doctor system_expert system_expert_off system_expert_on system_keep "
    "system_update team_add team_join team_new team_show text_rewrite texts_waiting tracker_file tracker_list "
    "tracker_note tracker_show"
)

_BROWSER_PARTS: Final = "click close key navigate open read screenshot scroll tabs text type"

_OWN_TOOLS: Final = (
    "access_ask date_count day_limit deeds_list heinzel_change heinzel_make heinzel_propose job_change job_list "
    "job_model job_tell mail_answer mood_set named_place note_delete notification_send playbook_list playbook_preview "
    "playbook_propose role_change skill_retire skill_write schedule_current schedule_propose source-set_current "
    "source-set_propose source_current "
    "source_propose tag_follow tag_join text.word_count think_change todo wake_me workspace_list "
)
_SELF_TOOLS: Final = (
    "answer_of answer_talk bundle_look bundle_write calendar_cancel calendar_change calendar_free calendar_put "
    "code_change code_commit code_copy code_send connected_read connected_read_set draft_key drive_change drive_make "
    "fact_read file_find file_make file_read file_work heinzel_list heinzel_read known_about_person mail_post_answer "
    "message_list message_send note_read note_search note_write own_file picture_change place_change place_look "
    "place_tools processes run shared_notes skill_open tag_list take_back transcript_read transcript_search "
    "transcript_timeline turns_compare web_fetch web_pictures web_search widget "
)

OWN_WORDS: Final = frozenset([*(_OPERATIONS + name for name in _OWN_OPERATIONS.split()), *_OWN_TOOLS.split()])
"""Tools whose answer is what hz itself says."""

SAYS_ITSELF: Final = frozenset(
    [
        _OPERATIONS + "helper",
        *(f"{_OPERATIONS}ui_browser_{part}" for part in _BROWSER_PARTS.split()),
        *_SELF_TOOLS.split(),
    ]
)
"""Tools that mark the turn themselves when somebody else's words are in their answer."""

THEIR_WORDS: Final = frozenset({"drive_find", "drive_read"})
"""Tools whose answer always counts as somebody else's words, whatever it holds this time."""

_OUTSIDE: Final = "mcp__external__"
"""The tools of a server outside hz; each call marks the turn."""


def is_named(name: str) -> bool:
    """Whether somebody has said whose words this tool's answer is."""
    plain = name.replace(":", "_")
    return plain.startswith(_OUTSIDE) or plain in OWN_WORDS or plain in SAYS_ITSELF or plain in THEIR_WORDS


def heard(name: str, rights: object) -> bool:
    """Mark `rights` before the model gets a stranger's answer, or one nobody has named; whether it was one."""
    if is_named(name) and name not in THEIR_WORDS:
        return False
    note_stranger(rights, "tool")
    return True


def repeated(rights: object, repository: "SessionRepository", session: str, turn: str | None) -> None:
    """Mark a turn whose tool says again what somebody else wrote, also for the turns that will hear its answer."""
    if hasattr(rights, "note_stranger"):
        note_stranger(rights, "tool")
    elif turn:
        from heinzel.modules.heinzel import _data_journal  # noqa: PLC0415 - only for a turn without rights

        _data_journal.note_stranger(repository, session, turn, "tool")


__all__ = ["OWN_WORDS", "SAYS_ITSELF", "THEIR_WORDS", "heard", "is_named", "repeated"]
