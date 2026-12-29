---
status: proposed
date: 2026-12-05
implementation: partial
decision-makers: owner (act from the notification), architect (shape)
amends: 0176
amends-0176: a paired device may register an action key that signs background actions
related: 0046, 0068, 0121
---

# 0181: A paired device's action key signs background actions

## Context and Problem Statement

A push notice ([0176](0176-push-notices-through-a-heinzel-relay-end-to-end-encrypted.md)) offers Reply, Approve and
Reject, and today every one of them opens the app: the paired device token
([0046](0046-an-installable-web-app-with-paired-devices.md)) lives in the page's storage and never crosses the native
bridge, so nothing outside the page can reach hz. The owner wants to answer and approve from the notification without
the app opening. A notification action without `.foreground` runs the app in the background for about 30 seconds,
without the page. 0176 named a per-device action credential as an option and said "not now". Which credential may a
background action carry, and how little may it reach?

## Decision Drivers

- No secret travels in a push, and the relay never becomes a path into hz (0176).
- The credential is never more than the paired device it comes from, and dies with it.
- Fail closed: a check that cannot be made refuses.
- One check, the same on every action, testable without a device.

## Considered Options

- **An Ed25519 action key per workspace, registered by the paired device, signing each request** (chosen)
- **Hand the paired device token to the native app**: a bearer that reaches the whole API, stored twice, replayable
  when copied; it is what 0046 keeps inside the page.
- **A second bearer for actions, like the widget credential**: still replayable in transit and in logs; the widget's
  read-only snapshot tolerates that, a write does not.
- **Actions through the relay**: ruled out in 0176.

## Decision Outcome

Chosen option: **an Ed25519 action key per workspace, registered by the paired device, signing each request**,
because a signature proves the key without ever sending it, binds the exact request, and a key that only signs cannot
be replayed from a log.

- The app makes one Ed25519 key per workspace on the device and never exports it. The page registers its public key as
  `action_key` with the push registration (`push-register`), with `action_scopes`: `notice.reply`, `notice.decide`,
  `share.send`, each a separate switch, and `places` for the places the person named (below). hz refuses an action key unless the registration came over a paired device's
  own token (not the session token, not the CLI, and only for the web head's audience), and records that paired
  device as the key's parent. A registration without the key removes it. A key another paired device registered is
  replaced only once its parent no longer stands or the key expired.
- **The key does not depend on push.** What protects hz is that the key is registered only over a paired device's own
  token, that hz records that paired device as parent and the key dies with it, that every request is signed with a
  fresh nonce inside a five-minute window, and that the key reaches only its switched-on scopes. None of this depends
  on APNs, the relay or `push_notices`: tying the key to a push registration added no protection, it only left the
  countdown's buttons unable to answer on a Mac without a push build. hz already accepted a countdown-only key with
  `push_notices` off (below); the registration now says so too. A **key-only registration** (`push-register` with
  `device`, `name`, `platform`, `action_key` and `action_scopes`, and without `token`, `public_key`, `topic` and
  `environment`, which are given all together or not at all) is accepted from a paired device when an action's own
  flag or switch is on (the countdown: the setting `attention_countdown`), whether `push_notices` is on or off, and keeps only the
  scopes whose action is switched on by its own feature, never `notice.reply` or `notice.decide`: it asks for less
  than a push registration and widens nothing. The record has no token, so nothing is sent to the relay, no push
  goes to it, and it is not listed as a push device; a sandbox build can hold one. A key-only registration never
  takes a push device's token away, and a later full registration of the same device replaces it. The app makes the
  key and the device id with the push keychain alone (bridge action `key`) and the paired page registers it on load
  while the feature is on; with it off, hz refuses the registration and the route answers 404.
- **Named places (ADR 0264) have a scope of their own**, `place`, so that a phone with the countdown and push off can
  tell of them. It opens the action `place` alone, and no other scope opens that action. The page asks for it with
  `places: true` where the person said that the workspace is their own, and with `places: false` where not. hz gives it
  only while `home_and_work` is on and a place is named. With the first place, and when the switch changes, the open
  page registers again. The action is gone (404) as soon as the switch is off, also for an older key. When the last
  place is forgotten the app hears the empty list once more, so that it forgets too; with that answer the scope ends.
  - It is no word of `action_scopes`: the device's record keeps it in a field of its own (`places`). An older hz skips
    a field it doesn't know, but drops a device with a scope it doesn't know, and with it the push.
  - A registration without `places` comes from a page or an app from before. Its key tells of places with the scope
    `attention`, as it did, while the countdown is on.
  - An hz from before `places` answers 422. The page then registers once more without the word, so neither push nor
    the countdown is lost. The app itself sends what it sent before.
- Settings > Notifications has one switch on a registered device, "Answer from notifications on this device" (on by
  default, kept by the page on that device): off, the page registers without `notice.reply` and `notice.decide`, and
  without the key when no other scope is left.
- Signed requests go to `POST /api/_web/device-action/{name}`, outside the API's bearer middleware; a bearer neither
  helps nor hurts. An action with a flag or switch of its own (the meeting countdown, scope `attention`,
  `attention_countdown`) is switched by that one instead of `push_notices`, under the same checks; with `push_notices`
  off, a key that asks for such a scope registers with only those of its asked scopes, without asking the relay. Otherwise the route answers 404 while
  `push_notices` is off and for any name without an action; each action
  names the one scope it needs. No action reads chats, settings or lists.
  The countdown's requirements (calendar read and write, mail write) are declared with
  `health_feature="attention_countdown"`: health lists them only while the countdown is on, and a missing adapter or write
  mode is no finding, because that act is then not offered. A binding to a connector that isn't installed stays one.
- The web head tells the injected `Notifications` once how to ask its paired devices whether a parent still stands
  (`trust_paired`); until it has, no key is accepted or replaced. Per request it first asks whether the action exists
  and push is on (404 otherwise, before reading anything), then reads the request (no query, at most 16 KB, each
  `Heinzel-*` header once) and hands it over (`device_action`). A paired device store that can't be read answers 503
  and drops nothing.
- The app signs, with no bearer, the UTF-8 lines `heinzel-device-action-v1`, the push device id, the method, the exact
  path without a query, the Unix timestamp, the nonce and the body's hex SHA-256, joined by `\n`. It sends
  `Heinzel-Device`, `Heinzel-Timestamp`, `Heinzel-Nonce` (22 to 64 base64url characters) and `Heinzel-Signature`
  (base64url, no padding). The context line differs from the relay's `heinzel-push-v1`, so neither signature fits the
  other.
- hz accepts a request only when all hold: each signed header once and well formed, no query, a body of at most 16 KB,
  a timestamp within five minutes of hz's clock, the registered key verifies, the key was registered or used within 30
  days, the parent is still paired (paired no later than the key was registered, and itself not expired), the nonce is
  new for that device, and the scope is switched on. A failed signature, a replay, a stale timestamp or a lost parent
  answer 401 with one message; a scope 403 (that of places 404, at which the app stops watching); anything that cannot be checked 503.
- Nonces are kept in a private file beside the push devices until their timestamp leaves the window, read strictly: a
  missing file is empty, a damaged or unreadable one answers 503 and is never rewritten. When 400 are kept, or 100 of
  one device, a new request is refused (429), never an old nonce forgotten. Refusals are logged at most once a minute
  per reason, with a count of those held back.
- Revocation: "Stop pushing to this device" forgets the device and so its key; unpairing the parent or 30 days unused
  drops the key at its next use; a relay that reports the device gone drops it with the device.

### Consequences

- Good: Reply and Approve can act from a notification without the app opening, through one check every action shares.
- Good: the key can do less than its parent: only the switched-on scopes, only the actions registered on the route.
- Bad: a second credential per device, in the app's Keychain; a page that only holds the session token cannot register
  one, so a Mac app page must pair before it can act from a notification.
- Bad: a decision is offered only for a notice whose source registers its exact terms (`add_notice_decider`); until a
  source does, a decision notice still opens the review.

### Confirmation

Unit tests refuse a wrong signature, a signature over another path or body, the relay's signature, a replay (also
across a new check), a wrong scope, an unpaired or re-paired parent, an expired key, a stale or future timestamp,
malformed or repeated headers, a full or damaged nonce store, one device's full share, and another paired device
taking a key; an integration test registers a key through the web head with a
paired device's token, refuses it with the session token, and shows the key dies with unpairing. A shared fixture in
`apple/tests/fixtures/device-action-signed.json` holds the exact canonical form and a signature the Swift side must
verify. The actions' own tests refuse a second use of a grant, another device's or an expired grant, a reply over
4,000 characters, Approve with over-long terms (Reject still allowed) and stale terms, and show the other devices'
notice cleared after an action.

## More Information

Related: [0068](0068-human-approval-proofs-and-head-parity.md) (a credential is never a human decision: an approval
from a notification goes through the human approval path) and
[0121](0121-confirm-each-captured-write-before-one-attempt.md) (decide re-observes the captured write). Dark behind
`push_notices` with the rest of 0176. The actions `reply` and `decide`, their grants and the `direct` rule are
specified in 0176's Actions section, which this record amends.

- Amendment (0.9.73), owner decision: the web app and the native apps do the same things. A signed-in web session
  may therefore send the meeting countdown's actions (late, decline, extend, ended, gonext, mute, skip, and approving a
  drafted message such as "running late") that otherwise need a paired device's signature. The path is a web-head
  operation, `org attention-web-act` (`POST /api/org/attention-web-act`, private, not for agents, not on the MCP or
  public REST heads), so the web head's own bearer authentication and its origin and host checks stand in front of it,
  as for every other write of the web head; an anonymous request and one from another origin are refused. It runs the
  same serving code as the signed route, so the draft and its text, the revision and draft checks (a stale or replayed
  action is a 409), the single use of an approved draft and the calendar and mail write requirements behave
  identically. The signed route, its key, scopes, nonce store and five-minute window are untouched. The act is told
  apart in the record: the history line of an object it finished carries `"via": "web"`, a signed device's `"device"`.
  The security trade is the owner's: a web session token, which already reaches the whole private API of its web head,
  now also reaches these acts, where before only a key that never leaves a paired device's keychain did.
- Amendment (0.9.99): a phone signed in only through iCloud holds the shared device token and nothing else: it never
  paired, so it has no widget credential and no action key, and it got no countdown without a word. It now reads
  `GET /api/_web/attention` with that token and answers through `attention-web-act`, as its page does. No right is new:
  a paired device's token reads and writes the whole private API already, and it ends with the device. The signed route
  is untouched, and a web session token still reads nothing there. When the sign-in is gone (signed out, removed here,
  or refused by hz) the phone ends the card, its planned and shown reminders and the kept copy at once.
- Amendment (0.9.99): a device that signs out of a workspace drops its push identity at once, so it can open no push of
  it any more, and asks hz with the action `push-off` to forget its address and key. It needs no scope, since it only
  takes away what the asking device has, and works while push is off. The app keeps the key for this one request until hz
  answered, at most 30 days, so a sign-out without a network is told later. Signing in again registers a new device. A
  phone with the iCloud sign-in alone has no key and calls `push-unregister` with that sign-in.
- Amendment (0.9.99), owner decision: hz serves the row of acts itself (`choices`: order, filled button, what is behind
  More) with the countdown and the meeting cards, so no client decides which button is shown. New acts under the same
  checks: `onmyway` for every next meeting (one click, tells nobody), `arrived`, `back`, `tell` (a draft first), and
  `accept` and `tentative`, which answer the invitation at once through `calendar.respond`: the person's own click on
  the button that says so is the confirmation ADR 0059 asks for. `join` and `onmyway` may carry `accept` only where the
  row offered them so. `can` stays for apps from before the row. The web head's private `calendar-answer` answers one
  invitation from a card or an event's details in the same way, a decline only once the person confirmed what the
  organiser gets; no agent reaches it. New facts are kept beside `attention.json`, in a file of their own, so going
  back to an older hz leaves it a file it can read. The calendar is the truth, by the table below.
  Whatever way it is given, one answer is on its way at a time, the same one again writes nothing only when a fresh
  read says it, one that failed can be sent again at once, and once the calendar took it nothing after it is reported
  as a failure. What was promised to a next meeting (On my way, joined) ends
  with that meeting: another one is counted down to as always. After an act hz wakes the iPhones
  with an empty background push, so steps they scheduled themselves stop.

**What a click is worth against the calendar**

A click makes hz announce (Accept, Maybe, and Join or On my way with the invitation accepted) or makes it quiet
(Decline, and the silence of On my way and Join for exactly that meeting). Both hold until a **fresh** read contradicts
them: one of that meeting's own calendar, begun after the click, not kept and not partial. A doubt ends only the quiet
kind, and on the loud side: the calendar did not confirm the write, it still says the old after 2 minutes, or the
meeting moved by more than 15 minutes. An answer given where the calendar's own word was not known (days ahead, or while
it failed) waits only for one that is not answered yet: any other word in a fresh read is a later answer and counts.

Each calendar's last good read of the next 24 hours is kept beside the countdown's state (`attention-calendars.json`,
readable by the owner only) and replaced by each good read. It holds titles, times, places, video links and the
person's own answer; of the others only how many they are and, while an invitation is unanswered, the name of who asks,
which the countdown shows. No address, notes or guest names.

It is used and kept for 12 hours, and deleted at once when no calendar
is connected, its connector is signed out, a calendar is switched off, or the countdown and the calendar reminders are
off; a damaged entry counts as nothing kept.

A failing calendar is judged from it for those 12 hours, also across a restart, so its meetings are
still said at their start and end, with "as of 09:40" in the line and in the push. What was kept is never evidence, and
an answer a healthy calendar gives now is never overruled by a copy a failing one held. While a calendar can't be read,
the answer says since when (`unread`), and a screen with nothing to show says so instead of looking free. Only when no
calendar was ever read is there no answer (503).

Each cell says what happens 1 minute after the click, 5 minutes after it, at the start and at the end of the meeting.
The click comes 9 minutes before a meeting of 20 minutes. A click that answers nothing (Join and On my way to an accepted
meeting, a refused Decline) leaves the answer to whatever read there is. A Decline by a read older than 2 minutes is
such a refused one: the person is asked to try again (ADR 0191).
`tests/integration/meeting_sequences_test.py` runs every cell of this table.

| Click | Calendar says it | Calendar still says the old | Calendar says something else | Calendar fails | Calendar fails for over 1 h | Calendar fails, hz restarted | Calendar fails for over 1 h, hz restarted | Calendar says it, another one fails | Calendar says it, another one fails for over 1 h, hz restarted | Calendar moved the meeting 20 min | Calendar read before the click |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Accept | loud loud loud loud | loud loud loud loud | quiet quiet quiet quiet | loud loud loud loud | loud loud loud loud | loud loud loud loud | loud loud loud loud | loud loud loud loud | loud loud loud loud | quiet quiet loud loud | loud loud loud loud |
| Maybe | soft soft soft quiet | soft soft soft quiet | quiet quiet quiet quiet | soft soft soft quiet | soft soft soft quiet | soft soft soft quiet | soft soft soft quiet | soft soft soft quiet | soft soft soft quiet | quiet quiet soft quiet | soft soft soft quiet |
| Join and accept | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet quiet quiet | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet loud loud | quiet quiet quiet loud |
| On my way and accept | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet quiet quiet | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet loud loud | quiet quiet quiet loud |
| Join | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet quiet quiet | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet loud loud | quiet quiet quiet quiet |
| On my way | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet quiet quiet | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet quiet loud | quiet quiet loud loud | quiet quiet quiet quiet |
| Decline | quiet quiet quiet quiet | quiet loud loud loud | soft soft soft quiet | quiet quiet quiet quiet | loud loud loud loud | quiet quiet quiet quiet | loud loud loud loud | quiet quiet quiet quiet | quiet quiet quiet quiet | quiet quiet loud loud | quiet quiet quiet quiet |
| Decline, refused by the calendar | loud loud loud loud | loud loud loud loud | soft soft soft quiet | loud loud loud loud | loud loud loud loud | loud loud loud loud | loud loud loud loud | loud loud loud loud | loud loud loud loud | quiet quiet loud loud | soft soft soft quiet |
