---
status: proposed
date: 2026-12-22
implementation: partial
decision-makers: owner (goal and behaviour), architect (shape)
related: 0059, 0160, 0181, 0191
---

# 0190: An invitation asks once and then waits in the calendar

## Context and Problem Statement

New invitations come in during the day. The owner wants to hear of them when he is not in a meeting, see whether they
fit, and answer with one click, without a second thing that asks for attention beside the countdown.

## Decision Drivers

- One thing asks at a time, and a countdown always wins.
- Nothing is lost, and nothing asks twice.
- Nobody is answered by accident; the calendar is the truth.

## Considered Options

- **hz plans one silent card and a list; the clients draw** (chosen)
- **A notification for each invitation**: the mail app does that already, also in the middle of a meeting.
- **Each client reads the calendar itself**: the same rules several times.

## Decision Outcome

Chosen option: **hz plans one silent card and a list; the clients draw**.

- **When it shows** (`invitation` beside the countdown): only while the person is free and no meeting starts within 5
  minutes, in the working hours, for the next 7 days. Focus time and time off are not free. In a meeting nothing shows,
  whatever starts soon: the owner wants to hear of invitations when he is not in one. What starts within 30 minutes
  comes first as soon as he is free, and is marked in the calendar and its menu meanwhile. More than two at once are
  one card that goes through them, overlaps first. Once a working day the card shows everything open for today and
  tomorrow. The first read ever makes nothing new.
- **It asks once.** Without a click it folds after half a minute into the list under the meeting cards, and comes back
  only when the meeting moves. On the Mac it has no sound, and waits while a display is mirrored, titles are hidden, the
  screen is locked or a call runs.
- **What it says**: who asks, what, when, where, and one line on the day then: free, an overlap, focus time or time
  off, no break before or after, or outside the working hours. A private one has no title.
- **The answer**: Accept and Maybe go out after five seconds, with Undo until then. Decline first shows what the
  organizer gets. What the display says afterwards is what the calendar confirmed. An answer belongs to the invitation
  and the time it was given for: the calendar is read again for it, or was read in the last 2 minutes; if that one
  moved or is gone, also out of the days that were read, nothing is sent, and the card says so; the web app shows the new
  time, and the next click is for that one. One further ahead than hz reads is asked for by its id, in one request, where
  the connector can (`CalendarSources.event`, optional); else the answer goes out and the web app says that its time was
  not checked. In a series the answer is for that date, and says so; the whole series is one link away in the calendar.
- **Changed and cancelled**: an accepted meeting that moved and asks again names the old time. A cancelled one is one
  quiet line, where the connector reports cancelled entries.
- **What is kept**: a digest of each occurrence, its times, the answer and whether it was shown, in the countdown's own
  store until it is over. No title, no name, no event id. Off deletes it.
- **The switch** (`org.countdown.invitations`): the pop-up, only the calendar and its menu, or off.

### Consequences

- Good: the calendar's list always has every open invitation, whatever popped up.
- Bad: with a connector that reads no single event, a moved one more than nine days ahead is answered unseen.
- Bad: one more calendar read every two minutes while a screen asks, nine days ahead.
- Bad: an Accept is lost when the Mac app quits within its five seconds; the invitation then stays open.
- Open: Decline with a note, and the card on the iPhone. There the web app shows the list.

### Confirmation

`tests/unit/modules/invitations_test.py` holds the rules, `tests/integration/invitations_test.py` the served routes with
an answer, a refusal, later and the switch. The Mac's panel probe runs the five seconds, the half minute and the
countdown that wins; `web/src/calendar/InvitationsCard.test.tsx` the list.
