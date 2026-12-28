---
status: proposed
date: 2026-12-26
implementation: partial
amends: 0219
decision-makers: owner (behaviour), architect (shape)
related: 0193, 0214, 0218, 0224, 0232, 0237
---

# 0246: Files and skills are the same on all Macs of a person, and words in them are found on each

## Context and Problem Statement

`~/Heinzel` is one place for a person and their Heinzels. On a second Mac only its notes arrive, about five seconds
late, and there only to be read ([0219](0219-two-workspaces-of-one-person-are-connected-directly.md)). `Files` and
`Skills` stay where they are. Even on one Mac a Heinzel finds words in `Files` only once its person has pointed there,
and only in the 400 newest files.

How are all of them found quickly, on every Mac, without a file ever being lost, and without a new way in?

## Considered Options

For finding words:

- **ripgrep names the files, hz opens them** (chosen), and hz's own search where a Mac has no ripgrep.
- **A full-text index as for the notes**: fastest to ask, but it copies every word a second time and must be kept up.
- **ripgrep's lines straight to the AI**: less work, but then a link made meanwhile could lead out of the folder.

For the other Macs:

- **Each Mac says what changed since a number, and each file has a version that counts who changed it** (chosen)
- **Each keeps the hash both last agreed on**: enough for two Macs. With three it reverses an undo and brings back what
  was deleted, because a change can also come by way of the third.
- **One list of all files at each visit, as for the notes**: simple, but 100,000 names are 10 MB for one changed word.
- **Read-only copies, one folder for each Mac, as for the notes**: nothing to settle, but the same file is then two.
- **iCloud, Syncthing or Git**: another service, account or program, and none keeps the mark of a stranger's words.

## Decision Outcome

**Finding words**

1. `file_find` looks into the shared files in every chat, as soon as something is in them. No new tool.
2. ripgrep gets a fixed list of options, no shell, no settings, no environment, and follows no link. What it names
   counts only when hz has seen that file itself. hz then opens it part by part, as before, and tells its words.
3. Hidden files, `Library` and programs' folders stay closed. If a file is only in iCloud, ripgrep is not used: it would
   fetch all of them.
   Without ripgrep hz opens every file itself and finds the same, which a test compares. So ripgrep is an optional
   prerequisite ([ADR 0112](0112-modules-declare-external-tool-prerequisites.md)): hz names it and installs it only when
   the person asks for it, and does not bring it along.
4. An answer ends at 12,000 characters, the newest files first, and says how many more there are.
5. What was found marks the turn: a stranger's words, and private data
   ([0193](0193-a-heinzel-reads-a-kind-of-your-data-once-you-pressed-yes.md)).

**The same on each Mac**

This amends points 2 and 6 of 0219: there are two more doors, and these files have more than one writer.

6. **A switch for each connection, on at first** (the owner, 28 December 2026): "Share files and skills with this Mac".
   It is there only where everything is shared, only the signed-in app changes it, and files go over only while both
   sides have it on. The door checks that itself. The person gets one line that names the Macs when it begins. Only `Files` and `Skills` go: no folder a person gave, nothing hidden, no link.
7. **What came from one Mac goes on to the others** that share files with this one, also when those two are not
   connected to each other. The text beside the switch says so.
   The switch names every Mac that gets the files, also those behind the other one, and when a new one comes in behind,
   each Mac says so in one line. A connection that is cut ends it for what lies behind it too. Only Macs of one person.
8. **Two more doors.** `files` says what changed since a number, in pages, with the random name of the list: with another
   name, as after a restored backup, it starts from 0 and deletes nothing. `file` gives a part of one content by its
   hash, and only one that is shared at that moment. No door writes: each Mac fetches and writes by itself. A Mac knocks
   there only when the other one has said that it has these doors.
   What comes is checked before it is used: the path as for any file here, the name of the Mac as one plain name, the
   version, time and size by their bounds, then the content by its hash. No file may be run because it came over.
9. **Each file has a version: one counter for each Mac that ever changed it**, also once it is deleted. A change made here
   raises only the own counter; taking a file over raises none. If one version contains the other, it is newer and is
   taken. If neither does and the content differs, both were changed, and **both files stay**: the one changed first keeps
   the name, the other is called after the Mac that wrote it, "offer (from the Mini).txt". So all Macs make the same second
   file, whoever acts. Times only decide the name, and at equal times the hash does. A change wins over a deletion.
   The file set aside starts a version of its own, counted for its content in the state it lost in, and for no Mac. With
   the one it had, the next file set aside under that name would count as newer and replace it. So both of them stay, the
   later one with a piece of its hash in the name, and one that was deleted doesn't come back. The same text comes back
   only when somebody wrote it again and it lost again: then it may be the only copy.
   The counter belongs to the random name of the list, not to the Mac. A list from a backup would count numbers a second
   time, and a new text would look older than what the others have. So it takes a new name before it sends or takes
   anything, as soon as one of three things says so: its file is another one on the disk; the random tag of a number is
   not the one another Mac remembers; or that Mac knows of a higher number. Each Mac keeps the tags of all numbers it
   took, so both find the last one they share. Only what was changed after it counts as changed anew.
10. **Nothing is replaced unread.** hz exchanges the new file and the one that is there in one step, where the Mac can,
    and looks at what came out; if it is another one than it knew, it counts as changed here and stays. The second file is
    written first, and what was there is kept. Names that a Mac takes for one, such as `Offer.txt` and `offer.txt`, count
    as one.
11. **Deleting** puts the file into the trash on each Mac for 30 days, with Undo. Only a signed entry that names the file
    as gone deletes. A folder that is missing or can't be read is never an empty one.
    A look that did not get through the whole folder names no file as gone. More than 20 files, or more than a quarter of
    all, gone in one go wait for a press on the other Macs: a mistake looks exactly like that. What a Heinzel deletes after a
    stranger's words, or while nobody watches, stays on its Mac until the person presses.
    A file **deleted for good** also loses the kept copies on each Mac. Instead of its name only the SHA-256 of its path
    stays, with its version; that hides the name from a look, not from somebody who guesses it. Each Mac says itself that
    it is done. Until then hz names it to the person, however long it is off, and also a Mac that was cut off or whose hz
    is too old. If the file was changed on another Mac meanwhile, that one stays, and the person is told.
    Only the person deletes for good. That also takes second files with the same content and what is on its way, and the
    entry stays until every Mac has confirmed it.
12. **Text up to 1 MB is copied at once**, so finding words needs no network. Of anything else each Mac knows name, size
    and where it is, and fetches it in parts when somebody opens it.
13. **A file keeps who wrote it, where and when, and its mark.** A mark never gets smaller on the way; one that is
    missing or unknown counts as a stranger's.
14. **A skill that came over is off** until the person says yes on this Mac. That first yes is never given elsewhere, and
    nothing that comes over is ever a yes (0219). After it, the yes stays only when the person changed the words of
    `SKILL.md` in the signed-in app of the other Mac; they get one line with the difference and Undo, and more than three
    in an hour wait for a press. It asks again for any other file or need of the skill, a change by a Heinzel, one found
    in the folder, and one with the mark of a stranger or of a read.
    One skill is one unit, and only the skills' own store reads and writes `Skills`. Written there directly, a Heinzel's
    text from the other Mac would count as the person's own change. So:
    - One that is off or waits for a yes is named as held back, never as gone. Switching a skill off deletes it nowhere.
    - It is put in place only if there still stands what stood there when the two were compared, else nothing is written.
    - It stands there exactly as it was sent, by its hash, or it is refused, and the person is told.
    - Only a text both Macs had can be changed or deleted from there. Any other of that name is another skill.
    A person has dozens of skills, so they have a list and two doors of their own, `skills` and `skill`: each state has a
    random stamp and names the stamps of up to 100 before it, in place of the counters of point 9. The newer one names
    the other. A list from a backup needs nothing more then: what is changed on it is a stranger to the others, and both
    stay, the later one as “water-the-plants-from-mini”, which waits for a yes like any that arrives.
    Until files go over too, the switch is called “Share skills with …”.
15. **It goes at once.** Whoever writes nudges, many writes in one go once; only a Mac that is there is visited. A look at
    the folder stays for what somebody changed by hand: every five seconds, and in a large folder so seldom that it takes
    no more than a fiftieth of the time (0.2 s for 10,000 files, 1.1 s for 100,000). Messages go first, then a few MB of
    files for each visit, so that a large folder holds up nobody.
16. **Limits**: 100,000 names, 1 MB for a text, 200 MB of text for each connection, 1 GB must stay free. At a limit hz
    says what did not go over, and never drops anything quietly.

### Consequences

- Good: one changed file costs one name and one file, however many there are.
- Good: a Mac that was off or cut off in the middle goes on where it was; doing a step twice changes nothing.
- Bad: what is shared stands on both Macs, also when one is lost. Switching it off does not take it back.
- Bad: a Heinzel on one Mac can spoil a file on both. That is why each change keeps what was before it.
- Bad: which of two clocks is right decides who keeps the name, never whether a file is kept.
- Bad: a list from a backup that counted on can reach a third Mac by way of a second one that never knew its tags. The
  third then takes its text for the newer one. What it had stays among the file's versions for 30 days.
- Bad: without ripgrep a search takes about twice as long: 0.3 s for 10,000 files, 3 s for 100,000.

Built so far: finding words, and the skills. Files do not go over yet: no door for them is open.
Not built either: a Heinzel that moves to a Mac which has the same files must not
take them along a second time.

### Confirmation

`tests/unit/modules/heinzel_between_skills_test.py`, `tests/unit/modules/heinzel_between_files_test.py` and `tests/unit/modules/heinzel_file_versions_test.py`.
