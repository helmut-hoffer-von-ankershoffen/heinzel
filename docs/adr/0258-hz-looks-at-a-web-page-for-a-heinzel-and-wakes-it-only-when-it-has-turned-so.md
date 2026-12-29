---
status: proposed
date: 2026-12-28
implementation: built
decision-makers: owner (behaviour), builder (shape)
amends: 0206
amends-0206: an entry of the schedule can wait for a web page, beside times and the closed list of what hz senses
related: 0180, 0193, 0229, 0241
---

# 0258: hz looks at a web page for a Heinzel, and wakes it only when it has turned so

## Context and Problem Statement

“Tell me when this page changes”, “when it says sold out”, “when it is down”: a Heinzel could do that only by waking
itself again and again and paying an AI for each look. Its schedule can already wait for rain or a network without any
AI ([ADR 0206](0206-a-heinzel-wakes-itself-at-times-it-sets-and-its-person-sees-them.md)), and hz can open a page
safely ([ADR 0241](0241-a-heinzel-opens-any-public-address-and-after-something-private-only-a-chosen-one.md)). How do
the two become one, without an address that goes out unseen and without a false alarm at night?

## Considered Options

- **A page is one more thing an entry of the schedule waits for** (chosen)
- **Pages as something a Heinzel may use in its jobs** (built once under the number 0204, never released): a second
  schedule, a second card and a second memory beside those of ADR 0206.
- **The Heinzel wakes at each look and compares by itself**: an AI for every look, and 48 wake-ups a day at most.

## Decision Outcome

Chosen option: **one more thing an entry waits for**, because times, pause, end, Undo, card and daily limits are there.

1. **What can turn so is a closed list**: any word is different (`changed`), some words stand there (`says`) or no longer
   do (`says_not`), the page is `down`, or it is `up` again. hz tells each of them without an AI. A number or a date is
   a word: `changed` goes by the print of all words of the page, without the numbers hz gives its links.
2. **hz looks once before it keeps the entry.** A page it can't read is refused in words. What is so already is said at
   once and wakes nobody; the first change after that does.
3. **An address counts at once only if the person typed exactly this one in the chat**, and nothing private and no
   stranger's words are in the turn. The site alone is not enough. Any other waits on the card of ADR 0206, with the
   whole address on it, and hz asks nothing there before the yes. A run nobody watches always asks. The first look
   after that yes is told like news if it is so already, or if the site does not let hz read the page.
4. **A look is one GET**, without a cookie or a sign-in, through hz's one guard for addresses outside. This computer and
   its network stay closed. Looks lie a quarter of an hour apart at least, one Heinzel has five pages at most, and a
   site that asks to be left alone is left alone.
5. **Down is said only after three looks within about a minute**, and only when something else answers this computer. A
   look that found out nothing changes nothing, and comes again a quarter of an hour later.
6. **News waits until a run that told it has ended well.** If the Heinzel is busy, its run fails or is cut off with hz,
   or its day is full (four wake-ups for each such entry, as before), it hears later what is different then. A failed run
   is none of the times of an entry that comes so many times. A page that is as before again is no news. After a pause
   hz begins anew; a Heinzel that ends the pause hears how the page is. A page that can't be read for a day is said
   once, also one that never could, but only while something else outside answers.
7. **What a page says is a stranger's.** The run hears the lines that are new and gone in a frame, and is marked as if
   it had opened the page itself: what it then wants for its schedule waits for the person.
8. **What hz knows of a page stands in the file of what it saw for this Heinzel** (`own-looks`), so it goes when the
   Heinzel is deleted, and a restart wakes nobody again.

Nothing runs before somebody asks for it, so there is no switch of its own: each entry is paused or taken out by itself.

### Consequences

- Good, because a watched page costs nothing until something happens.
- Bad, because a page with a clock on it wakes the Heinzel four times a day. It can say so, and wait for words instead.
- Bad, because a page that needs JavaScript or a sign-in can't be watched. It is refused in words.
- hz compares the first 20,000 characters line by line. A change behind them wakes the Heinzel without its lines.

### Confirmation

`tests/unit/modules/heinzel_own_pages_test.py` watches a small site with a clock of its own, and fails when an address
nobody typed goes out, a page that stays wakes somebody, or a computer without a network calls a page down.
