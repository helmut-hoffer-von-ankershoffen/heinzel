---
status: proposed
date: 2026-12-25
implementation: built
decision-makers: owner (behaviour), architect (shape)
amends: 0057, 0158, 0194
amends-0057: a turn on a Claude Code plan is recorded with what it is worth, for whom and for which answer and job; what a Heinzel's jobs use in a day is a limit that holds, not only a level that shows
amends-0158: in a job's run Auto goes by the kind of job, Low for one that reads nothing and Medium for one that reads, and a job may have a level of its own
amends-0194: how hard a job thinks is a part of it, and a Heinzel's jobs have an amount for a day
amended-by: 0242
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
   Under an answer only what a key costs is said. What a plan covers is not, since nobody pays it.

**Small**

3. **What never changes stands in front.** A request to Claude Code has hz's own words and its tools as the system
   prompt, then one block for each message, written the same way every time: no clock, no id and no count. So the next
   request reads all but its newest messages from the cache. Other programs on the computer can read a command line:
   nothing the person said, and nothing about them, stands in it. The next question of a chat does the same: how the
   Heinzel stands now comes first, then the talk, oldest first, and each message of the person says when it was said, so
   that no clock moves in front of it. Ways to Claude get a block for each message, because its cache holds whole ones.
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

**The talk**

11. **A person sees how full a chat is, and what fills it**: the talk, hz's own rules, the tools of each place, what the
    Heinzel is there for, and what is free. The total is what the AI itself counted of its last request. hz knows how long
    each part of that request was, shares the count among them and says that these are estimates. No request is made for
    it, and lengths, counts and names of places are all that is kept, in the journal and on the answer's stream.
12. **"Sum up now" is the person's press on what hz does by itself when the talk no longer fits**: one request to the
    chat's own AI, counted like an answer, one at a time, and a Stop leaves the chat as it was. The messages stay. It
    waits while an answer is being written, and what may repeat private data is summed up only by the person themselves.
13. **The person reads the summary and adds what is missing**, ten lines at most. hz keeps these as the person's own
    words beside it, sends them along with it, and no later summary rewrites them. A thin line in the chat stands where
    the part that was summed up ends, and opens it.
14. **How much of the talk goes along word for word is a setting**, at most 240 kB, and more than 48 kB of it only where
    the chosen model holds it beside hz's rules, its tools and an answer. It stays at 48 kB unless the person says more:
    older parts are summed up then, and in the tries nothing that was asked for later was lost by it.
15. **No question waits for a summary.** When the talk fills three quarters of its room, hz has all but the newest
    quarter summed up in the background, after an answer, but not at a terminal. That summary waits and nothing changes
    until the talk no longer fits; then, at the start of a question, it takes the older part's place, and about half of
    the room is word for word. Used at once it would make the AI read the talk anew long before that is needed. It says
    what is open, promised, wanted, decided and done, and names, dates and numbers letter for letter. hz itself, not the
    AI, writes down which days it covers and which files the person gave in them. When none could be prepared, the
    question that needs one asks for it as before.
16. **What is in a file stands in the talk, right above its message** (ADR 0214), and stays there as long as the cache
    holds the talk. So a new file moves nothing that was said before it, and a second question about one needs no second
    request.

**One answer**

17. **What an answer has read stays whole as long as the model surely holds it**, up to 400 kB, and 160 kB where nobody
    knows the model's room. Each step is kept in the cache, so the next one reads it at a tenth of the price; with the
    rules, the tools and the talk that makes four marks, all that Claude takes. When the room runs short the newest
    results stay whole, and an older one becomes its beginning behind a line that says it was read. That line never
    invites to read it again. A server outside hz is not asked the same thing twice in one answer: hz gives what it
    kept. What failed there may be tried again. hz's own tools are asked again, because a page or a job may have gone
    on since.
18. **An answer that comes near its limit ends with words.** From 80 % of what one answer may cost, or when one more step
    like the last one would pass a limit of dollars or tokens, the model is told to answer now with what it has and gets
    no more tools; it says that a limit was near, not which one. A model that goes on all the same ends at the limit, and
    hz says what was done.
19. **What came from the cache counts a tenth against the most tokens of an answer, as it is priced.** Writing to the
    cache, reading afresh and what the model writes count in full. Every step sends all that came before it once more:
    counted one by one, a cheap answer of many steps ended at its million tokens long before its limit in dollars. That
    limit stays as it is, and with a key it is the one that ends an answer.
19. **Beside each message hz says in which language to answer it**, in one line that stays with the message: the one the
    person wrote it in, unless they asked for another. Told nothing, Haiku answered 13 of 48 English questions in
    German, for hz's rules said how to speak German and its times name the person's zone. So that rule goes with a
    message where German is spoken or asked for, and no longer with every one. hz tells English and German by their
    small words, outside quotes and code. A message that tells none ("6:15") is answered as the one before it, and a
    third language is left to the AI. What a Heinzel writes when it wakes by itself, or because another wrote to it, is
    in the language its person last wrote to it in; a job's report keeps the language of the job (ADR 0194).

### Consequences

- Good: ten turns, each in a new chat, that used $2.12 use $0.17, the first of them with nothing in the cache. At list
  prices an hourly job that says the time comes to 14 to 33 cents a month, and a daily brief over two calendars to
  about 77, with nothing in the cache when a run begins.
- Good: a talk of 25 questions costs $0.23 with a key instead of $0.56. Before, each question cost more than the last
  one, 1.3 cents the fifth and 3.5 the twenty-fifth; now each costs about 0.9.
- Good: a question that reads many papers comes to its answer. Four real ones that cost $1.70 together, one of them
  without an answer, cost $0.71 and all have one.
- Bad: with a key the cache keeps a talk for five minutes. The first question after a longer break pays for all of it
  again, so a long talk that somebody comes back to is where the money goes.
- Neutral: the cache keeps a text for an hour and asks double for that where Claude Code is used. It pays in a chat and
  within a run of several requests; for a job that makes one request an hour it saves nothing unless the run before is
  less than an hour ago.
- Neutral: a change of what a Heinzel is there for, or of its jobs, stands in front of the talk, so the AI reads the
  talk anew once after it.
- Good: a job somebody set to every five minutes costs a dollar a day at most, and its person hears of it.
- Bad: hz explains its own answer format to a model, and has to be tried again for real when the models change.
- Bad: a plugin whose models name no price is not held by the day's limit, and the person is told; its own caps
  (ADR 0159) still hold. A request to such a model that is cut off leaves no line.
- Bad: a request that waited for nothing until it was cut off, because the network was gone, counts as if the model had
  written all that time.
- Not yet: an amount for all Heinzels together, and one for a month.

### Confirmation

Tests hold the format: two requests of a turn begin with the same bytes, each question of a chat repeats the one before
it letter for letter, no private word stands on the command line, and a lost report is asked for again. A stand-in for
Claude's cache counts what each of nine questions sends anew: it fails when the talk goes as one text again, or when a
clock stands in front of its old part. Tests hold the limit when jobs start together, are cut off, begin anew or end
with hz, and the press that alone allows more. The record of a running rc74 is among those every new file is held
against. Whether the reports are as good as before is checked by real tries on made-up calendars, in review only.

## More Information

The tries behind statements 5 and 6, all on made-up data in Berlin: the hourly time on the small model was right in ten
of ten runs, once its example no longer invited it to round. A brief over two calendars was right in ten of ten on both
models with the mended format; before, the small one missed something in six of ten and the middle one lost two of three
long reports. The middle model stays for jobs that read, because its reports say better what needs the person.

The tries behind statements 11 to 14, on a made-up talk with a key, on Claude Sonnet 5.6 at medium effort. The 25
questions had answers of about 950 letters; the same 25 were asked before and after. For the length of the talk, ten
questions about things said early were asked in a talk of 204 messages, 199 kB:

| Goes along word for word | Right | First question | Each of the next nine | First one after 5.5 minutes | Summaries before |
|---|---|---|---|---|---|
| 48 kB | 10 of 10 | $0.053 | $0.005 | $0.055 | six, $0.37 together |
| 120 kB | 10 of 10 | $0.112 | $0.008 | $0.113 | one, $0.14 |
| 240 kB | 10 of 10 | $0.233 | $0.013 | $0.235 | none |

The first words came after about two seconds with each of them. From these numbers, worked out and not measured, 48 kB
is the cheapest from about the sixth return after a break on. "Sum up now" in the talk of 240 kB took 25 seconds and
$0.14; the first question after it cost $0.12 instead of $0.23, and all ten were right. That is one talk and ten
questions, no proof that a summary keeps every detail.

The tries behind statements 17 to 19. A stand-in that is billed like Claude was asked about 17 papers: it read them 63
times and ended at its limit of a dollar without a word; now it reads each once and answers for $0.20. Four real
questions over servers with papers, on Claude Sonnet 5.6 at medium effort with a key, once before and once after:

| Question | Requests | Cost | Read afresh, in tokens | Ends with an answer |
|---|---|---|---|---|
| a medicine and depression | 16, now 6 | $1.07, now $0.32 | 477,000, now 200 | no, now yes |
| preprints on malaria | 8, now 6 | $0.22, now $0.13 | 86,000, now 200 | yes, yes |
| how a model finds its tools | 10, now 8 | $0.22, now $0.08 | 87,000, now 200 | yes, yes |
| two painkillers | 5, now 5 | $0.20, now $0.18 | 76,000, now 200 | yes, yes |

Part of it is that Claude made fewer steps this time. The last one saves little, because most of what it read came with
its last step, and storing that costs a quarter more than reading it once. None of the four came near a limit, so
"answer now" was tried with the stand-in only.
