---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: maintainer (product), architect (technical shape)
related: 0046, 0181, 0193, 0198, 0238, 0244, 0245
---

# 0249: A native widget of a Heinzel is data that one widget of the app draws

## Context and Problem Statement

A person says "make a widget for my iPhone that shows today's merged pull requests". Until now a widget on the Home
Screen, the Lock Screen or the Mac's desktop was Swift inside the app, so each new one needed a new app and a new hz.
A Heinzel already makes widgets for Today and pages for the chat
([ADR 0238](0238-a-heinzel-makes-artifacts-and-the-first-kind-is-a-widget.md)). How does the same wish reach the
devices of its person, with no release in between, and without bringing a model's code or a stranger's words there as
more than words?

## Decision Drivers

- One sentence is enough, also for the smallest model, and the next one changes it where it stands.
- No code goes to a device: the rules of the App Store say so, and a Heinzel may have read a stranger's text.
- What a locked screen shows gives nothing private away.
- A widget is still there, with its age, when hz can't be reached. It never shows a made-up value.

## Considered Options

- **hz sends a finished tree of parts, and one general widget of the app draws it** (chosen)
- **A small script for each widget, run by the app**: more freedom, but it is code from outside on the device, and
  a person can't see what it does.
- **A picture of each widget, drawn by hz**: any look, but blurred on other screens, silent for VoiceOver, without
  dark mode, tint and running clocks, and it can't hide only its private parts.
- **A fixed set of widgets in the app with settings**: safe, but each new idea waits for a release. That is what we had.

## Decision Outcome

Chosen option: **hz sends a finished tree of parts, and one general widget of the app draws it**, because then a new
widget is only new data, and everything clever stays in hz.

- **The tree.** A face is one node with parts: columns, rows, layers and grids; words, numbers, clocks, icons, gauges,
  progress, charts, days, lists, pictures, shapes; buttons and links. Colours are roles of the theme, or a pair for
  light and dark. At most 100 parts, 6 deep, 200 characters in a text, 128 KB for a card; no list or
  grid inside another, and in a button or link only words, icons, numbers, gauges, pictures and shapes. Beyond that iOS
  can run out of the memory it gives a widget. A part that an older app
  doesn't know is left out there, with the words of `else` in its place. New parts need a new app; new widgets don't.
- **Where it stands.** `device` is one more place of an artifact. The list for the app and every card, value and picture
  it can read are those of artifacts that stand there; for all else the answer is the same 404.
- **Two ways to a face.** hz makes good faces itself for every widget there is, for each size. Or the Heinzel designs its
  own: a template in which `$` names a value, `each` repeats a part, and `when` chooses a colour, a word or a part. hz
  fills it in. A value fills one text or one number, never a part, and is not looked through again.
- **What is checked is the finished tree**, before it is kept: bounds, clean text, finite numbers, icons by one list that
  hz and the app share, colours that can be read, and words that fit at nine tenths of their size. What is wrong is one
  line for the Heinzel. After three tries hz makes the face itself.
- **`private` comes from the source.** Notes, dates, reports, files, whatever a tool read of the person's data, and
  anything hz can't tell, mark every part that depends on them: also a colour, a goal or a part chosen by them. The
  Heinzel can add the mark and never take it away. The app hides such parts on a locked device. Where a private value
  leaves a part out, what holds it is private. Where it chooses the ground or the tint, the face says `private` beside its
  root, and a locked device takes its usual ones.
- **A note says whether its own words are clean.** With each look hz keeps whether anything private had been read when
  the Heinzel wrote it: its title, labels, units and start values. If so, or if hz can't tell, the whole card is private,
  and a turn that is shown such words has read private data. A stranger's words from the web or from
  a plugin hide nothing, also when it is the widget itself that calls the plugin; those from a server, an open page,
  another Heinzel or an unknown place may be a mail and do hide it. They all shut the addresses and outside pictures.
  The app gets the real title of every card that stands on the devices, not only of the placed ones, and shows it only
  where the person picks a widget on an unlocked device. Whether iOS
  itself keeps the name of a card that was picked is not known; the app keeps only its id.
- **An address is fixed text.** `link` and `opens` take no value. As soon as anything in a card is private or may be a
  stranger's, only the chat can be opened from it, or an address the person typed themselves, whole, in this chat.
- **What waits.** `waiting.count` is how many cards and questions wait for the person, all their Heinzels together;
  `waiting.first` is the Heinzel that waits longest, and private. `waiting` as a target opens that chat, or the workspace
  when nothing waits. It opens and never answers, and it holds after a private reading too, like the chat.
- **Who puts it on a device.** The person's typed words put it on a device in the very turn: a word of making, and the
  device right after "on", "for" or before "widget". With a stranger's words in the chat only a sentence counts that can
  mean nothing else; the rest is one press on "Put it on your devices" below the preview, for the design they see. Such a
  word counts more than the place the Heinzel named, unless the sentence names a place of hz as well. No
  run, wake, helper, agent or other workspace does it.
- **Headings are in the person's language.** A value may be called “Nächste Beiträge”: hz keeps a plain name for it and
  shows what its Heinzel said. An answer that holds several lists is asked for list by list. `language` on the card is
  that of its words, so that the app writes its own line in it too.
- **A 0 does not shout.** Its Heinzel may give words for it, and for what waits hz has its own. Then what comes next
  stands first. Not for a private value: a locked device would tell it by the look.
- **It keeps itself up to date.** Those typed words are also the wish to see it as it is each time. So the readings hz
  made for the card in that turn go on: at most two, hourly or slower, never an address of the web, and only while a
  needed Always holds. If a stranger's words are in the chat, each free text in the arguments must be the person's own,
  a moment hz fills in, or a choice of the tool, and each number typed or below 1,000. An address always waits for a
  press. It ends with "Stop", when the card is on no
  device any more, and rests when no device has asked for it for 30 days.
- **A press** changes only the card's own small memory: numbers and ticks, with their bounds, as its stored design says.
  The device sends the name of the button, never what it does. It is a signed device action
  ([ADR 0181](0181-a-paired-devices-action-key-signs-background-actions.md)), counted once, sixty in a minute at most.
  No AI starts, nothing is sent. The Heinzel can read the numbers later; they are data, not the person's word.
- **Reading** has the credential of the widget snapshot, which only reads, or, for the Mac's app, the sign-in of its page
  at paths of its own. An answer has an ETag made with that credential. The revision of a card is made with a secret of
  this installation, so that it tells nothing of a value.
- **On for everybody.** The setting `native_widgets` ("Widgets from your Heinzels", on Settings' page "Heinzels") is on
  unless its person switches it off (owner, 28 December 2026). A project's `hz.toml` can't set it.
- **The reading credential renews itself.** With the one it holds the widget asks hz for the next, so it goes on reading
  without the app being opened; hz sets the end, never later than 14 days after the page was last open, there are never
  more than two, and what the page took back can't be renewed.
- **Freshness.** Each card says until when it is fresh and when to look again, and brings along how it will look later
  when hz already knows, such as when a date is over.

### Consequences

- Good: five different widgets, one after the other, with no build between them.
- Good: every widget made before gets better when the app learns to draw a part better.
- Good: values, rules, versions and Undo are those of ADR 0238, unchanged.
- Bad: what the parts can't draw can't be shown. A page in the chat still can.
- Bad: the parts are drawn twice, by the app and by the page of hz for its preview. Shared samples keep them alike.
- Bad: whether words fit is an estimate from a table of widths; a person with larger letters can still see them cut.

### Confirmation

Unit tests hold the bounds, the marks and the list of who may put a card on a device; an integration test goes through
the routes with each kind of credential. The samples both sides are tested against are written from hz's own code, and a
test fails when they are stale.

## More Information

Next: pushes that tell iPhones and iPads to look again, without any content.
