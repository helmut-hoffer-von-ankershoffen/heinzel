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
   how many did not work or still run, the first and the last step. It holds no input, no output and no address but the
   name of the site that is being read. A person gets it, an agent never.
4. The kinds are few and fixed: commands, searches, pages, files read, files written, sub-Heinzels, questions, other
   tools. A tool of a plugin is one of the others and keeps its own title.
5. **One way to read, for each window**: the turn's state every two seconds while it runs, and at once when the stream says
   that a step begins or ends. A `step` event with an empty title marks an end, so nothing goes on saying what is over.

**What opens**

6. A group opens to the rows "Look inside" draws under Done, and a row opens to what went in and what came back, by
   `done-calls` and `done-work` alone. `turn` asks for the calls of one answer. `all` gives a text uncut, up to a million
   letters. A call that still runs says that nothing is back yet, and a command shows what it printed so far.
7. Everything hidden there stays hidden here: keys are taken out before a text is cut or sent, and what hz does not keep, it
   names in one line. After a web search that is the words, who got them and how many results there were, never the results.
8. A text that came from outside is marked "This may hold words of strangers." and stands as plain text in a box.
   Nothing in it runs or links.

**What a person sees**

9. Under the pieces stands one line of now: the time, what it does, and how many tasks run beside the answer. That line
   opens the list of these with Stop. The line above the message box waits until the answer is there.
10. The words are in the language the person wrote last, German or English (ADR 0198). The rest of the app stays English.
11. When the answer is there, the same groups stand folded above its last words, and one that was open stays open. Answers
    from before this record have one group, for the journal knows their steps but not where words stood.
12. The setting `heinzel_steps` is on from the start. Off, no sentence is asked for or kept, and the line of now stands alone.

### Consequences

- Good, because a person sees that the work goes on and what it is, and can check any step without leaving the chat.
- Good, because one function over the journal serves every window, the finished answer and each of the apps.
- Bad, because an answer costs a few more words of the AI. They are short, and only before steps that take a while.
- Bad, because a sentence may announce what then fails. The group below it says that a step did not work.

### Confirmation

`tests/unit/modules/heinzel_steps_test.py` holds the order of words and steps, the counts, what still runs or failed, that
an agent gets none of it, that a job keeps no words, and that a made-up key is nowhere in it.
`heinzel_steps_opened_test.py` opens steps: running, after a web search, with a stranger's words, uncut.
`web/src/chat/steps/Steps.test.tsx` holds the groups, the language and the line of now, and the walk `web/e2e/while-it-works.mjs`
goes through a running answer, its end, a reload and a second window at phone and desktop width.
