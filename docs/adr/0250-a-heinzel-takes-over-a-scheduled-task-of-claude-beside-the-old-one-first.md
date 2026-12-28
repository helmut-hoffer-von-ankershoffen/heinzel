---
status: proposed
date: 2026-12-28
implementation: partial
decision-makers: owner (behaviour), architect (shape)
related: 0062, 0194, 0197, 0214, 0224, 0237, 0245, 0247
---

# 0250: A Heinzel takes over a scheduled task of Claude, beside the old one first

## Context and Problem Statement

A person has scheduled tasks in Claude Desktop, such as a watchdog that looks every hour whether something is wrong. How
does a Heinzel take one over without a gap, without a surprise about what it can't do, and without hz touching Claude?

What Claude Desktop keeps on a Mac, read in its version of December 2026: a list `scheduled-tasks.json` for its Code tab and
one for Cowork, under `~/Library/Application Support/Claude`, by account. A row has an id, a cron line of five fields in
local time or one moment, whether it is on, its folders, the tools somebody allowed for good, and the path of a
`SKILL.md` with the prompt. A task that runs in Claude's cloud is not on the Mac.

## Decision Drivers

- A watchdog that nobody runs is worse than two: the old one stays until the person has seen the new one work.
- The person sees before the press what the task needs and what a Heinzel lacks.
- Only the person switches something off at Claude, and only their press gives a Heinzel a right (ADR 0194).

## Considered Options

- **A job of a Heinzel, made from a plan the person reads, run beside the old one** (chosen)
- **Import everything at once**: nobody looks at what can't work, and all of them come twice.
- **Let the Heinzel start Claude's task**: then Claude still does it, with Claude's rights.
- **Switch the old one off by its file**: Claude holds the list in memory and writes it back; and it is not ours.

## Decision Outcome

Chosen option: **a job made from a plan and run beside the old one**, because a trial shows more than any check.

1. **hz only reads** Claude's files: the two lists, the prompts, and for the comparison the last answer of a run of that
   task. It has no code that writes there. What it can't read it names.
2. **The plan** has the whole prompt, the times, and a line for each need with "has" or "missing" in hz's words: commands,
   folders, web pages, web search, a connector, mail or calendar, notices, an alert, a memory between runs, and time.
   Needs come from the tools somebody allowed for good and from the prompt; a task that names none is said to name none.
3. **Times are the same or said to be others.** hz counts the coming times of both for four weeks and compares them. A
   task more often than every 5 minutes gets 5 minutes, and the plan says so. Days of the month can't be taken over yet.
4. **One press** in the app takes the plan by its digest. It makes a Heinzel with the rights and the times of the plan
   and runs it once. It gives no folder, for no run could use it. A prompt too long for a job becomes a skill.
5. **The trial.** Both run. The last results of both stand side by side. Once Claude's list says that the old one is off
   or gone, hz calls it moved. Until then it says that both run, and where to switch the old one off.
6. **Agents propose.** Over MCP or at a terminal an agent proposes a task hz found, or describes one hz can't see: one
   from the cloud or from another Mac. That puts it on the list with the agent's name and sends one notice. No agent takes over, sees the results, or says that the old one is off.

A run has much of what a watchdog needs: commands in the shared folder, public pages, a web search, a notice, and a
missed time made up for once after sleep. It ends after 5 minutes. Its memory is a file in the shared folder, or its last
report where it only opened pages. What a run has not, the plan says before the press: another folder, the internet for
a command, and an alert over other windows (ADR 0245). Nobody watches a run, so ADR 0224 keeps folder and internet
closed, and this ADR changes nothing there.

### Consequences

- Good, because nothing stops until the person stops it.
- Bad, because during the trial a task that changes something does it twice; the plan says so.
- Bad, because Claude may change its files; then hz finds nothing, and an agent can still describe a task.
- Bad, because a watchdog over a project folder or with `curl` can't be taken over whole. Whether a press may open a
  folder for a job is a question of its own for ADR 0224.
- Not yet: days of the month, Chrome and other apps on the screen.

### Confirmation

Tests with a made-up folder of Claude take a watchdog from the list over the press to its first run, and check that no
file of Claude is different afterwards.
