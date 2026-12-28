---
status: proposed
date: 2026-12-25
implementation: partial
decision-makers: owner (behaviour), architect (shape)
amends: 0043, 0049, 0193
amended-by: 0198
amends-0043: a notice its person ordered with a time comes at that time, outside working hours and beside the rate limit, takes the place of the one before it, and ends when the next one is due; quiet mode still holds it
amends-0049: a Heinzel's recurring work is a job, a prompt and a time, not a contract and a schedule with one approval each
amends-0193: a Heinzel may be given kinds of data for its jobs; that yes holds for the runs of its jobs only, beside the rights of its chat
amended-by: 0197
related: 0021, 0045, 0046, 0099, 0115, 0146, 0160, 0186, 0192
amended-by: 0203, 0206, 0222
---

# 0194: A Heinzel has jobs, and you approve what it may use

## Context and Problem Statement

"Create a Heinzel that pushes a notification with the current time, once an hour." "Every morning, look at my calendar
and remind me of one thing." Today that takes a contract with a dollar limit, a review with JSON, a schedule in minutes
and a second review. How does a person get steady work done by saying it once, and still decide alone what works for
them and what it may use?

## Decision Drivers

- One sentence, one card, one press; the result is there at once and not tomorrow.
- A person writes no list, no JSON and no file, and is not asked about a changed word or another time.
- What can do harm is what a Heinzel may use. That is what a person must see and decide.
- Only a person says yes. Text never does, whoever wrote it, and neither does a script.
- What a stranger wrote must not travel from one run into the next.

## Considered Options

- **A job is a prompt and a time; what a Heinzel may use is a list of its own with a yes** (chosen)
- **Approve each job with everything in it**: every changed word asks again, and people learn to press yes.
- **Contract files** (ADR 0021): they have clock times and drafts, but no name, no chat and nobody to answer.
- **Let a Heinzel do what it finds useful and show it afterwards**: a sentence in a prompt is no limit.

## Decision Outcome

Chosen option: **a prompt and a time, and a list of what it may use**, because the words of a job harm nobody while the
list is short, and the list is short enough to be read.

1. **A Heinzel has a role, jobs and access.** The role says what it is there for. A job has a title, a task in plain
   words, its times, and when it tells the person: when something needs them, every time, or never. The access belongs
   to the Heinzel and counts for all of its jobs; it is empty at first.
2. **Times are times** of the workspace's clock: weekdays and clock times, or every so many minutes, 5 at least. An
   interval that fits into the hour or the day stands on the clock, so every 60 minutes is the full hour, day and
   night. A Mac that slept runs the newest missed time once and says that it is late.
   Days of the month (`1`, `last`, `last fri`, `first workday`) stand in place of weekdays; the background service
   wakes such a job every day at its time, and hz itself sees whether it is one of its days, so no run is paid for that.
   `not_after` is the latest useful start: a missed run that could begin only later is left out, and hz says so in the
   chat.
3. **What the person writes counts at once**: a job, a role, a pause, in the app, on the command line and over the API.
   An agent does not do it for them over MCP; one that types `hz` at a terminal counts as the person, in all of hz. In
   a chat its person watches, a Heinzel changes the words and times of its own jobs at once, and hz writes before
   the answer what is different, old and new. Once that chat has read or heard private data, the Heinzel can only pause a
   job there by itself: a mail or a calendar entry holds a stranger's words, and they must not become the order of a
   job. Any other change is then a card with the job as it is and as it would be. Every card written after such a read
   says so in hz's words and leaves out the Heinzel's reason.
4. **A new Heinzel is one card and one press.** Any Heinzel can suggest one: name, look, role, jobs and access, with
   hz's own choice for what nobody said. The press makes it and starts each of its jobs for the first time. If hz ends
   in between, the next press finishes the same Heinzel, and no job starts twice.
   The first run shows what will come, and its time has not: a reminder of tablets that came at half past nine read like
   the real one. So hz itself writes above its report "A sample from 7:57. The real one comes at 8:00:", in the language
   of the job, also in a notice the Heinzel sends then. A job that reads and tells only news has no such line: what it
   finds is real. A run a person asks for later hears that its time has not come, and when it comes.
   A card that was written after something was read says where those words came from, by hz's own records: "It had read
   your mail and pages on the web before it wrote this". Where the records can't name all of it, the card says so in
   general. Only a card that sets nothing but values from hz's own lists, such as the colour of a hat, says nothing.
5. **Access has kinds, and a yes for the whole list.** `read` is a kind of the person's data (ADR 0193), once an
   operation reads it without carrying a word out of hz. `folder` is one folder it works in, shown and approved as the
   real place a link leads to; hz refuses it until its commands run where they can't reach hz itself. A Heinzel has one
   or the other, for what it reads may come from strangers. The card shows all of it and what is new, where each kind comes from by name, and what is missing
   before the first run, such as a mailbox nobody connected. Taking it back needs no question.
6. **The press comes from the signed-in app** or a paired device, and names the exact text it saw by its digest.
   hz refuses it from a terminal, an API token, MCP, a run and a message. That does not stop a program of the same
   person on the same computer: it can speak to the app's own socket or load hz itself, and so press. A Heinzel that
   reads nothing gives such a program nothing it lacks; before a Heinzel may work in a folder, this has to be closed.
7. **A run nobody watches changes nothing**: no job, no role, no Heinzel, no access, not even its own. Its tools are
   the operations that read what the access names, and its one notice. It hears its role, its job, the time and its
   person's name as it stands in their profile, for a list of tasks names people and it has to know which one is theirs.
   No address, handle or role goes with it, and the setting says where the name goes. It hears nothing of the chat or of
   the run before. That also keeps it cheap: an hourly run is one short request. When nothing
   here can read a kind it may use any more, the run fails and says so; "nothing needs you" would be a guess. hz itself
   says before the report what was not read, such as one calendar of several, a second mailbox that is connected, the
   mail from before its list begins (it goes back three days at most, and the report before may be older), or the mail
   when the run never looked at it, whatever the Heinzel says of it. These lines are plain text: a stranger names a
   shared calendar, and an open comment in the report would hide what follows it. A run that left out a whole kind,
   because it never looked or could read nothing of it, is `partly` done and not `done`; its notice is the ordinary one.
   A run that read nothing of what it asked for has failed, and so has one whose report is a single stray word, after it
   was asked once more. When the person takes back the access or pauses the job while it runs, its answer is thrown
   away. The run hears when the report before it was made, and nothing else of it. A calendar is read from the first
   minute of today, not from now on: a run in the evening would find a full day empty. Each answer says in words from
   when to when it was read, and of each appointment whether it is over, so that a report can tell "nothing more today"
   from "nothing today" and "no new mail since yesterday, 18:00" from "no mail".
8. **Three things always wait for the person**: any spending, from the first cent; deleting for good, while the Trash
   and an archive are fine; and every email, also one to a single person. No access gives them. An exception would be a
   line of its own on the card of one Heinzel, never a general setting.
9. **A run ends in the chat**, as one line with its time and the report, or what went wrong, in hz's words. The report
   is in the language its job asks for, else in the one the job is written in; a mail never decides it. A notice goes
   out only as the job says, at most one for each run. One the person ordered from every run comes at its time,
   also at night, takes the place of the one before it in the list, and is gone once the next is due; quiet mode holds
   it, and 13 in an hour are the most for all jobs together. Any other waits for working hours, and the same one is not
   sent twice in a row. A Heinzel that may use private data keeps its words off the lock screen: the notice has the
   Heinzel's name and says only what waits: a report, a run that did not get done, or something that may need the
   person. A later chat hears a run as data, never as words of the person or of the Heinzel. If the job says so, its
   latest report stands on Today with its time; one that failed since is said first, as is that the background service
   is off, and several share one card. Agents get neither that card nor the reports: over MCP a Heinzel's chat says that
   there was a run and nothing of what it says. For the same reason `mail new` is no MCP tool: a person reads it at a
   terminal or in the app, and a Heinzel by its own tools under the yes on the card.
   With the report hz keeps which mails, appointments, issues and documents the run was handed, a hundred at most: the
   kind, the calendar or project, the id there, the subject and the time, and none of the text. So the Heinzel can find a
   thing again when its person asks about it later. This list is as private as the report, for a subject is a stranger's
   words. A run that failed keeps it too.
10. **The background service alone runs a due job**, and one run of a job at a time. A time runs at most once, also
    after a crash. If hz is ended in the middle of a run, the service says so in the chat within a minute.
11. **Who thinks is no part of a job.** It runs on every AI access a chat with a Heinzel runs on (ADR 0159). While
    another one is chosen, the Heinzel says so before anybody types, the first run that meets it says so once, and the
    jobs wait.
12. **What stands fixed for the runs is set by hz and never by the model.** A job may carry a few names and values that
    every command of its runs finds in its environment (`REHEARSAL=1`, `RUN={run}`), and one command that is asked
    before the run starts, where the commands of the run work, without network and for a minute at most. Any other answer than its yes ends the run before an
    AI is asked, with the reason in the chat (in a folder what it printed counts as a stranger's words, so it
    stays in the list of commands); so does a Mac on which commands are off. The record itself refuses both
    without the person's yes: a Heinzel proposes them on a card, a changed value is a new yes, and `hz` at a terminal asks
    too, because an agent types there as well. An Undo that would change them is a press on its button in the app; said
    in a chat or typed at a terminal, it takes back nothing. No name that hz sets itself is taken, nor many by which a
    shell or a program would load something else, nor one that sounds like a secret: the values are plain text. They
    tell the job's own programs what they may do; they are no fence, for a command line can set a name anew for what it
    starts.
13. **No preview flag** (ADR 0115): without a job nothing runs, and without a yes nothing is used.

### Consequences

- Good, because the person decides once about something that can be read, and never about a word or a time.
- Good, because the limit is held by hz and not by the model.
- Bad, because a Heinzel in a chat may be talked into other words for its own job by a web page or another server's
  answer it reads there. It can't widen its access that way, and hz's line in the chat says what changed. Narrowed by
  [ADR 0198](0198-a-heinzel-changes-itself-and-every-change-can-be-undone.md): such a change waits on a card.
- Bad, because a person who asked about their day presses once more for a changed job in that chat.
- Bad, because schedules of ADR 0049 stay beside jobs until each is moved over. New ones are made as jobs only.
- Not yet: a folder, documents, a choice among mailboxes and calendars for one Heinzel, an amount for a run and for a
  month. Until then a run reads every calendar the person has switched on, and is held by five minutes and 12 requests.

### Confirmation

A test goes from the sentence in the chat over the card and the press to the notice of the first run, and another
through the web API. The gates have their tables in `tests/unit/gates/job_test.py`; notices are tested with a fixed
clock at night, at the weekend, after sleep and in quiet mode.
