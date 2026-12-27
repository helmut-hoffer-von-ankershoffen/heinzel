---
status: proposed
date: 2026-12-26
implementation: built
decision-makers: owner (behaviour), architect (shape)
amends: 0194
amends-0194: the Heinzels of one person may read each other's chats and the reports of each other's runs; an agent over MCP still hears nothing of a report
related: 0049, 0180, 0193, 0198, 0203, 0217, 0218
---

# 0222: A Heinzel looks up what was said in its own records

## Context and Problem Statement

"What did I ask you on Tuesday about the choir?" A chat hears its newest messages word for word and the older ones as a
summary (ADR 0203), so a Heinzel guesses at such a question, or says that it can't know. Yet hz has kept every message.
How does a Heinzel find what was said, say day and time, and say no when there was nothing, without a stranger's words
or private data getting a new way through it?

## Decision Drivers

- The records are the truth. A summary is somebody's reading of them.
- A "no" must mean that hz looked everywhere, and say how far back.
- Reading the past gives no right that the past did not have.
- Nothing is private between the Heinzels of one person.

## Considered Options

- **Two tools that read the journal, with the words held in memory** (chosen)
- **A longer talk in every turn**: each question pays for all of it (ADR 0203), and a talk of a year fits nowhere.
- **An index in a file**: it survives a restart, but it is a second copy of private words that has to be found and
  emptied when a message goes. Reading 20,000 messages anew takes seconds, once for each start of hz.
- **Search by meaning**: it needs a second model and answers with what is alike. "Never" can't be said from it. The
  Heinzel names several words instead, also in the person's other language.
- **The search of the app** (`indexed-conversation-search`): it finds one phrase, oldest first, in one chat, and asks
  for every message again whose it is: the first search over 2,000 messages took 6.5 seconds. It stays for the app.

## Decision Outcome

Chosen option: **tools that read the journal**, because the record is there, is whole and can't be wrong about
itself.

1. **`transcript_search` finds, `transcript_read` reads around a place.** Search takes words, a time, who said it, and
   chat, runs or messages. The newest hit comes first, or the oldest when that is asked, with the message before and
   behind it, each with day, time and its place. Without words it lists a time. Reading gives the messages whole. A
   place is a name, such as p812, that never changes, so a note can say where it is from. It says nothing about order.
2. **They only read.** There is no way to change what was said, for a Heinzel or for anybody.
3. **It looks through all that was said**: the chat from its first message, also what a turn knows only from a summary,
   the reports of the runs, and what Heinzels wrote to each other (ADR 0217). Of those it finds what this Heinzel wrote
   or has read, not what still waits for it, and from all months, though their own list shows only the last three. The message that asks is left out, or each "did I ever" would find itself.
4. **A word is found as people write it**: capitals and marks don't count, a word of four letters or more is also found
   inside another one ("Chor" in "Kirchenchor", "Chöre"), a shorter one only alone ("red" is not in "shared"). Of
   several entries one is enough; the words of one entry must stand in the same message.
5. **hz works out the day.** "tuesday" is the last one on the clock of the workspace. When nothing stands in the time
   that was named, the answer says when else it was said.
6. **A no has its reach**: that hz looked at all messages there are, how many, and of when the very first is; how many
   are no longer kept, and whether some were left out here. "Every message since 12:07" was not enough: a model took it
   for a limit, and said that it could not rule out the time before.
7. **From a month down to a word**: `transcript_timeline` gives the Heinzel's own life by time (ADR 0223), a long time
   in months, a month in weeks, a week in days, each with its place. A day is then listed by `transcript_search`. All of
   it is counted from the journal at that moment, so no summing up takes anything away, however long ago it was.
8. **Another Heinzel's, too**, by its name, or everyone's. Its words are foreign text to the one who reads them: no
   right, no yes, no order.
9. **The marks go along** (ADR 0193, 0197). Each line says whether it may repeat private data or a stranger's words. A
   turn that is shown such a line, also one beside a hit, counts as having read it itself: its answer carries the mark
   on, and a change it then wants of itself waits on a card (ADR 0198). A turn that may not hear private data is not
   shown such a line and is told that something is left out.
10. **A run of a job doesn't have them.** It still hears nothing of the chat (ADR 0194, point 7). What wakes a Heinzel
   otherwise may be given them: the marks are kept there too.
11. **The words are held in memory, for each process**, and read anew from the records when they don't fit them. A
    message whose text is gone from the disk is gone from there before the next search. What is shown is always read
    from the record itself, with its checks.

### Consequences

- Good, because a question about the past has one right answer, and costs one more request.
- Good, because the talk that goes with every turn need not grow for it.
- Bad, because both tools go with every turn: some 500 tokens, nearly always from the AI's cache.
- Bad, because after a look at another Heinzel's chat a Heinzel changes itself in that talk only through a card.
- Bad, because it finds words and no meaning: what was said in words nobody names stays unfound, and the answer can
  only say that hz found nothing.

### Confirmation

`tests/unit/modules/heinzel_transcript_test.py` holds each statement, among them the marks for each way in, the text
that is gone, and that a search leaves the journal as it was.

## More Information

Measured on a Mac mini on 26 December 2026 with 20,000 made-up messages of 100 to 1,000 letters, 30,000 records: the
first search took 4.9 seconds with a cold disk, and 1.2 seconds when the disk had the files at hand; every later one
0.3 to 0.4 seconds, nearly all of it for reading the journal, which each turn does anyway. The process grew by 74 MB.

Tried with a real AI, Claude Code, in a made-up talk of 152 exchanges over three weeks of which it was told the last few:
six questions, six right. The day and the time of a message; a day on which nothing was said about it, with the right
days named; a red bike that never was, though there was a blue one; what another Heinzel had been told.
