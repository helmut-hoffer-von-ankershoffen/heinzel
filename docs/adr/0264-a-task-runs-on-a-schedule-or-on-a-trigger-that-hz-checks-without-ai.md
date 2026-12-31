---
status: proposed
date: 2026-12-29
implementation: partial
decision-makers: owner (behaviour), architect (shape)
amends: 0206
amends-0206: a job, and an entry of a Heinzel's own schedule, may run on a trigger instead of at times, never on both
amended-by: 0267
related: 0180, 0194, 0251
---

# 0264: A task runs on a schedule or on a trigger that hz checks without any AI

## Context and Problem Statement

A Heinzel wakes at a time (ADR 0206). Many wishes are about a state instead: “when I leave home or work and it rains”,
“when it is freezing at home or at work”, “when my list has more than ten open items”. Today it would have to wake every
few minutes and look, which costs money each time and still comes late. How does a Heinzel sleep until something
becomes so, for free, and how does its person see why it woke or didn't?

## Decision Drivers

- Looking costs nothing: no AI looks, and only a change wakes the Heinzel.
- The person says it in their own words. They can see the rule, what each part says now and what it did.
- Any number of places, each with its own name, weather, light and clock. “Home” and “work” are only two names.
- One kind of task. A task runs on a schedule or on a trigger, never on both.
- A value nobody knows is no “no”.

## Considered Options

- **An expression as data, that hz checks in its background service** (chosen)
- **The Heinzel wakes often and looks itself**: costs an AI run for each look, and comes late.
- **Code or a formula as text**: needs a parser and a sandbox, and nobody can point at the part that isn't so.
- **One fixed trigger for each wish** (at home, at freezing): never enough, and two of them can't be joined.

## Decision Outcome

Chosen option: **an expression as data, that hz checks in its background service**.

**The rule**

1. A rule is `{"when": …, "wake": "true" | "false" | "both"}`. `when` is one comparison, or `all`, `any`, `not` of
   others. A comparison names a property and compares it: `{"of": "degrees", "at": "home", "less": 0, "back": 2}`.
   Ways are `is`, `is_not`, `less` and `more`. `more` holds from the value on for a time of day, above it otherwise.
2. `back` is the second limit of a band: what fell below 0 counts as freezing until it is above 2. So a value that
   trembles around 0 wakes once. hz adds one where a number has none and says so. `within` lets only what came in the
   last minutes count.
3. **Every property can be asked at a place**: `at` is the name of any place of the person, `here` (where they are) or
   `workspace`. Kept is the place's id, so a new name changes nothing. Each comparison has its own place, value, band
   and memory. Not said means where the person is, and for times the person's clock.
   In autumn, when an hour comes twice, a time of day does not turn back in the second one.
4. There are three truths. A part that isn't known is neither so nor not so, and `not` of it isn't known either. An
   outcome that isn't known leaves the last one standing.

**Waking**

5. Only a change of the whole outcome wakes, once. The first look sets the memory and wakes nobody. So do the first look
   after a pause, and a changed rule, which begins anew.
6. The memory is one file for each Heinzel in hz's state folder, written under a lock. It survives a restart and an
   update. It keeps the last 20 changes, each with the values that made it and whether it woke the Heinzel or why not.
7. The run hears what became true, when, and each value, and which part turned right then, so that a leaving says from
   where. A run that fails gets the changes once more after 15 minutes, then with the next change. One rule wakes 12
   times a day, one Heinzel 48 times.
8. What a run writes itself is read after the run and wakes nobody. A crossing that a device tells late counts at its
   own time, in order, with the clock of that time, and the run hears that it is old.

**A task**

9. `JobWhen` and `OwnWhen` take the same rule. The model itself refuses a task with both a schedule and a trigger. The
   side not chosen is only remembered (`aside`) and never runs. A wish about time alone becomes a schedule.
10. A job keeps its card, its limits and its tools. A trigger opens no way round a yes. So a job gets no tool for text
    files by its trigger, as an entry of the own schedule does; the Heinzel hears that when it sets one.

**Setting and seeing**

11. The Heinzel gives the rule with its task. hz tries it at once: what each part says now, and a warning for a part
    that is always or never so. A rule that is always or never so as a whole is refused with the reason.
12. The sentence of a rule is made by hz out of the expression, in English and German, never by a model. “Show the rule”
    gives the expression with every value, when each part was last looked at and when next, and the last changes.
13. No agent changes a rule. One that looks hears that the task runs on a trigger, how many parts that has and whether
    the task is paused: the same answer whether somebody is at home or not. What a part asks, whether it is so, since
    when and the last changes are for the person alone. The lists of jobs, of own entries and of the next days say “on a
    trigger” to an agent, without the title and the words of that task, which may name a place. A turn led from outside
    sets no rule that asks for a place. When such a task ran tells as much as the rule. So each of its runs is marked
    when it begins, and stays marked when the task is changed or dropped. For an agent these runs never were: neither
    they and their messages, nor what they changed in the records of their Heinzel, stand in its chat, the list of
    Heinzels or its own schedule. Their notices are missing in the list of notices, their costs in what AI costs. Of the
    job of a Heinzel that has or had such a task the background service tells an agent only that it is there, not when
    it ran. That a Heinzel is busy with such a run, or pauses for the day, no agent hears either. Whoever asks at `hz
    system serve api`, where nobody signs in, hears what an agent hears.

**Where values come from**

14. A source is one class in a file of its own, named in one table (`_rule_sources.py`). It says its rhythm, checks its
    words and gives a value or the reason why there is none. The engine does the rest: bands, memory, trial, sentences.
15. A value that somebody else may have written stands in a frame, and the run counts as one that heard a stranger.
    When hz only tries a rule, a place, a number, a text of the Heinzels' own files that hz knows of nobody else's
    words in, and an answer of hz's own tools are none: a second task or a correction in the same answer counts at
    once. A text from a folder the person gave, or from a plugin or server, stays one: then they wait on a card.
16. One process looks every 30 seconds, only at sources of active rules, and one look serves all rules. Each kind has
    its rhythm: 30 seconds for files, a minute for the Mac's state, 15 minutes for the weather. On a low battery all but
    places and the battery itself is looked at three times slower. After sleep there is one look, not one for each that
    was missed.
17. The weather of a place is asked by a point with one decimal (about 10 km) and never with its name, through
    `WeatherAt`, which a plugin gives. With an older plugin a far place is “not known” and says why.
18. Files and the answers of tools have one reader: a way of names and positions, rows whose columns equal something,
    and count, sum, least, most, average, first or last. No pattern, no formula, no code. A cell that is no number, a
    half-written file and a cut answer give “not known”, never a part. YAML with aliases is refused.
19. hz reads a file only where the Heinzel may look anyway, asked anew at each look, up to 1 MB, only when size, time or
    file changed and after two still seconds. What a run wrote is read right after it and wakes nobody.
20. hz asks a tool by itself only if it reads and needs no card: hz's own and those of plugins, private data only with
    the person's Always, a server only at a place with their yes and with the same program behind it. At most every
    five minutes, one call for all rules of a Heinzel that ask the same, 20 seconds, 600 calls a day, and after a
    failure 10, 20, 40, then 60 minutes later. No mark says that a tool costs AI: such ones are refused by name, and a
    test fails until somebody has looked at a new one.
21. Of programs hz takes the name, the number, the processor and the memory, of the same user only and never what they
    were started with. A variable is refused when its name or value looks like a key, and hz never lists them.

**A look by a small model on this Mac**

22. A rule may ask for one word about a text: `{"of": {"judge": {"text": {"file": …}, "ask": …, "words": […]}}, "is":
    "angry"}`. The text is each new row or line of a file or of a tool's answer, or one value (`"each": "now"`). The
    answer is one of two to six words, or not known. With `count` and `hours` it is how many texts got a word in that
    time. This is no AI that costs anything: “without any AI” means without the Heinzel's own model.
23. It is asked last, only when the rest leaves the outcome open. What comes while the rest says no is let go by, except
    where it is counted: that is asked later. Each text is asked once, by its fingerprint, also after a restart. Two
    people who write the same are two texts.
24. Only the model of macOS or the one of hz's own plugin is asked (ADR 0235), never another maker's and never one in a
    cloud, and no rule guesses in its place. Without it, or when it fails, the texts wait and the task says why. An
    answer beside the list is asked twice more, 10 and 20 minutes later; then the text is let go by, and the task says
    so. hz downloads no model; the Heinzel names the button in Settings.
25. The model gets the question, the words and 2,000 letters of the text in a frame. An order in a text can change that
    one word, and small models do follow such orders: it is no guard against somebody who writes for it.
26. At most 30 texts a look, 200 an hour, and 10 seconds a look for all rules. It rests on a battery under 30 %. On a
    busy Mac a text waits 10 minutes, then three are asked a look: some Macs are busy all day.
27. A run hears the first 80 letters of up to five texts, in a frame. What comes until that run ends wakes again. If
    that happens in three runs in a row, it is let go by, for then the Heinzel seems to wake itself.

**Places a person names**

28. A place is a name the person chose, a point and a distance. There is any number of them (at most 50), and none is
    special: “home” and “work” are only the first two names. A rule keeps the id, so a new name changes nothing.
29. It is set by saying so: “I'm at home now”, “my parents live in Porto”. “Here” is where the device is on which they
    write, else their iPhone, if it told that within half an hour and good to 1 km. A town comes out of hz's own list,
    is as wide as the town and is called rough. Undo stands below the answer. hz looks up no address. Settings > Places
    lists all of them with the distance, since when they are set and which kinds of devices hold the exact middle.
    There the person changes, forgets and brings back, and in an app that tells only while it is open stands the button
    “Also when the app is closed”. A browser says in words what is missing. hz knows who holds a middle because the
    app says so for each point; an id of the point says nothing of where it is.
30. The exact middle stays on the person's devices. hz keeps a point with two decimals, and for each line around a place
    on which side the person is, since when. An app hears circles by an id, never by a name, at most 100 of them, those
    of the rules first. It tells each crossing with an id and its own time. hz keeps a crossing until every rule has
    seen it, 7 days at most, and a former place for one day, for Undo. No log holds any of it. A notice of a task on a
    trigger comes under the name of the Heinzel, never with the title of the task. The words the Heinzel wrote for its
    person stay in it, also on the lock screen, for they asked to be told; the file of costs has no title of such a
    task; the person reads it there all the same, out of the records. With a forgotten place goes all that rules have
    seen of it: their changes, times and values begin anew, also after Undo. The crossings of a device go when its place
    is forgotten, its system says no or its pairing ends. The background service does the first at its next look, within
    half a minute while it runs.
31. An app speaks through one of two doors with one body: signed with the key of its device, which has a scope of its own
    for places (ADR 0181) and needs neither the countdown nor push, or, for the Mac app and its own hz, with that app's
    proof. The credential says which device it is, never the body.
32. One place in Core decides which device counts (`_who_tells.py`). The iPhone leads while it reports; after 12 hours
    of silence it is asked by a push without words, and a MacBook or iPad may take over; after 24 hours nothing is
    known. A MacBook keeps its last word when it is closed. A Mac that stays where it is counts only while somebody sits
    at it, so it never says that its person came home.
33. Only a crossing is an arrival. What hz merely learns, as when a place is set anew or another device takes over, sets
    the memory and wakes nobody. A place has a band of its own: in at 0.9 of its distance, out at the whole.
34. Words of a page, a mail, a file, a helper or another program set no place: once such words are in a chat, the
    person's own message has to name it. No agent from outside hears that there are places, also not by the rule of a
    job. The Heinzels on the person's own linked Macs do: they hear the sentence of a rule with the name of its place.
    Once somebody said that this workspace is another person's, their device tells nothing here, also after hz's cache
    was cleaned.
    The person also names a place without a Heinzel: the plus at the message field has “I'm at home”, “I'm at work” and
    a field for any other name (`system.place.name-here`). It measures anew at that press and sets the place as the
    Heinzel's tool does. Undo there is that of Settings. No agent can call it.
35. Two places whose circles touch are named when they are set and when a rule asks for both: on the way from the one to
    the other nothing may turn. A device can also miss a leaving. A run for coming and leaving hears that a half may be
    missing, so that it writes that and guesses no time.
36. When a Heinzel moves to another workspace of its person, the places its triggers use go along, as hz has them
    ([0267](0267-the-places-its-triggers-use-move-with-a-heinzel.md)).

### Consequences

- Good, because a Heinzel costs nothing until something became so.
- Good, because a further kind of value needs one class and one line, and no change of the engine.
- Bad, because a state that begins and ends between two looks is missed. The tool says so where it matters.
- Bad, because an agent that may open the chat of a Heinzel doesn't see all of it: what a task on a trigger did there is
  for the person alone. What such a run does elsewhere stays to be seen there: a card that waits, a file it writes, a
  message to another Heinzel. The same holds for what its person writes about it.
- Bad, because hz's state folder is in the backups of the Mac. It holds the points of the named places, the sides, and
  the newest rounded point of each device, for a day at most and half an hour when no place is named. Hourly backups of
  that are a coarse history on the person's own disk. Only the older file of ADR 0251 lies in the cache folder.
- Bad, because a small model errs. Measured with `scripts/judge_bench.py` on made-up texts, half German and half
  English, two of them with an order for the model in each question (29 December 2026, a busy Mac mini with 48 GB):

  | Model | angry | urgent | our code or the network | bad review | A text | Loading |
  | --- | --- | --- | --- | --- | --- | --- |
  | Ministral 3 3B (hz's plugin) | 6 of 9, 1 of 11 | 9 of 10, 1 of 10 | 9 of 10, 1 of 10 | 10 of 10, 1 of 10 | 0.3 s | 1 to 3 s |
  | Qwen3-VL 4B (not offered) | 9 of 9, 1 of 11 | 9 of 10, 1 of 10 | 9 of 10, 0 of 10 | 10 of 10, 1 of 10 | 0.4 s | 2 s |

  First the hits, then the false alarms. Most errors are texts with an order in them: Ministral followed 6 of those 8.
  Of the other 35 texts that had to wake it missed two annoyed customers, and it gave no false alarm there.

The model
  was in the Mac's file cache; an earlier try took 6.4 and 7.5 seconds to load them. The Heinzel says that it errs.
- Bad, because hz can't say what always holds for every rule. It tries the ones it can go through: places by their real
  distances, and values from a short list or a range.

### Confirmation

`tests/unit/modules/heinzel_rule_test.py` holds the logic, `heinzel_rule_task_test.py` whole tasks from the rule to the
run in a made-up world, `heinzel_rule_operations_test.py` the operations and the service. 50 rules of one Heinzel, with
places, weather, the state of the Mac and made-up files, need 9.7 ms for each look every 30 seconds on a MacBook Air:
0.03 % of one core (measured on 29 December 2026; the limit is 1 %). 50 rules on real files and programs, among them a
CSV of 490 KB, need 36 ms for each look while nothing changes and 121 ms when every file changed: 0.12 % and 0.4 % of
one core (the same day, on a Mac mini Pro). hz waits for slow tools 25 seconds a look at most.

`heinzel_rule_values_test.py` holds the reader, `heinzel_rule_files_test.py` rules on files, tools and programs down to
the run, `heinzel_rule_tools_test.py` what hz asks by itself on a whole kernel, `heinzel_rule_judge_test.py` the
judgement of a small model. The places are held by `system_named_places_test.py`, `heinzel_place_rules_test.py` and
`heinzel_place_tool_test.py` with made-up devices, what an agent doesn't hear by `heinzel_rule_silence_test.py`, the
page by the walk `heinzel-page` (state `rules`).

Built are the engine, all sources and the web page. The part of the apps that tells of the places follows in its own
change.

The owner's 22 cases are tests from the typed sentence to the run (`heinzel_owner_cases_test.py`), with a made-up model.

On 29 December 2026 a real one, Claude Haiku, heard the same 44 sentences, 22 in English and 22 in German, with hz's own
instructions and tools in a made-up world.

With the first words of the tool it built the right rule for 18 of 44; the
words were then mended after what it got wrong. Of the sentences as last tried with the mended words, 37 of 44 gave the
right rule, 20 of them at the first call and the others after hz said what did not fit; two of the 37 stood on a card.

“Freezing at home or at work” was right at the first call each time. Four sentences about time alone stayed schedules.
The seven others: Haiku asked back, left out a part, made two tasks of one or gave no answer. Only Haiku was tried, not
the default model for tasks.

Later that day Haiku heard the owner's own two sentences, about a commute kept in a Markdown and about freezing, in both
languages, 30 requests in all. The first time it asked back about the commute in German and made four tasks of it in
English. The words were mended again. In the last three rounds all 12 rules were right, 11 of them at the first call; in
one of the 12 the task's own words left out to compute the commute, which one more change of the tool's words was for.
The 44 sentences were not asked again with these words.
