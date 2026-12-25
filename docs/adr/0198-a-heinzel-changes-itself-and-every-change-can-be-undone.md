---
status: proposed
date: 2026-12-25
implementation: partial
decision-makers: owner (behaviour), architect (shape)
amends: 0194
amends-0194: a Heinzel changes what it is there for and keeps skills in the chat, every change is listed with Undo, and times are more than clock times and intervals; once a chat has read a web page or another server's answer, a change of a job waits on a card there too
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
3. **The changes that are not undone, one after the other, make what counts.** Undo takes a change out of them, and
   Undo of an Undo puts back what that one took out. A later change of the same words goes with it, and whole, for half
   of a change that the list calls undone must not stay. Before the press the person sees which changes go and what
   stands then. The press names those changes and the newest one of the list, and hz refuses it when the list has moved
   on, so a press that arrives late undoes nothing it did not show. Undo of a removed job brings it back as it was, on
   or paused; it runs from then on, not for the times it was not there.
4. **What a Heinzel may use is no part of it.** It is neither in the list nor written by Undo, so no Undo gives access
   back. A job that comes back works with what the Heinzel may use now.
5. **Only the person undoes**, in the app, at a terminal or over the API. No agent sees the list, and what was written
   after a read is not repeated to the Heinzel once it was taken back.
6. **A chat hears how the Heinzel stands now**, before each answer: what it is there for, its jobs, and which of its own
   changes the person took back, one line each. Its history still holds the wish behind such a change: without that line
   a Heinzel did it again, unasked, together with the next one. It is paid for with every message, so it is short:
   some 420 characters (about 105 tokens) with one job, 80 more for each other one, and 300 more while something is
   taken back. The words of a job are in it only when somebody other than the chat wrote them after the talk began, and
   then no more than 600 characters of them. Beside what it is there for it never takes more than 2,000 bytes, and all
   of it no more than a quarter of what the turn may hold.
7. **In its chat a Heinzel changes what it is there for as it changes a job**: at once, in the list, with Undo. The words
   go into every answer and every run from then on. A new name or look stays a card, for it is what the person knows the
   Heinzel by.
8. **A run nobody watches changes nothing**, whether or not it has read anything.
9. **When two change the same at once, nobody's words are lost.** The page and the Heinzel say which writing of a job
   they saw, and only what they made different from it counts. When both changed the same words, the later one is not
   saved: hz says that somebody changed this in the meantime, with both texts, and a second press puts it over the other.
10. **After a stranger's words the person's own words still count at once.** A change waits on a card unless every new
    and every gone word, and every new clock time, stands in the message this turn answers, and the turn has
    read nothing itself. hz compares letters and digits, not the sense. Which days a job runs, whether it notifies and
    whether it stands on Today always wait there.

What a stranger wrote may ask for a change. What stops it, for each way in:

| Way in | What stops it |
| --- | --- |
| A mail, a calendar entry or a work item that a chat has read asks for another job or another role | The change waits on a card with the old words beside the new, marked as written after a read. The Heinzel's reason is left out: it may be the stranger's. |
| A web page, a browser tab, a plugin or an MCP server says so | The same, in the chat of any Heinzel. The turn carries the mark of ADR 0197, set where the words come in. |
| A read of a connected account that the person has approved for this chat | The same: the approval is for the read, not for what the text says. |
| A text or a page shared from a phone, which arrives as the person's message (ADR 0183) | The same: it is marked as a stranger's, and point 10 does not hold for it. |
| An earlier answer in the chat repeats such words | The same: the mark counts for each turn whose history holds such an answer, also behind a summary. |
| A run nobody watches has read them | A run has no tool that changes anything about a Heinzel. |
| A file in the chat | A chat takes none today. The operation that opens one sets the mark. |
| Such words now stand in a job, and another chat of the Heinzel hears of it, or an app that may not hear what was read (ADR 0193) | It hears that the job is there and when it runs. The words are left out, also in the list of jobs. |
| The person says "make it 06:30" after a page was read, and the change says more | Point 10: only what stands in their message counts at once. The rest waits on the card. |
| Words that were undone | No agent can read the list of changes, and Undo needs the person. What the Heinzel hears of an Undo leaves out a change that was written after a read, and an Undo that brings such words back carries the mark again. |
| A changed job or role wants more than before | A yes is bound to the access, which no change and no Undo touches. |

### Consequences

- Good, because a person can let a Heinzel change itself and look at it later.
- Good, because an old word is never lost, and an Undo can't take away more than it says.
- Bad, because after any web page in a chat a Heinzel changes itself there only through a card, unless the change says
  no more than the person's own message. "Make it shorter" is such a card: hz can't tell whose words the new ones are.
- Bad, because a text the person copies into their own message counts as theirs. Such a change stands in the list, has
  an Undo and gives no access.
- Bad, because old words stay in the journal until the Heinzel's data is deleted, also when they were wrong.

### Confirmation

`tests/unit/modules/heinzel_change_test.py` and `heinzel_change_review_test.py` hold each point, with a test for each
row of the table. One of them changes and undoes a job in any order and compares it with the changes that are not
undone. Another fails when a job gets a field that the list of changes has no words for.
