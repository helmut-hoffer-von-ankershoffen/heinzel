---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: owner (behaviour), architect (shape)
related: 0142, 0162, 0193, 0194, 0197, 0217, 0231
---

# 0247: An outside agent gives a Heinzel a task

## Context and Problem Statement

A person has other agents beside their Heinzels, such as Claude on another computer. hz's MCP server shows such an
agent every operation of hz, but no way to work with a Heinzel: it can leave a message that no turn begins for, and
that message then holds up what the person writes next. How does an outside agent find a Heinzel, give it work, hear
how it stands and get the result, without becoming the person?

## Decision Drivers

- The agent is a colleague, not the person: nothing it says stands for the person's yes.
- What the person writes to their Heinzel always goes first, and they see all that was asked and answered.
- A task is done once, without an open page and also after a restart.
- What a Heinzel read of the person's data does not leave through an answer.
- The agent needs few tools and starts them at once.

## Considered Options

- **A task with a record and a run of its own** (chosen)
- **The agent's message as a turn of the chat**: least to build. But such a turn hears the person's whole talk, and its
  answer goes to somebody outside. It also stands in the person's queue.
- **A message between Heinzels (ADR 0217), with the agent as one more**: those turns are made for short words, carry
  marks for the person's own workspaces, and wake each other.
- **The whole A2A protocol**: discovery, streaming and push are more than one computer needs. The word for a task and
  its states are close to it, so that a door for it can be added.

## Decision Outcome

Chosen option: **a task with a record and a run of its own**.

**The tools**

1. `crew_find` says who is there: role, what it can do, jobs, whether it is busy. `task_give` gives a task to one, or
   to whoever fits, and answers at once with an id. `task_look` says how tasks stand and can wait up to 50 seconds for
   a change. `task_say` answers a question or asks back, `task_stop` stops. Nothing else is offered.
2. A task is `waiting`, `working`, `asks-you`, `needs-the-person`, `done`, `declined`, `failed` or `stopped`. The
   Heinzel itself declines, with a tool; nobody guesses that from its words. The same `request` twice is one task.
   When the person says no to a change it suggested, the task is `declined`, and `why` says so; after a yes it is `done`,
   and `why` says that. The time of the press counts as a change, and a later run of the task hears of it.
3. `hz system serve mcp --crew --as NAME` is a small server over stdio. It starts without a kernel and sends each call
   over an owner-only socket to the hz that runs. Over HTTP the same tools stand beside the others. A token that only
   reads may find and look. A tool refuses an argument it does not know. Half of the places on the socket are kept for
   calls that do not wait. An agent with only a shell has `hz heinzel task-give`, `task-say` and `task-wait`, which go
   the same way; `task-wait` ends when the task is over or wants something, and carries on over a restart of hz. A
   task goes to a Heinzel by its name. A program that knows the id of its chat may give that instead, for two Heinzels
   may have the same name; no agent is told an id.

**Who asks**

4. Over HTTP the token's name is the proof (ADR 0142). Over stdio `--as` is only a name from the agent's settings:
   whatever runs on this computer runs as the person's own user, so the name keeps the tasks of two agents apart and
   proves nothing. The two kinds never meet: `token:NAME` is another agent than `here:NAME`.
5. An agent hears of its own tasks. Another one's id is told like one that does not exist. It hears of every Heinzel
   its name, role and jobs, without what was written after a read of private data. Of the steps of a task it hears
   only fixed words by the kind of tool: the address of a page and the words of a search can carry what the Heinzel
   has read a moment ago.
6. It is on at first for the programs of this person on this Mac, and Settings, MCP switches it off
   (`heinzel.outside_agents`). An agent that comes over HTTP with a token may be on another computer, so for those it is
   off until the person switches it on (`heinzel.outside_agents_over_http`). A project's settings say neither. The same
   page lists the agents with their last use. "Take away" stops an agent's tasks and refuses its calls until the person
   lets it in again. Switched off counts at once: no call is answered, nothing begins, and what runs ends.

**The run**

7. The record of the task comes first, in a store of its own; then a run like a job's (ADR 0194). It waits while the
   Heinzel is busy and never stands among the person's messages. A job of every minute begins what nobody began. A run
   that was cut off failed and says so; nothing is repeated by itself, for nobody knows what it had done. An update
   waits for a run as for an answer. An update in place keeps the number of the process, so the new hz itself ends the
   runs the old one had begun, half a minute after it starts; it also begins what waits, if the background service
   does not run. What the person wrote during a run is answered after it.
8. The run hears the task, what was said about it, the Heinzel's name and role, and nothing of its chat. The chat shows
   a line "From NAME", the agent's words and the answer.
9. At most 20 tasks of one agent are open, and 40 of all agents. Tasks from outside may use half of the Heinzel's money
   limit of a day; the rest is for the person's own jobs. An answer wakes no agent by itself, but an agent may wait for
   it and speak again. So hz takes six words of an agent in one task without a word of its person, and refuses the
   seventh. The task itself is the first word. A word of the person is a press on a card of this task, or a message
   they wrote themselves to its Heinzel in the app or on the phone; after it the agent has six again.

**The rights**

10. The Heinzel reads what the person lets it read by itself, and searches the web. The words of the task count as a
   stranger's, so every change it suggests stands on a card, also pausing something, which it may otherwise do at once.
   It has a short list of tools, and one that is not on it is not there: no commands, no notes, no messages.
11. An answer goes out only if every tool of the run is known to tell nothing of the person's. Else it stays here, and
    all later answers of this task as well, and no later run of it asks a place outside hz. If hz can name all kinds
    of data in it, one card asks the person. It names the agent, the AI company its program says it belongs to, the
    task, the answer, and how many more answers wait for the same yes. Yes and no hold for this agent, this company
    and these kinds, whichever Heinzel answers. One thing hz can't name, such as a draft, an answer heard or the tool
    of a plugin, keeps the answer here without a card, whatever else was read. Only the person reads the task and the
    answer on the card, for the agent may sit at a terminal as well. The agent hears that hz has asked only while such
    a card stands, for its company and for all that was read. Else it hears that nobody was asked. A question about
    other data stands beside an earlier one, and does not replace it. After a no the task is `declined`.
12. The agent's words mark the turn that repeats them in the chat as one that heard a stranger. A card that came from a
    task says which agent wanted it. The Heinzel hears only that the card waits, for its report goes out.
    One change of a task is one card: a reminder at the same times and in nearly the same words, or a new Heinzel of the
    same name, is the card that stands. If only the times are the same, hz asks the Heinzel back once.
    A change at a connected place (ADR 0197) names the agent as well, and the task waits for it like for any other. Two
    different changes there stand side by side. The very same one again takes the place of the older card, also when
    another agent asks for it; then both hear what became of it.
    A letter that a later run of the same task writes again, with another text, takes the place of the older one, too.
    Another task that waits for the older text keeps its card. A card names an agent whose task still waits for it.
13. A person has to read each of these cards, so at most 20 of all tasks wait for one Heinzel's person, and at most 10
    of them from one agent. What takes the place of one that waits is not refused. A task whose last run could not leave
    a change for this reason is `declined` once nothing of it waits any more, and `why` says so; its next run hears it,
    too. If that run asked its agent something, the task is `asks-you` with the same `why`.
14. The agent hears when nobody pressed a card for a week, and when the person took back what the Heinzel may change
    there: then the task is `declined`, until a later run of it ends well. When a change failed after the press, or
    nobody knows how it ended, the task is `failed`, and `why` says which. So it is when a card can't be read any more,
    until a run has begun after the loss: each run writes down which cards were lost when it began.
15. `task_stop` also takes back the changes at places that nobody has decided: their cards are gone and make room. That
    holds for a task that is over but for such a card, too. A card another task waits for as well stays until that one
    is stopped. A question of another kind, such as a reminder, stays with the person. "Take away" stops only what
    waits or is being done, so the cards of a task that is over stay as well.
    While the record of the tasks can't be read, hz can't tell what was stopped or replaced: the cards wait, and a press
    is refused and changes nothing.
16. An agent's name has no sign that looks like a quotation mark, for hz puts it between them; an apostrophe inside a
    word stays. What hz wrote down while it kept such names counts for the name as it is now: who was sent away stays
    away, finds its tasks once it is let in again, and the same `request` is still the same task.

### Consequences

- Good, because an agent can work with a Heinzel while the person does something else, and they can read all of it.
- Good, because a tool that comes later keeps answers here until somebody says that it is public.
- Bad, because a Heinzel does not know in a task what it knows in its chat; the agent has to say it.
- Bad, because everything a cut-off run had found is lost.
- Bad, because an agent can begin a new task instead of saying a seventh word; only the limits on open tasks and on the
  money of a day bound that.
- Neutral, because whoever runs programs as this person can take any name over stdio, and the yes and the "Take away"
  of that name with it; they could read hz's files too. The card and Settings say so. A token proves its name.

### Confirmation

`tests/unit/modules/heinzel_outside_test.py`, `heinzel_outside_ask_test.py`, `heinzel_outside_cards_test.py`,
`heinzel_outside_rights_test.py`, `heinzel_outside_state_test.py`, `heinzel_outside_shell_test.py`,
`heinzel_outside_places_test.py`, `heinzel_outside_room_test.py`, `heinzel_outside_words_test.py`,
`heinzel_outside_deleted_test.py`, `heinzel_outside_again_test.py` and `tests/unit/heads/crew_server_test.py`.

Not built: topics, files of a result, and a task for a Heinzel on a linked computer (`crew_find` names it and says
that it can't be reached from here).
