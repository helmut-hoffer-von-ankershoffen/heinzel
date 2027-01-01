---
status: proposed
date: 2026-11-28
implementation: partial
decision-makers: owner (transport, content, events, actions), architect (shape)
amends: 0043
amends-0043: notices may also reach the person's iPhone, iPad and Mac as end-to-end encrypted pushes
amended-by: 0181
related: 0027, 0046, 0068, 0115, 0120, 0160, 0170
---

# 0176: Notices also reach your Apple devices as pushes, end-to-end encrypted, through a Heinzel relay

## Context and Problem Statement

A notice pops up only where hz runs: in an open web app, or through the daemon's native notifier
([0043](0043-desktop-notifications-one-policy-shown-once.md)). The iPhone and iPad apps show a notice only while they
are open ("keep Heinzel active to receive new notices"). Apple delivers to a closed app only through the Apple Push
Notification service (APNs), and APNs takes a request only from a holder of the app's APNs auth key. Each hz install
can't hold that key: it is one secret per app, and every install would carry it. How does a notice reach a closed app
without the key on every install, and without anyone but the person reading it?

## Decision Drivers

- The owner's decisions: a small Heinzel relay holds the APNs key; full text, end-to-end encrypted, the
  relay and Apple see only ciphertext and a device token; every kind of notice is also pushed, each switchable, on by
  default, shown once across devices; approve, reject and inline reply from the notification, sent back over the
  existing authenticated app connection, never through the relay.
- Nothing is sent home ([0027](0027-nothing-is-sent-home.md)): the relay is an opt-in extra place, like chat
  ([0160](0160-chat-is-an-extra-place-for-notices-and-questions.md)), and learns nothing it could sell or leak.
- Merge dark ([0115](0115-merge-unfinished-work-dark-behind-named-feature-flags.md)) until the relay is deployed and
  the APNs key exists.

## Considered Options

- **A Heinzel push relay with per-device HPKE encryption; actions through the app** (chosen)
- **The APNs key in every install**: one leaked install leaks the key for every person's devices.
- **Web Push (VAPID)**: rejected in 0043; and iOS shows Web Push only for a home-screen web app, not the native app.
- **A third-party push service**: a vendor that sees device tokens and timing of every person, with its own account.
- **Actions through the relay**: the relay would become a path into hz; the owner ruled it out.
- **Actions from the background with a new per-device action credential**: a second credential next to the paired
  device token ([0046](0046-an-installable-web-app-with-paired-devices.md)), stored by the app outside the page; not now.

## Decision Outcome

Chosen option: **a Heinzel push relay with per-device HPKE encryption; actions through the app**, because only the
relay holds the APNs key, only the person's devices can read a notice, and nothing new can act on hz.

**Threat model.** Adversaries: the relay's operator or a breach of it, Apple, the network, another hz install, and a
lost locked device. The relay and Apple see the device token, the install id, the ciphertext's size and the time; never
a title, body, kind, route or notice id.

Another install can't push to a device it didn't register (routes belong to
the install that made them). A forged relay request fails its signature; a replayed one fails its time window or, inside
it, the relay's memory of signatures already seen (every hz request carries a fresh nonce); a stale or replayed notice
is dropped by the device by the time sealed inside it.

A lost locked
device shows notices on its lock screen as iOS's own settings allow, but can't approve, reject or reply without unlock
(Face ID / passcode). Accepted risk: another install that learns a device's APNs token can register it under its
own route and push to it; the device can't open such a push and shows only the placeholder.

The relay does not refuse
a token another install holds, since that would let an attacker who registers a victim's token first block the
device's own install. iOS shows that placeholder: an extension can't suppress an alert without the
notification-filtering entitlement, which the app doesn't have. Out of scope: a compromised hz install or unlocked device (it can read everything anyway), and
traffic analysis by timing.

**Key exchange.** The app generates a random device id and an X25519 key pair per workspace (hz install) in the
Keychain (shared with its notification service extension only, never synced), so a notice opens only with the key of
the install that sent it and its actions go back to that workspace only. Over the paired connection (the page's device
token, the registration in the JSON body), it registers with that install: device id, name, platform, APNs token, APNs
environment, bundle id and the public key.

Each push names the key that opens it by an opaque digest of the public key.
HPKE base mode does not authenticate the sender: anyone holding a device's public key could seal a notice it shows.
Only the registering install holds it (the relay never sees it), which is accepted; auth mode with a per-install key is
the way to close it if that changes.

hz keeps the
devices in `state_dir/notify/push/` (0700/0600) and never shows a token or key in a listing. hz encrypts each push per
device with HPKE ([RFC 9180](https://www.rfc-editor.org/rfc/rfc9180)) base mode, DHKEM(X25519, HKDF-SHA256),
HKDF-SHA256, ChaCha20-Poly1305, `info` = `heinzel-push-v1` and the device id. Python uses `cryptography`'s HPKE,
the apps CryptoKit's `HPKE` (`Curve25519_SHA256_ChachaPoly`); a fixture made by one is opened by the other in tests.

**The payload**, before encryption, is JSON, at most 2,600 bytes (sealed and in base64url it stays under APNs' 4 KB):
`v`, `type` (`notice` or `clear`), `at` (Unix seconds; the device drops a payload older than 12 hours or more than five
minutes ahead), and for a notice
its id, title, body (cut to fit), the Heinzel's name, route, kind and the actions offered; for `clear` the ids seen.

**Relay API** (`https://push.heinzel.team/v1`, in `relay/push/`): one implementation. The supported deployment is a
Cloudflare Worker on the custom domain `push.heinzel.team` (no `workers.dev` address, no request logs). Cloudflare
documents Worker subrequests over HTTP/1.1 and APNs takes HTTP/2 only, so this record first ruled the Worker out; a
throwaway Worker then reached APNs, 4 of 4 requests answered `403 InvalidProviderToken`, APNs'
own refusal of a test token.

The Worker keeps all its state in one SQLite-backed Durable Object, whose storage calls are synchronous,
so limits and the replay check are exact; KV, eventually consistent, is not used. It fits the Workers Free plan, which
offers only SQLite-backed Durable Objects. A small container with Node's HTTP/2 client, counters in memory, is the
fallback.

Every request but enrolment is
signed by the install: Ed25519 over method, path, timestamp and the body's SHA-256, within five minutes, in canonical
base64url only (the last character's unused bits must be zero, so a signature has one spelling), each signature
accepted once (remembered for ten minutes; a replay answers 409), at most 120 signed requests a minute per install
before anything is remembered for them, its key registered once (`POST /v1/installs` with the
public key, signed by it; the install id is a digest of the key). The relay never throws: anything unexpected, an APNs
transport error included, answers 500 or 502 without detail.

- `PUT /v1/routes/{route}` `{token, environment, topic}`: registers or rotates a device's token. The route id is
  random, made by hz; the relay keeps only route → install, token, environment and topic. At most 20 routes per
  install (409 beyond), 60 route writes an hour per install; a route expires after 60 days and an install key after
  90 unless registered again (the apps register on every launch).
- **Release signing.** A Developer ID (release) Mac build must be signed and authorized for the `production` push
  environment, and only an Apple Development-signed local build for `development`; the Mac release checks refuse
  anything else, as the iOS archive check requires `production`.
- **Production only, one topic.** The APNs key is Production-only and topic-specific to the app's bundle id
  (`team.heinzel.apple`, the Worker's `APNS_TOPIC`): the relay refuses a `sandbox` route or another topic, and hz
  already refuses a sandbox registration with that reason. TestFlight and App Store builds receive pushes; Debug and
  development builds use the APNs sandbox and can't, until a separate sandbox key is added.
- `DELETE /v1/routes/{route}`: unregisters it.
- `POST /v1/push` `{route, ciphertext, collapse, hint, kind}`: `alert` sends `mutable-content` with a fixed placeholder
  ("New notice") that the extension replaces; `background` wakes the app (a Mac's notice, or a clear on any device). `collapse` is a keyed digest of the
  notice id, the same for every device, so a later push replaces an earlier one.
- Rate limits: 20 enrolments an hour per address (behind a trusted proxy, the right-most forwarded address), 300
  pushes an hour and 3,000 a day per install, 60 an hour per route; answers 429 with `Retry-After`. Bodies over 4 KB
  are refused, the stream cancelled at the first byte too many. An IPv6 address counts by its /64. The Worker keeps
  counters, seen signatures and routing in its Durable Object's SQLite; the container keeps counters and seen
  signatures in memory, routing in one 0600 file.
- APNs `410 Unregistered` or `BadDeviceToken` deletes the route and answers `410`: hz then drops the device.
- The relay stores no payload, keeps no request logs (observability off, no `console` in its sources) and holds the
  APNs key, its key id and team id as Worker secrets; none of them is in the repository.

**The relay is off until switched on.** `[system.notify] push` (user scope, Settings > Notifications > Push to your
devices, default off) is the one switch for access to the relay, for new and existing installs alike; the preview
feature gates it while dark. Off, hz does not enrol, register a route or push. A device may still register with hz over
the paired connection, so its action key ([0181](0181-a-paired-devices-action-key-signs-background-actions.md)) works;
it is kept on this machine only. Switched on, hz registers the routes of the devices it holds, without the apps
registering again.

Switched off, hz removes the routes it registered (the only requests sent while off), retrying until
the relay confirms; this includes routes registered before the switch existed. Both happen when Settings next reads the
push status or at the daemon's next tick. The install's enrolment is not withdrawn: the relay has no request for that,
and an unused install key expires after 90 days.

**First registration.** With push enabled on the workspace, the paired app registers on opening a confirmed personal
workspace if Apple already allows notifications. The app recognizes its local Mac, a workspace in its iCloud
directory or one previously identified as the person's own. For a direct link to another Mac without that ownership
information, the person can choose “Push to this device” in Settings. A fresh registration uses the same action scopes as the app's
key-only registration. The app remembers a local stop across restarts and sign-ins. Before restoring delivery after
sign-out it checks that the previous device ID has left the workspace's active list and its removal list. Older
installs kept no record of a completed stop, so known inactive workspaces on upgrade retain manual setup. This includes a signed-out workspace whose old device ID was discarded.

**Token rotation and unregister.** While a workspace is on, its page registers this device again on every load and
whenever the app reports a new APNs token; the same device id updates its route. "Stop pushing to this device" (or
removing this device's row) forgets the workspace's key in the app and unregisters the device at hz, which deletes its
route at the relay; a `410` drops it too. After a reinstall (the Keychain outlives the app, its storage does not) the
app forgets every key and makes new ones.

**Removal sticks.** A device removed from the list (Settings or `push-unregister`) is remembered by its device id, and
its registrations are refused, action key included, until the person chooses Allow again (`push-allow`). A device
switching itself off sends `own`, because its app forgets that id, so it is not listed. The block follows the app's
device id, not the hardware: switching push off and on again on the device, or reinstalling, makes a new id. It is not
revocation; unpairing the device is.

**Unpairing ends its pushes.** A registration records the paired device that sent it (`parent`), and the page always
registers with its device token when it has one. Every process asks the store of paired devices before it seals
anything (`services/core/_paired_devices.py`), so a device whose parent is gone gets no notice, clear, countdown step
or wake-up, from the web head or the daemon. The registration is then forgotten here and its route removed at the relay,
asked again with every later push until the relay did. When the store can't be read nothing is sent and nothing
forgotten. A pairing that went unused for 30 days gets nothing either; its registration goes with its record, and a
notice says so.

A registration made by an older hz names no parent. It keeps working and learns its parent the next time the app opens
on the device; Settings shows which have none, and `hz ui serve --revoke` names them. Only when the last paired device
is removed do they end as well. The field is the one 0181 added, so an older hz reads it.

**Which notices, when, shown once.** Everything that pops up today is also pushed under the same policy (kinds, quiet
mode, working hours, rate limit); `[system.notify] push` switches the relay and pushing on (off by default) and
`push_<kind>` each kind (on by default). A notice is pushed when it is due, unless a head watches (the open web app
shows it) or it was already shown. When the web app shows or acknowledges it, hz sends `clear` to every device it went to, which
removes it from Notification Center. The Mac app takes the same pushes and posts them itself; it is the app, not the
daemon's notifier, so a person with both sees the daemon's pop-up only when push is off.

What the computer itself popped up less than five minutes ago is still pushed to the iPhone and iPad, however long ago
it became due: a notice held for the night is popped up first, and so is one whose time passed while the computer slept.
A push the relay did not take is tried again every five minutes, for an hour, unless the notice was read in an app.

A notice comes where its person wants it, on the phone, here, or both (`where`); without a word hz decides, as before.
"On my phone" is pushed also while hz is open on the computer, and is not shown there too. It is left to the phone only
when a push has gone or can go now; when no phone is registered, its kind is not pushed, or the relay did not take the
push, it comes here, so that none is lost.

What was ordered for the phone goes there up to twelve hours late, as late as
it would come here. "Both" means both: an open page that showed it neither stops the push nor takes it off the phone.
When hz ends before the relay answered, an ordered notice counts as not taken after two minutes: twice is better than never.

**Actions.** A notice in a Heinzel chat offers Reply (inline text); a notice that offers a decision offers Approve and
Reject. Each action requires unlock (`authenticationRequired`) and opens the app (`foreground`), which hands it to the
page: Reply sends the text into that chat at once, as `compose` does
([0170](0170-native-actions-and-chat-links-contract-v1.md)); Approve and Reject open the notice's review, where the
existing approval path decides. Nothing acts through the relay or from a locked device.

**Amended by [0181](0181-a-paired-devices-action-key-signs-background-actions.md): actions from the background.** A
device whose action key has the scope acts without opening the app, signing `POST /api/_web/device-action/reply` or
`/decide`. Its own sealed copy of the notice carries a one-use `grant` (32 base64url characters), bound at hz to that
device, the notice, the actions it allows, the digest of the terms shown, and 12 hours; the grant is kept hashed and is
useless without the device's key. A device without the key or scope gets the notice as before.

- Reply (`{grant, text, id}`): the text goes into the notice's chat as the composer sends it (at most 4,000
  characters, else `invalid` and nothing is sent; `id` is the request id, and a retry with the same id and text is the
  same message). Acceptance is the answer; the turn runs after it.
- Decide (`{grant, decision, digest}`): offered only when the notice's source can show exact terms. The payload carries
  `digest` and `direct`, and the complete `terms` only when they fit in 1,400 bytes; terms are never cut. **The
  `direct` rule** (owner): Approve acts from the notification, after device unlock, only with a `direct`
  grant; otherwise it opens the review. Reject is always allowed. hz reads the terms again before acting: a digest other
  than the one granted and sent answers `refused` (409) and nothing is decided; the decision goes through the source's
  own human approval path with the actor "paired device NAME, from a notification".
- The first use spends the grant and every other grant of that notice; on success hz sends `clear` to the other
  devices it went to. A spent, expired, unknown or another device's grant, or Approve with a grant that isn't `direct`,
  answers `refused` (403). A grant store that can't be read refuses and is never rewritten, and pushes then go without
  grants.

**Dark.** Behind the feature `push_notices`: off, hz registers no device, sends nothing, and Settings shows nothing.

### Consequences

- Good: notices reach a closed iPhone, iPad or Mac app, readable only there.
- Good: the relay is small, stateless but for routing, and holds the only APNs key.
- Bad: a new service the project must run, pay for and keep up; until then the feature stays dark.
- Bad: a new direct dependency (`cryptography`, already installed through `mcp`); the relay learns when notices happen.
- Bad: Debug and development builds can't receive pushes while the only APNs key is Production-only.
- Bad: Approve opens the review rather than deciding from the banner unless the notice shows the complete exact terms
  (the `direct` rule, amended by 0181): the review's exact terms are the trusted boundary
  ([0068](0068-human-approval-proofs-and-head-parity.md), [0120](0120-channels-carry-notices-and-approval-claims.md)),
  and a decision without them would bypass it. Approving from a notification is still weaker than the in-app review,
  bounded by the `direct` rule, the digest and the one-use grant.
- Bad: iOS throttles background pushes, so `clear` is best effort.

### Confirmation

Unit tests of the sender fail when anything is sent to the relay while push is off (other than removing routes), a payload leaves hz unencrypted, a switched-off kind or a watched notice is pushed,
a shown notice sends no `clear`, or a `410` keeps the device; a Python-made fixture must open in the Swift decryption
test. The relay's Node test suite fails when an unsigned, stale or foreign request, a sandbox route or another topic is
accepted, a limit is not enforced, or a body is logged or stored.

## More Information

Built in 0.9.59, dark behind `push_notices`: this record, the relay (tested, not deployed, as a container and a
Worker), hz's devices, sender, settings and per-kind switches, the web settings, the iOS notification service extension
embedded in the app, the push entitlements and the `remote-notification` background mode (the release check requires
them), the Mac app's own handling and its push entitlement on the profile-signed path (both Mac verifiers require it),
the categories and the hand-over of actions, and `scripts/apple_push_profiles.py`, which registers the extension's App
ID, enables Push and makes the App Store profiles. A device belongs to the workspace that registered it last. The
Production APNs key exists outside the repository.

Still to do by the owner: run `scripts/apple_push_profiles.py` and then `scripts/apple_devid_profiles.py`, store the
new secret `HEINZEL_IOS_NOTIFICATIONS_PROFILE_B64` (and the refreshed app profiles) next to those of ADR 0172, deploy
the relay with its secrets, and switch `push_notices` on. The app declares no non-exempt encryption today; whether
HPKE through CryptoKit changes that answer is the owner's export-compliance call.

The meeting countdown (setting `attention_countdown`) also uses this path, for iPhones and iPads only: the reminders
task pushes the step that is due, sealed like a notice and never stored as one, once per object, step and time, at
most 20 an hour, under one opaque collapse id per countdown. It follows the same switches plus `push_calendar` and
quiet mode. A collapse id cannot replace the phone's own scheduled notification without naming the step to the relay,
and would ring again if it did. Instead the app and the notification extension claim each step in the shared Keychain
(an atomic add); a push whose step is claimed, or that cannot tell, is shown silently.

A device's widgets may have a second route, of the topic `team.heinzel.apple.push-type.widgets` (iOS and iPadOS 26).
The relay can ask that route to look again. This push is no notice and carries no ciphertext: its body is the same for
everybody, so Apple and the relay learn when something on a device's widgets changed, and nothing else. It has limits
of its own, below those of the notices.

The relay takes it (`WIDGET_PUSHES = "1"`) and hz sends it while widgets are switched on and notices are pushed. Two
things are still missing before a device gets one: the APNs key must serve that topic, and no app registers such a route
yet, since the widget needs the push entitlement, which the release check refuses today.
