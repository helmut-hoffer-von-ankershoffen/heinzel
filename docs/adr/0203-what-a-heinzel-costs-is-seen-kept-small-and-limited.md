---
status: proposed
date: 2026-12-25
implementation: built
decision-makers: owner (behaviour), architect (shape)
amends: 0057, 0158, 0194
amends-0057: a turn on a Claude Code plan is recorded with what it is worth, for whom and for which answer and job; what a Heinzel's jobs use in a day is a limit that holds, not only a level that shows
amends-0158: in a job's run Auto goes by the kind of job, Low for one that reads nothing and Medium for one that reads, and a job may have a level of its own
amends-0194: how hard a job thinks is a part of it, and a Heinzel's jobs have an amount for a day
related: 0050, 0159, 0180
---

# 0203: What a Heinzel costs is seen, kept small and limited

## Context and Problem Statement

A Heinzel that works by itself uses AI when nobody looks. Until now a turn on a Claude Code plan left no line in the
ledger, so nobody could say what an hourly job uses. It was much: every request of a turn is a process of its own, it
sent the whole conversation and every tool's JSON schema again as one new text, and the model's cache could keep
nothing of it. Recurring work has to fit into 200, later 100 dollars a month for one person with several Heinzels. How
does a person see what a Heinzel uses, how does hz use less without a worse answer, and what stops a job that uses too
much?

## Decision Drivers

- An answer must not get worse. A saving counts only when the same made-up work comes out right as often as before.
- A person sees money and not tokens, and on a plan reads that the plan covers it.
- Code decides what is spent, never the model (ADR 0158).
- What a person sees being answered needs no limit; what runs unseen does.

## Considered Options

- **Send what never changes first and only once, let the kind of job choose the level, and limit the day** (chosen)
- **One long Claude Code process for each chat**: its session would keep the conversation on its own side, with
  authority and history hz can't check before each request.
- **The smallest model for every job**: twelve times cheaper for a brief, but it lost more of what the person asked for
  until the format was mended, and its reports are weaker where something has to be weighed.
- **A limit for each run**: it cuts a report off in the middle, after most of it is paid. It is the number of runs that
  makes a job dear.
- **A limit on everything a Heinzel uses**: the talk with its person would stop too, in the middle of a question.

## Decision Outcome

Chosen option: **the unchanging part first, the level by the kind of job, and a limit for the day**, because the first
costs nothing, the second is decided by code and can be overruled by a sentence, and the third holds what the other two
miss.

**Seen**

1. **Every request is a line in the ledger** (ADR 0057), also one that failed: whose chat, which answer, which job, what
   was read anew and from the cache, and who pays (`plan` or `api`). On a plan the price is what it is worth at list
   prices and is shown that way. No line has a word of the conversation. A request to Claude Code that hz cut off counts
   with what had arrived, and what nobody knows as the most it can have been: the input by the length of what was sent,
   the output by the time it had.
2. **The answer and the Heinzel's page say what it came to**: this month in all, each job with its runs, and the talk.

**Small**

3. **What never changes stands in front.** A request to Claude Code has hz's own words and its tools as the system
   prompt, then one block for each message, written the same way every time: no clock, no id and no count. So the next
   request reads all but its newest messages from the cache. Other programs on the computer can read a command line:
   nothing the person said, and nothing about them, stands in it.
4. **A tool is one line**: its name, its arguments with their kinds, what it does, and whether every call of it waits for
   the person's press. The rest is told when the model asks for it or a call did not fit. The instructions say that a
   Heinzel names what it can't do and never offers it, and counts nothing as its own doing that waits for a press.
5. **A report is plain text beside its other fields, never JSON inside JSON**, and no field of the answer may be null.
   An answer that lost its report on the way is refused by Claude Code itself and written again. Every answer it took
   counts: several actions named at once are all carried out, and an output beside them waits for their results. A
   sentence beside an action, or beside a report that stands in its field, is dropped. A report that comes wrapped in
   JSON is taken out of it or asked for once more; nobody reads the wrapping.
6. **The kind of job chooses the level** where the person chose Auto: a job that reads nothing runs on Low, one that
   reads on Medium. The person may say it for one job, "use the thorough one" or "the cheap one will do", and take it
   back; that wins over the Heinzel's own level, and an exact model wins over both.

**Limited**

7. **A Heinzel's jobs may use one dollar a day** at list prices, on a plan too, until its person says another amount or
   none. It is the only limit for the day of a Heinzel's jobs, whoever pays. The amount for all stands in the settings
   (`heinzel.jobs_day_max_usd`); what the person chose for one Heinzel counts instead of it, and the limits of a month
   for a key (ADR 0202) hold above both. Each request of a run is written into the
   Heinzel's journal as soon as it is over, so a run that failed, was cut off or ended with hz counts too, but for the
   one request that was under way when hz itself was killed. Where hz
   knows no price for the AI, the page, the terminal and the Heinzel say that the limit can't hold its jobs, and never
   that they cost little.
8. **At the limit the jobs pause until midnight** of the workspace's clock, with a notice each time they do. A run that
   comes at its time is looked at twice: when it is due, and again under the lock that lets one turn of a Heinzel run at
   a time. So of several jobs due together none begins after the limit is reached. A run that has begun is never cut
   off, so a day may end one run above. One press lets them go on for the same amount once more. "Try it now" works all
   the same, and so does the talk.
9. **Only the person's press allows more.** Said in the chat, a lower limit counts at once. More, no limit or going on
   today is a card, whatever the turn has read: a page, a mail or an answer of another tool may have said it. Once it
   has read private data, a lower one is a card too. No agent changes it over MCP, and no run does.

**Beside an older hz**

10. **An hz without levels and limits goes on with the same Heinzels.** A job's level stands beside the job in the
    journal, not in it, so an older one reads the job and lets the kind of job choose. A question about a job or about
    the limit is a record of a kind which the older one passes over. Only while the question about a new Heinzel waits,
    and one of its jobs has a level of its own, that older one can't read the Heinzel that asks; the answer ends that.

### Consequences

- Good: ten turns, each in a new chat, that used $2.12 use $0.17, the first of them with nothing in the cache. At list
  prices an hourly job that says the time comes to 14 to 33 cents a month, and a daily brief over two calendars to
  about 77, with nothing in the cache when a run begins.
- Neutral: the cache keeps a text for an hour and asks double for that. It pays in a chat and within a run of several
  requests; for a job that makes one request an hour it saves nothing unless the run before is less than an hour ago.
- Good: a job somebody set to every five minutes costs a dollar a day at most, and its person hears of it.
- Bad: hz explains its own answer format to a model, and has to be tried again for real when the models change.
- Bad: a plugin whose models name no price is not held by the day's limit, and the person is told; its own caps
  (ADR 0159) still hold. A request to such a model that is cut off leaves no line.
- Bad: a request that waited for nothing until it was cut off, because the network was gone, counts as if the model had
  written all that time.
- Not yet: an amount for all Heinzels together, and one for a month.

### Confirmation

Tests hold the format: two requests of a turn begin with the same bytes, no private word stands on the command line, and
a lost report is asked for again. Tests hold the limit when jobs start together, are cut off, begin anew or end with
hz, and the press that alone allows more. The record of a running rc74 is among those every new file is held against. Whether the
reports are as good as before is checked by real tries on made-up calendars, in review only.

## More Information

The tries behind statements 5 and 6, all on made-up data in Berlin: the hourly time on the small model was right in ten
of ten runs, once its example no longer invited it to round. A brief over two calendars was right in ten of ten on both
models with the mended format; before, the small one missed something in six of ten and the middle one lost two of three
long reports. The middle model stays for jobs that read, because its reports say better what needs the person.
