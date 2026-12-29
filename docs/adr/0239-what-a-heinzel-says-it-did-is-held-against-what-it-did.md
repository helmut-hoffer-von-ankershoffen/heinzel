---
status: proposed
date: 2026-12-26
implementation: built
decision-makers: owner (behaviour), architect (shape)
related: 0162, 0180, 0193, 0217
---

# 0239: What a Heinzel says it did is held against what it did

## Context and Problem Statement

Now and then an AI answers “I've passed your message on to Nele” and made no call at all. Its person believes that. By
the key, a Heinzel that another one had asked wrote “I am sending my answer now” as its report and ended its turn; so
the one that asked heard nothing.

## Considered Options

- **Hold the answer against the calls of the turn, and give it back once** (chosen)
- **Better instructions alone**: they help, and are there. They don't hold every time with a small model.
- **A second AI that reads each answer**: it costs a request for every answer, and can be wrong as well.
- **A line of hz's own under each answer**, saying what was done: true, but the person has to notice that it is missing.

## Decision Outcome

**hz knows every call of a turn, so it needs no judgement about what was done**, only about whether the answer speaks of
something. A turn that sent, wrote, set or changed something, or left a card for the person, is never asked.

**In a chat**, an answer that reads like a deed after a turn that did nothing is given back once: do it now,
or say plainly that it is not done. A list of words in English and German decides what reads so. It may be wrong, because
it only makes hz ask. What was on the screen is replaced by the next answer. What stands in quotes, what is denied and
what waits for the person's word doesn't count.

**In a turn that a message woke**, no words are looked at: somebody waits, and nothing was sent. hz asks once for the
answer itself and sends that text for the Heinzel (ADR 0217). When a stranger's words or private data may be in it, hz
sends nothing; then it only asks.

**An answer with words in it is an answer.** A small model sometimes ticks “nothing to do” beside a good answer in a
chat and gives no reason; hz takes the tick off and shows the answer. In a run the rule stays: silence needs a reason.
A draft or a change to the contract beside the tick stays refused everywhere.

**A plain order is a yes.** “Remember …”, “tell Nele …” or “retire Bruno” needs no second yes. When a chat's answer only
says that it is not done and offers to do it, and the turn called nothing, hz gives it back once: do it now, or name the
one thing that is missing. The step stands in the record of the answer. hz never presses when the order would spend,
leave this Mac or delete for good, when the answer leaves a choice to the person, when a card or a refusal is why it
asks, when a stranger's words are in the turn, or in a run.

**A yes to its own offer is an order, too.** “Shall I save Porto as your place home?” “Yes.” When the answer to a message
that is only a yes leaves that undone and called nothing, hz gives it back once, with the offer word for word as the
order. The offer comes from hz's own record of the answer right before, never from what the model says it was. It has to
be the one thing offered there; with a choice, another question or an answer still being written there is none, and all
exceptions of a plain order hold. A question in quotes, behind a “>”, in a draft or after “Ada asked:” is no offer.

Here hz goes by what may be pressed for, not by what may not: a known verb for something inside hz that has an Undo
(save, note, remember, remind you, make a task, change the look, in English and German), alone, and with no word beside it
that sends, shares, opens, spends, cancels, overwrites or deletes. Nor may it name a place outside hz: behind “in”, “on”
or “to” only a list, a note, a place, the look or a time may stand, and no service, device or card number. Any
other offer is answered as before. A missing word costs a second yes; one too many would do what nobody agreed to. A yes
with a sign like 👎 or “…” is no plain yes.

This look also asks when the one for deeds has asked first, since a small model then says “nothing is saved yet, shall
I?”; after any other repeat the answer stands. It asks only with room for the call and the answer after it. When the AI
then gives no answer that can be read, the person gets the one that was given back, or “Done.” if every call after it was
a change. If only some were, or the turn hit its limit, its closing answer says what is done and what is not.
Neither note lets the answer change its language or name a tool.

**An earlier answer comes with what was done for it.** The model reads its old answers without the calls behind them. A
small one then takes a true “I asked all three” for something it made up, takes it back and does nothing more. So hz puts
the names of the finished steps beside each earlier answer (`done_for_it`), and says that they happened. They never
change, so the stored part of the prompt stays valid.

A promise counts as a deed, too: an answer ends the turn, so “I'll make you three helpers” after no call means that nobody
makes them. An offer that waits for a word of the person (“tell me when, and I'll set it up”) is none.

The same happens to a Heinzel that another one woke: it says that it comes earlier now, hears that nobody was told, and
owns up instead of doing it. So where the talk began with the person's own word, that existing look asks first for the
wish to be carried out, and then for the answer. It asks no more
often than before, once in a run, and gives no new right. It leaves the wish out when only another Heinzel says that the
person has it, when a stranger's words were read in that talk, when a change waits on a card, and when the wish spends
money, sends something out of hz or deletes for good.

**Each look asks once in a turn, never in a loop.** The answer after that stands, whatever it says.

### Consequences

- A false alarm costs one short request, a second or two, and changes nothing.
- A call that was refused is no deed; one that hz can't place counts as one, so nothing is asked.
- A claim in another language than these two is not seen.
- A turn that did one thing and claims another is not seen either.
- An order the two lists of words don't know stays as it was: the person says it a second time.

### Confirmation

- `tests/unit/modules/heinzel_deed_check_test.py`: what reads like a deed and what does not, and what follows in a chat.
- `tests/unit/modules/heinzel_plain_order_test.py`: what is a plain order, when it is pressed for, and what the next turn
  hears of an earlier answer.
- `tests/unit/modules/heinzel_yes_order_test.py`: what is only a yes, what is one offer, and what is not pressed for.
- `tests/unit/modules/heinzel_nothing_to_do_test.py`: which answers are taken with that tick, and which are not.
- `tests/unit/modules/heinzel_message_test.py`: a woken turn that sent nothing.
