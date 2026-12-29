---
title: Calendar and meetings
description: A countdown on your Mac to join and end meetings in time.
---

# Calendar and meetings

Heinzel counts down to your next meeting on your Mac, so you join and leave on time.

- A small window on your Mac counts down to the next meeting, or to the end of this one.
- When meetings overlap, it asks which one you go to.
- New invitations wait until you are free.

## Connect your calendar

Heinzel reads Google Calendar through a plugin.

1. In Terminal run `hz system plugin add google --confirm`.
2. Follow [its set-up](https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins/tree/main/plugins/heinzel-google#set-up).
   It needs Google's program `gws` and, once, an OAuth client of your own from Google Cloud. This is the longest step.
3. Open **Calendar**. If it asks, choose **Read and change**, or **Read only** if Heinzel should never change an event.

**Today** and **Calendar** then show your day.

## The countdown is on

With a calendar connected there is nothing to switch on. The window needs the native Mac app: `hz app install` installs
it. Keep the app running.

**Don't want it?** Turn off **Settings → Organisation → You → Meeting countdown**. It takes effect at once.

**Only want a short notice?** Turn the countdown off. Turn on **Settings → Notifications → Calendar reminders**, and
**Turn on background service** in **Calendar**. A notice comes 5 minutes before a meeting starts or ends.

With both on, no notice comes while the Mac or iPhone app shows the countdown. If only a browser is open, the notice
comes.

## Before a meeting

The countdown appears 10 minutes before a meeting, 20 if you have to travel to an address. In the last minute it moves to the middle
of the screen. It rings too, unless you are in a meeting or a call.

- **Join** opens the video call.
- **On my way** stops the sounds and tells nobody.
- **Running late…** shows a mail to the organizer, or to the guests of your own meeting. **Send** approves it. It
  needs a connected mailbox that can send.
- **…** holds the rest, such as **Decline…**, **Mute** and **Hide**.

## Two meetings at once

Heinzel asks **Which one do you go to?** It never picks for you.

- One may stand first, with the reason, such as "you organize it".
- **Join** or **I’ll go** chooses. **Stay here** keeps you in the running meeting.
- Then you say what happens to the other one.

If the meeting you chose is cancelled or moves by over 15 minutes, Heinzel counts down to the other one again.

## End on time

- **End meeting** takes one click. A meeting of 15 minutes or less shows its end only in the last 5. **Join** and **On my way** for the next meeting end this one too.
- **Short break** is quiet until 2 minutes before a call, or 5 before a room.
- **Start focus** appears when focus time comes next.
- **Stay longer…** or **Extend…** offers 5, 10 or 15 minutes. It first shows what that costs.

## When an invitation comes

A silent card shows it in your working hours, but not during a meeting, a call, focus time or time off.

- On the card, **Accept** and **Maybe** go out after 5 seconds. Until then, **Undo** stops them. **Accept** in the
  countdown goes out at once, and closing **Calendar** gives a waiting answer at once.
- **Decline…** first shows what the organizer gets.
- In a series, you answer for one date.

After half a minute the card closes. The invitation stays in **Calendar**.

## Your week

**Calendar** tells only you how many meetings ended in time, going by your clicks.

## What others are told

- Joining, ending and breaks tell nobody.
- If staying longer makes you late, you first see a mail to the next organizer. You decide if it goes out.
- Two switches can act without asking. Both are off. One tells the next meeting that you are late, on Slack
  or else by mail, in simple cases at once. It needs the Slack plugin. The other moves your own meetings, and their
  guests get an update.
- No message names the meeting you are in.

The window hides a private title until you click, and all titles on a mirrored display. Heinzel cannot see that you
share your screen: turn on **Hide titles in the pop-up** first.

## Settings

The last six: **Settings → Organisation → You**.

| In the app | Key | At first |
| --- | --- | --- |
| Calendar reminders | `system.notify.calendar` | off |
| Meeting countdown | `hz.attention_countdown` | on |
| Invitations | `org.countdown.invitations` | `pop-up` |
| Hide titles in the pop-up | `org.countdown.hide_titles` | off |
| Show how your week's meetings ended | `org.countdown.week_line` | on |
| Tell your next meeting on Slack when you extend | `org.countdown.extend_notify_slack` | off |
| Move your own meetings when you extend | `org.countdown.extend_updates_calendar` | off |

See [iPhone and iPad](iphone-and-ipad.md), [Troubleshooting](troubleshooting.md).
