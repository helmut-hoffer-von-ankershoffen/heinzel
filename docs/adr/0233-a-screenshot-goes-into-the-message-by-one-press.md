---
status: proposed
date: 2026-12-26
implementation: built
decision-makers: owner (behaviour), architect (shape)
related: 0183, 0214
---

# 0233: A screenshot goes into the message by one press

## Context and Problem Statement

What a person wants to ask about often stands on their screen. Until now they took a screenshot with the system's keys,
looked for its file and added it. How does one press in the chat get a part of the screen into the message, with the
fewest questions by the system, and without a picture of the screen lying around anywhere?

## Decision Drivers

- Dragging over an area and clicking a window must both work. Escape gives up.
- The picture waits beside the message and is sent only with it (ADR 0214).
- The fewest questions by the system, and never a dead end when it says no.
- A picture of a screen shows more than one thinks. It exists in the message and nowhere else.

## Considered Options

On a Mac:

- **The system's own `screencapture -i`, started by the app** (chosen): area, window and Escape as everybody knows them,
  on every macOS the app runs on. It needs the app's right "Screen & System Audio Recording".
- **ScreenCaptureKit with the system's picker** (chosen where that right is missing): it needs no right, for the choice
  is the permission. It offers windows, apps and screens, but no area.
- **`getDisplayMedia` in the app's web view**: no area either, and WebKit refuses it on a Mac unless the app answers a
  private call.

## Decision Outcome

1. **"Screenshot" is the first line of the plus**, with a key of its own: Shift-Command-S, or Ctrl-Shift-S.
   In Firefox that is the browser's own key for a screenshot; in a chat it is ours. The picture
   takes the way of an added photo; there is no second way for uploads.
2. **Only a press of the person takes one.** The app checks for real input a moment ago before it starts, as for sharing.
3. **macOS is asked at the first press, never at start.** Without the right the chat offers "Choose a window" through the
   system's picker and says in one line how to allow areas.
4. **The picture lies on the disk only until it is read.** `screencapture` writes to a file (macOS
   replaces a pipe in its place by a file, tried with a made-up picture), so it gets a new folder in
   the app's own temporary directory that this user alone can read. The folder goes as soon as the file is read, after
   a failure too, and at the next start. It never goes through the clipboard, which holds something of the person's.
5. **A browser on a computer opens its own chooser**, takes one frame and ends the sharing.
6. **On an iPhone and iPad no app takes a picture of another one.** The app opens Apple's picker with screenshots only.
   It runs outside the app, which sees the one that was tapped and needs no access to the photo library.
7. **Where none of this is possible the line isn't there**: a browser on a phone, a page without a safe address, the
   Electron app, an older Mac app, and an AI that takes no pictures.

### Consequences

- Good, because one press and one drag are enough, and the page never sees more of the screen than was chosen.
- Bad, because the right for areas covers the whole screen and has to be given once in System Settings; then the app
  has to be opened again.
- Bad, because `screencapture` doesn't say why it ended without a picture: a refusal at that moment looks like Escape.
- Not verified: since macOS 15 the system asks again about once a month for apps that go past its picker. Whether that
  also happens for `screencapture` started by an app is written nowhere we found.

Left for later:

- A key that works while another app is in front.
- "Share" on a screenshot. ADR 0183 refuses pictures: it needs a signed upload with a body above 16 KB, a place in the
  outbox for files, and a way from the inbox to the things of ADR 0214.
- The Electron app for Linux.

### Confirmation

`tests/integration/apple_screenshot_test.py` and `web/src/chat/add/screenshot.test.tsx`.

## More Information

`apple/App/Screenshot.swift` takes it, `web/src/chat/add/screenshot.ts` asks for it. Tests use a script in the place of
`screencapture` and made-up pictures. Read on 26 December 2026:
[SCContentSharingPicker](https://developer.apple.com/documentation/screencapturekit/sccontentsharingpicker),
[control access to the screen](https://support.apple.com/guide/mac-help/mchld6aa7d23/mac),
[WebKit's UIDelegate](https://github.com/WebKit/WebKit/blob/main/Source/WebKit/UIProcess/Cocoa/UIDelegate.mm),
[the monthly question](https://www.macrumors.com/2024/08/15/macos-sequoia-screen-recording-app-permissions/).
