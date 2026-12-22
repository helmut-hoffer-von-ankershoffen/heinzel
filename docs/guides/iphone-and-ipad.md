---
title: iPhone and iPad
description: Get the Heinzel app on your iPhone or iPad, connect it to your Mac, and know what works when the Mac sleeps.
---

# iPhone and iPad

The iPhone and iPad app shows the workspace that runs on your Mac. Heinzel itself stays on the Mac. The app
connects to it.

## Get the app

The app is on TestFlight, for an internal group only. Ask the owner of your team's Apple developer account to add
your Apple Account to that group, then install **TestFlight** and open the invitation. It needs iOS or iPadOS 18.

## Connect it to your Mac

The phone reaches your Mac over a private Tailscale network. Nothing is public.

1. On the Mac, make sure the Tailscale plugin is installed. The standard app has it.
2. Open **Settings** and turn on **Share over Tailscale**. Sharing is off until you do this.
3. Choose **Copy sign-in link** in the sharing pane.
4. On the phone, open the app, choose **Add Workspace** and paste the link.

The link is a secret for that device. Each new device signs in with its own link. See
[private web sharing](../PRIVATE_WEB_SHARING.md) for what the link can and cannot do.

Each workspace row shows one status in words: **Connected**, **Online · Sign in**, **Not reachable**, **Access
denied**, **Check address** and so on. Choose **Check address** to paste a new link. On the iPhone, open the
navigation drawer and choose **Workspaces**.

## Notices

Notices pop up in the app while it is open. To get them when it is closed, hz can push them through a Heinzel
relay. They are end-to-end encrypted: the relay and Apple see no title or text. This is off by default and
needs the preview feature `push_notices` in `hz.features` and `system.notify.push` on.

Run
`hz system notify push` to see its state, the kinds and your devices. Each kind has its own switch, for example
`system.notify.push_calendar`. Approve, reject and reply go back to your Mac through the app, never through the
relay.

## Meetings on the Lock Screen

The countdown for the next meeting can ring on the phone. The last minute is time-sensitive. While more than one
meeting could be meant, a notification offers no **Join**. It opens the choice in the app. A private meeting has
no title on the Lock Screen.

## Live Activity

A Live Activity shows the next meeting or a Heinzel at work on the Lock Screen. It is switched off behind the
feature `live_activities`. No release build starts one today. Debug builds can.

## Widgets

Add **Workspace**, **Active Heinzels**, **Heinzel Status**, **Heinzel Picker** or **Heinzel Roster** from the
widget gallery. On the Lock Screen, add **Workspace** or **Connection Help**. In Shortcuts, **Ask Heinzel** opens a
prompt for a Heinzel of your choice. A widget always shows the age of its snapshot.

## When the Mac sleeps

The workspace is served by the Mac. A sleeping Mac serves nothing, and the app shows **Not reachable**.

- Widgets keep their last snapshot and say how old it is. Expired statuses are marked as last known.
- Meeting steps the phone already planned still ring. The phone does not know whether anyone sits at the Mac,
  so you may hear one reminder too many.
- Pushed notices wait until the Mac is awake, because hz pushes them.
- Answers and approvals need the Mac.

Keep the Mac awake and on the network while you rely on the phone. If something fails, see
[Troubleshooting](troubleshooting.md).
