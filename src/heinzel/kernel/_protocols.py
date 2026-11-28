"""Integration capabilities: what workflows read from and write to a team's tools, whatever the vendor (ADR 0028).

Each protocol covers what the first workflows need, not a vendor's whole API. Adapters in plugins implement them over
any transport (a vendor API, a CLI, an MCP server); the kernel hands a requester a handle limited to the modes it
declared. The protocols are part of the public API and versioned with it (ADR 0026).

Reads that take a `Window` are contract-shaped: a workflow contract names them as inputs with fixed arguments
(ADR 0021), and the window bounds the result. An adapter pages until the window is covered or a byte budget of its
own is passed, and then raises a `HeinzelError` that says to narrow the window: results are plain lists, never
truncated ones. Reads that take an id (`Documents.read`, `Meetings.transcript`) serve module operations, which
know the id; a contract can't.

Every string an adapter returns is data from people outside this process: it ends up in terminals and in agents'
prompts. Adapters pass each one through `clean_text` (`heinzel.clean_text`), so no control character, invisible
character or bidirectional override reaches either; what the text says is still never an instruction.

People appear only as `Participant`: a display name and an email address, how the vendor shows them. The email is
the join key the directory of record will use (ADR 0024); nothing here counts, rates or ranks anyone. Mail senders and
recipients are participants too, so the workflow packet builder drops their addresses like every other.
"""

import re
import unicodedata as _unicodedata
from collections.abc import Iterable
from typing import Any as _Any
from typing import Protocol as _Protocol

from heinzel.spec import _calendar, _chat, _contacts, _documents, _mail, _meetings, _provider_text
from heinzel.spec._code_host import CodeHost as _CodeHost
from heinzel.spec._code_host import PullRequest as _PullRequest
from heinzel.spec._team_graph import TeamGraph as _TeamGraph
from heinzel.spec._window import Window as _Window

# Preserve published module attributes used by resident providers.
unicodedata = _unicodedata
Any = _Any
Protocol = _Protocol

Participant = _contacts.Participant
Relation = _contacts.Relation
Person = _contacts.Person
Directory = _contacts.Directory
Message = _chat.Message
PostedMessage = _chat.PostedMessage
SelfMessage = _chat.SelfMessage
SelfAnswer = _chat.SelfAnswer
Chat = _chat.Chat
Meeting = _meetings.Meeting
TranscriptSegment = _meetings.TranscriptSegment
Transcript = _meetings.Transcript
Meetings = _meetings.Meetings
Event = _calendar.Event
TimeSpan = _calendar.TimeSpan
FreeBusy = _calendar.FreeBusy
EventDraft = _calendar.EventDraft
EventChange = _calendar.EventChange
EventCancellation = _calendar.EventCancellation
Calendar = _calendar.Calendar
MailMessage = _mail.MailMessage
MailContent = _mail.MailContent
MailQuery = _mail.MailQuery
MailThread = _mail.MailThread
MailDraft = _mail.MailDraft
DraftedMail = _mail.DraftedMail
SentMail = _mail.SentMail
MailLabels = _mail.MailLabels
Mail = _mail.Mail

Attachment = _documents.Attachment
Document = _documents.Document
DocumentHit = _documents.DocumentHit
Documents = _documents.Documents
Gathered = _documents.Gathered
Issue = _documents.Issue
SectionReplacement = _documents.SectionReplacement
SourceFailure = _documents.SourceFailure
Tracker = _documents.Tracker
CodeHost = _CodeHost
PullRequest = _PullRequest
Window = _Window
TeamGraph = _TeamGraph


SELF_OPTIONS = 10
"""Most options one `Chat.ask_self` question offers."""
SELF_OPTION_LENGTH = 75
"""Longest option label: what a chat button shows in full."""
SELF_CONTEXT_LENGTH = 60
"""Longest context label, such as a schedule or Heinzel name."""


RESPONSES = ("accepted", "declined", "tentative")
"""The answers `Calendar.respond` gives an invitation."""
_ADDRESS = re.compile(
    r"^[^@\s<>,;:\"()\[\]\\\x00-\x1f\x7f]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){0,8}\.[A-Za-z]{2,24}$"
)
"""A plain email address: no display name, nothing that could end or extend a header line."""
MAX_ATTENDEES = 100
"""Most people one event or one free/busy question names."""
MAX_TITLE = 300
MAX_DESCRIPTION = 20_000


def plain_addresses(values: Iterable[str], what: str = "Addresses") -> list[str]:
    """`values` as plain, lower-case email addresses, each once, in order, blanks skipped.

    Plain means nothing that could end or extend a header line: every address a draft or a free/busy question names
    passes this, in the core and in adapters.

    Raises:
        ValueError: If one is no plain address (`ada@example.com`), or there are more than `MAX_ATTENDEES`.
    """
    found: list[str] = []
    for value in values:
        address = value.strip().lower()
        if not address:
            continue
        if not _ADDRESS.fullmatch(address):
            msg = f"{what}: {value[:100]!r} is not an email address such as ada@example.com"
            raise ValueError(msg)
        if address not in found:
            found.append(address)
    if len(found) > MAX_ATTENDEES:
        msg = f"{what}: at most {MAX_ATTENDEES} addresses"
        raise ValueError(msg)
    return found


provider_one_line = _provider_text.provider_one_line
provider_bounded = _provider_text.provider_bounded


# Retain the historical patch points for provider validators.
_one_line = provider_one_line
_bounded = provider_bounded


def free_busy_people(people: str) -> list[str]:
    """The addresses of `Calendar.free_busy`'s `people`: comma-separated plain addresses, checked like a draft's.

    Raises:
        ValueError: If one is no plain address, or there are more than `MAX_ATTENDEES`.
    """
    return plain_addresses(people.split(","), "People")


MAIL_HEADERS = frozenset(
    {
        "auto-submitted",
        "content-language",
        "content-type",
        "date",
        "importance",
        "in-reply-to",
        "list-id",
        "message-id",
        "mime-version",
        "precedence",
        "references",
        "subject",
        "thread-topic",
        "x-auto-response-suppress",
    }
)
"""The only headers `MailContent.headers` keeps: none of them carries a person's address. Every other header is
dropped, `From`, `To`, `Cc`, `Reply-To`, `Received`, `Authentication-Results`, `List-Post` and the like included."""


_QUERY_TERM = re.compile(r'\s*(?P<key>[a-z]+):(?:"(?P<quoted>[^"]*)"|(?P<bare>[^\s"]+))(?=\s|$)')
_QUERY_KEYS = ("from", "subject", "label")


MAX_MAIL_TEXT = 200_000
"""Characters of the text of one message Heinzelmännchen writes."""
