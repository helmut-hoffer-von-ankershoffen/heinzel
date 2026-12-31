---
status: proposed
date: 2026-12-26
implementation: built
decision-makers: owner (behaviour), architect (shape)
amended-by: 0267
related: 0043, 0180, 0193, 0194, 0206, 0218, 0219, 0220
---

# 0225: A Heinzel moves whole between connected workspaces, and never works in two

## Context and Problem Statement

A person has two connected workspaces ([0219](0219-two-workspaces-of-one-person-are-connected-directly.md)) and wants a
Heinzel to live in the other one from now on, for example on the Mac that never sleeps. It should come with everything
that makes it this Heinzel, and its person should notice only where it answers from. A word can be lost and either Mac
can go off at any moment. How does it move so that it never works in both places, and never for good in none?

ADR 0201 (proposed on its own branch) moves a Heinzel as one text on the clipboard. That stays for workspaces that
aren't connected.

## Considered Options

- **The old home hands the decision over at one point, and the new home says the last word** (chosen)
- **Both work until the person says it works well** (0201): nobody is ever without it, but its jobs run twice.
- **The old home asks, waits a while and then goes on**: simple, and wrong each time the answer is late.
- **A new Heinzel with the things of the old one**: no record has to fit, but its chat, its run numbers and every link
  to it break, and a time that both homes knew runs twice.

## Decision Outcome

Chosen option: **one side decides at any time**. "Never two" is the rule that everything else gives way to.

1. **The steps.** It answers first and ends its runs. What outlives an answer ends first, too, in any process of hz: a
   helper with its answer, the word about a run, a summary written ahead, a night. Then it stands still, and only then
   its things are packed and sealed with one hash. The other workspace fetches them in pieces. Once it has all of them,
   the old home writes down that it no longer decides, and asks for the last word. The new home checks everything as a
   whole and writes down `here` or `never`. It does not work yet: the answer says what the clock there shows, and the old
   home asks once more at once, with that time. Within eight seconds of it the new home lets it work. The old home waits
   ten seconds for an answer, and nobody can take it back there while it waits. Later than that, or after a cut, it
   begins nothing, however long a computer slept or a question was on its way, and waits to be asked again. The new home
   says `here` once it works and all its things are in place; until then the old home keeps what it packed. What was said
   never changes, however often it is asked for.
2. **When something is lost.** Before the decision passes over, the old home can let it go on by itself: at once at the
   person's word, or after ten minutes without an answer. After that only the word counts. Until it comes the Heinzel
   works nowhere and the old home asks again and again. If the connection is cut right then, nobody but the person can
   tell, so the page asks them to look there before they take it back here. One that did not work there
   by then never will: the new home begins none by itself, not at a cut there either, and only finishes one that works.
   All that says in its record that it lives there is written at one stroke, right after the clock was looked at; so one
   that did not begin can come another time.
3. **It keeps its id and its record.** The new home goes on with the same entries, numbers and times in a chain of its
   own, and keeps the one that arrived byte for byte beside it. A run is known by the Heinzel, the job and the time, so
   one time can't run in both. What fell due on the way is done once, by the rule for a Mac that slept.
4. **Two closed lists say what comes along and what stays.** An entry that stays leaves an empty line that says only its
   kind, and so does one of a kind neither list knows: it may be a yes from a newer hz. Its page and its diary come with every version, its files, its widgets, its unread
   messages, its jobs, its own times and what its mood is made of. A file it made in a folder can be opened and saved at
   the new home. Undo and going back to an earlier version stay behind, for the folder is on the other computer.
   The places its triggers use come after it, when it lives there ([0267](0267-the-places-its-triggers-use-move-with-a-heinzel.md)).
5. **No yes comes along.** What it could use counts in the workspace it was pressed in. Keys, sign-ins, folders and
   connectors stay. A folder it was given is closed from then on, also if one of the same path is at the new home. The page at the new home shows one list of what it was allowed: one press gives all that is there,
   and each of the others says what it needs. Its other jobs run meanwhile. Check-ins and agent schedules of before
   ADR 0194 stay paused until the person resumes them.
6. **Who can move it.** The person, by a press or by their own word in its chat, under the rules of
   [0220](0220-one-heinzel-knows-changes-and-makes-heinzels-at-its-persons-word.md). A connected workspace can offer one
   that lives there and can't ask for one that lives here. Both have to share everything. It is on at first, with a
   switch for each connection in Settings, Workspaces; off on one side, none moves either way, whatever the other side
   asks. One already on its way then ends in one of the two places.
7. **What stays behind.** The old home keeps the record as it was, retired by the move, so that an hz of before lets it
   do nothing either. It can't be restored there. Its page and diary, which live on
   at the new home, are deleted with every version: a copy here would outlast being deleted for good there. What somebody wrote into
   them after they were packed becomes a note of its own first, and the page names it. What was written to it leads to
   where it lives.
8. **Undo.** On its way, "It stays here" stops it. Afterwards it moves back the same way, from its new home, and goes on
   below the record it left. So nothing is written into that one any more: every change there is refused, and the
   refusal says that only its new home can change it. If an older hz changed it all the same, the Heinzel stays where it is, and the page says so.

### Consequences

- Good, because a power cut at any step ends with it in exactly one place, without anybody repairing anything.
- Good, because a link to one of its answers, and a message to it, still lead to it.
- Bad, because a cut in the wrong second leaves it still until both Macs are on again.
- Bad, because eight seconds are a limit and no proof. Two can still work if the new home has not heard of the cut and
  the old one stopped waiting early (its hz ended, or the line broke with an error), and its person cut the connection
  and took it back within the same eight seconds; or if the new home stalls inside the one step that lets it work.
- Bad, because one more door is open to a connected workspace. It takes in at most 512 MiB, writes only this Heinzel's
  own things, and a stolen key could bring in a Heinzel. It would come without any yes.
- Bad, because what one Mac has recorded is believed by the other. The hash shows damage, not a lie.

### Confirmation

One test cuts the power before and after every act that lasts and loses every question and answer in turn; each run ends
with it in exactly one place. Another holds the new home up in the middle
of the last question. Others move a real Heinzel between two workspaces, there and back.
