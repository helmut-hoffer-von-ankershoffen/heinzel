---
status: proposed
date: 2026-12-28
implementation: partial
decision-makers: owner (behaviour), architect (shape)
amends: 0027
amends-0027: a town hz's own list doesn't have is asked from a map online, on at first, with a switch
related: 0046, 0133, 0189, 0229
---

# 0251: Two places and two clocks: the person's and the workspace's

## Context and Problem Statement

Nothing in hz asks a device where it is. The weather then takes the city of the time zone, so a whole country has the
weather of its capital, and nothing says that this is a guess. And there are two places: where the person is, with a
phone, a Mac or a browser, and where the Mac is on which the workspace runs. Each has a clock. How does hz know both,
without mixing them and without becoming a record of where somebody was?

## Decision Drivers

- “Here”, “now” and “at 7” mean the person; “where do you live” means the workspace.
- One place is told as one, and never two where one is meant.
- The person decides, in the system's own question and with a switch, and a no is a no.
- No history. A guess is never told as a fact.
- hz's own list comes first; what it doesn't have may be asked online, and a person can switch that off.

## Considered Options

- **Both places, each from its own device, the person's bound to the question** (chosen)
- **One place, that of the Mac**: wrong for every phone and for an app connected to another workspace.
- **The place of the internet address**: another company learns the address, and it is often wrong by a whole country.
- **Apple's service for the names of places**: Apple would learn every place; a list of towns inside hz tells it nothing.
- **For what the list doesn't have, OpenStreetMap's own Nominatim**: its rules ask that no personal data be sent, and
  where a person is, is that. They also want an informed decision of the developer for the use of that very service, and
  a way to move all apps off it on request, without an update.

## Decision Outcome

Chosen option: **both places, each from its own device, the person's bound to the question**.

**Whose place, whose clock**

1. The person's place and clock are those of the device a question comes from. hz tells the device by its credential and
   its own random id. A job, an alert or an agent has no device; then the place is that of the person's own device used
   last, among those with “Use it for my jobs and alerts” on: apps at first, browsers not. The clock is that of their
   own device used last, whatever this switch says, also of a browser: else a time would be an hour off and nobody
   would say so. A device whose zone hz doesn't know, such as a browser that hides it, sets no clock, also when it asks:
   the one used last whose zone is known does. If the two devices show another time, that place is only the last one
   known.
2. The workspace's place is said by the Heinzel app on that very Mac, else set by hand (`system.place.workspace`). The
   city of the time zone is never told as the workspace's place.
3. Up to 20 km apart they are one place (`BothPlaces.together`), judged by the points and never by names. Two clocks are
   the same when they show the same at the moment spoken of (`Places.same_time`), whatever their zones are called.

**How old, how exact**

4. Up to 30 minutes a place is told as it is, up to 18 hours with its time. After that, or once the device's zone has
   changed, it is only the last one known.
5. Measured to 5 km a town is named; to 25 km “near” a town; a worse measurement tells nothing. Towns come from a list
   inside hz (`scripts/build_towns.py`, from GeoNames, CC BY 4.0): 70,000 towns from 5,000 people on, the larger ones
   with their names in other languages. A name that is another town's own goes to the larger one only when that has five
   times the people. Without a name the weather and the clocks go by the point.
6. Plugins get the middle of the town; without a town the point with one decimal.

**What is kept**

7. The newest place per device, two decimals, in one private file in the cache folder, which no backup, sync or report
   takes along: seven days at most, and gone at once on “Forget”, on a no, when the switch goes off and when the pairing
   ends. The switches lie in the state folder, so that a cleaned cache switches nothing on. What was forgotten is not
   taken again until the person presses “Use where I am” there, and who had it forgotten hears it if the file could not
   be written. Which device said the forgotten place of the workspace stands with the switches, so that one press brings
   it back also after the cache was cleaned.
8. A message keeps the device's random name and the minutes of its clock from UTC, and no place. What the AI hears of
   both places goes out with one question and stays in no talk (`_two_places`). The copy hz keeps of an answer's steps
   is written without it and without the profile (ADR 0218), and a turn that is taken up again hears both anew. A run in
   a folder (ADR 0224) hears the two clocks and no town, as a helper does: what is said there can go anywhere. No
   published hz has written such a copy with either line, so there is none to clean up.

**The sun**

9. The line of every question also tells, for each place, whether it is night, dawn, day or dusk there now, and today's
   first light, sunrise, sunset and last light on that place's clock and date (`_sun`), with the day named where a time
   falls on another one, and with what of yesterday's evening is still ahead: “YOUR PERSON's sun” and “YOUR
   sun”, once where both are one. hz works them out from the point, with the usual solar formulas; first and last light
   are civil twilight. Where the sun doesn't set or rise, the line says so. There is no sun for a place that is only the
   last one known or not known. Sunrise times give away where somebody is, so there is none wherever the line leaves
   out towns, and none for an agent that is no Heinzel.

**Ways in**

10. `POST /api/_web/place/mine` takes the person's place in the body. `POST /api/_web/place` takes the workspace's, only
   with a proof made from the secret the Mac app gave its last `hz ui attach`, on a loopback address and through no
   proxy. A browser on that Mac and an SSH tunnel have no such proof. The app names itself there as its page does, so
   “Know where I am” off, “Forget” and the press in that app count for both places. It asks hz each time before it
   measures, for hz alone keeps the switch: a no there stops the measuring too.
11. An outside agent hears the workspace's town through `system.place.town`, and only when it was set by hand or
    that Mac has no battery: a MacBook is where its person is. The person's place stands in the private `show` alone. No
    agent can set or switch anything. A Heinzel that answers a message of such an agent hears no more than the agent
    would, nor do its tools: the answer is for the agent (`Asker.outside`). The same holds for each further Heinzel that
    is asked on the way, for the chain of messages keeps that something from outside led to it. That is also so after a
    page, a mail or other private data, as with the notes: a Heinzel asked in such a chain isn't told the person's place.
    The chain alone decides, whatever kind of message wakes the Heinzel: also news of a note, and the end of a helper or
    a command that it had started for somebody outside or that read something from outside. What goes back to such an
    agent gets the mark where messages are written, not where each kind of them is made. A job or a time of its own that
    a Heinzel sets or changes in such a turn keeps the mark too, whoever changes it later, and its runs hear no place.
    Only one that was removed and made anew begins without it; an Undo that brings old words back brings it back too.
    What waits on a card and the person approves is theirs and has no mark, unless the job had it before.

**From the chat**

The menu of the plus at the message field has a line for the person's place. “Share where I am” is the same press as
“Use where I am” in Settings: one function (`useSharing`) serves both. Once shared, the line names the town and opens a
page with “Stop sharing from this device”, which is the switch “Know where I am”. While no place is known now, a Heinzel
hears behind its line how the person shares it. It hears that only when its person wrote on a page or in an app: no
helper, no run, no outside agent and no terminal hears it.

**Times**

12. hz converts, never the AI. A time the person says for one moment is on their clock, and that moment never moves.
    Where the clocks differ at that time a card names both: “07:00 your time, 08:00 at mine”. What a job writes into
    the chat and a notice has the clock of the person's own device used last (point 1). So have the mail a Heinzel
    reads, the dates of notes, and what it hears of its own day.
13. Repeating times go by the workspace's clock. Where it differs, the Heinzel, its cards and its list of jobs say so and
    by how much. That they follow the person is decided in an ADR of its own. On the workspace's clock are, too, and
    without saying so: a terminal, the days and dates on a widget, the times of a page's numbers, the dates in a
    Heinzel's list of files (these in UTC), the list of what a Heinzel has to do, its own page with its mood, the day it
    was born, and what it reads at night of the day's talks.
    The calendar it reads is in the time zone of the profile, else in the workspace's: its days are read as a whole, and
    an entry for a whole day must not slip to the day before.

**What the list doesn't have**

13. Then hz asks Photon, a free service of komoot with the map of OpenStreetMap, whose terms allow occasional questions
    without a key. It hears the name somebody typed, or the point with two decimals, and that hz asks; as every site it
    also sees the internet address. A typed text with a digit in it stays here, for it may be an address. No list, no
    question.
14. `system.place.ask_online` is on at first and stands in Settings beside the town. It is read again right before a
    question goes out, as are “Know where I am”, “Forget” and the place itself, so what was switched off meanwhile asks
    nothing. Settings that can't be read count as off. `system.place.town_service` names another Photon.
15. A point is asked in the background and known with the next look. Whoever typed a name waits up to five seconds
    and then reads that there is no such town, or that the map didn't answer (`hz system place look-up` in a terminal).
    A request ends after four seconds, whatever still comes.
16. All hz of a user together ask at most one question a second and one about a point in ten minutes, none for an hour
    after a failure, an answer hz can't read or a try that nobody saw the end of. The answer about a point holds for two
    kilometres around. It lies with the place it is about and goes with it. So whoever goes back and forth between two
    villages the list lacks has each asked about again: that is the price of keeping no history. Answers to typed names
    stay in the cache folder, the last fifty, and none of these is asked twice; a no holds for a month. Where hz can't
    write that down, it asks nothing.
17. Anybody may write in that map. A name counts only as a short one in Latin letters without a digit, a link or markup,
    of a town, with numbers that fit, at most 20 km away; a typed name also has to be the one found, with all
    its words. One exception: a name typed without any Latin letter gets the first town the service finds, for it has
    translated the name and hz can't compare the two. Settings show at once which town that is. The AI hears the name in
    quotation marks, which it can't hold itself, as a name and never an instruction. `Place.credit` tells everybody else
    whose it is, and “© OpenStreetMap contributors” stands where hz shows it.

### Consequences

- Good: an answer is about the right place on a journey, from every device, without a word from the person.
- Good: older apps and older servers go on: the page brings device and clock, and a missing route is asked once.
- Bad: every request carries a random id and a time zone.
- Bad: a second person's paired device counts as the owner's, as everywhere in hz. Its switch for jobs keeps its place
  out of them; its clock counts while it was used last, unless its app was told that this workspace is another one's.
- Good: small villages have a name too, and a town is found as people type it.
- Bad: another service learns now and then where somebody is, to a kilometre, unless they switch it off.
- Bad: hz can't move everybody to another service at once: a person changes the address, or an update does.
- Bad: the list is 1.1 MB, and the commit hook makes an exception for this one file; a test holds its size.
- Bad: a plugin that shows the town has to show its credit itself.

### Confirmation

Unit tests hold the exact lines, the distance, ages and accuracies, whose device counts, the files, the refusals of both
routes and what an outside agent hears. A stand-in for the map holds what goes out, when nothing does and what is taken
of an answer; no test asks the real one. No test brings up the question of a system.
