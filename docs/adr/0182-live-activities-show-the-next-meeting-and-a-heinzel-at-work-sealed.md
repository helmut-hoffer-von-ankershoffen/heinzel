---
status: proposed
date: 2026-12-05
implementation: partial
decision-makers: owner (the two activities, without opening the app), architect (shape)
related: 0115, 0126, 0170, 0176
---

# 0182: Live Activities show the next meeting and a Heinzel at work, sealed, started by hz through the relay

## Context and Problem Statement

The owner wants the countdown to the next meeting and a Heinzel working on a task on the Lock Screen and in the Dynamic
Island, without opening the app. The system decodes a Live Activity's `content-state`, and no notification service
extension runs for it, so the push path of
[0176](0176-push-notices-through-a-heinzel-relay-end-to-end-encrypted.md) does not apply: whatever is in the state, the
attributes and the alert is readable by the relay and Apple unless we seal it. The sandbox also refuses the Keychain
while an activity renders ([Apple forum thread](https://developer.apple.com/forums/thread/857673)). Apple's
[push documentation](https://developer.apple.com/documentation/activitykit/starting-and-updating-live-activities-with-activitykit-push-notifications)
describes starting and updating one through APNs.

## Decision Drivers

- 0176's promise: neither the relay nor Apple reads content.
- Both activities start and update with the app closed.
- Something useful works before the relay is deployed.
- Merge dark ([0115](0115-merge-unfinished-work-dark-behind-named-feature-flags.md)).

## Considered Options

- **Sealed state, opened by the widget extension with a display key in the app group** (chosen)
- **Plain state through the relay**: breaks 0176.
- **The display key in the Keychain**: refused while the activity renders.
- **Text only in the sealed start, written to the group store by the woken app; updates carry phase and times**: the
  fallback if a device refuses the file read too.
- **Local starts only**: nothing begins while the app is closed on iOS 18 to 25.

## Decision Outcome

Chosen option: **sealed state opened by the widget extension with a display key in the app group**, because it keeps
0176's promise and needs no new entitlement, App ID or profile.

- Two attribute types, `MeetingActivity` and `WorkActivity`. Attributes are exactly `{id, scope}`, both opaque.
- `scope` is 32 random bytes in hex, made once per workspace with the display key. It is not the widgets' scope, a plain
  digest of the workspace address that the relay or Apple could guess. The device alone maps it back.
- `content-state` is exactly `{e, k}`. `e` is base64url of a ChaCha20-Poly1305 box (nonce, ciphertext, tag) over JSON,
  at most 3,000 characters, with `heinzel-live-v1`, the kind, the scope and the activity id (zero-byte separated) as
  authenticated data. `k` is the first 12 bytes of SHA-256 over `heinzel-live-hint`, a zero byte and the key.
- The app makes one key per workspace, stores it with the widgets' scope in a file in the app group (protected until
  first unlock, excluded from backup) and registers key and `scope` with hz over the paired connection.
- A view that cannot open the state shows a generic line ("Meeting soon", "Heinzel at work"), never the blob.
- The relay starts with a fixed alert named by `LIVE_MEETING_ALERT` or `LIVE_WORK_ALERT`, which the app ships. The
  relay and Apple see the type, timing, `stale-date`, `dismissal-date`, the key hint and the two opaque attributes.
- Meeting: starts 10 minutes ahead, `stale-date` is the start (the view then reads "Now"), ends 5 minutes after.
  The meeting countdown the app starts itself is gone 2 minutes after its target (30 seconds after an answer), with the
  app closed too: the app ends it as it starts it, with that dismissal date, which is the only one the system keeps
  without the app or a push. The system then draws it once, so its line names the time ("Time is up at 14:30.") and
  never the minutes left, and the Dynamic Island does not show it.
  Work: starts after 20 seconds of a running turn, updates on a phase change at most every 15 seconds, ends 15 minutes
  after "Done" or "Waiting for you". At most one of each per device; several working Heinzels share one.
- hz decides and starts through the relay (push-to-start; the woken app registers the update token with a signed
  device request). Locally, the app schedules the next meeting (iOS 26) and starts work it sends itself; hz then skips
  the remote start for the same id.
- A tap opens the chat through the widgets' native chat route, otherwise the workspace. Join carries only the activity
  id; the app takes the address, https only, from the sealed state.
- Dark behind the feature `live_activities`. On a Mac, macOS 26 shows the iPhone's activities itself; native Mac
  ActivityKit is not used.

### Consequences

- Good: titles, places, names and results stay on the person's devices.
- Bad: a second key per workspace, on disk rather than in the Keychain. It opens only what an activity shows.
- Bad: the relay and Apple learn that a meeting is near or a Heinzel works, and when.
- Bad: a locally scheduled countdown cannot be ended without the app or a push; it reads "Now" until dismissed or the
  system removes it. The meeting countdown avoids this at the price of the Dynamic Island; a push that ends it on time
  would allow both.
- Open: whether a locked device lets the extension read the file while rendering is unproven.

### Confirmation

The Swift probe (`tests/integration/apple_live_activities_test.py`) fails when a state sealed by Python does not open,
another key, activity or workspace opens it, the state has other keys, the activity scope is the widgets' scope, or the
generic and "Now" words change. The relay's refusal of other state keys and attributes is its own test suite's.

## More Information

Built so far: the attributes, sealing, display key file, Lock Screen and Dynamic Island views, tap routes, alert
strings and Debug launch arguments that show examples. Not built: the local start, push-to-start, the key and
token registration, hz's rules and sealing, the settings switches and the Mac menu bar countdown. The relay request is
recorded in the amendment of 0176 that comes with it.
