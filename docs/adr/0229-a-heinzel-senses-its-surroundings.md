---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: owner (behaviour), architect (shape)
amends: 0221
amends-0221: the surroundings move a mood by one step at most, and the line about the mood stays in the talk with its message
related: 0180, 0193, 0203, 0206
---

# 0229: A Heinzel senses its surroundings, and hears only what is different

## Context and Problem Statement

A Heinzel knows its jobs and its talk, and nothing of where it lives: when it was born, which Mac it runs on, whether
that Mac is overloaded, whether it rains, whether its person holds a phone or sits at a desk. Asked, it guesses. How
does it know these things truly, without an answer that waits, a talk that gets dearer with every question, or a
Heinzel that chats about the weather?

## Decision Drivers

- An answer never waits for a sense.
- What was once sent stays in the talk letter for letter; otherwise the AI's cache of everything behind it is lost
  (ADR 0203).
- What isn't known is left out, never guessed.
- An old line must not be taken for the present.
- Its surroundings go to the company whose AI answers, so the person can read exactly what goes.

## Considered Options

- **A sheet kept ready in the background; with a message only what is different** (chosen)
- **The whole sheet with every message**: about 200 tokens each time, and most of them say the same again.
- **A tool the Heinzel calls**: costs a request each time, and it wouldn't know that there is something to ask.
- **The sheet among the instructions**: one changed word there makes the AI read the whole talk anew.

## Decision Outcome

Chosen option: **a sheet kept ready, told by its differences**.

**What it knows**

1. Its birth and who made it; its Mac by name and kind, never a serial number; the load; how many Heinzels live here and
   on connected Macs; its person's name, role and team, and the device they write from; the part of the day, the weather,
   the degrees and the town when a plugin tells them; the net, the power and the limit of its day.
2. Its person's email address isn't told, nor any address: the town is the closest it gets.
3. **That it is a Heinzelmännchen** stands first among its rules, in English or German by how the talk began: one story
   of at most 170 words, for every Heinzel of everybody, from the old tale of Cologne to its AI version of today, who
   created hz and what else that person created (`_who_it_is.py`). Jobs hear it, too. A Heinzel whose person has that
   name in their own settings hears that it talks with its creator (`_who_made_it.py`); that gives no right. A plugin
   can add the world its person's work belongs to (`@module.world`, at most 120 words).

**When it hears of it**

4. **A background thread reads the sheet**, at most every 30 seconds and only when somebody uses hz. An answer takes what
   is there. A sheet older than fifteen minutes counts as not known.
5. **The first message of a day brings all of it, later ones only what is different.** hz compares with the lines that
   still stand in the talk. When the older part of a talk was summed up and the full line left with it, the next message
   brings all of it again, with no further bookkeeping.
6. **Different is what a person would mention:** the weather when it turns from dry to rain, snow or storm or back, or by
   four degrees; a new part of the day; the load once the last minute and the last five agree that it is busy or calm
   again; power, net, limit, company and device at once. That time has passed is no news: each message has its time.
7. **Each line carries its time** and is kept in the record beside its message.
8. **One that wakes by itself**, for its own schedule or a message, hears all of it: hours may have passed.
9. **During long work** a line stands behind a tool's result, at most once in ten minutes, and only for the day, the load,
   the power, the net and the limit. The weather waits.
10. **No AI is ever asked because time has passed or something changed.** A Heinzel that wants to be woken "when it rains"
    sets that on its own schedule (ADR 0206); hz looks by itself, by a closed list of conditions, and what it can't know
    wakes nobody.

**What it is and where it runs**

11. **One line of its own goes with every turn**, of a chat, a job and a sub-Heinzel alike: the model by name and exact
    version, the effort or that it takes none, the way to it and who pays, how long the Mac has run and been awake since
    its last sleep, the power, and how warm the Mac is. It is made from the choice the turn starts with, so it is right
    a moment after a switch, and says what was before when something changed. What nobody has said is "not known".
12. **In a chat that line is kept beside its message, like the others.** Behind the talk, where only this question reads
    it, it hid the whole talk from Claude's cache: a request marks its last block, and the next question finds only what
    was marked. A test counts the letters.
13. **When a company answers with another model than hz asked for**, its answer names it. The Heinzel hears that behind
    its next tool's result, and at the latest with its next turn. A web search runs on a small model of its own; that
    one is counted with the turn and never named as the one that answers.
14. **Reading the Mac costs an answer less than a millisecond**, and the first one after a pause a few thousandths of a
    second, for it waits a moment for how warm the Mac is; on a very busy Mac it can be more. What needs a program of
    macOS (charging, Wi-Fi or cable, language, screens) is read in the background. No permission is asked for and no
    network is named. The rest, such as the system, memory and disk, stands only in its own profile, under `your_mac`.
15. **How warm it is comes from the chip that watches over the Mac**, which answers any program and is only ever read:
    the mean of the sensors at the processor's cores, the same for the graphics, and how fast each fan turns. Which
    sensors these are is known for each chip by name; on any other, and on Intel, Linux and a virtual machine, there is
    no number and no guess. It is read in the background with the other slow facts, and two minutes later it is no longer
    told. Whether macOS slows the Mac for heat stands beside it, for 90 °C alone is no reason to worry. That comes from
    the level macOS publishes to every program: `pmset -g therm` said "no warning" of a MacBook Air it held back.
16. **Each turn's record has no words in it** and is read from what the journal holds: model asked for and answering,
    effort, way, version of hz, time, first word, tokens, cost, tool calls, end, and what the person did about it. A
    field an old turn lacks is "not recorded". Whether the model takes an effort is written down as the turn starts,
    for an answer without one may only have had none chosen. `turns_compare` counts turns alike together, for the
    Heinzel and for people, and says when there are fewer than ten.

**What it does to its mood**

17. Only one that is calm minds its surroundings, and by one step: sun or snow by day make it happy, no net or a Mac with
    twice the work it can do make it a bit restless. Work and company count more: nice weather hides no failure, and a
    busy Mac spoils no good talk. Each stands among the facts of the mood.

**What the person sees**

18. "Look inside" shows the lines word for word. `heinzel_read` gives a Heinzel its own whole sheet, with what it used
    today; that number is in no line, because it is wrong a minute later and an AI repeated it.

### Consequences

- Good: an answer reads the sheet in memory and opens nothing.
- Good: the line about the mood no longer makes every later question pay for the whole talk.
- Bad: what changed since the last read, up to 30 seconds and after a pause longer, isn't in the answer.
- Bad: the line about itself adds about 50 tokens to a talk with each question, which later questions read from the
  cache.
- Bad: a Mac wakes for moments at night, and macOS counts each. So "awake since" can mean one of these.
- Bad: with no plugin for the weather a Heinzel knows nothing of it.
- Bad: on a Mac that is always overloaded every Heinzel without work or company is a bit restless.

### Confirmation

`tests/unit/modules/heinzel_senses_test.py` runs a made-up hour with ten questions in which weather, load and device
change, and checks which question brings which line, and that none comes twice. `heinzel_mood_test.py` checks the single
step. Ten questions to Claude Haiku on one Mac, once each before and after the lines were kept with their messages:

| | Read from the cache | Written into it |
| --- | --- | --- |
| before | 120,041 tokens | 30,343 tokens |
| after | 136,706 tokens | 19,468 tokens |

A talk of ten questions to Claude Haiku in which a made-up weather and the device changed (26 December) brought a line
with five of the nine later questions. Each of them wrote 565 to 809 tokens into the cache, the answer before it
included, and read all else from there. The weather came up only when it was asked for, with the newest reading and its
time.

`heinzel_runs_on_test.py` switches the model between two turns, gives a job its own, lets another model answer, and
checks that nothing before the line changes. `heinzel_mac_heat_test.py` reads made-up Macs, and holds that the chip is
only ever read. `heinzel_turns_compared_test.py` checks the counting.

**Not built yet.**

- Waking when a condition comes true: the conditions are there (`_senses_so.py`), the own schedule doesn't take them yet.
- Waking when the Mac gets hot. A job that looks every now and then can tell it already.
- Public holidays: nothing in hz knows them.
- How full the talk is.
- When it last dreamt, and its timeline.
- Since when it lives on a Mac, once a Heinzel can move; until then that is its birth.
