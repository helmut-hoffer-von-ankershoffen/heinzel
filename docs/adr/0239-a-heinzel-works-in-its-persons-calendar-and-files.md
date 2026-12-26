---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: owner (behaviour), architect (shape)
related: 0180, 0193, 0194, 0197, 0198, 0215, 0216
---

# 0239: A Heinzel works in its person's calendar and files

## Context and Problem Statement

A Heinzel could read a calendar and a document its person let it read, and write into neither. "Find two hours for the
tax papers next week and put them in" ended in advice. Both places hold other people: guests get mails, folders are
shared, and what stands in an entry or a file may have been written by a stranger. When may a Heinzel act there at once,
when does it ask, and how is it taken back?

## Decision Drivers

- What a person asks for about their own things needs no second yes, and one press takes it back.
- Nobody else gets a mail, an invitation or a file without the person having seen what goes out.
- "You are free on Tuesday" is only said by who has looked.
- Few tools with plain names: small models choose wrongly among many.

## Considered Options

- **hz's own tools over the connector's writes, with a record of before and after** (chosen)
- **The connector's own tools handed to the model**: many, different for each provider, with no Undo, and with
  "tell the guests" as an argument the model fills in.
- **A card for everything**: safe, and ten presses for one request.
- **Free times worked out by the model** from a list of entries: wrong over summer time, whole days and two calendars.

## Decision Outcome

**At once with Undo, or a card.** A Heinzel does it at once when the person asked for it in this chat, is there, only
their own things are touched and the answer has read nothing that somebody else may have written. In every other case a
card shows what would happen: with guests in the entry, whenever the provider would send a mail, and after a stranger's
words. Once the chat holds such words, a new entry's title and time must come from the person's own message, or the time
from hz's own search for a free one. Somebody else's entry is never changed. Nothing is deleted for good.

**A run only suggests.** A job's turn nobody watches puts nothing in. A suggestion is a record in the Heinzel's
journal and no entry of the calendar. The calendar pane shows it dotted at its time, with "Take it" and "No". What was
refused is not suggested again.

**Free time is worked out by hz.** It takes every calendar the person shows, their working hours, their time zone and
the setting `org.travel_minutes`, which keeps a gap beside an entry that has a place. A meeting that was declined and an
entry marked as free take no time. When a calendar could not be read, hz names it and does not call a time free.

**One record for each thing done,** with how it stood before and after. Undo puts back what was changed, and refuses
with a sentence when the entry was changed since by somebody else. A cancelled entry comes back as itself where the
connector can do that (`restore_event`), otherwise as a new entry with the same content. If guests were in it, the
card says before the press that they would have to be invited again.

**A series is one thing or one day of it.** The tools change the day that was named unless the person says all of
them. A series keeps its clock time over summer time. One that names its weekdays is not moved to another day as a
whole.

**The narrow right for files.** Making and changing files asks the provider only for files hz made or the person picked.
The wide right to search all files is asked for when the person wants that, and the sign-in says so in one sentence.

### Consequences

- Good: one request may put, move and link several things, and each can be taken back alone.
- Good: another provider needs the capability's methods, not tools of its own.
- Bad: after reading an entry, a request that would have been done at once needs a press.
- Bad: a time next to an entry without a place may still be too tight; hz does not know how far places are apart.

### Confirmation

Whole-turn tests run the tools against a calendar with a full week, guests, a series and a stranger's entry; they fail
when a mail would go out without a card, when a run changes the calendar or when Undo does not restore what was there.

## More Information

The files' tools are not built yet; this record says how they will behave.
