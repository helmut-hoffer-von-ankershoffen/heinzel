---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: owner (behaviour), architect (shape)
amends: 0194
amends-0194: beside its jobs a Heinzel keeps a schedule of its own, with its own words for each time; it writes it in a chat and in a run nobody watches, up to a number of times a day
amended-by: 0258
related: 0169, 0180, 0193, 0198, 0203
---

# 0206: A Heinzel wakes itself at times it sets, and its person sees them

## Context and Problem Statement

"Look every hour whether the washing machine is done, until six." "Wake me every morning at 7 with the question what I
am grateful for." With [ADR 0194](0194-a-heinzel-has-jobs-and-you-approve-what-it-may-use.md) that needs a job, or
another Heinzel, and nothing ever ends by itself. A first version hung such entries below a job and put a number of
starts on its card. A review found three holes in it: what the person had paused came back, a time that came while
another run went on was lost, and it went on after its last day. And a Heinzel without a job had no schedule at all. How
does a Heinzel say "wake me then, with these words", so that its person sees it, can stop it, and gets no bill they did
not agree to?

## Decision Drivers

- One sentence in the chat is enough; no card for something that is only a time and a few words.
- What the person paused stays paused. A promised time never vanishes without a word. After the end nothing comes.
- What a day can cost has a limit that nobody has to set first.
- One tool with plain words, for every AI hz can use.

## Considered Options

- **Entries that belong to the Heinzel, with one tool and fixed limits a day** (chosen)
- **Entries below a job, with a number of starts on its card** (the first version): a Heinzel without a job has none,
  each higher number is a question, and a run of an entry took the time of the job.
- **A job for each entry**: every small thing would have a card and a voice of its own, and need a yes.

## Decision Outcome

Chosen option: **entries that belong to the Heinzel, with one tool and fixed limits a day**.

1. **An entry** has a few words for the person ("looks whether the washing machine is done"), the words the Heinzel
   wakes with, times, an end, when it sends a notification, and a pause with a reason. The times are one moment, every so
   many minutes, also only between two hours, or clock times, on some days. The end is a moment, a day or a number of
   times. The words are the Heinzel's own: a run hears them, the time, and nothing of the chat.
   Its times may begin on a day (`starts`), come only every so many weeks (`every_weeks`, with days of the week) and
   leave days out (`not_on`). Instead of days of the week they may be days of each month (`of_month`): the 1st, the
   last day, the last Friday, the first workday, which is Monday to Friday and knows no holidays. A month without a 31st
   has its last day for it. hz counts all of this itself, so no run is paid for that only looks at the calendar. The
   weeks count from the first time it comes, and a change of the weekday keeps them. One
   time that moves is a day left out and a new entry for one moment. hz says the next three times back to the Heinzel,
   so a wrong count is seen, and what `tell` means, because a reminder without a notification is worth nothing.
2. **One tool, `wake_me`,** with an action: add, change, pause, resume, drop, list. A chat has it always, a run of the
   schedule too, and a run of a job once there are entries. **It counts at once, with Undo** below the answer and on the
   Heinzel's page. **Once a turn has heard words somebody else may have written**, a mail, a page, another Heinzel, or
   when it did not begin with the person's own word, a new entry and other words or times **wait on a card** that shows
   all of it, beside what stands today. A pause and taking an entry out need no card, for they only make it quieter. If
   the entry changes meanwhile, a press on the old card does not count. Five such cards wait at most.
3. **A day has room for 48 wakings of one Heinzel**, all entries together: every half hour, or every hour twice. Six of
   them are for what it set while nobody watched, or after it had read words from outside, unless its person asks for it
   in the message it answers. hz counts the fullest day to come when an entry is written, and says the numbers in the
   refusal. It counts again under the lock of the journal before each start; what is over the number waits until
   tomorrow. The limit in dollars of [ADR 0203](0203-what-a-heinzel-costs-is-seen-kept-small-and-limited.md) holds, too.
4. **The person's pause is above everything.** What they paused, only they start again: on the page, or by asking the
   Heinzel for it in a chat. A turn that nobody watches, or that has read words from outside, never does it. The Heinzel
   can't drop such an entry, nor put a pause of its own in its place, nor write the same one anew, and a change it makes
   is made to what stands under the lock, so that a pause pressed meanwhile stays. What it
   paused because its person asked for it in a chat, no run starts again. Retiring a Heinzel stops its schedule; after a restore the person starts it.
5. **While the Heinzel does something else nothing begins and nothing is written down.** The entry stays due, comes when
   the Heinzel is free, and says that it is late. Several missed times are one run. A run of an entry has an id of its
   own kind, so it neither takes the time of a job nor waits as one. One moment is given up after a week.
6. **After its end nothing comes, not even late.** A time exactly at the end counts, with ten minutes for the service.
   Then the entry goes from the list. If its last time never came, it stays there for a week and says so.
7. **A run ends when its person pauses or removes its entry meanwhile**: it sends nothing any more. When the run itself
   drops its entry, because the parcel is here, it still comes to its end and tells.
   **A run ends only what its person named an end for.** One run had posted the plan of the week, took “done” for the
   end and dropped the entry, so nothing came the next Friday and nobody was told. An end that is a time or a number is
   hz's own (`until`, `times`). Any other end (`ends_when`), such as “until the parcel is there”, is kept in the
   person's words, and hz takes them only from what they typed in this chat lately. Without them a run can't drop,
   pause it, end it sooner, make it rarer on any day of the next eight weeks, or have it tell less, however often it
   asks; it may say in its report that it could end. With them the entry goes when the run is through, and a run that
   is cut off, breaks or writes no report ends nothing. hz's own line above the report says what has
   ended, with Undo below it, and the notification says it, too. hz knows the words for “until” in a few languages; in
   any other the entry goes on until the person stops it. What they end in a chat needs none of this.
8. **Words written after reading keep that mark**: the run they start is told so, and another chat hears that there is
   such an entry and not its words.
9. **hz can set an entry for every Heinzel** (`register_standing_entry`), such as thinking back on its day once a night.
   It stands in the same list. The person can pause it and let it go on; nobody can remove it. One moment of it begins
   once, also after a crash. It counts in no number of point 3, and takes care of its own cost.
10. **The service looks every minute, but only while something comes within the hour**, and rests until the next time
    ([ADR 0169](0169-the-background-service-is-a-resident-scheduler.md)).
   Without the service nothing wakes a Heinzel. So the answer to a new or changed entry tells it when the service is
   off, or when notifications from Heinzels are, and it doesn't call the reminder done. The page says it, too.
11. **The person sees it** on the Heinzel's page, at a terminal, over the API, and in its own answer. An agent over local
    MCP reads the list without the words of point 8 and changes nothing.
12. **What it has to do stands on a checklist** in the section "To do" of its own page, one line of Markdown for each
    item, so that it outlives the talk and the person can change it by hand. The Heinzel sends the whole list with the
    tool `todo`; what the person added, ticked or took out since it last saw the list stays so. An item is open, doing,
    waiting for the person, stuck or done, and what waits for the person is shown first. What is stuck for more than a
    day the Heinzel says once. A turn that a message woke may keep the list, too, and takes nothing off it when the
    message did not begin with the person's own word.
13. **One day may be different, and all the rest stays** (`one_day`, kept as `but` in the times): a day and every time
    it comes on that day, or none. It holds for a job and for an entry of this schedule, because “tomorrow at 8 pm
    instead of 6” is said of both. Before, a Heinzel paused itself until the day after, and that evening's tablets were
    gone without a word. So a pause now also names what it leaves out today, and tells the Heinzel what to do if only
    one day was meant. The day stands in the times, so Undo, a card and the page carry it, and it goes two days after it
    has passed. For the service a time that is not one of the usual ones is a let of its own for that moment. In the
    record it stands beside the words of the job: an older hz reads the job as it was before, with its usual times.
14. **Jobs and its own schedule are one list for the person**, the soonest first: who asked for a reminder can't know
    which of the two it became. `heinzel coming` puts the next days of all Heinzels together, one row for each thing and
    day, and shows a paused one where it would come. Of another workspace hz knows only title and times in words, so it
    counts no days there. An entry that waits for something, such as rain, stands beside the days with what it waits
    for: its looks every few minutes are no times at which it comes.
15. **Instead of times it can wait for something** (`it_is`): that it rains, snows, storms or is dry, that the Mac is
    busy or calm, has a network again, runs on battery or is plugged in. The list is closed, and hz answers yes, no or
    not known ([ADR 0229](0229-a-heinzel-senses-its-surroundings.md)). It looks every five minutes, without any AI, in
    one short process of the service, only in the hours and on the days the entry names, and wakes the Heinzel when it
    turns from not so to so, four times a day at most. What is so at the first look wakes nobody, unless the entry's
    hours of the day begin with it; not known changes nothing, and what this hz can never see is refused at once, in
    words. So is “when the network is gone”: no wake-up reaches the AI then. If the Heinzel does something else at that
    moment, it wakes afterwards, and only if it is still so.
15. **Its notification comes where the person wants it** (`where`): on the phone, here, or both. Without a word hz decides
    as before. It is said only when the person said it, stands at the end of the entry's line (“tomorrow at 19:00, once,
    on your phone”), and so in the list, on a card and in Undo. A chat and a report are where they always are; only the
    notification moves. When hz reaches no phone, the Heinzel hears it as it writes the entry and says so instead of
    promising; the notice then comes on the computer ([ADR 0176](0176-push-notices-through-a-heinzel-relay-end-to-end-encrypted.md)).

### Consequences

- Good, because one sentence is enough, also for a Heinzel without a job, and it stops by itself.
- Good, because the most a day can wake it is known without a setting.
- Bad, because an hourly entry without an end costs a run every hour. The page and its answer show it, and ADR 0203
  stops it at the limit of the day.
- Bad, because a run that nobody watches writes something that acts later. Points 3, 4 and 8 hold it: it reaches and
  tells no more than before.
- An entry may come “with a sound” (`with_sound`, ADR 0043). Only its person asks for it: never a run, and once the
  words of somebody else are in the turn only their own message or the card. They take it back at the entry.
- Not yet: a look by a program of the person, and questions into a table.

### Confirmation

`tests/unit/modules/heinzel_own_schedule_test.py` goes through a day with a clock of its own, and
`heinzel_own_schedule_review_test.py` holds the tests of the review that found the three holes.
`heinzel_one_day_test.py` holds the one day that is different, `heinzel_own_ask_test.py` the card and Undo,
`heinzel_own_where_test.py` the place of a notification, `heinzel_todo_test.py` the checklist and
`heinzel_coming_test.py` the days of all Heinzels.

## More Information

Point 7 of ADR 0194, "a run nobody watches changes nothing", has this one exception.
