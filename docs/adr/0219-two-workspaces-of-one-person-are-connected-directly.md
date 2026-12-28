---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: owner (behaviour), architect (shape)
related: 0027, 0030, 0046, 0081, 0084, 0181, 0193, 0198
---

# 0219: Two workspaces of one person are connected directly, and each can do little at the other

## Context and Problem Statement

A person has hz on more than one Mac. Each is a workspace with its own Heinzels, journal and notes. How do their
Heinzels write to each other and find each other's notes, without a service in between, without a second way into
everything a workspace holds, and without a word lost or doubled when one of them is off?

A paired device's token ([0046](0046-an-installable-web-app-with-paired-devices.md)) opens the whole private API. State
repositories ([0081](0081-state-repositories-one-writer-per-branch-the-daemon-pushes.md)) are pushed every 15 minutes
and hold no text. The action key of [0181](0181-a-paired-devices-action-key-signs-background-actions.md) is the right
kind: it only signs, for named acts, on a route of its own.

## Considered Options

- **A key for each connection that signs each request, on a route of its own in hz's web server** (chosen)
- **Pair the other hz as a device**: least to build, but one stolen token opens the whole workspace.
- **A private repository as the carrier**: works where two never meet, but is slow, and its history can't be deleted.
  It stays possible: what is carried does not know how.
- **One shared folder both write into**: two writers for one file, and a sync service decides who wins.

## Decision Outcome

1. **A press on each side.** Larch makes a code: one use, ten minutes, five tries. It holds larch's public key and a key
   to sign with once; birch signs its own key, name and address with that. Each side sees the other's name before it
   presses, and a press counts only for what was shown. Only the signed-in app connects, hands over or cuts. No tool,
   command, MCP or token does, and no Heinzel can ask for it.
2. **A handful of doors**, `POST /api/_web/between/{door}`: `who`, `message`, `notes`, `note`, and for the ends
   `connect` and `cut`. Any other name is 404. None takes an operation, a path or a query; `chat`, which is there only
   after a press of its own, takes those of a short list ([0243](0243-a-chat-with-a-heinzel-on-another-own-computer-is-carried-through-the-connection.md)).
3. **Every request and answer is signed** (Ed25519) over connection, door, time, nonce and body. A request counts once
   and for five minutes. So a program at the address of a workspace that is off can't say "arrived" or "it is gone".
4. **One choice when connecting.** *Everything*: messages, the list, all notes. *Only what is handed over*: messages to
   named Heinzels, no list, only picked notes; for a workspace at work. The narrower choice of the two holds.
5. **Once and only once.** The journal of messages is the outbox, and the receiver knows every id it had. Pauses grow to
   ten minutes and end when the other is heard again. After 14 days a message is *not delivered*. hz never says more
   than it knows.
6. **Each writes only its own notes.** Whoever changed something says so with one hash of all notes; the other fetches
   what is different and checks each hash. A note that is gone goes to the trash. An answer that is unsigned or cut off
   removes nothing. What somebody changes by hand in a copy lasts until
   something changes there; a note is changed where it was written.
   A note deleted for good is told by its id, as a record that waits as long as the other is off. The other deletes its
   copies, also from its trash, and only those of that workspace; not yet is asked again. Where a connection was cut the
   copies stay, and hz names that workspace. **Not switched on yet:** hz sends no such record, and answers one with
   "not yet", so copies elsewhere stay for now.
7. **Trust follows the choice.** From a workspace that shares everything, texts count as the crew's own, with the marks
   they have there: what a stranger said stays a stranger's
   ([0193](0193-a-heinzel-reads-a-kind-of-your-data-once-you-pressed-yes.md)). That begins once the folder of copies was
   made exactly what the other has. From any other workspace, and after a cut, they are a stranger's. A workspace at work
   can't even word why a message failed. Nothing that comes over is ever a yes.
8. **The list** gives name, look, mission, mood, jobs with their times, when each wakes itself, and followed tags; its own
   tags stand on the page a Heinzel has among the notes. A chat's list of all Heinzels names them too, and "all" writes
   to them where everything is shared. From a workspace at work a chat hears names alone, cut to three words. The
   person's list shows them beside their own, each with its home, and since when a home is off. No word of a chat goes
   over, unless the person opened chats from there
   ([0243](0243-a-chat-with-a-heinzel-on-another-own-computer-is-carried-through-the-connection.md)), and none written after a read ([0198](0198-a-heinzel-changes-itself-and-every-change-can-be-undone.md)). Of a
   Heinzel whose name was, the id alone is told. Whoever got a message from it knows its name and can answer.
   A press opens the chat at its home. The Apple app goes there in the same window. It can't see the press itself, so it
   holds to what it can check: the page is one of the person's own workspaces, the other workspace is one it is signed in
   to, and the chat only opens, nothing is sent. The Electron app shows its list of workspaces, a browser follows the
   link. That click gets a page of a few words that leads on without what stands behind the `#`: the app acts on that
   part, so a link of another site must not bring one.
9. **On the private network** ([0084](0084-explicit-https-origins-for-private-web-sharing.md)), or on one
   computer. An address is `https` and leads only to private addresses, checked at each call. No redirect, no proxy.
10. **Keys are in the keychain** ([0030](0030-credentials-live-in-the-os-keychain.md)). A throwaway hz keeps them in its
    state folder when `HZ_BETWEEN_KEYS=folder` is set. A cut drops the key first, so it holds even if the other is off.
11. **Two versions understand each other.** A field that is not known is left out, never shown or acted on; in the words
    about trust it counts as a stranger's. What must not be missed gets a new kind or door instead. When one can't read
    the other, both say which hz needs the update.

The visits run in the web server: whoever can be reached can also reach others.

### Consequences

- Good: larch can be off, and birch still knows who lives there and what they noted.
- Good: a stolen connection key opens no chat, mail or setting. It starts only what a message can start.
- Bad: whoever takes over a workspace that shares everything is believed here, for a mark can't be checked from outside.
- Bad: all notes of one Mac are on the other, also when that one is lost. A cut does not take them back.
- Bad: a workspace may fill this disk with up to 5,000 notes of 256 KB.
- Bad: two that never meet on a private network stay unconnected.

Not built: shared files. Their door would give names, sizes, who and when, like `notes`.

### Confirmation

`tests/unit/modules/heinzel_between_test.py`, `tests/unit/modules/heinzel_between_doors_test.py`, `tests/unit/modules/heinzel_between_notes_test.py` and
`tests/unit/modules/heinzel_between_messages_test.py`.
