---
status: proposed
date: 2026-12-25
implementation: partial
decision-makers: owner (behaviour), security review (shape)
amends: 0202
amends-0202: a key kept on one Mac may be offered to the person's other Macs, each of which takes it with a press
related: 0030, 0094, 0176, 0189
---

# 0212: One AI key on all of a person's Macs

## Context and Problem Statement

A person types an AI's key once and hz keeps it in that Mac's keychain
([ADR 0202](0202-a-heinzel-works-through-any-ai-that-can-run-it.md)). With three Macs that is three times, and a key that
is replaced or taken back has to be found on each. How does the key reach the other Macs by a press, without lying
anywhere a page, a file, a log or another program finds it?

## Decision Drivers

- One press on each Mac, and none that a page or another Mac can make for the person.
- The key in no answer, address, argument, setting, log or crash report.
- After taking a key back, the person sees which Macs still have it.
- No Mac takes a key at limits it doesn't show.

## Considered Options

- **iCloud Keychain, through the signed Mac app** (chosen).
- **hz writes to iCloud Keychain itself**: macOS refuses it to a program without a signed entitlement, which Python has not.
- **Over the private network, from hz to hz**: the key would go through a port, and both Macs must be awake together.
- **A file in iCloud Drive**: a key in a file, which every program of the person reads.

## Decision Outcome

Chosen option: **iCloud Keychain, through the signed Mac app**. The app alone holds the entitlement for the group
`team.heinzel.ai-key`. The iPhone app, the extensions and hz are not in it.

1. **The switch.** "Use it on my other Macs too" is in the dialog that takes the key, and off at first. A key being typed
   is shared when hz has kept it. For a key kept earlier the app asks macOS for that one keychain entry. macOS then asks
   for the login password, because hz wrote the entry. A line above the press says so, and a no changes nothing.
2. **The other Mac.** Settings, AI says from which Mac the key comes and since when, with "Use it here" and the four
   limits beside it. Nothing arrives before that press. The key is taken only if the limits in force are those shown.
   A Mac whose hz keeps its keys outside the login keychain, or under a name of its own there, is offered none and shares
   none: there the app could not tell a shared key from one typed later.
3. **A new key.** It replaces the shared one. A Mac with the older key goes on with it, says "A newer key from ..." and
   needs the press again. A key typed later on that Mac is newer than the shared one, so nothing is offered over it.
4. **Taking it back.** The person removes the key only here, takes it back from the other Macs, or removes it on all.
   Each Mac removes its own copy when its app next looks: at start, when it comes to the front, and every five minutes.
   No press is needed there, because it was made on the Mac that took the key back. A Mac that keeps the key says so
   before anything is taken back, so a failure on the way never costs it its copy. Its own key is ended last, so after
   such a failure its page still has the switch to take the rest back. Where iCloud Keychain can't be read either, the
   switch is back at the first look that can: only then is it known whether this Mac's key was ended. A key left in
   iCloud Keychain by such a failure is removed at the next look of any Mac.
5. **Who still has it.** Every Mac writes one line about its own copy: it uses the key, removed it, or has another one
   since. The list shows a Mac as waiting until that Mac itself said that its copy is gone. Whether a key arrived is read
   from the keychain, not from how hz ended. An error of the keychain counts as no answer, never as "removed". A Mac whose
   hz keeps its keys elsewhere by now stays waiting, because the copy in its login keychain is still there. The list never says
   "everywhere", because two kinds of Mac are not in it: one where somebody typed the key by hand, and one that was set up
   from another Mac and got its keychain. The dialog says that deleting the key at the company stops it at once.
6. **Another key is never removed from another Mac.** The app notes when the keychain entry was written. If that time
   changed, the Mac has a key of its own. It stays whatever becomes of the shared one. A take can be cut short before that
   time is noted. The next look then notes it, but only for an entry written within 90 seconds after the press: hz gets
   60 to keep a key, so an older or later entry is another key. While iCloud Keychain refuses the note, the app itself
   remembers it. The Mac that shared a key first is no exception to taking back: it loses the key when another Mac takes
   it back.
7. **What it costs.** Each Mac counts its limits for itself. The dialog names the sum in dollars from the month's limit in
   its own field and the number of Macs, since the limits of the others are not known here.

**What iCloud Keychain refuses is remembered.** Each write and each removal can fail, and nothing may answer afterwards.
Where that isn't put right in the act itself, the app remembers what is still to be done: this Mac's own line, a key to be
removed, and an offer that was refused. What it remembers counts at once, and each look tries it again. So a sharing that
failed leaves no key behind, and a key the page said isn't shared is not lost when another Mac takes one back. If a refused
offer is there all the same, its key is ended, because another Mac may have taken it meanwhile.

**How the key travels.** The app reads it from the login keychain or gets it from the page it was typed into. It writes it
to iCloud Keychain, where the other Mac's app reads it. That app hands it to its own hz on the standard input of
`hz system credential set`. The facts lie on another shelf than the key, so that no look at the list ever loads it.

**Which entry.** Neither a page nor another Mac names a keychain entry. The app asks its own hz with
`hz ai access key-place <option>`, which answers with the one credential the option's module declares and never with a
value. A module that declares several is refused. So Core and the app know no plugin by name
([ADR 0094](0094-plugins-own-features-and-independent-delivery.md)).

**Whose press.** Only the main page of this Mac's own hz reaches the app's handler. For each act the app takes a click or
key press that it saw itself within the last second. It then allows this one act, for this one AI, once, within a minute.
One click gives one act.
The answer is a fact or a word for what went wrong.

### Consequences

- Good: a key is typed once, and replaced or taken back in one place.
- Good: a build that isn't signed for iCloud Keychain has no switch and says what is missing.
- Bad: a Mac needs the Mac app and a press at its own screen. A page on an iPad can't do it.
- Bad: a Mac that is off keeps its copy until its app runs again. The list says so.
- Bad: the app can't tell whether iCloud Keychain is on, so the dialog says where to look.
- Bad: a script in hz's page could use a press the person meant for something else. It could then share or take back a key
  among the person's own Macs, or offer them another key than the person's. It gets no key by that, and another Mac takes
  one only by a press there.
- Bad: a key typed on a Mac in the very moment its app removes a shared one there can be removed with it.
- Bad: if the app ends before it noted that time, and another key is typed on that Mac within 90 seconds of the press and
  before the app looks again, that one counts as the shared key.
- Bad: if the app ends while it takes a key back, or before iCloud Keychain can be read again, the other Macs may still
  use the key while this Mac's switch is off. Sharing it again and taking it back does the rest.
- Bad: the app remembers this only while it runs. If it ends during or after a failed sharing, before the
  app has looked again after iCloud Keychain answers, the key can stay in iCloud Keychain without an offer. Taking a key
  back later removes it there, and the Mac that failed to share it can then lose its own copy.
- Bad: if the app ends while it takes a newer shared key, before hz kept that one, the Mac lists its older shared key as its
  own, and taking that one back doesn't remove it there.
- Bad: a Mac that was given away stays in the list as waiting.

### Confirmation

`apple_shared_keys_test.py` compiles the app's part and runs it on made-up Macs with one made-up cloud. It holds the
presses, the replaced key, the key taken back from a Mac that slept, a refusal, a failure at each step of sharing,
taking and taking back, an iCloud Keychain that then can't be read either, a key typed by hand after a take cut short, a
login keychain that gives an error, and that the key is in no fact, argument or answer. A table fails each single call to
a keychain in each act, in five ways, with a key typed or taken in between and with a second refusal at the next look. `KeyOnMyMacs.test.tsx` holds
what the dialog says and in which order it asks, `ai_access_key_test.py` that `key-place` tells no value, and
`apple_macos_developer_id_test.py` who is in the keychain group. Two real Macs with a signed candidate and a made-up key
are still to be tried.
