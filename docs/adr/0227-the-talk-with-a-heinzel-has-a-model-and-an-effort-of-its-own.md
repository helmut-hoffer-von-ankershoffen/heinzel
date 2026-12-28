---
status: proposed
date: 2026-12-26
implementation: built
decision-makers: owner (behaviour), architect (shape)
amends: 0158
amends-0158: a model can be chosen by the chat input again, for the talk alone; Claude Code gets an effort; and a Heinzel changes the effort of its own talk, up to High
related: 0159, 0180, 0193, 0198, 0202, 0203
---

# 0227: The talk with a Heinzel has a model and an effort of its own

## Context and Problem Statement

[ADR 0158](0158-intelligence-level-per-heinzel-auto-routed-by-code.md) took the model picker away from the chat
input: a level for each Heinzel, no names of models. The person who uses hz all day wants it back for one case. In the
middle of a talk a question is harder than the ones before it, or so simple that the fastest model will do, and going to
the Heinzel's page for it also changes what its jobs run on. How does a talk change its model and effort between two
answers, without making a job dear, and may the Heinzel do it itself?

## Decision Drivers

- The person sees what answers them now, and changes it with two presses.
- A talk is watched and a job is not: what is chosen for one must not cost in the other.
- Nothing dear begins without a press: the choice of a model is a choice of price.
- An answer says what it ran on, also when the AI took another model than the one it was asked for.

## Considered Options

- **A choice of its own for the talk, beside the level** (chosen)
- **Change the Heinzel's level or exact model from the chat**: one press beside Send would move every job to that model.
- **A model for each message**: the choice would have to be made again for each one, and a retry could run on another.
- **Auto reads the message and picks**: ADR 0158 leaves room for such a router. It doesn't help who already knows.

## Decision Outcome

Chosen option: **a choice of its own for the talk**, because the level goes on meaning the same for everything nobody
watches.

1. **A record in the Heinzel's journal.** `talk.model` holds a model, an effort or both, and who chose; the newest one
   counts. An hz from before this record passes it over and goes by the level. The profile, the level and approved
   schedules stay as they are.
2. **From the next answer on.** A turn reads the choice once, as it begins, and keeps it for all its requests. An answer
   that is being written stays on what it began with, also when the person chooses meanwhile.
3. **Only models of the AI the Heinzel is on.** Through a plugin these are its offers; through Claude Code its aliases
   `fable`, `opus`, `sonnet` and `haiku`. Another company is never chosen here. A choice belongs to the way it was made
   for: on another way the level decides, so nothing carries a dear model from a plan over to a key that pays for each
   answer.
4. **A model that levels keep away from talks may be chosen.** What a person picks by name, they get.
5. **An effort the model doesn't take is refused** in a sentence that names the ones it takes. With a new model alone,
   the chosen effort stays where the new model takes it.
6. **Each answer says what it ran on.** `ran_on` is made from the answer's own record: the model that the AI reported,
   else the one it was asked for, and the effort. Claude Code may take another model when one can't be had.
7. **A Heinzel changes the effort of its own talk.** The tool `think_change` counts at once for Low, Medium and High,
   with hz's own line in the answer, a place in the list of changes and Undo. Extra high, Max and another model are a
   question on a card. So is all of it when the turn heard somebody else's words, or when an agent or a program wrote
   the message. A run of a job doesn't have the tool.
8. **The limits in dollars stay above everything**: for an answer, a month and the jobs of a day (ADR 0203).
9. **A job can have a model and an effort of its own.** `runs_on` stands beside the job's words in its record, as how
   hard it thinks does, so an older hz still reads the job. Quick, normal and thorough stay the simple choice and mean
   a model and an effort. A job has one of the two: the later one takes the place of the other.
10. **The person's own words count at once.** "Do this one with Opus, high effort" is the tool `job_model`. hz looks for
    the wish in the person's message itself. The names are ordinary words: Max is a neighbour, a fable is read to
    children. So a model counts only behind a word that takes it, and an effort beside "effort" or behind the model.
    What is quoted, stands behind a colon, is a question, says no or is about this one answer counts for nothing. In
    doubt it is a card. There is an Undo, as for every change (ADR 0198).
    An effort named alone changes only the effort of what the job runs on now, whoever chose that: also where that is a
    simple choice, such as thorough. A model on a card is not what the job runs on. Where the person spoke of it, the
    card gets the effort too; what the Heinzel only suggested counts for nothing. Another model named alone thinks at its
    usual effort, and the one the job runs on already keeps its effort. A model the person names takes the waiting card
    about another one back; onto their own card for an effort alone it goes. Written for a job with no model of its own
    and no simple choice, such a card names no model: it keeps the one the job has when it is pressed, and says so where
    that one doesn't take the effort. Else it keeps the model it was written with.
    A yes covers only what the card showed. A card whose choice is for another AI than the Heinzel has now can't be
    pressed, and says why. Where a card for an effort alone goes with a model or a simple choice the job has got, and
    the model behind that is another one since the card was seen, the press is refused and the card shows the new one.
    A simple choice on a card stays that word, and means what it means when it is pressed. A model that is no longer
    offered is replaced at each run (point 12). The table of all cases stands in `_job_model_rule.py`, and its test goes
    through it.
11. **By itself a Heinzel suggests.** What costs no more than now counts at once, more is a card. A model beyond the
    levels and an effort above High it can't even suggest, unless the person spoke of it, and then it is always a card:
    no reading of a message is sure enough for the dearest in every run. After words of somebody else each of them is a
    card. Nothing it finds by itself takes the place of a card with the person's own wish.
12. **No run fails for its model.** Where it is not offered any more, the same family under a new number does it, else
    the family beside it, else the middle level, but never the dearest in the place of another. An effort the model
    doesn't take becomes the nearest below. A choice for one way to the AI carries nothing over to another. The report
    says it once, and the job's page as long as it is so.
13. **What costs clearly more is said before it is saved.** `job-model` compares the choice with what the job runs on
    now, at list prices. Where hz has none, the order of the families decides, and else hz says that it doesn't know.
    How much longer a model thinks at an effort is an estimate, so no number for it is shown.
    Where hz can't say what the job runs on now, the page says so and waits for the press as well.

What happens to the conversation: it goes along whole. Through Claude Code hz sends words and no thinking blocks. On the
Claude API a model drops the thinking of another one that it can't read, without an error and without a price, and the
prompt that is kept belongs to one model, so the first answer after a change reads the talk anew.

### Consequences

- Good: a hard question gets a strong model for as long as it lasts, and the hourly job stays on its own.
- Good: "think harder" said in the chat does what it says.
- Good: one job that needs it runs on Opus, and the others of the same Heinzel stay cheap.
- Bad: how hard a job thinks can still be raised to thorough without a card, as before; only named models are weighed.
- Bad: names of models are in the chat again. The button shows one, and the list has a plain line for each.
- Bad: the first answer after a change costs more, for nothing of the talk is in the new model's cache.
- Bad: Claude Code is now always told an effort, so a Claude Code whose help doesn't list `--effort` is refused.

### Confirmation

`tests/unit/modules/heinzel_talk_model_test.py`, `tests/unit/modules/heinzel_job_model_test.py`,
`tests/unit/modules/heinzel_job_model_rule_test.py` and `tests/integration/levels_claude_test.py`. In an hz of its own,
through Claude Code: Haiku, Sonnet at Low and Haiku again in one talk, each answer with the right `ran_on`; "think
harder", taken back with Undo; and a card for Max.

## More Information

On some plans Fable is billed on top of the plan, and Claude Code doesn't ask first; its line in the list says so.
