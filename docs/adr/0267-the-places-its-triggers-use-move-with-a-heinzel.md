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

1. **Who can take them.** With every greeting a workspace says what it takes: places with their points while “Places you
   name” is on there, only their names while it is off, and an older hz nothing. Nobody is sent a point who has not said
   so. To an older hz the Heinzel moves as before; if it is updated within the day, the places go then. While the switch
   is off at the old home, nothing goes at all.
2. **When.** After the move is over. The new home has said `here`, its last word, and the old home has written it down as
   before this decision; then the places are offered as a step of their own, in one request. That step can be refused, cut
   or lost without a word, and neither the move nor anything else of the visit hears of it: nothing may hold that word back,
   or the Heinzel could be taken back and work on both Macs. It is tried again with each visit for one day, in the first
   minute every few seconds, and after a cut no more. When nobody answers, the others wait for the next visit. Once the
   places are answered for they go no more. A move that is stopped, refused, damaged, cut or taken back before its last
   word never sends anything.
   **Every permission and fact that let the move happen must still hold at that moment.** One function, which each offer
   passes right before a point is read, checks that the Heinzel left by this move and is not back, the other side
   confirmed it is active, the link shares everything, both sides let Heinzels move, “Places you name” is on here and
   the day is not over. A greeting may end before it lists that Heinzel. In that case the sender asks about that move
   and Heinzel alone, without any place names or points. Only a signed answer confirming it is active allows the
   sender to check again and send the places. The new home checks its own side at its door again and holds the
   same lock as retirement while taking the places. A retirement defers delivery until restoration within the day.
   What no longer holds settles it. The places stay and the person is told. Of a Heinzel that no longer lives there
   nothing is said.
   When the sender writes down that the Heinzel has gone, it records a single first attempt for its places. It
   consumes that record before trying to mark the offer. Only the process that saw the move finish may send places.
   It keeps the start time on a monotonic clock in memory and closes the offer there before writing any refusal or
   expiry. A service rebuilt in that process may resume an unused first attempt or, in the first minute, retry a
   signed “Not now” once if both clocks agree. A new process cannot know whether the old one saw the day end while
   the disk was read-only. After a process restart or reboot it leaves the places behind and says what stayed.
3. **What.** For each place that a task on a trigger asks for, also a paused one: its id, name, distance, town, time zone,
   the id of its point, and the point as hz has it, with two decimals. The exact middle stays on the person's device; hz
   never had it. A side of a task that is only remembered, and a task that is over, take nothing along. **Ten places** come
   along by one move at most, so that one Heinzel can't fill the fifty there are; of the others only the names go. Only a
   name goes, too, for an id that came along from another workspace and means a place the person had here already, or none:
   where that place is, the next home never hears, not even when it is the one the id came from.
4. **Who may send them.** The door is open to a connected workspace that shares everything, for a Heinzel that lives here
   and whose last move was this one, from that workspace, as long as Heinzels may move between the two. The new home reads the triggers itself and leaves out what none
   of them uses.
5. **What the answer says.** Which places have come, whether “Places you name” is on, that the triggers go by name for the
   others, which ids no trigger there asks for any more, and whether the Heinzel still lives there. It is the same whether a place is new or was there before, wherever that one is, and also when the list is
   full and the place could not be named: a paired Mac could otherwise guess points until one fits, or fill the list and
   try names. The first answer to a move is kept beside it and repeated word for word; then the door is closed, nothing is
   compared or written any more, and a place that was forgotten since stays forgotten. What can't be written there now, also
   on a full disk, is answered with a signed “Not now”.
6. **The way.** That of the move ([0219](0219-two-workspaces-of-one-person-are-connected-directly.md)): `https` with a
   checked certificate and TLS 1.2 or newer, only to addresses of a private network, with question and answer signed by
   the keys both sides got when the person connected them. Two workspaces on one computer talk without `https`, inside
   that computer.
7. **What is there stays.** A place with the same id, the same name or a word for the same is never changed. Names are
   compared as they look: full width and signs that can't be seen make no other name. The trigger then goes by that one.
   For each Heinzel apart, hz notes beside the places the id its trigger knows, the name, and which place here it is, and
   no point; so a later Heinzel changes nothing for the tasks of the first. A name is noted without signs that can't be
   seen. While there is none, the trigger goes by the place of that name as soon as the person names it. The task itself is
   not written anew, for its record has to fit when the Heinzel moves back.
8. **What the person hears.** At the new home the page of the Heinzel says which places its tasks miss there, for as long
   as they do, and what comes first: to switch on “Places you name”, or to forget another place when the list is full. For
   a day it says which ones stand at another point there. At the old home it says for a week which ones did not go along,
   and what helps: to name the place there, once the switch is on, or, for an older hz and with the switch off at the old
   home, to set the task anew. One that is retired there before its places have gone gets them when it is restored within
   the day; when it is restored later in that week, the old home says then that they did not go along. The old home never
   says which places the other one has or lacks, for it isn't told.
9. **After the move** a place that came is one of the person's places there, like any other. They change or forget it in
   Settings, Places. It stays when the Heinzel moves on, for other tasks may use it by then. The names that were noted go
   when the Heinzel is deleted for good.

### Consequences

- Good, because no file, record, queue or log ever holds the point for the move: it is read from the list of places,
  sent, and written into the other list.
- Good, because a further word of this kind can wait for the same greeting.
- Bad, because the point is on one more Mac, and in its backups.
- Bad, because a device measures no exact middle for a place that came: until the person says “I'm at home now” there
  once, “home” is right to about 800 metres.
- Bad, because a cut between the last word and the places leaves the Heinzel there without them and without their names. Its
  task says so itself, and has to be set anew.
- Bad, because for some seconds after a move, or up to a day when the new home can't take them, its tasks there wait for
  their places.
- Bad, because the old home doesn't learn that a list is full there; only the page at the new home says so.
- Bad, because a place the new home named by a move goes back with its point when the Heinzel does, and one it had before
  goes back by name alone. So a sender who gets its Heinzel back can tell the two apart, but never where a place is.

### Confirmation

`heinzel_moves_places_test.py` moves a Heinzel between two workspaces: a made-up phone comes home and wakes it at the new
home and after the way back, each move that comes to nothing sends no place, and the point is searched for in every log,
record, file and other request. `heinzel_moves_places_door_test.py` knocks at the door as a paired Mac that guesses,
repeats and claims, and `heinzel_moves_places_later_test.py` changes each permission and fact while the places wait. They
fail when a point is found anywhere, when an answer depends on a place that is there, or when
such a place changes.
