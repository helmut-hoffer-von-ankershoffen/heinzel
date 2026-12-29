---
status: proposed
date: 2026-12-28
implementation: built
decision-makers: owner (behaviour), architect (shape)
amends: 0045, 0159, 0242
amends-0045: what the agent did for an answer, and what it said between two steps, stands in that answer and opens there
amends-0159: what a model says beside a call of a tool is kept and shown, on every AI; it was dropped before
amends-0242: the calls of one answer open in the chat as well, by the same rows, while they run and afterwards
related: 0157, 0180, 0198, 0224, 0226, 0228
---

# 0252: An answer shows its steps, and each of them opens

## Context and Problem Statement

While a Heinzel worked on an answer the chat said one thing in one line: the title of the step it was at, and a number.
Which commands ran, what they printed, which pages were read and what the Heinzel said in between was visible only in
"Look inside", or nowhere: words beside a call of a tool were thrown away. A person who waits for minutes wants to see
what is going on, where it goes on, and wants to look into any of it. How does the chat show that without a flood of
rows, without anything private in a new place, and the same in each window?

## Decision Drivers

- What happens is seen where the answer will stand, not in a panel beside it.
- Few quiet lines. The details are one press away, for one step or for all.
- The same after a reload, in a second window and on another device, while it runs and years later.
- Nothing of what goes into a tool or comes out of it gets a second copy or a second way out.

## Considered Options

- **Words and groups of steps in the order of the journal, read from the turn's state** (chosen)
- **One row for each step, always open**: an answer of forty steps pushes the answer itself off the screen.
- **Everything through the answer's stream**: only the window that asked would see it, and a reload would lose it.
- **The AI's thoughts as well**: they are no promise and no record, and may hold what nobody asked to see.

## Decision Outcome

Chosen option: **an answer is a row of pieces, words and groups of steps, made from the journal by one function**.

**What is kept**

1. A sentence the AI says beside a step is written down when its request ends, before the step begins, as
   `interactive.said`. Its text lies in a body like the answer's, and what looks like a key is taken out before that.
   Only in chats, never in a run of a job. A text that is JSON is data and no sentence.
2. The rules of a chat ask for one short sentence before steps that take a while, and never for a result in it. On a Claude
   plan the place for it is `text` beside the action; hz passes it on like the words of any other AI.

**What is told**

3. `did` stands on an answer and on `chat-turn-state`: the language, and pieces with the words, the steps counted by kind,
   how many did not work, were stopped or still run, the first and the last step. It holds no input, no output and no
   address but the name of the site that is being read. A person gets it, an agent never. An answer that breaks off is no
   message; then the same stands on the words that asked, for what was done by then is done.
4. The kinds are few and fixed: commands, searches, pages, files read, files written, sub-Heinzels, questions, other
   tools. A tool of a plugin is one of the others and keeps its own title.
5. **One way to read, for each window**: the turn's state every two seconds while it runs, and at once when the stream says
   that a step begins or ends. A `step` event with an empty title marks an end, so nothing goes on saying what is over.
   Of several steps at the same time the line of now goes on with one that still runs.

**What opens**

6. A group opens to the rows "Look inside" draws under Done, and a row opens to what went in and what came back, by
   `done-calls` and `done-work` alone. `turn` asks for the calls of one answer. `all` gives a text uncut, up to a million
   letters. A call that still runs says that nothing is back yet, and so does one that is over before hz has kept what
   came back; the row asks on until it is there. A command shows what it printed so far. Its box stands at the newest line,
   also once it is over, until the person scrolls up in it, and its lower edge stays in view for whoever saw it.
7. **A step stands as what it started does**, not as its call came back. A call of `run` comes back also when its only
   command failed or was stopped, and one that starts something beside the answer comes back at once. So sign, word, time
   and result are those of the commands and of the sub-Heinzel, read from their own records, also after the answer.
   "Stopped by you" is said only where a person did it, not their Heinzel or hz. What never began is not counted as run.
8. A card is tied to the call that left it by the call's id in the journal. Where an older record has none and more than
   one step could have asked, no step is called a question. A call that put a change in the calendar or in Drive on the
   card (ADR 0248), and a look at a connector that waits for a press, are recorded as proposed: nothing has happened yet.
9. Everything hidden there stays hidden here: keys are taken out before a text is cut or sent, and what hz does not keep, it
   names in one line. After a web search that is the words, who got them and how many results there were, never the results.
   What hz writes into a result for the AI alone, such as how to go on, is left out.
10. A text that came from outside is marked "This may hold words of strangers." and stands as plain text in a box.
    Nothing in it runs or links. The mark is kept with each call of a sub-Heinzel; where an older copy does not say it and
    that one did not come to a good end, the sentence stands there in doubt.

**What a person sees**

11. Under the pieces stands one line of now: the time, what it does, and how many tasks run beside the answer. That line
    opens the list of these with Stop. The line above the message box waits until the answer is there.
12. Who opens a group or a step reads there: the talk no longer follows its end, as after scrolling up, until they go back
    to the end or send a message. A press on something in the talk, as on the line of now, and what it scrolls into view are
   no way back. A question that comes meanwhile does not move it either: the chat says that it waits
    below.
13. The answer of a sub-Heinzel that worked beside the answer reaches its Heinzel as it is, links and all. Its keys are taken
    out where the person reads that line.
14. The words are in the language the person wrote last, German or English (ADR 0198). The rest of the app stays English.
15. When the answer is there, the same groups stand folded above its last words, and one that was open stays open. They
    also stand while a reloaded or second window still reads the answer that has come. Answers from before this record
    have one group, for the journal knows their steps but not where words stood.
16. The setting `heinzel_steps` is on from the start. Off, no sentence is asked for or kept, and the line of now stands alone.

### Consequences

- Good, because a person sees that the work goes on and what it is, and can check any step without leaving the chat.
- Good, because one function over the journal serves every window, the finished answer and each of the apps.
- Bad, because an answer costs a few more words of the AI. They are short, and only before steps that take a while.
- Bad, because a sentence may announce what then fails. The group below it says that a step did not work.
- Bad, because the line of a group is made from the journal alone: a command that goes on beside the answer and fails later
  is told in its row, and by the Heinzel itself, but not counted in that line.

### Confirmation

`tests/unit/modules/heinzel_steps_test.py` holds the order of words and steps, the counts, what still runs or failed, that
an agent gets none of it, that a job keeps no words, and that a made-up key is nowhere in it.
`heinzel_steps_opened_test.py` opens steps: running, after a web search, with a stranger's words, uncut.
`heinzel_steps_ends_test.py` and `heinzel_steps_commands_test.py` hold how a step ends: stopped, failed, beside the answer,
at the same time as another, in an answer that broke off. `web/src/lib/stayAtEnd.test.ts` holds that what was opened stays.
`web/src/chat/steps/Steps.test.tsx` holds the groups, the language and the line of now, and the walk `web/e2e/while-it-works.mjs`
goes through a running answer, its end, a reload and a second window at phone and desktop width.
