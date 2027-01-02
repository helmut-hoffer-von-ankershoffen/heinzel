---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: maintainer (product), architect (technical shape)
related: 0043, 0176, 0193, 0194, 0206, 0231, 0238
---

# 0245: A Heinzel brings an alert up only at its person's word

## Context and Problem Statement

A person says "alert me when somebody writes in #mood", or when a number falls below a limit. They mean more than a
notice in a list: a screen like the one at a meeting's end, with the Heinzel, what is the matter, and what to do. Such a
screen takes the keyboard and the eye. Who may bring it up, how often, over what, and what does somebody read who only
sees the locked phone?

## Decision Drivers

- It interrupts only when the person has asked for exactly this.
- A stranger's words, in a mail or a followed topic, can never bring one up or start one.
- It asks for nothing and catches no press that was meant for something else.
- It is there once, in one place, also with two windows, a Mac and a phone.
- hz does it without an AI turn: at once, and at no cost.

## Considered Options

- **A right for each thing, one port in hz, and one screen for all of them** (chosen)
- **A tool with which the Heinzel brings a screen up**: a page that says "alert him now" would be enough.
- **A level on each notice** ("urgent"): the caller would decide, not the person, and a list has no screen.
- **The countdown window of the meetings, with other words**: it is the Mac app's alone, and it has to stay free for
  the meeting.

## Decision Outcome

Chosen option: **a right for each thing, one port in hz, and one screen for all of them**, because then one place
decides who may interrupt, and whoever watches something only says what happened.

- **The right.** `alert.allowed` in the Heinzel's journal holds a key and its plain words ("New in #mood"). hz makes the
  key from the thing itself, such as `topic:mood`, never from words of an AI, and it holds for this thing alone. Only
  the person's word makes one: typed in the app, in a chat they see, in a turn without a stranger's words; else a card
  asks. It stands on the Heinzel's page beside its jobs, and "Take it back" stands there and on the screen. A Heinzel has
  at most twenty; a retired one has none.

- **The port.** `Alerts.alert(heinzel, title, line, opens, key, at, writer)` is called by hz when a rule holds or a
  topic has something new. It is no tool. `opens` is a place by its id (`chat`, `topic:mood`), never an address or a
  path. The answer says what became of it: up, waits, only a notice, no right, too old, or notices are off.

- **One screen.** Everything that is up stands on it, the newest first. The same key changes what is up; what people
  wrote in one topic stays there together, ten pieces and then a number. After a screen for a key there is no other one
  for it for ten minutes, and at most six open in an hour; the rest is a line in the list of notices that does not
  pop up. Alerts and what jobs say have a limit each, so a busy topic never silences a reminder.

- **Three answers.** "Open" leads to the place, and with several the others come back later. "Later" and Escape bring it
  back after ten minutes, also in the evening, for the person asked for that. "Got it" ends it. None of them is a yes to
  anything, and none is written into the chat.

- **Screen controls.** In a local chat a Heinzel can use `wake_me` with `do: screen` to list its existing rights.
  Calling it with an ID from that list and a `screen` object changes the presentation for that right. For example,
  `{"detail":"Stretch before the next session.","show_open":false,"choose_snooze":true}` adds an extra line,
  hides Open and offers a duration picker. The person selects 5, 10, 15 or 30 minutes and presses Snooze.
  An empty object restores the default screen. Escape still means ten minutes. Custom controls and detail stay
  off shared or veiled screens and out of notifications. Selecting a duration never sends a chat message.

- **Counters.** A person can ask for a button to count glasses of water or completed sessions. For example,
  `{"counters":[{"label":"Glasses","buttons":[{"label":"Drink","by":1},{"label":"Undo","by":-1}]}]}`
  adds a tally. A button can set an absolute value with `"mode":"set"`. The number survives snooze and changes
  to sound. Different counter definitions start a new tally.

  The app draws buttons separately from the report. Only the person can press one. The host checks both the
  alert identity and the displayed version under the board lock, so a replay cannot count twice. No press starts
  a command, sends a message or authorizes another action.

- **Rich alert content.** The same screen object accepts an optional `html` fragment up to 64 KiB with a plain
  summary in `detail`. It can include headings, lists, tables, styled sections, inline SVG charts and embedded
  PNG or JPEG images. For example, `<table><tr><th>Focus</th><td>45 min</td></tr></table>` is a complete fragment.

  Use balanced tags and literal CSS values in inline styles or simple style rules. The host checks and rebuilds
  display markup and strips image metadata. The web app shows it in a scrollable, scriptless sandbox and the Mac
  uses a separate ephemeral WebKit view. Navigation, forms, scripts and external resources are unavailable. The title,
  summary and answer buttons belong to the enclosing alert, and notifications contain no markup.

- **A press belongs to the displayed version.** Every answer checks the alert content, right revision and snooze round.
  Open validates the target and displayed siblings together before opening one and snoozing the others.

- **No wrong press.** It opens with no button chosen. Its buttons do nothing for 700 ms, and neither does what lies
  under it after it closes. It waits while a card on the screen asks for a yes or another dialog is open.

- **Quiet hours.** The policy for notices ([ADR 0043](0043-desktop-notifications-one-policy-shown-once.md)) decides: with
  working hours on it waits for their next start, unless the right says "also at night"; in quiet mode it is a notice in
  the list. When the person's own message asks for the alert, or their Yes on a card, it comes at any hour for the next
  four hours, but not after 22:00, and for one hour when they ask at night: they are there, and one asked for on a
  Saturday would else come up on Monday. In the morning everything that waited is one screen, and each line says when it
  happened.

- **Outside hz.** With each screen goes one notice, for a Mac or a phone without an open page. It says "Helmi has
  something for you" and never what: a locked phone shows it to everybody. Only hz's own sentence about a number of a
  page that isn't private, such as "No PRs of hz merged from 17:00 to 18:00", stands there as it is (ADR 0238). A page
  that shows the screen marks the notice as shown. The notice offers no answer into the chat, and the phone treats it as
  important.

- **Over other apps on the Mac.** One window appears on every display and Space without taking keyboard focus.
  It gets alerts for the selected workspace from the page that the app keeps running in the background.
  Browsers and older apps still use the page's alert screen. The Mac offers Snooze, Got it and Open.
  Escape snoozes for ten minutes once the window has focus.

  A locked screen or a meeting countdown hides the window. An invitation alone does not hide it.
  During screen sharing, the window shows only who has something for you. The countdown's Hide titles setting
  applies to alerts even when the countdown is off. A notice counts as shown only after keyboard or pointer
  activity in the past minute, so a phone can still reach someone away from the Mac.

  Permissions stay on the Heinzel's page. Buttons ignore presses for the first 700 ms, including after unlocking.
  After the window closes, a press goes to the window beneath. A pending question in the app leaves the alert
  available because the alert does not take keyboard focus.

- **A sound** comes with the notice only if the person asked for one (`with_sound` of the right, ADR 0043). Beside the
  words of somebody else, only what the person typed in that very message counts. The list of the rights has a switch for it.

- **Words of others** stand in quotes under their writer's name, as plain text, without characters nobody sees.

### Consequences

- Good, because the callers can't get it wrong: without a right nothing happens.
- Good, because a second hz process, a second window and a phone share one file and one notice.
- Bad, because the phone's words say so little; the person has to open hz.
- Bad, because an alert waits behind a card that nobody answers. The notice goes out all the same.
- What is up is kept in a small file beside the notices for a day at most. It holds the words of the alert, so it is
  readable for its owner alone.

### Confirmation

`tests/unit/modules/heinzel_alert_test.py` (the right, the limits, the quiet hours, what leaves hz),
`web/src/alerts/alerts.test.tsx` (the 700 ms, the card, the quotes) and `apple/tests/AlertPanelTests.swift` (when the
Mac's window stands).

## More Information

The window on the Mac and the importance on the iPhone need new builds of the apps. An app from before shows the notice
as any other.
