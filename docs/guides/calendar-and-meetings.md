---
title: Calendar and meetings
description: A countdown on your Mac to join and end meetings in time.
---

# Calendar and meetings

Heinzel reads your calendar and helps you through the day.

- A small window on your Mac counts down to the next meeting, or to the end of this one.
- When meetings overlap, it asks which one you go to.
- New invitations wait until you are free.

## Switch it on

The countdown is a preview: off at first, and it may still change.

1. Open **Calendar** in the app. Choose **Connect a calendar…** and sign in.
2. Open **Settings → This computer → Configuration files**. Under **Preview features**, turn on **Attention
   countdown**.
3. Choose **Restart now**. Keep the Mac app running.

The window needs the native Mac app: `hz app install --flavor native` installs it.

**Only want a short notice?** Leave the preview off. Turn on **Settings → Notifications → Calendar reminders**, and
**Turn on background service** in **Calendar**. A notice comes 5 minutes before a meeting starts or ends.

## Before a meeting

The countdown appears 10 minutes before, or 20 for a meeting at an address. In the last minute it moves to the middle
of the screen. It rings too, unless you are in a meeting or a call.

- **Join** opens the video call.
- **On my way** stops the sounds and tells nobody.
- **Running late…** shows a mail to the organizer, or to the guests of your own meeting. **Send** approves it.
- **…** holds the rest, such as **Decline…**, **Mute** and **Hide**.

## Two meetings at once

Heinzel asks **Which one do you go to?** It never picks for you.

- One may stand first, with the reason, such as "you organize it".
- **Join** or **I’ll go** chooses. **Stay here** keeps you in the running meeting.
- Then you say what happens to the other one.

If your choice is cancelled or moves by over 15 minutes, the other one counts again.

## End on time

- **End meeting** takes one click. **Join** and **On my way** for the next meeting end this one too.
- **Short break** is quiet until 2 minutes before a call, or 5 before a room.
- **Start focus** appears when focus time comes next.
- **Stay longer…** or **Extend…** offers 5, 10 or 15 minutes. It first shows what that costs.

## When an invitation comes

A silent card shows it in your working hours, but not during a meeting, a call, focus time or time off.

- **Accept** and **Maybe** go out after 5 seconds. Until then, **Undo** stops them.
- **Decline…** first shows what the organizer gets.
- In a series, you answer for one date.

After half a minute the card closes. The invitation stays in **Calendar**.

## Your week

**Calendar** tells only you how many meetings ended in time, going by your clicks.

## What others are told

- Joining, ending and breaks tell nobody.
- If staying longer makes you late, you first see a mail to the next organizer. You decide if it goes out.
- Two switches, both off, change that. One tells the next meeting on Slack, in simple cases at once. The other moves
  your own meetings, and their guests get a calendar update.
- No message names the meeting you are in.

The window hides a private title until you click, and all titles on a mirrored display. Heinzel cannot see that you
share your screen: turn on **Hide titles in the pop-up** first.

## Settings

The last five: **Settings → Organisation → You**.

| In the app | Key | At first |
| --- | --- | --- |
| Preview features | `hz.features` | none |
| Calendar reminders | `system.notify.calendar` | off |
| Invitations | `org.countdown.invitations` | `pop-up` |
| Hide titles in the pop-up | `org.countdown.hide_titles` | off |
| Show how your week's meetings ended | `org.countdown.week_line` | on |
| Tell your next meeting on Slack when you extend | `org.countdown.extend_notify_slack` | off |
| Move your own meetings when you extend | `org.countdown.extend_updates_calendar` | off |

See [iPhone and iPad](iphone-and-ipad.md), [Troubleshooting](troubleshooting.md).
