---
status: proposed
date: 2026-12-22
implementation: partial
decision-makers: owner (goal and behaviour), architect (shape)
amends: 0185
amends-0185: a stay-longer concerns only the next meeting the person goes to; anything but the plain case is shown first
related: 0059, 0160, 0181, 0182
---

# 0191: Ending is easy, and what comes next decides the choices

## Context and Problem Statement

The owner's goal for the meeting display: end meetings in time, or earlier, and never miss the next one. He tends to
make meetings longer and does not want to, but needs the possibility. What fits after a meeting differs: another
meeting, focus time, the way home, lunch, nothing. The display knew only "a meeting follows" and "nothing follows".

## Decision Drivers

- Ending costs one click; staying longer costs a thought.
- What follows is told by the calendar's own types, never guessed from a title.
- One place decides, every client draws (ADR 0181, amendment of 0.9.99); an older app keeps working.
- Honest: what hz does not know it does not claim.

## Considered Options

- **hz serves what follows, the acts, the price of each stay-longer and when to set out** (chosen)
- **Each client works it out from the calendar**: five implementations of the same rules, as before.
- **Block or limit stay-longer**: the owner needs the possibility.

## Decision Outcome

Chosen option: **hz serves what follows, the acts, the price of each stay-longer and when to set out**.

- **What follows** (`after`): a meeting with others within 15 minutes hands over as before. Otherwise `focus`
  (`focus_time`), `away` (`out_of_office`), `place` (another `working_location`), `own` (a block without guests),
  `later` or `last`, with tomorrow's first meeting. A plain block of one's own is nobody's meeting: it is never handed
  over to and never makes the end loud; one that begins during a meeting is one soft line. An appointment of one's own,
  with an address or a link (a doctor, a train), is announced like a meeting.
- **The row**: at most four in sight. Ending stands first (End meeting, Start focus, or going to the next one); Short
  break is offered while at least 3 minutes are left before it is time to go; staying longer comes last and is never
  the filled button. The rest is behind More.
- **The price** (`prices`) of 5, 10 and 15 more minutes: nothing, a meeting that waits with its people, or minutes of
  focus time, of one's own block or of time off. `extended` says how often it was made longer.
- **Longer tells only who it concerns, after a preview**: a stay-longer writes to or moves (ADR 0185) one meeting at
  most, the next one the person goes to and that has not begun, and only when it makes them late. Every line that goes
  out and every time that moves is shown first; if it would be another one by the approval, it is shown again. The
  switches of ADR 0185 are the owner's standing yes to the plain case: the one next meeting, someone else's. That goes
  out at once, and the display says for a minute what went to whom and which way (`followed`). Several that begin
  together, or one the person organizes, is shown first there too.
- **The yes is to the line above the button.** `prices` serves that line with the new end (`until`) and a digest (`key`)
  of all it does; the app sends both back. If the calendar, read again for the click, gives another digest or another
  end, or a calendar fails that did not when the line was made, nothing goes out and the card shows the preview with the
  reason. The new end is the one shown, and
  a second device with the same line sends nothing twice. An app from before this sends no `key`: its click counts at the
  revision it saw, as before.
- **An approval does what was shown, or it is asked again.** The calendar is read again for it. While it can't be read,
  its last good read counts for 2 minutes; after that nothing goes out, the card says so in plain words and keeps the
  message for another try. A message or a Decline needs the calendar its meeting is in; a stay-longer needs none. Whom it goes to, its text, its times and what moves are bound
  by a digest, never by the words of the preview: "a guest" may be somebody else by now. If one of them differs, the
  card shows the new preview instead of sending. The time a message names is the time the countdown then runs to.
- **A calendar that fails keeps nobody in a meeting from staying longer.** One that can't be read is left out: what it
  held more than 2 minutes ago is told nothing and not moved. The line before the click names it (`without`: "Without the
  calendar "Team": it can't be read since 09:40. So Review isn't told."), and the click does exactly that. Only one that
  fails for the first time at the click shows the preview first; the second click goes through without it, whatever else
  fails by then. So two clicks are always enough.
- **"Not done" is said only of what certainly did not go out.** From the moment a message or an answer is handed over, no
  error and no silence says whether it went out. Then the card says "It may have been sent. Look in Sent before you send
  it again.", with the connector's own warning to look first, and the button that sends it is gone (`unsure`). Another
  message needs another preview. A stay-longer stands all the same, so that asking for it again writes to nobody twice.
- **One person gets one message** of a stay-longer: Slack where that switch is on and Slack knows them, else a mail,
  never both. After a Slack that failed there is no mail either, since it may have arrived; a notice says so. Which way is
  decided once, at the click; without a connected Slack it is the mail, with its preview.
- **A window that opens by itself may have an audience.** A private meeting has no title, place or people in the Mac
  pop-up until a click opened it. While a display is mirrored (a projector, AirPlay) nothing in it has, only "Next
  meeting in 4 min" and its buttons. macOS has no public way to know that an app records or shares the screen, and
  whether `sharingType = .none` still keeps a window out of a ScreenCaptureKit picture is not proven here, so the pop-up
  claims neither. For that there is a setting, "Hide titles in the pop-up" (`org.countdown.hide_titles`, off), and the
  same as a switch behind More for the running meeting, which ends with it. A second display that is not mirrored
  (a projector as an extended desktop) cannot be told from a desk monitor either; the setting's help says so.
- **Without titles nobody can tell two meetings apart.** While more than one could be meant there is no Join and no
  "I'll go", only "Show": the titles for a minute, or until the next step. Such a click is the person's decision, before
  a mirrored display too. There a message is shown, and can be sent, only after "Show". A notification of the countdown,
  which stands on a locked screen, calls a private meeting "Private meeting", and the menu bar icon's VoiceOver text
  names no meeting.
- **On the iPhone** the Lock Screen and a notification offer no Join while nobody chose between several: they end the
  running one or open the choice in the app ("Choose…"), where each has its own Join. A private meeting has no title
  on the Lock Screen. A tap asks hz first, for two seconds; then what the phone knows counts, so its links open also
  without hz, and a Join never opens another meeting than the one it was made for. The last minute before a meeting is
  time-sensitive there, once per meeting. After an act on any device hz sends a silent push, and the app removes what
  it had planned; iOS does not wake an app the person closed by force, so there it can still ring. The iPhone does not
  know whether somebody sits at the Mac, so this holds at the Mac too: rather one sign too many than a missed meeting.
  Without Apple's time-sensitive entitlement iOS shows it as a normal notification.
- **The week in one line**, for the person alone and never as a score: "This week: 14 of 17 meetings ended in time, 35
  minutes given back, 2 unknown." hz counts the meetings with others that ran while it looked. Only a click says when
  one ended, so without one it is unknown and never in time. Digests and times are kept for a week, no titles and no
  people. The line stands under the meeting cards from the third meeting of the week, on Friday from the first; one
  setting switches it off and deletes them.
- **No message names the running meeting**, nor its guests or room, in Slack, mail or a preview: who gets it need not
  know of it. Only the meeting it is about, and the delay.
- **An error from outside is never repeated.** What a mail, chat or calendar service says when it refuses may hold an
  address, a title or its whole answer. The log and the notices of a stay-longer, an answer and a reminder get only the
  kind of error; the card says in hz's own words who refused it and what to do.
- **When to set out** (`go_at`): 2 minutes before a call, 5 before a room, the way there plus 5 before an address. hz
  cannot measure a way; a device that may use its location reports it (`travel`), else an address counts as 20 minutes
  and no travel time is claimed.
- **A short break** (`pause`) is silent until `go_at`; then the countdown to the start goes on as always. `level` says how
  loud it is from then on, so that an iPhone plans those steps even if it does not run again.
- **An outage of a calendar silences nothing.** The countdown, the meeting cards and the calendar reminders (ADR 0126) go
  by one rule (`_reminder_look.GOOD_FOR`): each calendar that can't be read is known from its last good read for 12
  hours, and every line about such a meeting says so ("as of 09:54"): the next one, the running one, the second at the
  same time and what comes later. A meeting that moved or was cancelled meanwhile may
  remind once too much; after the first good read everything is right again and nothing is said twice. After 15 minutes
  of asking in vain, awake and with a network (a sleep or a dropped network adds nothing and takes nothing), in working hours and in no meeting, one notice without a sound says it once
  per outage and at most once an hour, whichever process asks: "Your calendar can't be read since 09:54. I go on with
  what I know." The card has the same line. What was kept is still never
  evidence: an approval or a message to others has a stricter rule of its own.
- **On for everybody, and nobody loses a reminder** (owner, 28 December 2026): the setting `attention_countdown` switches
  the countdown off (ADR 0115). A calendar reminder is silent only while an app has read the countdown within the last
  2.5 minutes the computer was awake, and for a meeting already answered on a card; a browser alone keeps the reminder.
- **Focus time** is started, never counted down to; only its end, once started here, is one soft line.
- **Meetings of 15 minutes or less** show their end in the last 5.
- **Ended early** is said once, for half a minute (`saved`): minutes given back, and to how many people.
- **A moved or cancelled** next meeting changes the display at once and is said for a minute (`notice`).
- **Several accepted meetings at once** (`overlap` beside the countdown): a person is in one meeting, so hz names all that
  overlap, asks once and remembers the answer per meeting, on every device. It never chooses, never drops one silently
  and changes no calendar answer. A choice is about one start: choosing one of those that begin together sets the others
  aside, "Stay here" sets aside those that begin then. A later start, also inside the chosen meeting, is announced in
  full and asks again. So the end that counts is the earlier of the running meeting's own end (`runs_until`) and the next
  start among those not set aside. Joining or setting out for one of two is the choice too.
- **The order is a hint with its reason** (`why`): I organise it, I am required, the smaller group; then the earlier
  start, which is no reason. Without a reason no button is filled.
- **When it asks** (`ask`): quietly before the day's first meeting and from 30 minutes before, in no meeting; from 10
  minutes before until 10 after the start the pop-up shows them all, each with its Join (`either`), and ending the
  running meeting stays the first button.
- **One that starts while another runs** is asked about the same way, before the earlier one begins. Choosing the later
  one is leaving the earlier one at that start (`leave_at`); choosing the earlier one is staying to its end, and hz asks
  about the later one: join late, decline, leave it. The answer names the start it is about (`about`), so it never sets
  aside another one. Without an answer the running meeting is left at the next start.
- **The choice is a view on the calendar**: the chosen meeting cancelled, declined or moved by more than 15 minutes, and
  the others count again at once, in full, with the reason (`notice.instead`). A read that misses a calendar proves
  nothing. The choice is kept in `attention-more.json`, so an older hz still reads its own file.
- **Stepping out and back**: after a short meeting inside a longer one, or when the chosen one ends first, `after` says
  that the other still runs, with its Join; the longer one's own end counts again.
- **A copied invitation** (the same call at the same time and length) is shown once. A chain is named with its end
  (`then`), and a stay-longer with every meeting it makes late (`late`). Out of office declining stands first. Two hours
  without a break are said once in the morning (`long_run`).

### Consequences

- Good: the easiest click is the one the owner wants to make.
- Bad: the calendar is read up to two days ahead for the countdown, one read of the same kind as before.
- Bad: a way by car is known only where a device shares its location.

### Confirmation

`tests/unit/modules/attention_next_test.py` holds one case per row of the table, the prices and the reminder times;
`tests/unit/modules/attention_overlap_test.py` one per row of the table of overlapping meetings;
`tests/integration/meeting_sequences_test.py` drives breaks, focus time, moves and cancellations through the served
routes and records every push.
