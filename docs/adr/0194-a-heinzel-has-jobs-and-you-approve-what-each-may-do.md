---
status: proposed
date: 2026-12-25
implementation: partial
decision-makers: owner (behaviour), architect (shape)
amends: 0049, 0193
amends-0049: a Heinzel's recurring work is a job with one approval, not a contract and a schedule with one each
amends-0193: a job may name the kinds of data it reads; the yes to the job is the yes to them, in that job only
related: 0021, 0045, 0046, 0099, 0115, 0146, 0160, 0186, 0192
---

# 0194: A Heinzel has jobs, and you approve what each may do

## Context and Problem Statement

A person wants a Heinzel that looks after something: "every morning, look whether my blog is well, and tell me when
something needs me". Today that takes a contract with a dollar limit, a review with JSON, a schedule in minutes and a
second review. Scheduled turns can't read a program's answer, and the background service refuses to run them. How does a
Heinzel get steady work, act on it without somebody watching, and still do only what its person agreed to?

## Decision Drivers

- Role, job, times, "tell me when": a person knows these words. Terms, bindings and cadences they don't.
- One yes for one job, given to a list that can be read. What is not on the list, the Heinzel asks for.
- The freedom grows by asking: a yes today covers what was on the list today, never what is thought of tomorrow.
- Only a person says yes. Text never does, whoever wrote it.
- The same job through every door: the app, a chat with a Heinzel, the command line, the API.
- A Heinzel lives in one workspace now, and can move to another one later.

## Considered Options

- **Jobs with an approved list, run by hz** (chosen)
- **Extend contract files** (ADR 0021): they have clock times and drafts, but no name, no chat and nobody to answer.
- **Make the two reviews of ADR 0049 nicer**: a contract and a schedule stay two things for one wish, and neither can
  say "may run these three commands in this folder".
- **Give a Heinzel a shell and tell it in words what not to do**: a sentence in a prompt is no limit.

## Decision Outcome

Chosen option: **jobs with an approved list**, because a list of exact things is the only kind of freedom a person can
judge before giving it, and hz can hold a Heinzel to it.

1. **A Heinzel has a role and jobs.** The role says in the person's words what it is there for. A job has a title, the
   task in plain words, its times, what it may do, and when it tells the person: when something needs them, every
   time, or never. A role alone gives no right to anything.
2. **Times are times.** Weekdays and clock times of the workspace, or every so many minutes, or only when asked. A Mac
   that slept runs the latest missed time once and says so.
3. **"May" is a list, and the list is the limit.** Each entry is of a kind hz knows and can hold the Heinzel to:
   - `commands`: a folder and exact commands, each a list of words, never a shell line. hz runs them itself before the
     turn and gives the Heinzel their answers. The model chooses no command, no word and no folder.
   - `read`: a kind of the person's data (ADR 0193), for this job only. A kind counts once an operation reads it without
     carrying a word out of hz, for nobody watches a run and reading ends sending.
   A job has either commands or data: a run with commands has no tool that reads. An unknown kind can't be proposed.
   The tools of a run are picked from the approved card, one by one: the operations that read a kind it names, asking
   for a job, and its one notice. Nothing else of hz is there, not even as a proposal, and nothing hz learns later
   until a card can name it. A job without an entry only thinks and writes its report.
   New kinds, such as writing in a folder, sending or publishing, are changes of this record. Notes on the board and
   drafts stay inside hz and need no entry.
4. **One question, one press.** A new or changed job is an *ask*: hz's card names the Heinzel, the task, the times and
   every entry in full, new ones first, and *Yes* and *No*, none preselected. The press names the exact text it saw by
   its digest; a different text is refused. *No* ends the question. The approved job goes on unchanged until a change of
   it is approved. No text of a job can look like a line of the card: a long one or one with several lines stands
   apart. A folder is shown and approved as the real place a link leads to, and characters nobody sees are refused.
5. **Who can press.** The signed-in app and its paired devices, and a person at a real terminal who saw the same list.
   Not an API token, not MCP, not an agent, not what somebody writes in a chat. The API and scripts can do everything
   else: create, change, pause, remove.
6. **A Heinzel asks with the same card.** It can propose a job for itself, more entries for one it has, another Heinzel
   with a role and jobs, taking over a task that something else does today, and a move to another workspace. Its reason
   stands on the card as its own words. hz never switches off the old task: the card says who does.
7. **Three things always wait for the person**, whatever was approved: any spending, from the first cent; deleting for
   good, while the Trash and an archive are fine; and every email, also one to a single person. No kind of entry gives
   them. A run prepares them and says that they wait. hz can't see what a program does, so a command that does one of
   them is the one gap: a Heinzel is told never to propose it, and the card says so and shows the person every word.
   An exception, such as one named kind of email that goes out without a press, would be an entry of its own on the
   card of one job, never a general setting.
8. **Commands run small.** No shell; the person's own rights; an environment with a search path, the home folder, the
   language and nothing else; a time limit each and for all together; the whole process group ends with it; output is
   cut at a limit, and the cut is said. The folder is the exact one that was approved, belongs to the person, can't be
   written by others, and is looked at again before every run. A command that fails, is missing or is cut off is
   reported as *not known*, never as good. If the person chose which keys of an answer the Heinzel hears, it hears
   nothing else, also when the command fails. Each command starts only while the yes still stands.
9. **What a command prints is data** (ADR 0146). A turn that got such answers has only tools that stay inside hz: the
   board, drafts, asks and the notice to its person. Every raw answer is kept with the run, so that a report can be
   checked against it.
10. **A run leaves a report in the Heinzel's chat**, with the time it was meant for. What went wrong is a report too. A
    notice goes out only as the job says, at most one for each run, and the same one not twice in a row, unless the
    person wants to hear every time.
11. **The background service is the only one that runs a due job.** A run it started is known by a mark only it can
    hand over. *Try it now* is the person's press and needs none. One time runs at most once, also after a crash. If hz
    itself is ended in the middle of a run, the run is over: the service says so in the chat within a minute, and ends
    the command it left only with proof that the process is that command (its number, the moment it was born, its own
    group). With it, everything the command started in that group ends too, and hz says so only once it has. Without
    that proof it leaves the process alone and says that too.
12. **A job can move.** Role, look, jobs, notes and drafts are one document without approvals, sign-ins or keys. In
    another workspace every job waits for its yes again, for a folder and a program there are not the same ones.
13. **Who thinks is no part of a job.** A job names what it may reach, never which model reads it or who pays. The same
    job runs on every AI access a chat with a Heinzel runs on: Claude Code with a subscription, and every plugin that
    brings models (ADR 0159).
14. **Not yet.** A job that asks for mail or documents is refused with one plain sentence, and so is a yes to the last:
    - *Mail*: no operation reads mail, so a job can't look at it, and can't put an answer into the drafts of a mail
      program. The text of an answer can stand in the report.
    - *Which mailboxes and which calendars*: today an entry names a whole kind. A choice becomes one more field of the
      entry, whose default means all of the kind, so that what was approved before stays approved.
    - *Documents*: a search goes out to the service that holds them, and nothing may go out after the first read. A job
      that gathers notes from documents needs a rule of its own for that.
    - *An amount for a run and for a month* on the card. Until then a run is held by its minutes and its 12 requests.
    - *Another Heinzel and a move* are stored and shown as questions.
15. **No preview flag** (ADR 0115): without a yes nothing runs, and the yes is the switch.

### Consequences

- Good, because one press decides one thing that can be read, and more freedom is always one more question.
- Good, because the limit is held by hz and not by the model.
- Bad, because an approved command runs whatever its folder holds at that moment. Who may change the folder changes the
  run. The card says so, and work in a closed box is ADR 0192.
- Bad, because schedules of ADR 0049 stay beside jobs until each is moved over. New ones are made as jobs only.

### Confirmation

Tests go through the real child of the background service for a due job, a job typed by hand, a changed digest, a changed
folder, a command that hangs, forks or floods, and an answer that tries to give orders. The security review of the
commands is written down before the first release that has them.
