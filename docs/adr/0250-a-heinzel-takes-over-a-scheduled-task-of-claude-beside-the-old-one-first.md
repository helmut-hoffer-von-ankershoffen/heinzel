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

Claude Desktop (December 2026) keeps a list `scheduled-tasks.json` for its Code tab and one for Cowork, under
`~/Library/Application Support/Claude`, by account. A row has an id, a cron line in local time or one moment, whether it
is on, its folders, the tools allowed for good, and the path of a `SKILL.md` with the prompt. A task in Claude's cloud is
not on the Mac.

## Decision Drivers

- A watchdog that nobody runs is worse than two: the old one stays until the person has seen the new one work.
- The person sees before the press what the task needs and what a Heinzel lacks.
- Only the person switches something off at Claude, and only their press gives a Heinzel a right (ADR 0194).

## Considered Options

- **A job of a Heinzel, made from a plan the person reads, run beside the old one** (chosen)
- **Import everything at once**: nobody looks at what can't work, and all of them come twice.
- **Switch the old one off by its file**: Claude holds the list in memory and writes it back; and it is not ours.

## Decision Outcome

Chosen option: **a job made from a plan and run beside the old one**, because a trial shows more than any check.

1. **hz only reads** Claude's files: the lists, the prompts, and the last answers of a task's runs. No code writes there.
2. **The plan** has the whole prompt, the times, and "has" or "missing" for each need: commands, folders, pages, web
   search, connectors, mail or calendar, notices, an alert, a memory between runs, and time. Needs come from the allowed
   tools and from the prompt.
3. **Times are the same or said to be others.** hz compares the coming times of both for four weeks. More often than
   every 5 minutes becomes 5. Days of the month can't be taken over yet.
4. **One press** in the app takes the plan by its digest, makes a Heinzel with its rights and times, and runs it once.
   It gives no folder, for no run could use it. A prompt too long for a job becomes a skill.
5. **The trial.** Both run, and their last results stand side by side. Once Claude's list says that the old one is off or
   gone, hz calls it moved. Where hz can't see that, the person says so.
6. **Agents propose**, over MCP on this Mac or at a terminal: a task hz found, or one they describe because hz can't see
   it. The person gets one notice. No agent takes over, sees the results, or says that the old one is off.

A run has commands in the shared folder, public pages, a notice, and a missed time made up for once after sleep. It ends
after 5 minutes. Its memory is a file in the shared folder, or its last report where it only opened pages. It has no web
search, also where a chat has one, no other folder, no internet for a command, and no alert over other windows (ADR
0245).

Once it has read mail or a calendar, it opens no page and asks no place, and the next run hears nothing of that;
the plan says both. Nobody watches a run, so ADR 0224 keeps folder and internet closed, and this ADR changes nothing
there.

### Consequences

- Good, because nothing stops until the person stops it.
- Bad, because during the trial a task that changes something does it twice; the plan says so.
- Bad, because a watchdog over a project folder, with `curl` or with a web search can't be taken over whole. Whether a
  press may open a folder for a job is a question for ADR 0224.
- Bad, because Claude may change its files; then hz finds nothing, and an agent can still describe a task.

### Confirmation

`tests/unit/modules/heinzel_takeover_test.py` goes from a made-up list over the press to the first run, and checks that no
file of Claude is different. `heinzel_takeover_watchdog_test.py` holds the plan to what a run then does.
