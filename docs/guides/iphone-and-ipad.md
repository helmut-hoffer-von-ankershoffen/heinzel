---
title: iPhone and iPad
description: Heinzel on your iPhone or iPad, and what works when the Mac sleeps.
---

# iPhone and iPad

Heinzelmännchen runs on your Mac. The app shows it on your iPhone or iPad. You get:

- your chats, calendar and settings
- widgets for the Home Screen and the Lock Screen
- a meeting countdown (preview)
- notices when the app is closed (preview)

## Get the app

The app is on TestFlight, for invited testers. Ask the maintainers for an invitation. You need iOS or iPadOS 18 or
newer.

## Connect it to your Mac

The two talk over Tailscale, a private network. Nothing is public.

1. Install Tailscale on both. Sign in with the same account.
2. On the Mac, open **Settings → Tailscale** and turn on **Share over Tailscale**.
3. When the address shows, choose **Copy link** or **Share**. **Copy app link** does not sign you in.
4. Send the link to your phone and copy it there.
5. In the app, tap **+** (Add Workspace), then **Paste**, then the arrow.

The link works like a password. The phone needs it once and is then paired. After 30 unused days it needs a new one.

Your Mac may already be in the list, through iCloud. That opens Heinzel, but widgets and the countdown need the
link once.

## Add widgets

- **Heinzels:** **Active Heinzels**, **Heinzel Status**, **Heinzel Picker**, **Heinzel Roster**
- **Quick start:** **Workspace**, **Write a Prompt**
- **Music:** **Soundscape**, **Music and Chat**
- **Lock Screen:** **Workspace**, **Connection Help**

Open the app once a day. Widgets and the countdown lose their access after 24 hours.

## Turn on the previews

Previews may still change.

1. On the Mac, open **Settings → Configuration files**.
2. Under **Preview features**, turn on **Attention countdown**, **Push notices** or both.
3. Choose **Restart now**.

## The meeting countdown

It needs a [connected calendar](calendar-and-meetings.md).

1. Open the app in the last 10 minutes before a meeting starts or ends. The countdown cannot start without it.
2. Allow notifications when iOS asks.
3. Lock the phone. The countdown is there, but not in the Dynamic Island.

**On my way** and **End meeting** work right there. **Join** and **Running late…** open the app. If several meetings
start together, you see **Choose…** instead of **Join**. A private meeting shows no title.

The phone also reminds you, for example 5, 2 and 1 minutes before. A Focus can silence that. The countdown goes
away 2 minutes after its time.

## Notices when the app is closed

1. On the phone, open **Settings → Notifications**.
2. Turn on **Push to your devices** and pick the kinds.
3. Tap **Push to this device** and allow notifications.

Our relay, `push.heinzel.team`, and Apple carry them. Both see only encrypted text. Nothing is pushed while a
Heinzel window that shows notifications is open.

## When the Mac sleeps

The list of workspaces says **Asleep or offline** or **Reconnecting…**.

- Widgets keep the last status and say how old it is.
- A countdown on the Lock Screen runs on, and its reminders still come.
- **Join** still opens the meeting. **On my way** and **End meeting** need the Mac.
- No notices arrive. After waking, the Mac pushes those from the last hour.

## If it does not connect

Tap your name in the menu, then **Workspaces…**.

- **Waiting for Tailscale**: open Tailscale on the phone.
- **Heinzel not running**: start Heinzel on the Mac.
- **Online · Sign in** or **Check address**: paste a new link.

See [Troubleshooting](troubleshooting.md).

## Lost phone

Do both steps on the Mac. Unpairing alone does not stop notices yet.

1. In **Settings → Notifications**, under **Devices**, choose **Remove** beside the phone.
2. In Terminal, run `hz ui serve --devices`. The phone is called "A browser on macOS", so compare the dates. Then run
   `hz ui serve --revoke ID`.
