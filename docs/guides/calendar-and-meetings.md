---
title: Calendar and meetings
description: Meeting reminders, the countdown, overlapping meetings, running late, invitations and what others are told.
---

# Calendar and meetings

Heinzel reads your calendar and helps you reach each meeting and end it on time. It changes nothing in your
calendar unless you answer, extend or move a meeting.

## Turn it on

1. Connect a calendar with **Connect a calendar…** on the Calendar page.
2. In **Settings → Notifications**, turn on **Calendar reminders**.
3. Turn on the background service when the page asks. It reads your calendar about every 30 seconds, also while
   the app is closed,.

## The countdown and the pop-up

The Mac app shows a countdown window and a pop-up before and during a meeting, with the buttons that fit now: **Join**, **On my way**, **Running late…**, **End meeting**. At most
four are in sight. The rest are behind **More**. Ending comes first. Staying longer comes last.

## Two meetings at once

When accepted meetings overlap, Heinzel names them all and asks once: **Which one do you go to?** It never
picks for you, drops none and changes none of your answers.

- It hints with a reason: you organize it, you are required, or the group is smaller.
- It asks from 30 minutes before. From 10 minutes before, the pop-up shows each meeting with its **Join**.
- Joining one is your choice. **Stay here** keeps the running one. The choice holds on every device.
- If the chosen meeting is cancelled, declined or moved by more than 15 minutes, the others count again.

## End on time, or stay longer

**End meeting** is one click. **Stay longer…** offers 5, 10 or 15 minutes and shows the price first: nothing, a
meeting that waits with its people, or minutes of your focus time or time off.

Heinzel also shows what comes next, by the calendar's own types (meeting, focus time, time off, a block of your own,
nothing), never by a guess from a title. **Short break** is offered while 3 minutes or more
remain before you must go. **Start focus** starts focus time.

A quiet line under the meeting cards counts the week's meetings that ended in time. It is for you alone.

## On my way and running late

**On my way** says when to set out: 2 minutes before a call, 5 before a room, and for an address the way plus 5.
Heinzel cannot measure a way. Without a shared location it counts 20 minutes.

**Running late…** drafts a short message to the organizer. You see it first.

## Invitations

New invitations show only while you are free, in your working hours, with no meeting in the next 5 minutes. Each
asks once, then folds into a list under the meeting cards after half a minute.

**Accept** and **Maybe** go out after 5 seconds, so you can undo. **Decline…** first shows what the organizer
gets. In a series, your answer is for that date. `org.countdown.invitations` chooses where they show: `pop-up`
(default, a silent card), `menu` (only the calendar and its menu) or `off` (also deletes the stored
digest).

## What others are told, and what never

- Only one person can hear from a stay-longer: the organizer of the next meeting you would be late for. It is one
  fixed line, such as "I'm running N min late for Y". You see it first, unless it is the plain case you switched on.
- Two switches, both off: `org.countdown.extend_notify_slack` (Slack, needs the Slack plugin) and
  `org.countdown.extend_updates_calendar` (moves the end of a meeting you organize, that date only).
- No message names the running meeting, its guests or its room.
- A private meeting has no title in the pop-up or on a locked screen.

## Settings

`system.notify.calendar` (off), `org.countdown.invitations` (`pop-up`), `org.countdown.hide_titles` (off),
`org.countdown.week_line` (on), `org.countdown.extend_notify_slack` (off) and `org.countdown.extend_updates_calendar`
(off). They are yours alone: a project's `hz.toml` cannot set them. Find them in **Settings** or with
`hz system config show`. Heinzel cannot tell when you share a window, so
`hide_titles` (or the switch behind **More**) hides them in the pop-up. If the calendar cannot be read, see [Troubleshooting](troubleshooting.md).
