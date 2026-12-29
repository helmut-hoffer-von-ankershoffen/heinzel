---
status: proposed
date: 2026-11-13
implementation: partial
decision-makers: maintainer (product), architect (technical shape)
amends: 0049
amends-0049: a Heinzel can be deleted for good, leaving a tombstone without content
related: 0043, 0045, 0120, 0122
---

# 0148: Delete a Heinzel for good, with one press and one question

## Context and Problem Statement

[ADR 0049](0049-heinzelmaennchen-are-durable-agents-one-session-each-owned-by-hz.md) §7 lets a person retire a
personal Heinzel: it is hidden, never woken, and its whole history stays, so `restore` undoes it. ADR 0049 left open
whether a Heinzel's history may ever be deleted, and [ADR 0122](0122-preserve-authoritative-chat-history.md)
keeps chat history unless the owner expressly chooses deletion. People now want to remove a Heinzel they will never
need again, with everything it saw and wrote.

A personal Heinzel's private state lives in several places:

- Under `heinzel-sessions/<owner>/`: its main journal with turn bodies, its control journal (profile, contracts,
  schedules, drafts, lifecycle) and, from releases that had channel delivery, a channel-processing folder, each a
  directory named by the session id, plus each store's SQLite index, which copies every raw journal line.
- Owner-wide stores that reference it by id: the creation catalog, the model budget ledger, the subscription slot
  ledger and the draft-target fences.
- The runner's continuous chat (bound by `personal_session_id`) and the notification store's notices (route
  `/heinzel?chat=<id>`, ADR 0043).
- Search's disposable in-memory index.

The session store reports a vanished folder as "Session spine is missing", and the owner check refuses a folder the
catalog does not explain, so removing a folder by hand reads as tampering.

## Decision Drivers

- Irreversible on purpose, and a person's own act: one press and one question that says what goes, what stays and what
  the gentler way is. No agent, no job and no other head can do it.
- Nothing is forgotten later: whoever adds a store has to say what becomes of it when a chat goes.
- Never half state: a crash at any point leaves either the Heinzel or a resumable deletion, never a damaged store.
- Gone means gone on this machine: no byte of its content stays in a file or a free SQLite page.
- Owner-wide accounting stays true: budget caps and publication fences must not change because a Heinzel left.

## Considered Options

- **One press in the app, one question; what it does now is stopped first; a content-free tombstone stays** (chosen).
- **Retire first, then type the name** (an earlier draft of this record): two steps and a riddle for something a person
  has already decided. The question offers to retire instead, which keeps the undoable step in sight.
- **Offer it over MCP or on the command line**: any agent with a shell could answer for the person, and nothing a Heinzel
  does needs to delete one.
- **A registry each store adds itself to at start**: a store whose module does not load would be missing silently. One
  list in the source, held by a test, can't.
- **Keep the receipt-grade events in a shared state journal** (ADR 0049's recommendation): leaves descriptions of
  what the Heinzel did, which is the content the person asked to remove.
- **Rewrite the owner-wide ledgers without the Heinzel's lines**: they are append-only hash chains; rewriting breaks
  their verification and would lower the owner's spent budget.

## Decision Outcome

Chosen option: **one press, one question**, because the person who asks has decided, and the question names what goes.
It covers personal Heinzels only; a team Heinzel's state on `hz/state` (ADR 0049 §10) is out of scope.

1. **Who can delete.** The owner, in the app: the chat's own menu and the view inside the Heinzel open the same question.
   The operation is declared for the web head alone, never for MCP, the command line or the API; a test fails if
   another head lists it. From another workspace ([0243](0243-a-chat-with-a-heinzel-on-another-own-computer-is-carried-through-the-connection.md)) it is not offered and refused. It refuses an agent, and a call that does not say `cannot_be_undone`. Not a boundary: an agent that
   runs as the same operating-system user with a shell can obtain the app's token and call what the app calls. Only
   operating-system isolation keeps it out; the user guide says so.

2. **What is removed.** What belongs to a chat outside its record is one list, `_chat_parts.PARTS`: each line says in
   plain words what it is and takes it away. `chat_parts_test.py` finds every module that writes to the disk where hz
   handles chats, and fails for one that is neither in the list nor says why nothing of a chat is in it. The record
   goes last. In all: the main journal with every turn body (messages, replies, tool activity, drafts, lessons and
   what it remembered, which lives in its outputs); the control journal (profile, contract versions, schedules and
   their proposals, draft workflows and approvals, retire and restore); the channel-processing
   folder; each store's index rows, written with SQLite `secure_delete` and followed by `VACUUM`, and every
   quarantined `.index-*.sqlite` copy in those stores; the runner chats bound to it or naming it as their context,
   with their proposals and pending MCP approvals; every notice with its id anywhere in it, in the notification store and
   in every `notify-recovery` archive an earlier release left (each archive's receipt is rebound to the new digest and
   records how many notices were removed, never which); every notice list hz was writing when it ended;
   every copy of a damaged notice list, whole, unless hz can read all
   of it and it does not name the Heinzel; every damaged chat whose own record still says that it is one with it;
   what it was waiting for; its files, photos and folders
   (a folder that was given stays where it is), and what this process holds of it in memory; its commands, which end
   first, with what they printed; the marks its sub-Heinzels left; its alerts on the screen; what its widgets last
   showed; its own page and diary with all older versions, also from the trash (ADR 0218); and in the record of what
   the AI used (ADR 0057) its name, its id, and the names and ids of its jobs and answers. Tokens, cost, times and
   models stay there as those of "deleted Heinzels", so the month's sums stay true; a digest of its id keeps a request
   that ends later from bringing the name back. Half a line, which is in no sum, goes if it may name the Heinzel. Which widgets were its
   own only its record says, so every value goes that belongs to no other Heinzel's widget; it is read anew if it is
   needed.

3. **What is kept.** Every other note and file, also those it wrote for others, and the skills: they belong to all.
   What Heinzels wrote to each other: the others have it, too. In the same way what it and outside agents wrote to each
   other (ADR 0247): the question says so. An open task of theirs is stopped, and hz hands out nothing more of its
   answers, also of those it had kept back. In the owner catalog: the original `creation.reserved` record (request id, session id, a digest
   of the creation payload); the `creation.deleting` intent (session id); and the `creation.deleted` tombstone
   (session id; the record's time). In the owner-wide budget and subscription ledgers and draft-target fences:
   existing records naming the session id with amounts, token envelopes and digests, and no text. Ids without
   content may also stay in the calendar's Heinzel choice and the self-chat thread ledgers, which drop them on their
   next use, and in the list of Claude's tasks that Heinzels took over (`claude-takeovers.json`), where a deleted one
   counts as gone and its task can be taken over again. Not recalled, because they left hz: messages already sent to a chat or channel, notices already shown by
   macOS Notification Center, and drafts already placed in a document. The user guide says so.

4. **Channel copies.** hz no longer posts approval requests to channels, so deletion asks no plugin to forget
   anything. Copies a plugin kept from a release that did post them stay with that plugin.

5. **Stopping, locks and checks.** An answer or a job's run that goes on is asked to stop, as the person's own Stop
   does, and so is every sub-Heinzel of it that is still at work; they have 30 seconds, and a change that has begun ends
   first. If it does not end, nothing is deleted and the answer
   says so. Then delete holds the main writer, the control writer and, for the intent, the catalog writer; this is the
   order turns use. Under these locks it checks that no `draft.target-intent` of this Heinzel lacks an outcome (an
   unsettled document append refuses; it would fence that document for every Heinzel). Runner chats are removed under
   the runner's proposal lock and each chat's own lock, without waiting. Under the same locks everybody in
   `_chat_parts.HOLDS` is asked whether it can go now. One that is on its way to another workspace (ADR 0225) is held,
   and the person hears what to do first; a move can't begin meanwhile, for it needs the same locks. A run of a job is
   stopped from the moment it begins, also while a command that is asked first works in a folder (ADR 0224).

6. **Order, crash safety and resume.** After `creation.deleting`, every read and write of the session is refused and
   it leaves every list. Finishing goes through the list first, then the channel-processing, control and main folders,
   then what the deleting process holds of them in memory, which could be filled again before. Another hz process that
   had read the Heinzel may keep that in its memory, out of reach of its commands, at the longest until hz is started again.
   A part that can't go now does not keep the others from going, but the record stays until all are gone. Each removal
   survives a crash at any point:
   - The session store renames a folder to a hidden `.removed-<id>` name its index ignores, deletes its index rows,
     runs `VACUUM`, then deletes the renamed folder; each step is a no-op when done, and `VACUUM` runs on every
     attempt, not once. When there is too little room for that, the deletion is unfinished like any other and goes on
     once there is; no fault of one deletion keeps the list of the other Heinzels from showing.
   - A note whose file is gone but not yet its versions or its words in the index is finished by the job below.
     One whose file is still there is not, and no other deletion takes it along: its person may have brought it back.
     While the folder of the notes is away, nothing counts as gone.
   - The runner moves each chat folder, under its lock, out of the chat root into `chat-removed/`, where no reader
     looks, then deletes it; every attempt sweeps `chat-removed/` first. A damaged chat
     that doesn't say whose it is may be another Heinzel's, and the person agreed to lose only this one: it stays, the
     deletion finishes, and the answer names it with a press of its own for each. Doctor names it from then on.
   - A recovery archive's receipt first records the pending redaction with the new file's digest, then the archive
     is rewritten, then the receipt is bound to it; a retry that finds the pending digest on disk finishes the
     receipt.

   If `system.runner` or `system.notify` is turned off, delete refuses up front. A deletion already started removes
   everything else and writes no tombstone until the module is on again; `hz system doctor` names each unfinished
   deletion by id with what it waits for, and a job every minute and every list retry with backoff from a minute to an hour. Last comes
   `creation.deleted`; it is never written while anything waits.

   A crash after the intent leaves a pending deletion that the next start of hz finishes; a crash before it leaves the
   Heinzel untouched. Deleting again returns the same result.

7. **Late writers and the running daemon.** Every session writer, and every shared ledger writer, re-checks the
   catalog after taking its lock; a writer that waited past the intent refuses before writing and removes a folder
   it recreated. A store writer also refuses a lock won on a folder that was renamed away. Daemon loops read the
   live catalog each tick and skip a Heinzel deleted mid-tick instead of aborting; no restart is needed. A search
   index held by another process cannot be read (the ownership check refuses first) and is dropped when that
   process evicts it or restarts.

8. **One catalog projection.** Every reader takes live, deleting and deleted from one projection of the catalog
   (`reserved_session_ids`, `deletion_state`): ownership, the list of Heinzels, input receipts, cross-Heinzel search,
   and the store check, which expects the folders of live sessions and tolerates those of deleted or deleting ones
   under their own or hidden names. Replaying a deleted Heinzel's creation request is refused.

9. **Downgrade.** A release before this one reads the new catalog records as unknown and reports the owner stores as
   needing repair. The blast radius is the whole owner: on the older release every one of their Heinzels shows
   "needs repair", not only the deleted one. It fails closed and never deletes or rewrites anything, and upgrading
   again restores normal operation. The only automatic rollback, the update's startup check, runs before the new
   release does, so it cannot meet these records; only a manual downgrade can, and the release notes say so. The
   tolerant readers are a separate commit from the writer, so a release train that can ship them one release
   earlier removes this case.

10. **The question.** It names the Heinzel, its jobs and how many files are in the chat, says that its page and diary go
    and everything else stays, that there is no way back, and offers **Retire instead**, which can be undone. Focus
    starts on the way out. After success the browser drops what it kept for that Heinzel. Another of the person's
    computers may have a copy of its page: it goes with the next exchange, and when that computer isn't there now, the
    answer names it. One that is not connected any more may keep it, and the answer says that too, or that hz
    can't tell
    (`_chat_parts.ELSEWHERE`). Of one that moved ([0225](0225-a-heinzel-moves-between-connected-workspaces.md)) the question says
    more. Where it lives now, it says that the chat from before the move is still at the old home. At the old home it
    says that the Heinzel goes on where it lives, and that only what is left here goes.

11. **No undo, no content in logs.** There is no restore after delete, no trash and no grace period. Log lines
    about a deletion carry the session id at most.

### Consequences

- Good: a person can remove a Heinzel and its history completely, with one press.
- Good: the session store gains a safe, resumable remove, so deletion never looks like tampering.
- Bad: the catalog and the owner-wide ledgers keep growing by a few content-free records per deleted Heinzel.
- Bad: copies outside hz stay (channel posts, Notification Center, published drafts); the guide must say so.

### Confirmation

Unit and integration tests remove each store and check it is gone, crash the deletion after each step and check the
next list finishes it, stop an answer that goes on, keep everything when it does not end, and keep the record while a
part stays; a test asserts that only the app has the operation. A canary test
plants unique strings in a message, the name, a file, a notice, a recovery archive and a runner chat,
first proves the scan finds them in every kind of store (a positive control), deletes, and scans every byte under the
test's directories again, dotfiles and SQLite journal, WAL and shared-memory files included, for an ASCII canary
and a non-ASCII one in UTF-8 and JSON-escaped form. An end-to-end journey deletes through the dialog in Chromium and
WebKit, phone layout included.

## More Information

This answers ADR 0049's open question on deleting a Heinzel's spine,
and no receipt-grade event stays beyond the tombstone. It is the owner deletion choice ADR 0122 reserves.
