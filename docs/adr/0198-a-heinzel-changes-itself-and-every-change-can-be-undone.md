---
status: proposed
date: 2026-12-25
implementation: partial
decision-makers: owner (behaviour), architect (shape)
amends: 0194
amends-0194: a Heinzel changes what it is there for and keeps skills in the chat, every change is listed with Undo, and times are more than clock times and intervals
related: 0021, 0049, 0146, 0193
---

# 0198: A Heinzel changes itself, and every change can be undone

## Context and Problem Statement

"Helga, make it 06:30 and leave out newsletters." A Heinzel changes the words and times of its jobs at once
([ADR 0194](0194-a-heinzel-has-jobs-and-you-approve-what-it-may-use.md)), and hz says so in one line. The line scrolls
away, and with it what stood there before. The same person wants a Heinzel that knows what it is there for, learns how
to do something well, and works "on the 1st" or "every 15 minutes between 9 and 17". How does it get this freedom
without a question for every word, and without a stranger's words settling in it?

## Decision Drivers

- No question for a word. A person must be able to look back and take a thing back instead.
- What the list of changes says and what counts must be the same.
- Words of a mail, a page or a shared document must not become an order that acts later.
- Nothing a Heinzel writes about itself may give it more than the person's press gave it.

## Considered Options

- **Change at once, keep each change, and offer Undo** (chosen)
- **Ask before each change**: a person learns to press yes, and the talk stops for every word.
- **A separate log of changes**: it can miss one or say something else than what counts.
- **Go back to a version of the whole Heinzel**: one wrong word would cost everything that changed since.

## Decision Outcome

Chosen option: **change at once, keep each change, and offer Undo**, because looking back costs a person nothing while
all is well, and one press when it is not.

1. **The records are the list.** A role, a name, a look, a job, a pause and a skill each stand in a record of the
   Heinzel's journal. The list is read from these records and nothing else. Each names when, who (the person or the
   Heinzel), why in the Heinzel's own sentence, before and after. What came with a new Heinzel is no change.
2. **One hand at a time is one change.** All a Heinzel changes about one thing in one answer is one, and so is all a
   person types into it within five minutes.
3. **Undo brings back only what that change made different**, and is a change itself, so it can be undone. Later
   changes of the same words go with it. They are named before the press, the press names each of them back, and hz
   refuses it when others would go. Undo of a removed job brings it back as it was, on or paused; it runs from then on,
   not for the times it was not there.
4. **What a Heinzel may use is no part of it.** It is neither in the list nor written by Undo, so no Undo gives access
   back. A job that comes back works with what the Heinzel may use now.
5. **Only the person undoes**, in the app, at a terminal or over the API. No agent sees the list, and what was written
   after a read is not repeated to the Heinzel once it was taken back.
6. **A chat hears how the Heinzel stands now**, before each answer: what it is there for, its jobs, and which of its own
   changes the person took back, one line each. Its history still holds the wish behind such a change: without that line
   a Heinzel did it again, unasked, together with the next one.

What a stranger wrote may ask for a change. What stops it, for each way in:

| Way in | What stops it |
| --- | --- |
| A mail or a calendar entry a chat has read or heard asks for another job | The change waits on a card with the job as it is and as it would be, marked as written after a read. The Heinzel's reason is left out. |
| The same, in a run nobody watches | A run has no tool that changes anything about a Heinzel. |
| Words that were undone | No agent can read the list of changes, and Undo needs the person. What the Heinzel hears of an Undo leaves out a change that was written after a read. |
| A changed job wants more than before | A yes is bound to the access, which no change and no Undo touches. |

### Consequences

- Good, because a person can let a Heinzel change itself and look at it later.
- Good, because an old word is never lost, and an Undo can't take away more than it says.
- Bad, because old words stay in the journal until the Heinzel's data is deleted, also when they were wrong.

### Confirmation

`tests/unit/modules/heinzel_change_test.py` holds each point, with one test for each row of the table. One more fails
when a job gets a field that the list of changes has no words for.
