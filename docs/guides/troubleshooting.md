---
title: Troubleshooting
description: Ten questions people ask when something does not work, each with one command or click and what it shows.
---

# Troubleshooting

Start with `hz system doctor`. It lists every check and the fix for each problem. If an answer below does not help,
paste the doctor's text when you ask for help. It names your computer, your user name and your plugins: take out what
others should not see.

## 1. The command `hz` is not found

Run `uv tool update-shell`, then open a new terminal and type `hz --version`. It prints the version, your
platform, the installation and the desktop app.

## 2. `hz` stops with an error about configuration

Exit code 78 means a setting is invalid. Until it is fixed no `hz` command works. The message names the
setting or the file.
Open the settings file, on a Mac `~/Library/Application Support/hz/config.toml`, on Linux `~/.config/hz/config.toml`,
and correct or delete that line. If it isn't there, look for an `HZ_…` variable in your terminal or an `hz.toml` in
the folder.

## 3. An update hangs or fails

Run `hz system update --preview`. It shows the plan and installs nothing. If it names a plugin whose repository
can no longer be read, run `hz system update --skip NAME`. If Heinzel does not start after an update, run `hz system doctor fix` in Terminal. It asks before each repair.

## 4. The background service stopped a job

After repeated failures the service stops a job. Run `hz system daemon jobs`. It lists every job with its last run
and, for a stopped one, why. Fix the cause, then run `hz system daemon resume-job NAME`. If the whole service is
paused, run `hz system daemon resume`.

## 5. The calendar is not read

**Calendar** says "Can't read your calendar since" and a time. Choose **Sign in to Google** there. If Heinzel asks
instead whether to **Read only** or to **Read and change**, choose one of the two. Google's page opens on the computer
that runs Heinzel: allow access there.

If there is no button, run `hz system connector test google`. It makes one read-only call and says whether it worked.
With a wrong name it lists the right ones.

## 6. No meeting reminders on the Mac

First see which of the two you use. The countdown replaces the short notices.

**The countdown window:** the Mac app must run, and it must be the native one. In **Settings → This computer →
Configuration files**, **Attention countdown** must be on. If you hid the window, choose **Show countdown window** in
**Calendar**.

**The short notices:** **Attention countdown** must be off, and **Calendar reminders** on in **Settings →
Notifications**. `hz system daemon status` must say the background service is installed and loaded.

macOS must also allow Heinzel Notifier. `hz system notify settings` opens the right page. Then
`hz system notify test --native` pops up a test notice, and exits 1 if nothing could show it.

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
The [calendar guide](calendar-and-meetings.md) covers reminders and the countdown.
