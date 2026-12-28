---
status: proposed
date: 2026-12-26
implementation: built
decision-makers: owner (behaviour), architect (shape)
related: 0158, 0180, 0193, 0198, 0202, 0219
---

# 0228: A Heinzel sends helpers

## Context and Problem Statement

A Heinzel does one thing after the other. Three look-ups take three times as long, each fills the talk that every later
turn pays for, and a small question is answered by the same model as a hard one. How does a Heinzel hand work away
without the helper getting a way to do what the Heinzel may not?

## Decision Drivers

- A helper may do at most what its Heinzel may at that moment.
- Every request counts against the person's limits.
- The person sees what runs and can stop it.
- What may have changed something is never done a second time by itself.

## Considered Options

- **One tool, `helper`, on hz's own engine** (chosen)
- **The sub-agents of a connected AI** (Claude Code, Codex): only there, with their own tools and their own rules, past
  hz's cards, limits and record.
- **A Heinzel for each piece of work**: it has a face, a memory and a place in the person's list, which a look-up does
  not want.

## Decision Outcome

Chosen option: **one tool on hz's own engine**, because policy, cards, limits and record are already there.

The person's word for a helper is **sub-Heinzel**; `helper` stays in the code.

1. **A task, and if wanted a model, an effort and whether to wait.** The helper gets its task, what the Heinzel
   passes on and who sent it (point 10), answers once and is gone. Without a word it thinks on the Heinzel's
   model with low effort; a model is one of the Heinzel's own company.
   With the model `this-mac` the task goes to the small model on this Mac (ADR 0235), where one answers: no tools, no
   cost, only the task and what was passed on, and the answer says that it is that model's. What it can't do, the
   Heinzel's own AI does, and the answer says so.
2. **Side by side**: four for one Heinzel, twelve on a computer. A helper starts none itself.
3. **Its tools are built as the turn's own were**, without the browser. It searches the web where its Heinzel could,
   and what was read goes with it, so a search after private data waits on a card all the same.
4. **A card names the helper's task.** What a stranger wrote comes back marked, and what was read too (ADR 0193).
5. **Its requests count for the turn that sent it.** Looking at what was spent and writing down what comes are one step,
   so helpers that ask at once pass a limit by one request at most (ADR 0202).
6. **The record is the Heinzel's journal**: that it began, by which call, its steps, how it ended, what it cost and its
   whole answer. The Heinzel is shown the first part of a long answer and can read the rest. When it has ended, what
   went into its calls and what came back is kept there too, so its person can look at it (ADR 0242).
7. **Not waited for**, its answer wakes the Heinzel or goes with the next turn.
8. **Listed and stopped** with what else runs in the background. Stop on the answer stops all of them, Stop on one
   leaves the others. One that was lost with its process is said to be, and is not begun again.
9. **A run of a job is offered none**, until a reviewer has said yes. Its helpers would have the run's tools only.
10. **It knows who sent it.** It is told what the Heinzel is told of itself (name, role, jobs), without what may repeat
    private data (a name written after a read is then "a Heinzel"), that it is a sub-Heinzel that ends with its task,
    and the person's language. What hz knows of the
    person, and the shared notes, it looks up only when it asks (`known_about_person`, `shared_notes`): nobody watches
    it, so what it has not read it can't send out. Looking the person up counts as a private read, after which its search
    waits on a card; a stranger's words in either are marked on its own answer, also when it goes on. A turn that
    may not hear private data gives it neither. It can't change its Heinzel.
11. **One place says whose words a tool's answer is** (`_turn_mark`): a tool nobody has named there counts as a
    stranger's words.

### Consequences

- Good, because work that falls apart takes the time of its longest part, and stays out of the talk.
- Good, because a helper can be given a cheaper model than the Heinzel's.
- Bad, because four helpers cost four times the requests in the same moment.
- Bad, because a helper knows only what it is told.

### Confirmation

`tests/unit/modules/heinzel_helper_test.py`, `heinzel_helper_rights_test.py`, `heinzel_helper_marks_test.py`,
`heinzel_helper_run_test.py`, `heinzel_sub_heinzel_test.py`, `heinzel_sub_heinzel_marks_test.py` and
`heinzel_turn_mark_test.py`.
