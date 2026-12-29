---
status: proposed
date: 2026-12-28
implementation: partial
decision-makers: owner (behaviour), architect (shape)
amends: 0046, 0220
amends-0046: the windows of one browser share one notice stream; it is given up after six seconds of silence, and says what changed of the Heinzels
amends-0220: whatever changes a Heinzel is told where it is written, with how it stands now, instead of a word that something changed
related: 0180, 0188, 0194, 0198, 0245
---

# 0255: Every change of a Heinzel is told once, with a number, and seen everywhere

## Context and Problem Statement

A person says "wear a grey hat", the chat answers "a grey hat", and the figure beside it is still red. The windows heard only
that something had changed, once a second, and then read some twenty answers anew, each window for itself. An older read came
late and put the old look back. Moods, notes, topics and the AI were told to nobody, for each press had to remember to tell.

With six windows open nothing worked any more: a browser opens six connections to one address, and each window kept one for its
stream. How does every window show each change at once, and how can no later change be forgotten?

## Decision Drivers

- What the chat says and what the figure shows may never differ.
- A new press, tool or kind of record must be told without anybody thinking of it.
- Nobody hears more than they may read: a guest, a phone and an agent get what the list gives them today.
- Many windows, a busy computer, sleep and a restart of hz are the usual day.

## Considered Options

- **Tell each change where it is written, with a number, and send how the Heinzel stands now** (chosen)
- **Look more often and read everything again**: the same reads, only more of them, and a late one still wins.
- **Each press tells by itself**: what we had. Every review found another one that did not.
- **A shared worker for the stream**: one stream too, but Safari on iPhone and private windows end it as they like, and a page
  that is frozen can't be told from one that is gone.

## Decision Outcome

Chosen option: **tell each change where it is written, with a number, and send how the Heinzel stands now**.

- **One place.** The writer of a Heinzel's record tells, after each entry: which Heinzel, and which parts the entry is about, by
  a table from the kind of entry. An entry of a kind that is not in the table is told with all parts. Five places keep something
  that is no record, and tell where they write: the notes, the skills, the alerts, the places for all Heinzels and the choice
  who speaks for the calendar. A setting tells once it is written by the app, a Heinzel or `hz system config set`, so an open field shows it. The record of what the AI used tells once an entry can be read, so an open page shows the new cost then.
  Whole stores that only count tell nothing.
- **What is not told.** A setting written into a file by hand, the choice of a theme, a key or a sign-in, a plugin or connector
  that is added or removed, a note copied from another workspace, and that all Heinzels together have reached the limit of
  the month. A window shows these after its next read.
- **Numbers.** Each change gets a number from the clock, always larger than the one before. The last few hundred stand in a small
  file of the workspace, so every process of hz hears of it: in the same process at once, from another one within a quarter of a
  second. The file holds numbers, ids and names of parts, and no words of anybody.
- **How it stands.** `news` says for each Heinzel that changed since a number: its row of the list, its revision, its AI, and to
  its person also what it is there for, its tags and its open questions. When the numbers don't reach back so far, it says "all".
  One that was deleted for good stands there by its number alone, as gone: every window takes it away, and no late answer
  brings it back.
  It is for the web only and never a tool.
- **The stream** asks `news` as the one who opened it, so it says what that sign-in may read and no more, and ends with it. It
  pings every two seconds. A new page has no number, and its first answers may be from before a change that came meanwhile: so
  the first event says how those stand that changed in the last minute, and from which number on that is all. A stream that is silent for six is given up, and the next one begins from the number the page has.
- **Every answer** carries the number up to which hz had told when it was read (`X-Heinzel-News`); the answer to a press the one
  of its own change. So the page takes an answer for new only when it is: an older one that comes late never goes over it.
- **One door in the page.** News are laid over every answer that shows the Heinzel, and only what the change is about is read
  anew, three at a time. Another look alone reads its jobs only while a card, or what came of one, draws it; an Undo of a
  look is told with the jobs, for they say what came of the button. What the person pressed lies on top until hz has
  counted it: the news name the last requests that changed the look or the name. So what another window changes is drawn at
  once, also while the answer is still on its way.
- **A press goes first.** All windows of a browser together have at most three reads on their way, the conversation before the
  rest; a read that takes long gives its turn on. So a connection is free for a press and for the stream, also when hz is slow.
  A press whose answer is lost is saved all the same when the news name it.
- **One stream for each browser.** The windows ask for one lock, named after the sign-in. The holder reads the stream and passes
  it on over a channel of the same name, and to a window that opens the news of the last minute. When it closes, the next one goes on; when it says nothing for eight seconds, another
  one takes the lock. A page a Heinzel made has an origin of its own and hears nothing.

### Consequences

- Good: a change is drawn from what was told, without a read, in every window and on the phone.
- Good: a change made elsewhere costs a window at most four reads, and a press six.
- Bad: what a window shows of a Heinzel depends on a table of parts. A part that is wrong there stays old until the next read.
- Bad: a browser without locks opens a stream for each window, as before.

### Confirmation

An integration test lists every operation that changes something: it is pressed and must be told, or stands with the entries it
writes, or with the reason why nobody has to hear of it. A new one that stands nowhere fails. A second test reads the source for
kinds of entries that are not in the table, and a browser walk holds eight windows and a phone to the times.

## More Information

An hz from before tells nothing and numbers nothing; the page then reads anew what a press may have changed, as it did.
