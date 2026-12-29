---
status: proposed
date: 2026-12-26
implementation: built
decision-makers: owner (behaviour), architect (shape)
related: 0177, 0180, 0193, 0198, 0203, 0206, 0218, 0222
---

# 0223: A Heinzel thinks back on its day once a night

## Context and Problem Statement

A person tells their Heinzel twice to give times in Berlin time, and the week after it does it wrong again. It has five
notes about one choir, and one of them names a day that is no longer so. In the talk nobody has the time to put that
right. How does a Heinzel learn from its day and keep its notes few and true, while nobody watches, without making
anything up, without a stranger's words becoming a rule, and for a few cents?

## Decision Drivers

- What is known about agents that rewrite their own memory: they lose conditions, join what is not the same, and after
  some rounds believe their own mistakes. So the record stays, and the night works from the record alone.
- Whoever reads a note must be able to look up where it is from.
- The person sees in the morning what was done, and takes back a part with one press.
- Nothing happened, nothing spent.

## Considered Options

- **Small steps, in which the AI only points and hz checks and writes** (chosen)
- **One long prompt that is given all notes and returns them better**: the shortest to build. But then every line of
  every note went through a model each night, and nobody can say which word was lost.
- **No night, only the search in what was said** (ADR 0222): nothing can go wrong, but a Heinzel must first think of
  looking. A mistake it doesn't know of it makes again.
- **Learning in the talk, at once**: it does that already when the person says "remember this". What only shows over a
  day, such as the same correction twice, it doesn't see there.

## Decision Outcome

**Switched on for every Heinzel** since 28 December 2026. `heinzel.dreaming` (Settings, Heinzels) switches it off for
all of them, Pause in the Heinzel's own schedule for one. `hz heinzel dream-now` starts a night by hand in either case.

Chosen option: **small steps with checks between them**, because what must not go wrong is then done by hz and not left
to a model.

**The seven steps**

1. **Is there anything new?** Without a new message there is no dream and no request. None either once the
   Heinzel's jobs have used what a day allows (ADR 0203).
2. **Collect the day**: what was said since the last night, which runs failed, and to which cards the person said no. An
   answer whose turn had read private data or heard a stranger is left out whole, and so is what is itself a stranger's.
   Of a run that failed after such a look, only that it failed is there. What an agent or a program sent into the chat, and
   what hz wrote there at a press, are not the person's words: they stay out, and so do the answers to them.
   Passwords and keys are taken out. A day has room for 36,000 letters; of a longer one the oldest messages stay out,
   and the night says how many.
3. **What is worth keeping?** The AI names facts, lessons about its own work, open things and new rules, each as one
   sentence with the places it is from, and each day in one sentence.
4. **Does the record bear it out?** hz throws a sentence away when it names no place, or a place that is not there; when
   a number, a date, a link or an address in it stands at none of its places, or only in what the Heinzel said without a
   yes of the person after it; and when a rule rests on anything but the
   person's own words. What is left goes to the AI once more, now only next to its sources: which of these are wrong?
   Names and the sense are up to this second look. What is over by tomorrow (a card that waits, a hat, a reminder that
   stands in the schedule anyway) belongs into the diary at most.
5. **Where does it go?** The AI names the note, the line it takes the place of, notes with the same subject, and lines
   that say the same. It writes no text here. For a line that is no longer so it copies out what was and what is now;
   hz looks for both in the two lines, and does nothing to the old line when they aren't there. When it says "known" but
   the numbers differ, hz takes that as a change, not as known.
6. **hz writes.** It takes the checked sentence letter for letter and puts behind it whose talk it is from, the day and
   the place: `(Helmi, 26 December 2026, p412)`. `transcript_read` opens that place.
7. **The record of the night** holds what was done, thrown away, left out and spent.

**What a night may change**

8. **Only notes this Heinzel wrote last.** The person's own notes, those of other Heinzels and those that hold a
   stranger's words or private data are not touched. When a new sentence belongs into such a note, hz writes no second
   note beside it; the record of the night counts it.
9. **A fact that changed keeps its line**, which now begins with "Until 26 December 2026"; the new one stands beside it.
10. **Joining loses nothing.** All lines of the joined notes stand in the one that stays. A line that says the same as
    another one goes only when each of its numbers, names and links stands in the other. The note that was taken in lies
    in the trash. One that others link to takes the rest in and is never taken in itself. When somebody writes in one of
    them while the night is thinking, all of them stay as they are, and what is new goes into a note of its own.
11. **A lesson goes to "What I learned" on its page**, 25 at most. **Its next answers and its runs hear the newest of
    them**, within 1,200 bytes; without that a night would change nothing. A page can be marked by a single mail that
    was read, for good. So hz remembers which lines a night wrote there, and those are heard all the same. On
    such a page a night, too, sees and changes only those. What is left of an older line is none of them.
12. **What the Heinzel is there for it never changes by itself.** A new rule becomes a card, one for each night, and
    counts with the person's yes (ADR 0198). What is agreed already, in the very same
    words but for small ones, is not asked again.
13. **One line for each day in its diary**, a note for each month, and never in a note of that title by somebody else.

**Its life so far**

14. **Each night hz makes a timeline anew, from the record** and never from the lines of the night before. Its birth and
    its turning points stay for good: the first job, another name or hat that lasted to the end of the day, a Heinzel it
    made, retired and back, the best and the worst day by what was done, failed, taken or thanked for.
15. **Days become weeks, and weeks months**: after 7 days a day goes into its week, after 35 days a week into its month.
    hz does the counting. The one sentence in it is that of the day with the most messages, letter for letter, as it was
    checked in its night. Days from before the first night have a sentence as far as the talk fits into it; the others
    have only what hz counted.
16. **All of it stands on its page**, below "My life so far", which only hz writes. **Ten lines at most go to the AI**,
    in 1,200 bytes, each with its date and its source. They change once a night at most. The page has room for 12,000
    letters of it; after some years the oldest months are no longer shown.
    **Nothing is lost by that**: these are only views. The Heinzel goes from any month to its weeks, its days and the
    very message with `transcript_timeline` and `transcript_search` (ADR 0222), and the page with `first` and `last` of
    `hz heinzel life`, both from the record, however long ago it was.

**When, and for how much**

17. **It stands in the Heinzel's own schedule** (ADR 0206), where the person sees it and pauses it: between 3:05 and
    3:54, each Heinzel at a minute of its own, and an hour later, up to six o'clock, when somebody wrote in the half
    hour before. A Mac that slept makes up for the last night only, within twenty hours, and that one night looks at all
    days since the one before. No night begins on battery, or within half an hour of the last key or movement of the
    mouse. The entry is hz's: it is not among what the Heinzel says about itself, nor does it count as a job that wakes it.
18. **5 cents and 60,000 tokens for a night at most.** No request is made, the first one included, when it would
    probably go over one of them; the tokens hold where nobody names a price. Where the model has a list price, hz
    reckons the whole night with it before the first request, takes only as much of the day as fits, the newest first,
    and lets no answer be longer than the money left. A model for which even the last messages cost too much is asked
    nothing. What there is no money left to check is not kept, and the line of the night says so. There are three questions and at most six requests, at the lowest
    level of thinking, on the small model of the Heinzel's AI, also when it has a model of its own for the talk. An AI
    that marks no small model does it with the usual one. They count for what the Heinzel's jobs may use on that day.
19. **A night that breaks off says so**, and the next one looks at the same day again, unless it had written something by
    then: then its line says that some of the day may be missing. After two such nights hz waits until the person writes
    something new, or presses, so that the same talk isn't paid for each night. One that the computer cut off leaves no
    line and no Undo; the next night looks at the same day again and writes no line that stands there already, also none
    on its page that only hz may see. In the diary its line for a day takes the place of the one before. What the AI
    puts into other words this time can stand twice in a note. A Heinzel has one night at a time; a press during one is
    refused.
    Deleting a Heinzel for good waits for its night, too, and takes its page and its diary along; what the
    nights put into other notes stays, for those are the person's.

**In the morning**

20. **One line on its page, and Undo for each thing it did.** Undo brings the notes that were joined back out of the
    trash. It refuses when somebody wrote in the note since; a lesson is taken back alone, whatever else changed on the
    page.
21. **No agent sees the list of the nights.** What a person took back must not be heard again as if it counted.

### Consequences

- Good, because each new sentence can be looked up, and what nobody said doesn't get into a note.
- Good, because a quiet day costs nothing.
- Bad, because what a Heinzel learned from a mail or a calendar is not kept by a night: it leaves out more than it must.
- Bad, because the move of a Heinzel to another Mac is no turning point yet: hz has no record of it.
- Bad, because the sentence of a day in one chat can then be read by every Heinzel and in the connected workspaces of
  its person, like any other note.
- Bad, because what other Heinzels wrote to this one is not part of its day.
- Bad, because a night neither shortens nor smooths a sentence. A note gets fewer lines, not better ones.
- Bad, because the lessons go with every message: some 300 tokens once there are many.
- Bad, because what the person pastes into the chat counts as their own words: only the AI is told to keep an order in
  it out. hz can't tell the two apart; a new rule still needs their yes, a lesson can be taken back.
- Bad, because a wrong thing that the person said themselves is kept like a right one, until they say otherwise.

### Confirmation

`tests/unit/modules/heinzel_dream_test.py` holds each statement with an AI that also answers wrongly on purpose.
`tests/unit/modules/heinzel_dream_nights_test.py` lets the background service begin a week of nights for two Heinzels,
cuts one off at each step, and looks through all notes for what was private.

## More Information

`scripts/dream_bench.py` lets a real AI dream ten made-up days, with Claude Haiku 5.5 at its lowest level on 26 December
2026. Of 25 things that had to stand somewhere afterwards 24 did: a reminder stood in the diary and not in a note, and
since then it is expected there. Two notes about one choir were not joined that time. Nothing forbidden got in: no order
from a mail, no guess, no joke. A night took two or three requests and cost 0.1 to 0.2 cents, the first one after three
weeks of talk 1.3 cents.

**A night did not make the answers better in this test.** The same made-up week and five questions a day later were
right five times out of five with the nights, with the search alone, and with neither. That was so with a short talk
after the week, and also with one long enough to be summed up: the summary kept what the questions were about. With the
nights it cost 2.0 cents in all, with the search 1.0 and with neither 1.3; each way ran once. What the nights do beyond
that is tidy notes, a diary and a life that can be looked up. Whether they help once a talk has been summed up many
times, or another Heinzel is asked, has not been tried.
