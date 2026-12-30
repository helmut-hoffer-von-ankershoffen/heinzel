---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: maintainer (product), architect (technical shape)
related: 0056, 0065, 0193, 0194, 0198, 0206, 0214
---

# 0238: A Heinzel makes artifacts, and the first kind is a widget

## Context and Problem Statement

A person says "create a widget on Today that shows a random number", and it must stand there. Until now only a module
in Python can add a card to Today ([ADR 0056](0056-modules-contribute-status-items-actions-and-widgets-as-data.md)), and
a Heinzel can only have the report of a job stand there. Later a Heinzel shall also make pages, charts, tables,
documents and small tools. What is such a thing, where is it kept, and how does it stay harmless when its words or its
script come from a model that has read a stranger's text?

Ideas come from artifacts in Claude and Claude Code, as their public documentation describes them on 26 December 2026:
[Claude Code: artifacts](https://code.claude.com/docs/en/artifacts) (a page that keeps its address while each change is
a new version, private until shared, a strict content policy that blocks requests to other hosts, live data only
through connectors that the viewer allowed, and an origin of its own for the page) and
[Build artifacts](https://www.anthropic.com/news/build-artifacts). Nothing is copied from there.

## Decision Drivers

- One sentence is enough, also for the smallest model, and the widget is there within seconds.
- What a Heinzel makes gives it no right: it can't read, send or press anything through it.
- Every change can be undone, by the same Undo as all else a Heinzel changes.
- The next kinds need no second store, no second list and no second Undo.

## Considered Options

- **An artifact is a record in the Heinzel's own journal; hz draws what it can, and a shut-in page does the rest**
  (chosen)
- **A widget contribution made while hz runs** (a `WidgetLet` for each): these are declarations of a module, checked
  when it is loaded; they have no maker, no versions and no Undo, and a page or a document is no widget.
- **Every widget is a small page with its own script**: one way instead of two, but slower to write, never quite in
  hz's look, and each one is code that has to be shut in, also for a number.
- **Files in the shared folder**: easy to read, but nobody knows who changed one and why, and Undo would be another one.

## Decision Outcome

Chosen option: **an artifact is a record in the Heinzel's own journal; hz draws what it can, and a shut-in page does the
rest**, because then versions, authorship and Undo are there already.

- **An artifact** has an id, a kind, a title, what it shows, where it stands, its size and its place among the others.
  `artifact.saved` holds all of it, so each record is a version; `artifact.removed` takes it away. The only kind today
  is `widget`. A new kind is a new value of `kind` with its own `shows`; an hz that doesn't know it leaves it out and
  shows the others.
- **Undo** is that of [ADR 0198](0198-a-heinzel-changes-itself-and-every-change-can-be-undone.md): an artifact is one
  more thing whose changes are listed on the Heinzel's page and below the answer that made them.
- **What hz draws itself**: a random number (another one at each press; the app draws it, nothing is asked) and a
  countdown. The app makes these values, so they need no job and no request.
- **What hz reads for a card**: how many notes there are, the latest ones, or how many were written each day; the next
  dates; the last report of a job of this Heinzel; a file in Files. hz reads it when the person looks at the card, one
  request for each card, so a slow calendar holds up only its own. The Heinzel isn't told what it says, so it needs no
  right to it, and a value never gets into a chat this way. If it can't be read, the card says why in one line.
- **What a Heinzel says for a card**: a value, a list, or a line of up to 60 points. This is the way for everything
  hz can't read itself, such as a connector: a job of the Heinzel reads it with the rights it has, and says the value.
  A new value is an `artifact.value` record: no version and nothing to undo, and Undo of a new size keeps it.
- **A page** is HTML with ready parts of hz (a chart, a table, a number), and a script only where those can't do it. It
  can also stand in the chat, below the answer that made it. "Put it on Today" is the same page in one more place, and
  another wish is a new version of it. A new look stands below the answer that made it; an answer that only changed how
  it goes on has one line of hz.
- **A person never reads code where a page was meant.** A small model sometimes sends the tags of a page escaped, as
  `&lt;hz-chart …&gt;`. When a page has no element of its own but such tags, hz makes them real, once, before every other
  check; they are trusted no more than any other HTML. What is still code then, or shows nothing at all, isn't kept, and
  the Heinzel hears why. Code in a real element, such as `<pre>`, is shown on purpose and stays. A page that was kept
  with escaped tags is mended whenever it is read, without a new version.
- **A page names its data**, each with one call of a reading tool of hz or of an installed plugin, its arguments and the
  part of the answer it takes. hz makes this call again as often as the person said, at least 15 minutes apart, without
  an AI; each value at its own interval, and a rule alone at full hours. Before each call hz asks anew: the Heinzel is there, the page is there, the tool is the same one of the same
  plugin, the call is the one that was agreed (by its digest), and private data still has the person's Always. No tool
  that does more than read, no MCP server and no web page is called this way. Times that go with the day are a fixed list
  of words, such as `$today`; the tool puts them in, nothing that was read does.
- **The last value stays** when a look fails, with its time and one line why. A failed look is never a number. The
  values lie beside the journal, one file for each page: they are no version and nothing to undo.
- **A notice and an alert are sentences** in the language the person asked in: “Only 1 PR of hz merged from 17:00 to
  18:00. You wanted to know below 2.” The Heinzel gives only what stands after the number, in plain words, and hz asks it
  once when that is missing. hz writes the rest, in English or German. The name of a tool, a value or a column is never
  shown, and of a private number neither the number nor what it counts. These words are a short name without a sign of a
  sentence, and only the person's own wish for a limit changes them. The notice beside the alert screen says the same
  sentence (ADR 0245 keeps the words of an alert in hz; this one is hz's own and holds nothing private).
- **A rule keeps the time its person named:** an hour, a day, a week or a month. “Below 2 in an hour” is about the last
  full hour, whatever the chart shows. A value whose rows can't be hours is refused for it, and the Heinzel adds one that
  has them. With two times in one sentence the one beside the number counts; when that isn't clear, hz asks back once.
  Who names no time gets that of the value, and the answer, the notice and the alert say which. A new look at the chart
  never moves a rule. When the rows become others later, or a rule of an older hz looks at another time than its person
  typed, the rule ends at the next look and hz says so.
- **A rule** is one number: below, above or equal, and either a notice or an alert. Only the last hour or day that is
  over counts, once for each; of several rules that hold, an alert speaks alone. An answer that says it isn't whole yet
  can be drawn and rings nothing; hz looks again up to four times in this hour, ten minutes apart. After two hours without a number there
  is one notice that hz can't look. hz writes the words itself: the name of the value, the number and the hour, but no number of private data and no
  words of a service.
- **What the person typed counts, not what a model says of it.** In a turn that holds words of somebody else, repeating
  a call, a notice and a place on Today or in the bar need words for it in this very message, outside quotes and code; an
  alert needs them in every turn, with its number and the direction they named; one number they typed is one rule. Everything else waits on a card of hz, outside the frame, with the
  tool and all its arguments, for a press in the app. After private data was read it waits, with one local exception.
  A direct request to put the one existing chat page on Today adds that same page with Undo. It must come
  from an earlier turn. No new content, refresh, alert or other action is authorized by this request. To take away works
  at once, ends all of it, and Undo brings all of it back.
- **What nothing of hz can draw** is a small script of its Heinzel, shut in twice:
  - The frame is one fixed page of hz, `made-frame.html`, in a `sandbox` without `allow-same-origin`: it has an origin
    of its own, so no session, token, cookie or storage of hz, and it can't reach or move the page around it. Its own
    policy lets only its one script run, by its hash, and lets nothing load or connect.
  - The Heinzel's script runs in a worker behind that frame: no page, no navigation, no net. It shows HTML as text; the
    frame parses that without running it and copies only the elements and attributes on a list.
  - It gets only the data its card names, read as above. To hz the frame can say three things: ready, a height up to
    2,000 (on Today it scrolls from 600 on), and that it broke. Nothing it says starts anything.
  - A script that doesn't answer for two seconds, says too much, or fails is stopped; the card is then one quiet line
    with a button that puts a request to repair it into the chat, for the person to send.
  - The page of hz may now frame its own origin (`frame-src 'self'`); every other page of it still refuses to be framed.
- **Words written after reading** keep their mark through every later version, also one made by hand or by Undo; the
  card says so, and a turn that hears them again is marked itself
  ([ADR 0193](0193-a-heinzel-reads-a-kind-of-your-data-once-you-pressed-yes.md)).
- **One tool**, `widget`, with `do`: make, change, remove, list. A change names only what changes; without an id the
  latest widget is meant. In a chat it counts at once. A run nobody watches can only say a new value for a widget of
  its own Heinzel that takes one; it can't make, move, rename or remove any.
- **Where it stands**: `today`, `top` (the bar at the top of the window: icon and value, the whole of it at a press,
  and in the Mac app also its menu in the menu bar),
  both or neither. By hand a person makes it bigger or smaller, moves it, puts it into the bar and takes it away.
- **Who sees it**: only the person, in the app and at a terminal (`hz heinzel artifacts`); no agent lists or changes
  them from outside, for a card may show private data.

### Consequences

- Good: a wish becomes a card in one tool call, and it goes away with one press.
- Good: the next kinds take the store, the versions, the list and the Undo as they are.
- Bad: reading Today goes through the journal of every Heinzel once more.
- Bad: a browser can't limit the memory of a worker. A script that fills it can end the tab; the time limit makes that
  short, not impossible. In a browser that runs the frame in the process of the page, heavy drawing can slow Today.
- Bad: a small model still picks which of the typed wishes it does first; hz only sees to it that none is made up.
- Bad: the window in the Mac's menu bar shows no frames, so a widget with a script is only its title there.
- Bad: a Heinzel that is retired takes its widgets with it, until it is restored.

### Confirmation

`tests/unit/modules/heinzel_artifact_test.py` fails when a widget is made without an Undo, when an agent from outside
sees one, or when one that can't be read hides the others.
`tests/unit/modules/heinzel_artifact_values_test.py` fails when a run does more than say a value, when a card reads a
file outside Files, or when the Heinzel hears what hz read.
`tests/unit/modules/heinzel_artifact_page_test.py` fails when a failed look counts as 0, when an hour is told twice, when a
call goes out that nobody agreed to, or when a rule stands that the person did not type or press.
`tests/unit/modules/heinzel_artifact_word_test.py` holds the sentences that count and those that don't.
`web/src/heinzel/made/made.test.tsx` fails when a press gives no new number. `tests/unit/heads/made_frame_test.py` fails when the frame's policy or its script changes without the
other.

## More Information

Next: the other kinds.
