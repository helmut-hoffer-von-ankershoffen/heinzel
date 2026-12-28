---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: owner (behaviour), architect (shape)
amends: 0194
amends-0194: another Heinzel's message gives a Heinzel a turn of its own, beside its jobs, and counts in what they may use in a day
related: 0180, 0193, 0198, 0203
---

# 0217: Heinzels write to each other

## Context and Problem Statement

A person has several Heinzels, and each knows only its own chat. “Ask them all how they are doing” ends with “I can't
write to the others”, and a wish for one of them has to be said in its own chat or waits on a card. How does one Heinzel
reach another, so that the person can ask for it in one sentence and read every word, and so that a stranger's words
don't travel along and two of them don't talk for ever?

## Decision Drivers

- The person asks once and gets one answer, in under a minute.
- What a Heinzel says about itself is what hz has on record, not what sounds good.
- Text of another Heinzel is foreign text (ADR 0193): it gives no right and is never a yes.
- What runs unseen has a limit that code holds (ADR 0203).
- The same message has to work between two workspaces of one person.

## Considered Options

- **A message that wakes its reader, and a sender that waits a while** (chosen)
- **A board everybody reads in their next run**: cheap and calm, but “how are you?” is answered tomorrow at eight, and a
  Heinzel without a job never reads it.
- **Asking hz instead of the Heinzel**: a list of jobs and runs answers “what did it do”, and nobody has to be woken. It
  can't pass on a wish, and it is no answer of the one who was asked.
- **One turn that speaks for all of them**: quick, but the words are invented and nothing about the others changes.

## Decision Outcome

Chosen option: **a message that wakes its reader**, because it is the only one where the other Heinzel does something.

**The message**

1. **Two tools, one thing.** `message_send` takes names, or “all”, and a few sentences; `message_list` shows what was
   said, by whom and when. A name is the address; more is said only when two have it: “Nele on birch” in another
   workspace, “Nele [4F2K]” in the same one. What a Heinzel answers in its chat no other hears.
2. **“Arrived” is not “read”, and neither is “yes”.** A message has a state for each reader: sent, arrived, read, not
   delivered yet, not delivered. Nobody asks another for what was refused to them, and nobody looks again and again
   whether an answer is there: it comes by itself. The tools say this in plain sentences.
3. **One journal for each month and owner**, beside the chats. Its records hold who, whom, when and how far; the words
   stand in bodies next to it. Ids are random and good in every workspace, so a message that arrives twice counts once.

**Being woken**

4. **A message wakes its reader at once. One that comes right behind another is collected for two seconds, then its
   reader has one turn for all that came.** One that is busy gets it right after that. The turn hears what hz knows about it: what it is there for, its jobs word for word with their next
   times, how its runs of the last two days went, and when its person last wrote. A report that holds the person's data
   is named, not repeated. Then it hears the messages, in the frame of foreign text.
5. **It can answer, change its own jobs and what it is there for, and send its person one notification.** It reads no
   mail and no calendar: a message can't make one Heinzel read for another. If somebody waits and nothing was sent,
   hz asks once for the answer itself and sends that text for it: an AI that has to end with a report takes the report
   for its answer. Text that may hold a stranger's words or private data hz never sends for it. Its chat shows what came and what it answered, word for word, above its report.
   **Its answer says only what is so.** What it writes in the same step as a change is not sent before hz knows what
   became of that change, or “done” would go out for something that has only now become a card. While something it was
   to change waits on a card, hz adds one sentence of its own to every message of that turn, whatever the answer says.
   The one who asked hears it, and the person reads it there, below the name that opens the other chat.
6. **The start is written down before anything happens.** A message wakes nobody twice, also after a crash; then the
   sender reads that the app was closed in the middle. A job of every minute picks up what nobody woke for.
7. **The sender waits, in a chat and in a job's run**: forty seconds at most for all it writes in one answer, with a
   line the person sees (“Asking Nele, Bruno and Ida …”). It goes on as soon as everybody has answered, is done without
   an answer, or can't be woken. What comes later arrives as a message in that chat. A turn that a message woke never
   waits, or two would wait for each other.
8. **News of a note somebody follows comes the same way**, as a line of hz's own: collected for ten minutes, or together
   with a message. It counts in both limits below, and a Heinzel never hears of its own change. The end of something it
   started and did not wait for comes this way, too, but at once, and the same end only once.

**What holds**

9. **A chain ends after six messages** without a word of the person. The number is the length of the chain a turn has
   heard, from the records and not from its text, so “ask all twelve” is one step and not twelve. The seventh is refused.
10. **Twenty wakings a day for each Heinzel, and its daily amount.** What the person has asked for in a chat does not
    count: the limit is against Heinzels that talk among themselves. These turns count in what its jobs may use (ADR
    0203). At a limit the message has arrived, wakes nobody, and the sender reads why.
11. **Each message says whether something from outside may be in it**: its writer's turn had read private data, a page, a
    plugin or a server, or an earlier message was marked. A reader changes itself at once, with Undo, only if every
    message it was woken by goes back to words the person wrote themselves and none is marked. Otherwise the change is a
    card in its chat. A marked message marks the turn that reads it, so what comes after waits, too (ADR 0198). One that
    is not marked is still foreign text, but doesn't turn the person's next wish into a card. hz says in its own words,
    above the messages, which of the two holds: told only that a message is no word of the person, a reader sent them
    away to say it again in its own chat.
12. **Private data stays with the company that has it.** A message written after reading it says which AI has seen it. A
    reader with another company's AI hears only that there is one. Between Heinzels with the same AI nothing is hidden.

**Between workspaces**

13. **The address has a workspace, and what is for another one waits in an outbox.** Whoever connects workspaces carries
    it and brings the states back (`MessageRoad`). The limits are counted where the reader lives. News of a note goes
    the same way, with its chain; the end of something a Heinzel started stays where it lives.

**It can look into the notes.** A Heinzel that is asked something must not say "I have nothing" where it could not look.
So a woken turn hears the few notes that fit and can search and read, like a run of a job: nothing that may repeat private
data, and a stranger's note marks what comes after.

**It writes one note, if its person wants that.** “Tell Ada to note that the ladder is in the cellar” is the person's own
order, and Pip only carries it. So the woken one may write one note in that turn, or change one, if hz's records say that
the talk began with the person's own word and nothing from outside came in between. The note says through whom the order
came, and Undo takes it back as always. It deletes, brings back and takes back nothing, leaves a note alone that may
repeat private data or a stranger's words, and writes none for what came to a topic, or each follower would. Otherwise
the tool isn't there, and it is told why, to pass that on.

**Whoever asked always hears a reason.** Where its own words can't go out because a stranger's may be in them, hz sends one
sentence of its own in their place: that no answer came, why, and where it stands.

**Work stays out.** Who is woken from a workspace at work gets no notes,
and a turn that has read some writes to nobody at work: else a message could ask them out of the house.

### Consequences

- Good, because “ask them all” is one sentence, and the answers agree with the record.
- Good, because the person reads every word in each chat, in the app and with `hz heinzel messages`.
- Good, because hz decides about waking, limits and cards; no model can talk another into more.
- Bad, because a question to five Heinzels costs five turns. They think at the quick level unless the person set another.
- Bad, because an answer takes as long as the slowest one, up to forty seconds.
- Neutral, because one that works hears a message only when it is done, not in the middle of it.

### Confirmation

- `tests/unit/modules/heinzel_message_card_test.py`: an answer never says “done” while its change waits for a yes.
- `tests/unit/modules/heinzel_message_test.py`: asking all, the change with Undo, the card when a stranger may have
  written, the pair that never stops, the twenty-first waking, words for another company, a crash, news of notes, and
  a message from another workspace.
- The same three questions in a real app with a real AI, with their time and price, in the pull request.

## More Information

- Not built yet: how a Heinzel feels. The wake-up has a place for that line (`_mood` in `_message_turn.py`).
