---
status: proposed
date: 2026-12-29
implementation: partial
decision-makers: owner (behaviour), architect (shape)
amends: 0206
amends-0206: a job, and an entry of a Heinzel's own schedule, may run on a trigger instead of at times, never on both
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
4. There are three truths. A part that isn't known is neither so nor not so, and `not` of it isn't known either. An
   outcome that isn't known leaves the last one standing.

**Waking**

5. Only a change of the whole outcome wakes, once. The first look sets the memory and wakes nobody. So do the first look
   after a pause, and a changed rule, which begins anew.
6. The memory is one file for each Heinzel in hz's state folder, written under a lock. It survives a restart and an
   update. It keeps the last 20 changes, each with the values that made it and whether it woke the Heinzel or why not.
7. The run hears what became true, when, and each value. A run that fails gets the changes once more after 15 minutes,
   then with the next change. One rule wakes 12 times a day, one Heinzel 48 times.
8. What a run writes itself is read after the run and wakes nobody. A crossing that a device tells late counts at its
   own time, in order, with the clock of that time, and the run hears that it is old.

**A task**

9. `JobWhen` and `OwnWhen` take the same rule. The model itself refuses a task with both a schedule and a trigger. The
   side not chosen is only remembered (`aside`) and never runs. A wish about time alone becomes a schedule.
10. A job keeps its card, its limits and its tools. A trigger opens no way round a yes.

**Setting and seeing**

11. The Heinzel gives the rule with its task. hz tries it at once: what each part says now, and a warning for a part
    that is always or never so. A rule that is always or never so as a whole is refused with the reason.
12. The sentence of a rule is made by hz out of the expression, in English and German, never by a model. “Show the rule”
    gives the expression with every value, when each part was last looked at and when next, and the last changes.
13. No agent changes a rule. One that looks hears how the rule is built and how it stands, without places, files and
    values. A turn led from outside sets no rule that asks for a place.

**Where values come from**

14. A source is one class in a file of its own, named in one table (`_rule_sources.py`). It says its rhythm, checks its
    words and gives a value or the reason why there is none. The engine does the rest: bands, memory, trial, sentences.
15. A value that somebody else may have written stands in a frame, and the run counts as one that heard a stranger.
16. One process looks every 30 seconds, only at sources of active rules, and one look serves all rules. Each kind has
    its rhythm: 30 seconds for files, a minute for the Mac's state, 15 minutes for the weather. On a low battery all but
    places and the battery itself is looked at three times slower. After sleep there is one look, not one for each that
    was missed.
17. The weather of a place is asked by a point with one decimal (about 10 km) and never with its name, through
    `WeatherAt`, which a plugin gives. With an older plugin a far place is “not known” and says why.

**Places a person names**

18. A place is a name the person chose, a point and a distance. There is any number of them (at most 50), and none is
    special: “home” and “work” are only the first two names. A rule keeps the id, so a new name changes nothing.
19. It is set by saying so: “I'm at home now”, “my parents live in Porto”. “Here” is where the device is on which they
    write, else their iPhone, if it told that within half an hour and good to 1 km. A town comes out of hz's own list,
    is as wide as the town and is called rough. Undo stands below the answer. hz looks up no address.
20. The exact middle stays on the person's devices. hz keeps a point with two decimals, and for each line around a place
    on which side the person is, since when. An app hears circles by an id, never by a name, at most 100 of them, those
    of the rules first. It tells each crossing with an id and its own time. hz keeps a crossing until every rule has
    seen it, 7 days at most, and a former place for one day, for Undo. No log, notice or push holds any of it.
21. An app speaks through one of two doors with one body: signed with the key of its device, or, for the Mac app and its
    own hz, with that app's proof. The credential says which device it is, never the body.
22. One place in Core decides which device counts (`_who_tells.py`). The iPhone leads while it reports; after 12 hours
    of silence it is asked by a push without words, and a MacBook or iPad may take over; after 24 hours nothing is
    known. A MacBook keeps its last word when it is closed. A Mac that stays where it is counts only while somebody sits
    at it, so it never says that its person came home.
23. Only a crossing is an arrival. What hz merely learns, as when a place is set anew or another device takes over, sets
    the memory and wakes nobody. A place has a band of its own: in at 0.9 of its distance, out at the whole.
24. Words of a page, a mail, a file, a helper or another program set no place: once such words are in a chat, the
    person's own message has to name it. No agent from outside hears that there are places.

### Consequences

- Good, because a Heinzel costs nothing until something became so.
- Good, because a further kind of value needs one class and one line, and no change of the engine.
- Bad, because a state that begins and ends between two looks is missed. The tool says so where it matters.
- Bad, because hz can't say what always holds for every rule. It tries the ones it can go through: places by their real
  distances, and values from a short list or a range.

### Confirmation

`tests/unit/modules/heinzel_rule_test.py` holds the logic, `heinzel_rule_task_test.py` whole tasks from the rule to the
run in a made-up world, `heinzel_rule_operations_test.py` the operations and the service. 50 rules of one Heinzel, with
places, weather, the state of the Mac and made-up files, need 9.7 ms for each look every 30 seconds on a MacBook Air:
0.03 % of one core (measured on 29 December 2026; the limit is 1 %). Real files and tools come on top.

Built are the engine and the properties hz knows itself. Values out of files, tools and processes, the judgement of a
local model, the places in the apps and the web page follow in their own changes. The places are held by
`system_named_places_test.py`, `heinzel_place_rules_test.py` and `heinzel_place_tool_test.py` with made-up devices.
