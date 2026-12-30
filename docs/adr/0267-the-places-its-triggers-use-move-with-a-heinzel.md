---
status: proposed
date: 2026-12-30
implementation: built
decision-makers: owner (the point may go along, and its limits), architect (shape)
amends: 0225, 0264
amends-0225: the places its triggers use come along, too, at a door of their own once it lives there
amends-0264: the rounded point of a place goes to another own workspace with a Heinzel whose trigger uses it
related: 0180, 0219
---

# 0267: The places its triggers use move with a Heinzel

## Context and Problem Statement

A Heinzel that moves ([0225](0225-a-heinzel-moves-between-connected-workspaces.md)) keeps its triggers but not the
places they ask for ([0264](0264-a-task-runs-on-a-schedule-or-on-a-trigger-that-hz-checks-without-ai.md)). “When I get
home” then stops working, for the new home knows no “home”. The point of a place is private, and it was never meant to
leave the workspace. How does it get there, and nowhere else? An older hz refuses a packed file with anything in it
that it doesn't know.

## Decision Drivers

- The owner's yes covers this alone: the places its triggers use, to another own workspace, never over one that is there.
- No point stays behind where the Heinzel doesn't live, in whatever way a move ends.
- An older hz still takes the Heinzel, exactly as before.

## Considered Options

- **Hand them over at a door of their own, once it lives there** (chosen)
- **Pack them among its things**: they would lie in two files on both computers while it is on its way, go over also when
  the move comes to nothing, and an older hz would refuse the whole Heinzel.
- **A new field in the last question of the move**: an older hz leaves out a field it doesn't know without a word.
- **Ask the person to name each place again**: nothing private goes over, but their task fails until they are there.

## Decision Outcome

Chosen option: **hand them over at a door of their own, once it lives there**.

1. **Who can take them.** With every greeting a workspace says whether it takes places: its hz knows how, and “Places you
   name” is on. Nobody is sent a point who has not said so. To an older hz the Heinzel moves as before.
2. **When.** The new home has just said `here`, its last word. Before the old home writes that down, it sends the places
   in one request. If the answer is lost, the old home asks for the last word again and sends them again; doing it twice
   changes nothing. A move that is stopped, refused, damaged, cut or taken back before that word never sent anything.
3. **What.** For each place that a task on a trigger asks for, also a paused one: its id, name, distance, town, time zone,
   the id of its point, and the point as hz has it, with two decimals. The exact middle stays on the person's device; hz
   never had it. A side of a task that is only remembered, and a task that is over, take nothing along.
4. **Who may send them.** The door is open to a connected workspace that shares everything, for a Heinzel that came from
   it by this very move and lives here. The new home reads the triggers itself and leaves out what none of them uses.
5. **The way.** That of the move ([0219](0219-two-workspaces-of-one-person-are-connected-directly.md)): `https` with a
   checked certificate and TLS 1.2 or newer, only to addresses of a private network, with question and answer signed by
   the keys both sides got when the person connected them. Two workspaces on one computer talk without `https`, inside
   that computer.
6. **What is there stays.** A place with the same id, the same name or a word for the same is never changed. The trigger
   then goes by that one: beside the places hz notes which id the trigger knows it by, and no point. The task itself is
   not written anew, for its record has to fit when the Heinzel moves back.
7. **What the person hears.** One sentence on the page of the Heinzel, when a place is missing there or stands at
   another point there. It is kept beside the move, names places and no point, and goes when the Heinzel is deleted for
   good.
8. **After the move** a place that came is one of the person's places there, like any other. They change or forget it in
   Settings, Places. It stays when the Heinzel moves on, for other tasks may use it by then.

### Consequences

- Good, because no file, record, queue or log ever holds the point for the move: it is read from the list of places,
  sent, and written into the other list.
- Good, because a further word of this kind can wait for the same greeting.
- Bad, because the point is on one more Mac, and in its backups.
- Bad, because a device measures no exact middle for a place that came: until the person says “I'm at home now” there
  once, “home” is right to about 800 metres.
- Bad, because a cut between `here` and the places leaves the Heinzel there without them. Its task says so itself.

### Confirmation

`heinzel_moves_places_test.py` moves a Heinzel between two workspaces: a made-up phone comes home and wakes it at the new
home and after the way back, each move that comes to nothing sends no place, and the point is searched for in every log,
record, file and other request. It fails when one of them holds it, or when a place that is there changes.
