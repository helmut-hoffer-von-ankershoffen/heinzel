---
status: proposed
date: 2026-12-28
implementation: built
decision-makers: maintainer (product), architect (technical shape)
related: 0158, 0180, 0194, 0203, 0206, 0227
---

# 0256: Every job says which model, version and effort it runs on

## Context and Problem Statement

A job of a Heinzel runs again and again, and nobody watches it. Until now most jobs said nothing about the model that
does them, "Sonnet" meant whatever Claude Code called Sonnet that day, and a model that was gone could be replaced by a
weaker one. The maintainer asked for three things: the model, the version and the effort of a job are explicit; a
version that is gone is replaced by the next higher one; and a Heinzel that makes a job judges what it needs.

## Decision Drivers

- A person reads on one line what does the work, also for a job from before.
- Nothing changes what a job runs on without a word.
- hz never takes a weaker model in silence, and never guesses when it can't tell.
- No new paid call only to find out what is there.

## Considered Options

- **Hold each choice to its version, and go up when that is gone** (chosen)
- **Follow the family**: "Sonnet" is always the newest. Simple, but the job changes without anybody's word.
- **Stop the job when its version is gone**: explicit, but the morning brief is missing until somebody looks.

## Decision Outcome

Chosen option: **hold each choice to its version, and go up when that is gone**. This takes the place of point 12 of
ADR 0227.

1. **Named everywhere.** `runs_on` of a job in the page, the list, the CLI, the API and the tools of a Heinzel is a
   sentence such as "Sonnet 5.6, medium". Each run keeps `ran_on`, what really answered, and nothing where nothing did.
   A job for which nobody chose an effort has the one of its level, low, medium or high, on Claude Code as on a plugin,
   and hz asks for it, as it does in a talk, which has the effort of the Heinzel's level where nobody chose one
   (ADR 0227). An older job had none on Claude Code:
   its next report says once that it has one now. Where a version isn't known yet, the AI names no model, or it takes no
   effort, the words say that: "Opus (version not known yet), max", on the page of the job, in hz's lines in the chat,
   on the cards and in the list of changes. The same holds for a Heinzel's own schedule. An AI may answer with another
   model than it was asked for, without an error. hz keeps for each model which one answered (`models-answered.json`, on
   this machine alone), so `runs_on` names that one with the reason, and the next report says it once. A card names it
   beside its cost, and hz's line in the chat names it, too: "Opus 5.6 (it answers for Sonnet 5.6), high". A tag that
   only one of the two names has, as in `qwen3:8b`, makes no other model. hz goes on asking for the one that was chosen,
   or, where that one is gone, for the next one, and then says both. A line or a card about what a job runs on names the
   job, also the only one of a Heinzel, whose own chat stays on what it has. Where a change in the chat gives a job
   another model, effort or simple choice, hz's line names model, version and effort as they are then, also where only
   one of them was said.
   A change of the model alone keeps the effort the job had, where the new model takes it; else the job has the new
   one's usual effort, and the line says which. This takes the place of that sentence in point 10 of ADR 0227.
2. **Held to a version.** Claude Code takes a family by its name. The first run that is done writes down the version
   that answered (`job.kept`), and the job stays on it when a newer one appears. A job nobody chose a model for goes on
   as before; when hz's own choice becomes another version, model or effort, the next report says so. An exact model of
   the Heinzel's own counts for its jobs like a choice, also once it is gone; its chat goes on without a stand-in.
3. **Gone.** Only the AI's own answer that it has no such model, or its list without it, counts. An outage, a limit, a
   missing sign-in and a list that can't be read do not. Nor does a list that is cut, or has a row this hz can't read,
   where the model is missing on it: such a run fails and says so, as in an outage. With such a list, a model that is
   gone by the AI's own answer goes up only inside its family, else the run fails, too. hz keeps the answer for a week in
   `models-gone.json`, on this machine alone: another Mac with another list decides for itself, and the job carries only
   the person's choice.
4. **What takes over.** The next higher version of the family, by numbers (5.10 is above 5.6; a date or a build behind
   an id belongs to its version, also a short one as in `gpt-4-0613`). Else the lowest version of the next stronger
   family, which may also be the dearest one: the maintainer ordered going up, so it needs no card, but it is said, with
   the cost. Only with nothing higher does a weaker one do the job, and the report says that nothing higher is there.
   The effort becomes the nearest one offered.
5. **The same run goes on.** A run that ends because its model is gone, before anything answered, is recorded as begun
   again, and a new one starts at once on the next model, three times at most. In the chat each leaves one short sentence
   and no answer of a turn; it says that the next model takes over, which stays true if the job is paused at that moment. The report says it once; the page as long as it is so, beside what was chosen. The limit of
   the day counts as before (ADR 0203).
6. **The Heinzel judges.** `heinzel_make`, `heinzel_change` for a new job and `wake_me` need `model`, `version`,
   `effort` and `why_model`. The tool lists what there is and how to judge. One that is missing or not there is refused
   with the list. The person's own words win. The dearest still take their word and a card (ADR 0227, point 11). The
   reason stands on the card and the job, and where the job counts at once, in hz's own line in the chat, in English or
   German. A job made on the page or by `save-job` without a choice stays hz's to choose, named.

### Consequences

- Good: a job costs and does tomorrow what it did today, until somebody or hz says otherwise.
- Good: small work goes to small models, because somebody has to think about it once.
- Bad: a held job does not get better with a new version. A word or a press moves it.
- Bad: Claude Code has no list of versions. hz knows only those that have answered here, so the next higher one it finds
  can be a later one than the next there is.
- Bad: a model that is offered again counts as gone for up to a week, unless it answers elsewhere before.
- Bad: where a row of a plugin's list can't be read for long, a job whose model is really gone waits until it can, unless
  its family has a higher version on the list. The note about such a row doesn't tell which model it is.
- An older hz passes over what it doesn't know: it runs the job on the choice, and shows no version.

### Confirmation

`tests/unit/modules/heinzel_model_versions_test.py` (numbers, what takes over, what counts as gone),
`heinzel_job_version_test.py` (runs, outages, old jobs, two Macs), `heinzel_job_judged_test.py` (the tools),
`web/src/heinzel/page/RunsOn.test.tsx`, and the walk `ranOn` of `web/e2e/heinzel-jobs.mjs`. Asked with the words of the
tool, Haiku chose Haiku at low for a reminder and a count, Sonnet at medium for a weekly summary and a comparison, and
Opus at high for contracts.
