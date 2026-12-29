---
status: proposed
date: 2026-12-25
implementation: partial
decision-makers: owner (behaviour), architect (shape)
amends: 0194
amended-by: 0226, 0241, 0257
amends-0194: searching the web is a kind of access of its own, which goes with data, with pages and with a folder
related: 0159, 0180, 0193
---

# 0213: A Heinzel searches the web, and asks once it has read something private

## Context and Problem Statement

"When does the last train go?", "what do others charge for this?": a helper who can't look something up is not much of
one. A Heinzel can open no page by itself. The words of a search leave this computer, though,
and a Heinzel that has read a mail may put a word of it into a search, by mistake or because the mail told it to. How
does it look things up without the person's private words going out unseen?

## Decision Drivers

- Also a Heinzel that reads mail must be able to look up a train: nobody is shut out by what they may read.
- No private word goes out that the person has not seen.
- What the model says it found must be what was found.
- No new account and no new key for a person who has an AI already.

## Considered Options

- **Free before it has read anything private, afterwards the exact words wait on a card** (chosen)
- **Either private data or the web, never both**: safe and simple, and it shuts out the Heinzels that need it most.
- **A yes for good, for all searches**: after it no search is seen by anybody, so a mail that asks for one gets it.
- **A second model that judges whether the words are harmless**: it reads the same stranger's text and can be talked
  round by it.
- **The AI's own search tool inside the conversation**: the model would search with all the private text around it, and
  hz would see the words only afterwards.

## Decision Outcome

Chosen option: **free first, then a card with the exact words**, because the person decides about the very text that goes
out, and only where it could tell something.

1. **Searching is a kind of access of its own.** In a job the person allows it on the card of the Heinzel, which says who
   gets the words. It goes with private data, with pages and with a folder. In the chat it needs no yes of its own: the
   person is there and rule 2 holds.
2. **Before a turn has read or heard anything private, it searches at once.** An earlier answer of the chat that may
   repeat private data counts as heard. The tool tells the model so: search first, then read.
3. **Afterwards, and in a folder always, the exact words wait on a card** in the chat, for a run as for an answer. The card
   shows the words, with every character nobody would see written out, and who gets them. Only a press in the signed-in
   app counts, once, for this one search. There is no "Always". One card at a time; it closes when the person writes on.
4. **What a press allows, hz does itself.** In the answer that follows, hz searches for the words on the card, whatever
   words the model gives then, and opens the first three pages, or the next ones for those it can't read. The model
   chooses nothing: which page it opens could tell a little too.
5. **The search is one of its own.** hz sends the words alone, in a request without the conversation, and takes the
   results from what the search returned, never from what a model writes about it.
6. **Who searches is the AI the Heinzel runs on**: the model of a plugin that brings a web search, such as Claude with the
   person's own key, or Claude Code with their plan, started with this one tool, without settings, files or memory. An AI
   that has none offers no search, and the card of a new Heinzel says that this is not possible here.
   Claude has to call the search itself: left alone, a newer one writes a program that searches, and in the first trial
   three of five such searches came to nothing.
7. **A page is opened by the number of its result**, never by an address, through the one guard for addresses outside (`services/core/_outside.py`). Once something
   private is read, the model opens none. Titles and pages are a stranger's words, between marks that are new in each
   turn, and a change the Heinzel wants to make to itself afterwards waits for a card (0194, point 3).
8. **Five searches and five pages for each answer or run**, 200 characters a search.
9. **Every search is shown** below the answer and in the run: who searched and the words; the links stand in the
   answer (ADR 0226).
   A search nobody could do says why, and "not found out" is never "there is nothing". The words stand in the Heinzel's
   private texts, not in its journal.

### Consequences

- Good, because a Heinzel that knows when a guest comes can find the train, and the person sees what is asked.
- Good, because a mail that orders a search gets a card in front of the person instead.
- Bad, because a run nobody watches can't search after it has read: it finishes without, says what it would look up, and
  the person's press later gets the answer in the chat.
- Bad, because before it has read anything a model may put into a search what the person wrote in the chat a moment ago.
  They wrote it to the same AI, and the words stand below the answer.
- Bad, because a search with a key costs money beside its words; hz knows the tokens and not yet the price of a search.
- Not yet: searching in the run of a job, "Always" for harmless words, more than one card at a time.

### Confirmation

Tests run a chat and a run on a made-up web: words go out at once only where the model does not know the private text;
after a press hz sends the words of the card although the model gives others; an answer from the terminal, a connected
program or the service is refused; an address a model only writes is no result. The page is walked in Chromium and WebKit
at 390 and 1280 pixels.
