---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: owner (behaviour), architect (shape)
related: 0061, 0180, 0193, 0194, 0198, 0218, 0220, 0224
---

# 0237: A Heinzel has skills, makes them and changes them

## Context and Problem Statement

A scheduled job often does nothing but go by a skill: a folder with a `SKILL.md` that says how a piece of work is done.
hz read such skills (ADR 0061), but no Heinzel knew of one, could write one down after a talk, or had a job that names
one. Their person could not see which skills there are and how they did. The form is open
([agentskills.io](https://agentskills.io/specification)), and Claude's skills have it too.

## Considered Options

- **A folder for each skill in the shared space, in the open form, with hz's own records beside it** (chosen)
- **A skill as a kind of note**: one store, but a note has no files beside it, and Claude's skills would have to be rewritten.
- **A skill for each Heinzel**: nothing to share and nothing to switch off, but what one learned the others would not know.
- **The text of the skill in the task of the job**: no second thing, but five jobs would hold five copies to mend.
- **hz's own fields in `SKILL.md`** for writer, versions and uses: all in one place, but no longer the skill that was brought in.

## Decision Outcome

**One kind of skill.** `~/Heinzel/Skills/<name>/SKILL.md` with text files beside it, as ADR 0061 reads them. A skill of
Claude's comes in unchanged; keys hz does not use stay and are shown. What a skill asks for stands in its head as
`metadata.heinzel-needs`. All else (who wrote it, every version, every use, for whom it is off) is kept beside, in hz's
own folder.

The folder counts: what a person changes there with an editor is the skill from then on, as a version of
theirs. No link is followed, and what hz leaves out of a folder is named.

**Three tools.** `skill_open` looks at the list, with one's own uses, or opens one. `skill_write` makes, changes,
renames and takes back. `skill_retire` puts one in the trash, for 30 days. A run of a job has the first two.

**The list goes along, the steps do not.** Each talk hears a name and a line for each skill, 1,500 letters at most, cut
evenly. It stands before the talk and has no dates or counts, so it is the same letter for letter until a skill is
another one, and the AI's cache holds.

A job can name its skill, and so can what a Heinzel sets itself (ADR 0206). Then
the run has the steps in its message instead of the list. If that skill is gone, waits, or is off, the run fails and
says so; it never guesses. The page says it before that, beside the job, with a way to the skill. A skill that is renamed takes its jobs along, and its old name stays with it: no other skill can take that name.

**At once in a talk, on a card otherwise.** What the person asks for counts at once, and hz says it above the
answer. In a run, which nobody watches, and in a turn that holds private data or a stranger's words, all of the skill
stands on a card, beside what stands there today.

**A skill gives no right.** It opens no data, place or tool, and the Heinzel hears that with it. A card and the page say
what it asks for. Programs beside it are started only as commands inside the fence (ADR 0224), which can read the
skills this Heinzel may use and change none. They, and the person's own AI, read a copy that hz makes of the version
that has the yes, never the folder: there may lie what hz left out, or what came a moment ago.

**Nobody's text becomes a skill by lying there.** A folder hz did not make waits for the person's yes, and so does a
skill whose file was changed by something from the web. One brought in is shown whole first, and the yes is for exactly
that text.

It says for good where it came from. An answer or a run that opens such a skill has a stranger's words in it, and so has
all that hears that answer later (ADR 0193): what needs the person's own wish goes on a card. The one exception is a
change of this very skill in the answer that opened it. The trash gives no yes: what waited before waits again, and only
the person takes it out.

**How it went.** Each use is kept with its version. A run that was done went well, one that failed or was partly done
did not, and a chat says nothing. A version that went wrong twice is what the night may suggest to mend (ADR 0223).

### Consequences

- What one Heinzel writes down, all others can use. A person switches one off for one Heinzel on its page.
- A skill that is written after reading private data or a stranger's words needs the person's yes. It keeps that mark
  from then on, and a command with the network can't read it, nor one that was brought in.
- A job by a skill that was brought in is a run with a stranger's words in it: it writes marked notes, and its commands
  have no network. For full use the person writes the steps down as a skill of their own.
- The person's own AI reads them over MCP like their other skills (ADR 0061), but for one that waits. One that a Heinzel
  wrote never takes the place of a skill of hz, a plugin or a team.
- hz's own skills (ADR 0061) are for an AI that runs hz's commands. They are not in a Heinzel's list.
- The older tool that suggested a draft of a skill is offered to no Heinzel any more. Its drafts stay.
- Other connected Macs do not have the skills yet.

### Confirmation

`tests/unit/modules/heinzel_skill_shelf_test.py`, `tests/unit/modules/heinzel_skill_tools_test.py` and
`tests/unit/modules/heinzel_skill_operations_test.py`.
