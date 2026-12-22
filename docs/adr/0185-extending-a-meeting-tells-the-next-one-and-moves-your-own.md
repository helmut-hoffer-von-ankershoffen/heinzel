---
status: proposed
date: 2026-12-08
implementation: built
decision-makers: owner (behaviour and switches), architect (shape)
amends: 0160
amended-by: 0191
amends-0160: besides the owner's own direct messages, hz may send one line it composed itself to one other person
related: 0028, 0038, 0159, 0181
---

# 0185: Extending a meeting tells the next one and moves your own

## Context and Problem Statement

The meeting countdown lets the person extend the meeting they are in (ADR 0181). When that makes them late for their
next meeting, the people waiting there don't know, and the calendar still shows the old times. The owner asked for two
things, each switched on by itself: a Slack direct message to whoever runs the next meeting, and moving the meetings the
person organizes. The `Chat` contract had no way to message another person: ADR 0160 kept chat to the user's own
direct messages.

## Decision Drivers

- Never hold up or fail the extend: the person is in a meeting and pressed one button.
- Tell exactly one person, with a fixed sentence hz composes; no agenda, notes or other content leaves.
- Never change a meeting the person doesn't organize, nor a whole recurring series.
- A connector that can't message people keeps working; an older one keeps loading (ADR 0159).

## Considered Options

1. An optional, core-only `Chat.message_person(email, text)` that the bound chat adapter serves, and the existing
   `Calendar.update_event` for the moves.
2. Reuse `Chat.post` with a person's id as the channel: it would open direct messages to anyone to every publish
   operation, against ADR 0160.
3. Mail the organizer, as the countdown's stay-longer draft does: already there, but the owner asked for Slack.

## Decision Outcome

Chosen: option 1.

- `Chat.message_person(email, text) -> PostedMessage | None` is optional and core-only, like `notify_self`: no head,
  agent or plugin operation calls it, only hz's trusted `SelfChat` view of the bound adapter, which cleans the text,
  makes mentions inert and waits at most 15 seconds. None means nobody in the workspace has that address. heinzel-slack
  serves it with `users.lookupByEmail`, which needs the bot scope `users:read.email`; until the person reinstalls the
  app it raises an error saying so.
- `[org.countdown]` holds two switches, both off and user scope only: `extend_notify_slack` and
  `extend_updates_calendar`.
- After an extend (direct, or an approved stay-longer draft), from any head, hz finds the next meeting Y: the first
  meeting that starts after the running meeting X started. With `extend_notify_slack` it sends
  "I'm stuck in X, will be N min late for Y." to Y's organizer, or, when the person organizes Y, to Y's first guest
  who accepted and isn't the person. N is the minutes past Y's start, rounded up; nothing is sent when N <= 0, when
  there is no Y, nobody qualifies or the person isn't in Slack. With `extend_updates_calendar` hz moves X's end to the
  new end when the person organizes X, and Y's start to the new end when the extension runs into Y and the person
  organizes Y; Y's end stays, and Y is left alone when no time would remain. Only the occurrence (`Event.id`) changes,
  and the calendar sends its guests its usual update.
- All of it runs in one background thread after the answer is settled; each outcome is one structured event
  (`org.countdown.extend.slack`, `org.countdown.extend.calendar`: sent, moved, skipped with its reason, or failed) and
  a failure is also a calendar notice.

### Consequences

- Good: the next meeting hears from the person in their own words of choice; since 0191 only in the plain case, else they see it first.
- Good: an adapter without the method, or an older Core, changes nothing.
- Bad: the Slack message comes from the person's Heinzel app (a bot), not from the person's own account.
- Bad: existing Slack installs need a reinstall for the new scope before messages go out.

### Confirmation

`tests/unit/modules/org_extend_followup_test.py` covers who is told, who isn't and why, and which occurrences move;
`tests/integration/org_countdown_extend_followup_test.py` extends through the web act and shows that the switches,
a chat failure and a calendar failure leave the extend's answer as it was.
