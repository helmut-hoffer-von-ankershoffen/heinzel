---
title: Troubleshooting
description: Ten questions people ask when something does not work, each with one command or click and what it shows.
---

# Troubleshooting

Start with `hz system doctor`. It lists every check and the fix for each problem. If an answer below does not help,
the doctor's text is what to paste when you ask for help.

## 1. The command `hz` is not found

Run `uv tool update-shell`, then open a new terminal and type `hz --version`. It prints the version, your
platform, the installation and the desktop app.

## 2. `hz` stops with an error about configuration

Exit code 78 means a setting is invalid. Run `hz system config show`. It lists the configuration files and the
value in effect for every setting, and where each value came from. Fix the file it names.

## 3. An update hangs or fails

Run `hz system update --preview`. It shows the plan and installs nothing. If it names a plugin whose repository
can no longer be read, run `hz system update --skip NAME`. If hz says the daemon or the web service refuses after an
update, run `hz system doctor fix` in a terminal. It walks four checks, asks before each fix and says what it did.

## 4. The background service stopped a job

After repeated failures the service stops a job. Run `hz system daemon jobs`. It lists every job with its last run
and, for a stopped one, why. Fix the cause, then run `hz system daemon resume-job NAME`. If the whole service is
paused, run `hz system daemon resume`.

## 5. The calendar is not read

The Calendar page says "Can't read your calendar since" and a time. Run `hz system connector test google`
(use the name of your calendar connector). It makes one cheap read-only call and says whether it worked. If the
sign-in expired, run `hz system connector connect google`, or choose **Sign in** on the Calendar page.

## 6. No meeting reminders on the Mac

Check three things. **Settings → Notifications** has **Calendar reminders** on.
`hz system daemon status` says the service is installed and loaded.

macOS must allow Heinzel Notifier: run `hz system notify settings` to open the
right page, then `hz system notify test` to pop up a test notice. The test exits 1 if nothing could show it.

## 7. No notices on the phone

Run `hz system notify push`. It shows whether push is available, which kinds are on and which devices are
registered. Push is off by default and needs the preview feature `push_notices`. A sleeping Mac pushes nothing.
See [iPhone and iPad](iphone-and-ipad.md).

## 8. The app and `hz` have different versions

Run `hz --version`. It shows the version of `hz` and of the desktop app. Run `hz system update` to bring both up to
date. If only the app is behind, run `hz app update`. `hz app doctor` checks whether macOS will open the app,
without starting it.

## 9. I want to go back to Stable

Run `hz system channel --to stable`. It says what would change and changes nothing.

Add `--yes` to make the choice. Nothing is downgraded: you stay on your version until Stable has a newer one.
Your settings, plugins and data stay. The channels are Stable, Beta and Dev.

## 10. The web app does not open

Run `hz ui status`. It shows whether the web service is loaded and ready, and on which port. `hz ui restart`
restarts it with the same port and session. With no service installed, `hz ui open` runs the web app in the
foreground, and **Ctrl-C** stops it.

## Still stuck

Run `hz system doctor --json` and read the failing checks. [Install](install.md) covers updates and recovery.
The [calendar guide](calendar-and-meetings.md) covers reminders.
