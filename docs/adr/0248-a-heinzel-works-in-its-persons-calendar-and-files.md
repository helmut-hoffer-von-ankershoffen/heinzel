---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: owner (behaviour), architect (shape)
related: 0180, 0193, 0194, 0197, 0198, 0215, 0216
---

# 0248: A Heinzel works in its person's calendar and files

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
- **A look into a file the Heinzel made trusted as its own words**: one press less, and one more answer whose
  harmlessness somebody has to prove again at every change.
- **Free times worked out by the model** from a list of entries: wrong over summer time, whole days and two calendars.

## Decision Outcome

**At once with Undo, or a card.** A Heinzel does it at once when the person asked for it in this chat, is there, only
their own things are touched and the answer has read nothing that somebody else may have written. In every other case a
card shows what would happen: with guests in the entry, whenever the provider would send a mail, and after a stranger's
words. So it does where the clock of the person's device and the calendar's show another time then: the card says both
(ADR 0251).

Once the chat holds such words, all that would be written must stand in the person's own message, in an entry and
in a file alike: its words, its hour and its day. A day named with its month is only that one, and a number alone is the
next such day.

What hz can't find in a sentence, namely a whole series, how often an entry repeats and a given end,
waits on a card then. So does whatever takes something away, for a sentence that only asks about a thing holds its
words, too: cancelling, the trash, a passage taken out or replaced, cells written over, and an old title, old notes or an old
place. A message that only asks, or says no to something, is no order at all then: what comes of it waits on a card, also
a new time or a new entry. "Can you move it to Friday at 17?" is an order.

Somebody else's entry is never changed. Nothing is deleted for good.

**What the Heinzel hears back.** An invitation's title or a file's name may give orders. The answer of a tool that
looks for files or into one always counts as a stranger's words, and what the same answer changes after it is a card;
so does a look at the entries themselves. The search for a free time does not: its answer is a fixed list of times,
numbers and hz's own sentences, without a word of an entry, the name of a calendar or a connector's reason. What takes
a time is asked with another tool.

The answer of a tool that changes something holds hz's own words and the values the
Heinzel sent with that call, never what the calendar or the files gave back: the line with the title is hz's own, above the
answer. When it holds words that neither the person nor the Heinzel wrote, the turn counts for later ones as one that
heard a stranger. When a connector refuses, its reason may quote anything, so that counts as a stranger's words, too.

**One request, one card.** What waits in one answer joins one card, at most ten steps, files before entries, so that
an entry links the file which the same press makes. The card says every value of every step. Whatever mails somebody,
takes something away or can be opened by others stands at its top in words of its own. The operation behind it refuses
when its steps are not what the card says, and looks before each step whether the entry or file is still as shown.

When
one fails, the card says what was done, with an Undo for each, and what was not. Each step is noted before it begins and
after it ended, so a second press goes on where the first one stopped and does nothing twice; a step whose end nobody
knows is not tried again.

**What a press may run.** No agent is offered the operations behind these cards; only hz writes such a card. The chat
runs seven of them after a press: put, change and cancel an entry, make, change and trash a file, and several of these
together. Undo is none of them, for it never stands on a card.

**A run only suggests.** A job's turn nobody watches puts nothing in. A suggestion is a record in the Heinzel's
journal and no entry of the calendar. The calendar pane shows it dotted at its time, with its notes, "Take it" and
"No". What was refused is not suggested again.

When the calendar does not answer in time after "Take it", nobody knows whether the entry
is there: the suggestion says so and can't be taken a second time. What was taken has its Undo below the answer that
suggested it.

**Free time is worked out by hz.** It takes every calendar the person shows, their working hours, their time zone and
the setting `org.travel_minutes`, which keeps a gap beside an entry that has a place. A meeting that was declined and an
entry marked as free take no time. When a calendar could not be read, hz names it and does not call a time free.

Where the person's clock and the calendar's differ, a chat hears the free times on the person's clock and in words on
both, because a time without a zone is taken on that clock when it is put in. A run hears and names the calendar's.
The line that says what was suggested names both times, as a card does (ADR 0251).

**One record for each thing done,** with how it stood before and after. Undo puts back what was changed, and refuses
with a sentence when the entry was changed since by somebody else. A cancelled entry comes back as itself where the
connector can do that (`restore_event`). Where it can't, cancelling always waits on a card, and the card and the words
beside Undo say what Undo can do.

A plain entry comes back as a new one with the same title, time and place. One that is
private, has notes, a call, a room or anything else a new entry could lack does not: Undo refuses and names the
calendar's own trash. A made file goes into the trash only while it holds what the Heinzel first put into it.

**What hz can't see stays.** An entry's notes reach hz as plain text, cut, and not at all when it is private. So hz never
writes them back: a link goes below the notes as the calendar holds them, and new notes replace only those it saw whole.
A title or a place of 300 characters or more may reach hz cut, too, so it is not replaced, and none that long replaces
another: Undo could not bring it back whole.
A cell keeps its exact value and type, and a text file its bytes.

**Guests hear nothing the person was not told of.** The card that cancels says before the press that guests were told
it is off, and that somebody has to tell them again. Undo that sends guests a mail says so beside its button, and a
sentence in the chat does not press it. A suggestion to move an entry says how many guests get a mail when it is taken.

**A series is one thing or one day of it.** The tools change the day that was named unless the person says all of
them. A series keeps its clock time over summer time. One that names its weekdays is not moved to another day as a
whole. hz writes to the main calendar only and says so when an entry is in another one.

**Files are a capability of their own,** `files`, beside `documents`: find, read, make, change, move, and into the
trash. The rules are the same: at once with Undo when only this person can open the file, a card when others can, and a
file somebody else owns is not changed. A file or a folder that was shared between the card and the press is left alone.
What a file says is a stranger's words, also in a file this Heinzel made. A job's run is not given files to read yet.

**A change says what must stand there now,** the passage or the cells, and is refused when that is gone or, of a
passage, there more than once. Undo works the same way, because a provider's own revision numbers may last only a day.
It names what stands around the changed words as well: so it changes that one place, does nothing twice, and refuses
when somebody wrote there since. What could not be taken back like that is refused beforehand.

A cell is written as
plain text, never as a formula, for a formula can send data out. A cell that holds a formula is left alone.

**The narrow right for files.** Making and changing files asks the provider only for files hz made or the person picked.
The wide right to search all files is asked for when the person wants that, and the sign-in says so in one sentence.

### Consequences

- Good: one request may put, move and link several things, and each can be taken back alone.
- Good: another provider needs the capability's methods, not tools of its own.
- Bad: after reading an entry, a request that would have been done at once needs a press.
- Good: "find two hours and put them in" is no such request. It is done at once, with Undo.
- Bad: a time next to an entry without a place may still be too tight; hz does not know how far places are apart.

### Confirmation

Whole-turn tests run the tools against a calendar with a full week, guests, a series and a stranger's entry, and against
thirty files, two of them with one name; they fail when a mail would go out without a card, when a run changes the
calendar or when Undo does not restore what was there.

## More Information

How a Heinzel wakes at a time and tells its person is
[ADR 0206](0206-a-heinzel-wakes-itself-at-times-it-sets-and-its-person-sees-them.md).
