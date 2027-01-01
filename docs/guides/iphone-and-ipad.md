---
title: iPhone and iPad
description: Heinzel on your iPhone or iPad, and what works when the Mac sleeps.
---

# iPhone and iPad

Heinzelmännchen runs on your Mac. The app shows it on your iPhone or iPad. You get:

- your chats, calendar and settings
- widgets for the Home Screen and the Lock Screen
- a meeting countdown
- notices when the app is closed (preview)

## Get the app

The app is on TestFlight, for invited testers. Ask the maintainers for an invitation. You need iOS or iPadOS 18 or
newer.

## Connect it to your Mac

Open **Workspaces**. If your Mac is already there through iCloud, tap it. Heinzel also sets up your widgets and
countdown on this iPhone or iPad. You can use both devices without copying a link.

If your Mac is missing, connect it over Tailscale, a private network.

1. Install Tailscale on both. Sign in with the same account.
2. On the Mac, open **Settings → Tailscale** and turn on **Share over Tailscale**.
3. When the address shows, choose **Copy link** or **Share**. **Copy app link** does not sign you in.
4. Send the link to your phone and copy it there.
5. In the app, tap **+** (Add Workspace), then **Paste**, then the arrow.

The link works like a password: send it only to yourself and delete the message afterwards. The phone needs it once.
After 30 unused days it needs a new one.

## Photos in a chat

Tap the plus beside the message. **Take a photo** opens the camera; iOS asks once whether Heinzel may use it. **Add files
or photos** offers your photo library, the camera and Files. If you said no, allow **Camera** in the iPhone's
**Settings**, under Heinzelmännchen.

## Add widgets

- **Heinzels:** **Your Heinzels**, **One Heinzel**, **Who Needs You**, **Heinzel Picker**
- **Quick start:** **Write to a Heinzel**, **Workspace**
- **Music:** **Soundscape**, **Music and Chat**
- **Lock Screen:** **Who Needs You**, **Write to a Heinzel**, **Workspace**, **Connection Help**
- **From my Heinzels:** a widget you asked a Heinzel for

If you pick a particular widget or Heinzel, it belongs to that workspace. When you switch Macs, tap the widget to
open **Workspaces** and choose its Mac. The Lock Screen hides the Mac’s name. **Let my Heinzels choose** follows
the current workspace instead.

Tap a Heinzel to open its chat. To choose who a **Write to a Heinzel** widget opens, hold it and tap **Edit Widget**.
You can choose a different Heinzel for each widget. If you leave it unset, it opens your last conversation.

Tap the widget, type your message in the app and tap **Send**. The Lock Screen shows who is waiting and how many
messages you have. It hides the text of the messages.

**From my Heinzels** shows new values for up to two weeks without you opening the app, and keeps the other widgets
going too. Without it, open the app once a day: the widgets and the countdown lose their access after 24 hours. When
your Mac does not answer, the widgets show the last state with its time, for a day at most.

## Turn on the preview

Notices when the app is closed are a preview: off at first, and they may still change.

1. On the Mac, open **Settings → This computer → Configuration files**.
2. Under **Preview features**, turn on **Push notices**.
3. Choose **Restart now**.

## The meeting countdown

It is on by itself and needs a [connected calendar](calendar-and-meetings.md).

1. Open the app in the last 10 minutes before a meeting starts or ends. The countdown cannot start without it.
2. Allow notifications when iOS asks.
3. Lock the phone. The countdown is there, but not in the Dynamic Island.

**On my way** and **End meeting** work right there.

**Join** and **Running late…** open the app. **Running late…** needs a connected mailbox that can send. If several meetings
start together, you see **Choose…** instead of **Join**. A private meeting shows no title. A meeting of 15 minutes or less shows its end only in the last 5.

The phone also reminds you, for example 5, 2 and 1 minutes before. A Focus can silence that. The countdown goes
away 2 minutes after its time.

## Notices when the app is closed

1. On the phone, open **Settings → Notifications**.
2. Turn on **Push to your devices** and pick the kinds.
3. Tap **Push to this device** and allow notifications.

Our relay, `push.heinzel.team`, and Apple carry them. Neither can read them. The relay also gets your device's push
address and an ID for your installation. Nothing is pushed while a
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

Do this at once.

1. Remove the phone from your Tailscale network. Without it, the phone can't reach your Mac.
2. Remove it from your Apple Account, or iCloud signs it in again.
3. In **Settings → Notifications**, under **Devices**, choose **Remove** beside the phone.
4. In Terminal, run `hz ui serve --devices`. Run `hz ui serve --revoke ID` for the phone (it is called "A browser on
   macOS"; compare the dates) and for "iCloud sign-in".
5. Restart the Mac. After that, no link you sent earlier works. Your other devices get a new one by themselves.
