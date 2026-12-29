---
status: proposed
date: 2026-12-26
implementation: built
decision-makers: owner (behaviour), architect (shape)
amends: 0193, 0202
amends-0193: what stands in a file or a photo counts as a stranger's words, also when the person sent it themselves
amends-0202: a turn may carry pictures, also over Claude Code
related: 0162, 0180, 0192, 0194
---

# 0214: Files and pictures are things a Heinzel has

## Context and Problem Statement

A Heinzel could read mail, calendars and web pages, but not the one thing people hold in their hands: a letter, a
receipt, a photo, a folder with last year's bills. A file from outside is also the oldest way into a computer: whoever
wrote it chooses every byte of it, and the words in it can pose as an order. And a picture costs AI every time it is
sent. How does a person give a Heinzel a file, what does the AI get of it, and what can the file do?

## Decision Drivers

- Adding, sending and asking again must feel like any other chat.
- Nothing about a file may reach the AI before it is sent, and nothing about a photo that is not in the picture.
- A broken or evil file harms nobody.
- The second question about the same file must not cost what the first one did, nor take longer.
- An answer about a file says what of the file was read.

## Considered Options

- **A file is a thing with an id, opened by a process behind a fence** (chosen)
- **The file goes to the AI as it is**: little work, but each question pays for it anew, and a broken file is opened
  with all rights of hz.
- **The AI gets a path and reads by itself**: only Claude Code and Codex can, and hz could not say what was read.

## Decision Outcome

1. **A file is a thing with a short id**, a name, a kind, a size and where it came from. Tools take and give the id,
   never a path and never bytes in text. hz tells the kind by the first bytes, not by the name.
2. **Adding is not sending.** A file or a photo waits beside the field, goes with the message, and is gone after a day
   if it was not sent; a folder is given with the press (7). What went along stays with the chat until the person takes
   it away; then hz deletes it, the message keeps its words, and the AI is told that it is gone.
3. **hz opens photos and PDFs in a process of its own** with a sandbox that is closed by default: no network, no
   file of the person, no other program, no question to a service of the Mac, and limits for time, memory, pages and
   pixels. hz keeps and shows only its own drawing of a picture, so where a photo was taken and with which camera
   never leaves that process. This exists on a Mac only. Elsewhere hz takes texts and tables and says so.
4. **A file stands in the talk right above its message while it is talked about, and is only named after that.** A photo
   goes as a picture with 1,000 pixels on its longer side, which is enough for a page of print; a PDF as its words, and
   only its pages without words as pictures; a text and a table as they are, the table added up. What is longer than
   48,000 characters is read on with a tool. There, and always in the same words, it is what an AI company can store
   with the rest of the talk (ADR 0203): the next question reads all of it for a tenth. After a break longer than the
   store holds (an hour on a Claude plan, else five minutes), and beyond 64,000 characters or twelve pictures, a file is
   only named, and the Heinzel reads it again when a question needs it. A model that holds little gets less with the
   message, 8,000 characters at least, and reads on: hz can shorten what it read, not what came with the talk.
   When nobody says how much a model holds, all 64,000 go along: less would be a loss with most models. These amounts
   are worked out, not tried with a real small model.
   Two other ways were built and measured first.
   Naming a file from the second question on: in 8 of 12 cases that question cost more than the first, for it took one
   request to see that the file was needed and one more to carry it again. And all files in front of the conversation:
   each new one moved the talk behind it, which then was paid anew. Already there a later question about a photo took
   one request instead of two and cost 0.05 cents instead of 0.13 (Haiku over Claude Code).
5. **A PDF is not handed over as a document**, also where an AI would take one: that costs the words and a picture of
   every page. The Heinzel asks for the picture of a page when it needs to see one.
6. **hz counts, not the model.** A table comes with its columns added up over all rows that were asked for, a search
   says in how many pages or files it looked and which it could not search, and a term is counted by hz.
7. **A folder is given to one Heinzel, to look or to look and change.** The person picks it from a list of folders,
   sees how many files it holds, and chooses: "Look" is chosen already. The press gives it, to this Heinzel alone and
   until it is taken back on the Heinzel's page or, before the message went, by taking it out again. The file tools list,
   search and read in it; none of them writes. What a Heinzel changes there it changes by a command, and whoever runs one
   asks `folders_of` in `_given_folders.py` at the beginning of each run. Every part of a path is opened from the one
   above it and never through a link; hidden files, the Library and the whole home folder stay closed. No agent and no
   other head sees the list of folders, gives one or takes one back. A folder that was sent before there were two choices
   is one to look at.
8. **What stands in a file is its writer's words**, also when the person sent it. The turn is treated as one that heard
   a stranger (ADR 0193): a change of the Heinzel's own work then waits on a card. It is the person's own data as well,
   so a later run that nobody watches and that hears the answer can carry nothing out.
9. **A picture is not written into the record of a turn.** A word stands in its place, so the photo is gone when its
   file is. The words read from a file stand there like any other result of a tool, for as long as those are kept.
10. **A given folder can say how work is done in it** (28 December 2026). hz takes `AGENTS.md` and `CLAUDE.md`, and `GEMINI.md`
    where there is neither, from the top of the given folder down to the place that is worked in, and nothing above the
    given folder. Two with the same text count once. A line `@file` takes in another file of the folder, up to five deep.
    Links are not followed: hz looks where one leads and opens that file only if it is in the folder too. What looks like a
    key is taken out. hz says of each file it does not take why.
    - **When.** The talk names the files at the top of each folder, always in the same words. The text comes with the first
      tool answer that has to do with the folder, once in each turn; a file further down when something below it is
      touched. A call that would change something or run a command is not done yet: the model gets the text and is asked to
      make the call again. So nothing changes before the instructions were heard. All files on one way have 32,000
      letters, the nearest first. If hz can't read the files, or a list of who changed them, the call is done without
      them: the model hears that once in the turn and is asked to tell the person. A tool that needs this very list for
      its own work, as `file_read` does that of the given folder, refuses the call and says why.
    - **What it counts for.** For how the work there is done, and for nothing else. It opens no data, place or tool, and is
      no wish of the person's. The turn is marked for it exactly as for `file_read` of the same file (8), before the model
      hears a word of it.
    - **Whose text.** What the person changes counts at once. What a Heinzel or a command of its changed, or what the Mac
      marks as downloaded, waits for the person's yes to exactly that text, and the one from before goes on counting. A
      link that turns up in a folder where Heinzels worked waits too, for hz can't tell who made it; so does a file that
      takes in another one through such a link. The same holds wherever hz can't tell: a look at the folder did not get
      to the file, for it has more than 100,000; without copies, above 20,000 files, only the time of the last change on
      the disk is new; a command gave the file a second name elsewhere (`ln`), and it was changed since; or the file is
      among the notes or skills, which no list of changes covers. A folder in the shared `Files` is judged by the list
      of `Files` as well. If the person brings back what a file was, whoever had made that counts: a text of a Heinzel
      waits again. A file can stand in two lists, that of a given folder and that of `Files` or of a given folder around
      it. If the one in which something was brought back does not say who had made that, and the other one ever noted a
      Heinzel at this file, hz can't tell. A text that is only touched or saved again stays whose it was. What a command
      removes is gone, a whole file or one that an `@file` took in: the rest counts as before, and no text of another
      comes in by that. The control journal of the chat keeps each text once by its fingerprint, which one was taken when,
      and what each answer had.
    - The runs of jobs and sub-Heinzels have no given folders, so there is nothing for them.

It is on for everybody since 28 December 2026, by the owner's decision, and the switch `heinzel_things` in Settings turns
it off (ADR 0115). Until then it was behind a flag of that name.

### Consequences

- Good, because a photo or a letter can be asked about like a mail, over every AI way hz has.
- Good, because a second question about a file takes one request and pays a tenth for the file.
- Bad, because a question about something else, right after a file, pays that tenth too.
- Bad, because the store looks back only so far: a message with about ten pictures or more pays for the talk before it
  once more.
- Bad, because the first file in a chat brings its tools along, so that question pays for hz's rules and tools anew.
- Bad, because hz can't tell whether a model of an AI plugin takes pictures; one that doesn't refuses the message.
- Bad, because a HEIC photo needs a page that can turn it into a JPEG: Safari and the app can, Chrome can't.

**Left for later.** Files a Heinzel keeps and shows, attachments of mail, a page a search has opened, a picture on Today. Not planned:
making pictures, Office files, changing a PDF, sending a file away.

### Confirmation

`tests/unit/modules/heinzel_thing_fence_test.py`, `tests/unit/modules/heinzel_thing_operations_test.py` and `tests/unit/modules/heinzel_thing_turn_test.py`.
For the instructions of a folder: `heinzel_instructions_test.py` which files count, `heinzel_instructions_turn_test.py`
when they are heard and that a hostile one gets no further than `file_read` of it, `heinzel_instructions_kept_test.py`
what waits, `heinzel_instructions_makers_test.py` that a text waits as well where hz can't tell who wrote it.

## More Information

`_thing_reader.py` and `_thing_fence.py` open files, `_thing_journal.py` keeps them, `_thing_folder.py` reads folders,
`_thing_tools.py` is what the AI gets, `_thing_operations.py` what the page calls. `_instructions.py` finds the instruction
files, `_instruction_turn.py` gives them to a turn, `_instruction_kept.py` says which text counts, `_file_makers.py` and
`_space_maker.py` who made a file what it is. The fence is tried with a script that
does what a broken picture could make the process do (`heinzel_thing_fence_test.py`).
