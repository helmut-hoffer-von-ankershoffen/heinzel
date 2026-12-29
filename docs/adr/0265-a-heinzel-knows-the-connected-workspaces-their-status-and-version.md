---
status: proposed
date: 2026-12-29
implementation: built
decision-makers: owner (Heinzels know all workspaces, their status and version), architect (shape)
related: 0180, 0219, 0229, 0243
---

# 0265: A Heinzel knows the connected workspaces, their status and their version

## Context and Problem Statement

A person with hz on several Macs asks one Heinzel: which Mac runs which version, is the Studio up, why does the Laptop
not answer? A Heinzel knew the names of the Heinzels elsewhere
([0219](0219-two-workspaces-of-one-person-are-connected-directly.md)) and how its own Mac is
([0229](0229-a-heinzel-senses-its-surroundings.md)), but nothing of the other workspaces themselves.

## Decision Drivers

- What a Heinzel says is true: not there is not broken, and what isn't known is said to be unknown.
- No new way between the Macs, no more traffic, and nothing that says who or where somebody is.
- What another computer sends is never an instruction.
- A person with one workspace pays one sentence for it, no tool and no line.

## Considered Options

- **Typed facts on the round that exists, one line each for the Heinzel, a tool for the rest** (chosen)
- **Ask the others when the person asks**: an answer would wait for a Mac that sleeps, and there would be a new door.
- **A list in iCloud or a service that all Macs write to**: a second truth, and personal data in one more place.

## Decision Outcome

Chosen option: **typed facts on the existing round**, because each workspace already asks each other one who is there.

1. **The facts.** The version that runs and the installed one, the channel, whether an update waits or the last one
   failed, the kind of Mac, chip, memory and macOS, what is not well (low on disk, on battery and low, background
   service not running, busy), and how many Heinzels live there and work. Each comes from what hz already has. Never
   an address, a name of a person, a path, a serial number or a town.
2. **The way.** They stand in the answer to `who`, signed as before, once both sides said yes. A workspace tells of
   itself alone, so nobody learns of a third one. One that gets only what is handed over hears no number of Heinzels.
3. **Data, not words.** Each fact is a number, a version or a word of a closed list, checked alone; anything else is
   dropped, and the connection goes on. A trouble this hz does not know is not called "fine". Names reach a Heinzel as
   letters, digits, apostrophes, hyphens and underscores, four words and 40 characters at most; what stands between
   these marks counts as a word, except in a name like "D'Almeida's".
4. **There or not.** A workspace is there if it was heard in the last three minutes. Otherwise it is "not there now,
   so asleep, off or out of reach", with the time it was last heard and what it said then. An hz from before
   0.9.99rc94 "says no more"; the connection works with it both ways. One that has not been asked yet, such as every
   connection right after the update, is not called older: its version is not known. One that woke and spoke before it
   was asked is there, and its facts are told with the time they are from. Once it cut the connection, no fact is told.
   The same holds for this workspace itself: what it read of itself more than three minutes ago, also before its Mac
   slept, is told to nobody. Until it is read anew it says its version alone.
5. **Versions** are compared as versions: rc92 before rc93, both before the final one. Whether a newer hz is out comes
   only from the look for updates that hz makes anyway.
6. **A Heinzel hears** one line for each workspace among what it senses, again only when it changes. With more than
   five others the lines sum up and name at most five that differ. The tool `workspace_list` tells the rest. Both are
   there only while a workspace is connected. A run of a job has the tool too, without the lines, so that "tell me each
   morning whether my Macs are up to date" works. A run that begins with mails to answer does not have it.
7. **Only the person's own Heinzels, for the person.** The lines and the tool are left out of a turn that an agent, a
   message of another Heinzel or a passed-on text began, and of tasks from outside and helpers. So they are of a message
   that came through a connection
   ([0243](0243-a-chat-with-a-heinzel-on-another-own-computer-is-carried-through-the-connection.md)): that workspace
   would learn of third ones. One function, `is_its_persons`, decides it for the lines, `workspace_list` and
   `heinzel_read`. A Heinzel that woke itself by its own schedule has both. In a message that came through a connection
   the Heinzel hears instead that it is told nothing of them there, so that it does not call a connected Mac "not
   connected", and that the person can ask at its own computer. What an earlier answer or the report of a run said of
   them stays in the talk, which the person opened to that workspace by their own press (0243): there it can be read
   and repeated, as old as it is.
8. **Not connected is not known.** The Heinzel says so, and where to connect: Settings, Workspaces. One sentence in what
   every chat hears says it, so that a person with a single workspace gets this answer too. The paired apps are not
   used as a list: they name devices, not workspaces, and can't vouch for one. hz has no iCloud list of workspaces, and this
   makes none.
9. **Rules** ask `facts_now(kernel, name)`: the facts as they are now, or that they are not known. Old facts never
   count as now.
10. **It only looks.** Nothing here updates, restarts or connects anything.

The page Settings, Workspaces shows the same facts from the same function.

### Consequences

- Good, because "which of my Macs runs which version" has an answer, with its age.
- Good, because an older hz ignores the facts and the new table, and goes on.
- Bad, because facts are up to three minutes old, the lines a Heinzel hears up to fifteen, and what a connected Mac
  says of itself is believed.
- Bad, because a message that came through a connection still hears the name of a third workspace and which Heinzels
  live there, as before this decision (`elsewhere_as_last_heard`, `heinzel_list`). That is a piece of its own.

### Confirmation

`tests/unit/modules/heinzel_all_workspaces_test.py` (versions both ways, an older hz, one asleep, rubbish, a name with
an order in it, one never asked, one that woke, its own facts after nine hours and after sleep, three that learn
nothing of each other, also through a chat that is open elsewhere, one workspace alone, a run of a job, who hears it,
rules), `tests/unit/modules/heinzel_senses_test.py` (what was sensed before a Mac slept),
`tests/integration/web_between_test.py` (two real servers) and `web/src/workspaces/WorkspacesSettings.test.tsx` (the
page).
