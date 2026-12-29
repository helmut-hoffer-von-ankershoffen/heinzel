---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: owner (behaviour), builder (shape)
related: 0118, 0157, 0194, 0221, 0222, 0235
---

# 0234: A chat is walked by its time and its sections

## Context and Problem Statement

A person has one chat with a Heinzel, for months. The page loads it in parts, from its end, so the browser's scrollbar
tells of the last fifty messages and "last Tuesday" is thirty presses away. People talk in bursts and remember when
something was, not which words it had. How does one get back to it, on a phone as well, without loading the talk?

## Decision Drivers

- Any day in two presses, any section in one, in a talk of 5,000 messages.
- Scrolling stays as fast as it is, and nothing moves that somebody is reading.
- It works without an AI. What a small model adds is a guess and may be missing.
- All of it stays on the Mac that has the chat.

## Considered Options

- **hz tells days and sections of the whole talk, and the page opens around any of them** (chosen)
- **The page works them out of what it has loaded**: that is why ChatGPT's contents came back only after one had
  scrolled to the very top.
- **Load the whole talk**: some megabytes and thousands of rows at each opening.
- **A year of days in the page, without sections**: a day may have 400 messages, and a month of jobs would look like a
  month of talk.

## Decision Outcome

Chosen option: **hz tells days and sections**, because it holds the words in memory already (ADR 0222) and the answer is
a few kilobytes.

1. **Sections are cut by rules**: 20 minutes without a word, a new day, a job's run. Runs in a row are one section. A
   burst with more than 40 messages of the person is cut at the longest pause between the 25th and the 40th. An answer
   stays with its question. A cut never moves when more is said.
2. **The name of a section** is what the person called it, else what a small model called it, else the first words of
   the person. A model never writes over the person. Headings stand in files of their own beside the chat's journal: they
   are no record of what was said, and they go when the chat goes. The small model of ADR 0235 is asked when the person
   looks at the chat, for one section after another that is over, never in the thread that answers, and without what
   somebody outside wrote. Its heading is a guess: plain text that starts nothing. Once its messages are
   gone it is shown no more, and the next look at the chat takes it from the disk.
3. **A page opens around a message or a moment** (`session` with `place` or `at`): some messages above it, the others
   from it on, and both ways lead on. A place is the message's number in the journal, which never changes.
4. **The page keeps about 300 messages** and lets the far ones go. Marked text, the focus and what is near stay. As the
   browser's search finds only what is in the page, Cmd+F in a chat is hz's search.
5. **The search is the person's**: one chat or all, every word, by day, by who said it, by files. The newest comes first.
   It finds words, no meaning, and tells how many messages are no longer kept, and how many chats it could not look
   through because their record is damaged.
6. **No agent is offered the search or the headings.** A Heinzel looks up what was said with its own tools, which carry
   the marks of private data. Whoever asks and is not the person is not told what the reports of jobs say.
7. **What a Heinzel does while one waits is told by its real step**: hz sorts the names of its tools into seven pictures.
   Nothing is guessed from words; an unknown tool "works".

### Consequences

- Good, because a talk of a month and one of three years are walked alike.
- Good, because an hz without a model has everything but the better headings.
- Bad, because the browser's own bar is hidden where the rail stands; who wants it has the rail and the keys.
- Bad, because the first look after a start of hz reads all messages once.
- Bad, because a section of forty messages may begin in the middle of a topic, until something can tell topics apart.

### Confirmation

`tests/unit/modules/chat_times_test.py`, `chat_naming_test.py` and `turn_doing_test.py` hold the rules; `web/e2e/chat-time.mjs` walks a talk of
5,000 messages in Chromium and WebKit, at 390 and 1280.
