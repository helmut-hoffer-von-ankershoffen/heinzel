---
status: proposed
date: 2026-11-15
implementation: partial
decision-makers: maintainer
amends: 0135, 0140
amends-0135: the managed Mac app is the Swift app, and replaces the Electron app that hz installed
amends-0140: support the Browser panel in the Apple WebKit shell
related: 0003, 0129
---

# 0147: Use a Swift shell for Apple workspaces

## Context and Problem Statement

Electron provides the desktop workspace, including native window controls, an integrated Browser panel and audio
capture. The maintainer wants that workspace on Mac, iPhone and iPad, with compact mobile chrome, paper-style
startup screens, and links that can open the app from Messages. The Mac must be able to run its own Heinzel service.
The mobile app connects to a Heinzel host selected by the user.

## Considered Options

- **One SwiftUI and WebKit app in the core repository** (chosen). Each platform uses the same web workspace and
  operations, with native code for services supplied by the operating system.
- **Electron on Mac and mobile browser access**. This provides the existing workspace on mobile, but lacks the
  mobile app's native routing, window integration and capture controls.
- **A separate Apple repository**. This would require coordinated revisions to the workspace assets, shell bridge,
  install tooling and release artifacts on either side of the same interface.

## Decision Outcome

The Swift shell lives in the same repository as the workspace it displays. macOS starts an owned foreground `hz`
process. iPhone and iPad connect to an existing private HTTPS workspace. All three use the same web application
and authenticated host operations.

- Keep the Electron title-bar layout and workspace commands on Mac. Give the mobile workspace the available display
  area with safe areas and compact controls. Use the same paper-style artwork for native startup on all three platforms.
- Reuse the Browser panel's isolation policy. Swift uses a separate WebKit guest, with its own persistent website data
  store, behind an authenticated loopback proxy that resolves public HTTPS destinations. The workspace keeps its own authenticated WebKit session.
- A shared HTTPS link names the workspace origin in its fragment. The public domain publishes the signed app's
  association file for the launch route. An explicit confirmation gates switching workspaces, and a new device pairs
  through a separate private sign-in link. The HTTPS launch page can hand the address to the registered `heinzel:`
  scheme. Builds with HTTPS links enabled share the public launch URL. See the [Apple build instructions](../../apple/README.md).
- Ask for microphone access when the workspace enables capture. Mac system audio uses a private Core Audio tap.
  The mobile shell uses the system capture picker where its SDK and device support it. The simulator does not qualify
  mobile system audio.
- The Mac app offers system audio to a workspace on another computer too, after a yes in the app's own window that names
  it; each workspace needs its own yes, which can be taken back. A workspace that refuses a sign-in, on whatever way,
  loses it, as another machine may answer there next. Capture for it ends when its window is closed, minimised or hidden
  or the screen is locked, and then starts only by a press. Its page comes from that computer, so the app decides what
  it gets; this Mac's own hz counts as one too when it is opened by its https address. It gets loudness and bass about
  15 times a second in 32 steps, and once a second the mean balance of eight octaves in 16 steps. That is at most 182
  bits a second, where the samples are 1.5 million. The spectrum moves slower than syllables and notes: the same four
  sounds within a second in another order give the same numbers. So no speech or tune can be made from them again, and
  the visualizer still has its beat and colours. hz's own code sends the numbers nowhere. A changed server could: it
  could then learn when this Mac makes sound, how loud and in which rhythm, which may give away a known song or that
  somebody is speaking, but not what is said. Only the page the app opens from its own service on this Mac reads
  samples. On iPhone and iPad, where the person picks what to share in the system's picker each time, the page still
  reads samples.
- The managed Mac application is the Swift app only (owner, 24 Dec 2026; until then `--flavor` chose, with Electron as
  the release default at first). Releases no longer build, sign or publish the Electron app for macOS; Linux keeps it.
  A Mac that has the Electron app, hz's own or a downloaded one, gets the Swift app with its next install or update, in
  the same place, by the rules of every update of an open app. The replaced app is kept until the new one ran, however
  many versions come in between, and then goes to the Trash; hz deletes none. If the new one does not start when hz
  opens it, the Electron app goes back with its record, and only a person or the next version tries again. One that
  was changed since, or is from before hz signed its apps, goes to the Trash instead. Nobody watches a start from Finder
  or the Dock; `hz app open` brings the old app back then. A Mac whose macOS is older than the Swift app needs (15) keeps
  its Electron app, which gets no more updates; hz says so once, downloads no later version only to refuse it, and brings
  the app once the Mac runs that macOS; `hz app install` tries at any time. `--flavor electron` on a Mac says that there
  is no such app any more.

### Consequences

The web workspace and host operations stay in one codebase. The Apple shell has its own packaging, OS permissions and
signed-device acceptance. Messages links also depend on the deployed domain association matching the app's signed identity.

### Confirmation

Run managed installer tests for flavor selection, verified artifacts and replacement. Verify native Browser isolation,
Mac title-bar interactions, trusted external link handoffs, native notices and the managed runtime lifecycle in the
Apple app. Compare the usable workspace area on iPhone and iPad with Safari on the same device and orientation.
Require at least the same usable area. Test a shared link from Messages on signed iPhone and iPad installations against
the deployed association, and exercise microphone and system audio on physical devices.
