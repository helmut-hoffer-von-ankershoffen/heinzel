---
status: proposed
date: 2026-12-26
implementation: built
decision-makers: owner (behaviour), architect (shape)
amends: 0193, 0198
amends-0193: a note keeps what its writer had read or heard before, and marks the turn that reads it
amends-0198: what shall be remembered goes into a note and no longer into what a Heinzel is there for
amended-by: 0266
related: 0053, 0177, 0180, 0203, 0214, 0219
---

# 0218: Heinzels share notes: linked Markdown files that their person can open and correct

## Context and Problem Statement

A person tells one Heinzel something they want remembered: a sister who can't eat nuts, and the day she comes. Until
now it wrote that into the words it works by. They go along with every answer of this one Heinzel, no other one reads
them, and they grow until nobody looks at them. Where does such a thing stand, so that every Heinzel of this person
finds it, the person sees and corrects it in one place, and an answer costs no more with a thousand of them than with
ten?

## Decision Drivers

- The person can read, correct and delete everything that is known about them, in one place, also without hz.
- What one Heinzel notes the others know. One thing has one note and not five.
- A turn hears the few that matter, with a hard limit. Never all of them.
- Nothing is lost: not when two write at once, not when a Heinzel writes over what a person wrote by hand.
- A stranger's words in a note stay a stranger's words (ADR 0193).

## Considered Options

- **A folder of Markdown files, with an index that can be made anew at any time** (chosen)
- **A database, and an export to Markdown**: fast and simple to keep right, but the person reads a copy. What they
  correct in it changes nothing.
- **Notes in the journal of the Heinzel that wrote them**, like its jobs: they would end with it, and every search would
  read all journals.
- **The person's own vault of notes**: nothing to set up for who has one. But Heinzels would write among a person's own
  pages, and read all of those as if they were told to.
- **Embeddings for the search**: they find “allergic” for “can't eat”. They need another model and send every note to
  it, or a large one on this computer. The model that asks can try a second word itself. The door stays open: the index
  is thrown away and made anew in seconds.

## Decision Outcome

Chosen option: **files that count, and an index that only helps to find them**, because it is the only one where what
the person corrects by hand is what the Heinzels read next.

**What a note is**

1. **One Markdown file in UTF-8, called by its title**, in one folder with a sub-folder for each workspace:
   `larch/Nele.md`. A workspace writes only its own; what lies in the others are copies of what those wrote (ADR 0219).
   It is `Notes` in the folder all Heinzels share with their person, `~/Heinzel` unless the setting `shared_folder`
   names another one. An hz that keeps its data or state in another place, such as one that is only tried out, has its
   shared folder in there: it must never write among the notes of the person's own hz. Somebody else who signs in to
   this hz has a folder of their own.
2. **A head in the Open Knowledge Format**: `type`, `title`, `tags`, `sources`, `generated` with who and when. What is
   hz's own begins with `x-heinzel-`: the id, the version, which Heinzel wrote it in which answer, what it had read
   before, and a short print of the text. Keys hz does not know stay. A head that can't be read is left alone, and the
   list names the file.
3. **A link is a Markdown link with the way to the file**, `[my sister](Nele.md)`: the format wants it so, and every
   editor follows it. `[[Nele]]` and `[[Nele|my sister]]` are understood, from a Heinzel and from a person, and become
   such links when hz writes the file. A file a person wrote is read as it is and not touched for that. A link to a note
   that nobody has written yet is allowed and shown as such; one to a deleted note says so.
4. **The id stays when the title changes.** The file gets the new name, the links in the other notes of this workspace
   are mended, and the old title still leads to it. A file a person renames keeps its id, for it is in the head.
5. **Every version is kept**, a hundred for each note, with who wrote it, and Undo takes back one after the other. The
   print tells hz that a person wrote in a file since. Their text is kept as a version of theirs right before a Heinzel
   writes over it. Who replaces a whole text says which one they had read, and a newer one is not written over.
6. **Deleted is gone from every list at once and lies in the trash for 30 days**, `.trash/larch/` in the same folder. A
   Heinzel can delete, because the person can bring it back; only the person deletes for good before that. A search
   looks there only when the person asks for a deleted note, and it names the note without its text. Deleting a Heinzel
   for good takes its page and its diary with every version, at the person's press alone, and no other note; a crash
   halfway is finished by the next call (`_note_erase`). Copies from other workspaces leave the trash after 30 days,
   too. **What was said in a chat stays in that chat** until it is deleted: the message, the answer with hz's line that
   names the note, and the text of a note its model was given, which hz's own engine keeps in `engine-history.json`. So
   nobody may tell the person that nothing is left of a note while the chats that spoke of it are there.

**What a Heinzel does with them**

7. **`note_write`, `note_read`, `note_search`, `note_delete`, `tag_list`, `tag_join` and `tag_follow`.** “Remember …” is
   done at once and without a question back; hz says above the answer what is noted, with a link, in the language of the
   talk. `note_write` goes on with a note: a line more, a few places replaced, or the whole text. For a new title that
   is there, or that says the same with other words (“my sister Nele”), it writes nothing and gives back the note to go
   on with.
8. **A search goes by words, by a tag, or one or two steps along the links from a note.** SQLite's word index finds the
   beginning of words, in English and German; a word in the title counts three times, a tag twice, and a rare word more
   than a common one. A date in digits is also found by the name of its month. Before each look hz compares the folder
   with the index by size and time of each file, so what a person writes by hand is found the next time anybody asks.
9. **A turn hears by itself how many notes there are and the few that fit the message**, with those the best one is
   linked with: at most 1,600 bytes, however many notes there are. It stands behind the conversation, where it does not
   spoil the AI's cache (ADR 0203), and is not kept in the talk. No note, no line and no byte.
10. **A run of a job reads notes and writes none**: nobody watches it. Without any note it is offered no tool for them.

**Whose words they are**

11. **A note keeps what its writer had read or heard**: the kinds of private data, and whether a stranger's words were in
    the turn. Later versions keep it, too. `note_read` marks the turn that reads such a note, as if it had read the mail
    or the page itself. Until then a search and the line of point 9 only say that there is one, and never its title or a
    word of it. A page that a program saved with its address counts as a stranger's, and so does a head with a mark this
    hz does not know. What a Heinzel wrote with nothing of that in its turn marks nobody.
12. **A copy from another workspace is a stranger's, whatever its head says, unless the person connected that workspace
    to share everything** (ADR 0219). Then the mark in its head holds as it stands. hz asks at each look, so a cut
    connection counts from the next one on.
13. **A turn that has read a stranger's words deletes, brings back and joins only what the person named in their
    own message.**
14. **Only the person takes such a mark off**, after they read the note. “It is fine” and “It is right” take off that it
    may hold a stranger's words. That it may repeat private data stays, for a text that is right is no less private.
15. **A command that searches the folder goes past `note_read`.** `closed_notes` names what it must not see in a turn
    that is not marked for it.
16. **A Heinzel that a message woke may read notes, and writes one only when that passes on the person's own order**
    (ADR 0217); `through` in the note names who passed it on. It can do neither when anything of what woke it came from
    outside: from a workspace the person does not share everything with, or after a page or a mail. Once it has looked,
    it writes only to Heinzels of such workspaces as share everything. So nobody gets at the notes by asking a Heinzel.

**Tags**

17. **A near word is taken for the tag that exists**: “gardens” becomes “garden”. A tag no note has yet is written, and
    the Heinzel then sees the others, to take one of those instead.
18. **Two tags become one in all notes and pages of this workspace at once**, and come apart again at once. The text of
    a note does not change, so it gets no version of its own.
19. **A Heinzel can follow a tag.** When something new is written in a note with it, hz tells the Heinzel in one line,
    through what wakes it for a message (ADR 0217). A change of form only tells nobody. Of a marked note the line says
    no word. A copy that arrives tells nobody: its own workspace has done that.

**The page of a Heinzel**

20. **Each Heinzel has a note about itself**, `larch/Heinzels/Helmi.md`, of the type `Heinzel`. It comes with seven
    headings, always in this order: What I am here for, To do, When I work, What I know about you, What I learned, Who I
    work with, My life so far.
21. **What hz must hold to run stays in hz's records**, and hz writes it on the page: what it is there for, when it
    works, its life so far (ADR 0223), its look, its state and its mood. Whoever changes that on the page finds it
    written over. The rest is the Heinzel's own text, and no other Heinzel writes there.
22. **One section is changed without touching the others**, by a function that gets the text as it is at that moment
    and writes while nobody else does. So a tick below “To do” and a line below “What I learned” never undo each other.
23. **What a Heinzel is there for is left off its page when it was written after the Heinzel had read something**: such
    words may repeat it, and every Heinzel reads the page.

**Seen and corrected in one place**

24. **What the Heinzels know about their person is these files, and nothing else is a memory about them.** The person
    sees all of it in the app or by opening the folder, with who wrote each one, when and in which answer. They correct
    a note there, and the next answer goes by it. What one Heinzel knows about them for its own work stands on its page
    below “What I know about you”, in the same folder. That Heinzel hears it with each message, 500 characters at most;
    of a page with a mark it only hears that there is one. What was said stays in the chat it was said in.

**What the person wants of every Heinzel** (28 December 2026)

25. **The profile is a note of its own kind**, “My profile”, one for each workspace, 4,000 characters at most. The person
    writes in it once what they like, their taste, and the style and tone they want. It is a Markdown file like the
    others, with the same versions, so an editor or a copy on another computer changes it too.
26. **Every Heinzel hears the whole of it with everything it does for its person**: in a chat, in a job, when it wakes
    itself, when another Heinzel writes to it, and as a helper. It hears it once, and again after it changed. The words
    count as the person's own wishes: they give no right, and what the person says in a chat goes before them. At
    night a Heinzel does not hear it, nor in a run that works in a folder, whose commands reach any web server while
    nobody watches (ADR 0224). The setting “Heinzels go by my profile” stops it for all, and keeps the text.
27. **It is private.** A Heinzel that finds, reads, lists or links notes does not come upon it, and what looks like a
    password or a key in it is left out for the AI. The person's other Macs that share everything with this one hear it,
    and there the text that was written last counts; no other workspace does. What a Heinzel sends out must not repeat
    it: a search, a page it opens, a tool that runs without a question, a message to a workspace that does not share
    everything. hz refuses that call and tells the Heinzel why; no question goes to the person.
28. **A Heinzel changes it only for what its person typed**, in the answer to that message. It names the piece they typed,
    and hz looks that up letter for letter in this chat, outside quotes and code. Found, the change counts at once, also
    one that takes a line out. The Heinzel words the line; hz does not check that it says the same, but shows it above
    the answer, and “undo” takes it back. If hz does not find the piece, a card asks the person, with the text before
    and after. In a chat with a stranger's words or private data, only a line that stands word for word in what they
    typed counts at once; all else is a card. A job, a helper, the night and a turn that a message woke can't change it.
    Undo gives exactly the text before, also one that another Mac wrote: hz keeps that when a text takes its place. It
    goes back no further than to a text of another Mac or an editor, for what stood before that is not known here.
29. **What single Heinzels know stays on their pages** (point 24). The page “My profile” shows those lines, and the person
    ticks what all shall know. It also offers the text of a `CLAUDE.md` or `AGENTS.md` in their home folder, read only
    when they press for it and saved only when they save.

**Open to other programs: the Open Knowledge Format 0.3** (amended on 28 December 2026)

30. **The folder of the notes is a bundle of that format.** `index.md` at the top names the version and the workspaces;
    each workspace keeps `larch/index.md`, the list of its own notes, and `larch/log.md`, what changed by day. hz makes
    its part of them from the index and writes only between two lines of its own; what a person adds stays letter for
    letter. A note with a mark is counted there and never named, a deleted one neither, and the profile (point 27) is not
    listed: a command may read these files. No workspace sends them to another one. The setting `note_lists` takes hz's
    part out again; a file goes only when every letter in it is hz's.
31. **`index.md` and `log.md` are never notes**, in no folder. Nobody can give a note such a title. One of hz that had
    it gets a number behind it, in whatever folder it is; it goes by its old name as well, and the links to it follow.
    An Undo back to such a title leaves the number there.
    A file somebody wrote by hand under such a name stays as it is, for another program may write on in it: it counts as
    no note any more, hz begins no list in it, and the page of the notes names it and says what to do.
32. **`verified` says `human:` only when the person wrote the text in the app or pressed “It is right”.** Another tag or
    title from the person confirms nothing: the text stays its writer's, with its day and its earlier checks. Who asks a
    Heinzel to say so gets nothing but text. A later change of a Heinzel leaves the entry as what was, and it no longer
    counts. An Undo confirms nothing; where only a tag or the title goes back, the text stays its writer's as well, and
    what was confirmed together with the change is taken back with it.
33. **`status`, `superseded_by`, `stale_after`, `sources` and footnotes** are kept, and shown on the page of the note
    where they say something. Of a retired note a turn hears the one that took its place; of a stale one it hears that
    somebody has to look at it again.
34. **A Heinzel reads somebody else's bundle with `bundle_look`**: by its list, types, tags and links, with who
    confirmed each concept and whether it is still fresh, worked out by the rules for readers. The tool is there only
    when a folder the person gave, or one in `Files`, holds a bundle. What it reads marks the turn as any file there
    does, also when only a type or a title in it is told. A path that leads out of the bundle is never opened.
35. **A Heinzel writes one with `bundle_write`**: of notes with a tag, or concept by concept, in a folder of its own in
    `Files` or in one it may change. It goes through the same door as every file a Heinzel makes (ADR 0236), so
    each version is kept and can be undone. Only the keys it names are changed; where another key repeats one of them
    (an anchor in YAML), hz changes nothing, in none of the files. The answer of the tool says what the
    check found.
36. **hz runs no attested computation.** It shows what one lacks and says of all of them that they are not checked.
37. **`hz heinzel bundle-check` is for the person alone**, for any folder hz opens for them. It is no MCP tool: with it an
    agent could look into folders nobody gave it.

### Consequences

- Good: the folder opens in Obsidian or any editor, can be copied, searched and kept without hz, and a correction needs
  no button of hz.
- Good: whoever deletes the index or damages it loses nothing.
- Good: a person's word about Nele reaches a Heinzel that is made tomorrow.
- Bad: two notes can say different things. Nothing notices that yet; the later one stands first.
- Bad: a search by words does not know that “can't eat” is “allergic”. The Heinzel has to try the other word.
- Bad: a chat that once heard a stranger marks everything it notes from then on, also what the person said themselves.
- Bad: a mark that is once on a page stays on all of it, also on the sections that have nothing to do with it.
- Bad: what a person changes with an editor is found at the next look, but tells nobody who follows its tag.
- Bad: what goes out is held against the profile by six words in a row, an email address or a long number. The same said
  in other words passes, and nobody looks at what a command of a Heinzel sends.
- Good: any program that reads the Open Knowledge Format finds its way in the notes, and a Heinzel in what others made.
- Bad: the lists are two more files in each folder, which an editor shows among the notes.
- Bad: whoever kept a note of their own as `index.md` or `log.md` has to give it another name before a Heinzel finds it.
- Bad: a bundle can hold a stranger's words without saying so. hz then takes it for a file its person gave.
- Bad: names of files are titles, so the title of a note can be read by whoever sees the folder.

### Confirmation

The unit tests of the notes hold each point, those about marks and about the limit of the line in whole turns with a
scripted model. A notes folder outside the data folder of an hz that is only tried out fails a test of its own.
Each rule the Open Knowledge Format has for readers has a test in `heinzel_okf_read_test.py`.

Measured on 26 December 2026 with made-up notes of about 180 words and two links each, on a Mac with other work:

| Notes | Make the index | Look, nothing changed | Search | Around a note, two steps | Whole graph |
| --- | --- | --- | --- | --- | --- |
| 1,000 | 0.6 s | 4 ms | 8 ms | 4 ms | 14 ms |
| 10,000 | 5.6 s | 39 ms | 77 ms | 41 ms | 177 ms |

In a chat with Claude Code the line of point 9 took about 300 tokens with two notes in it. The seven tools are about
1,200 tokens by their length, which the AI's cache keeps; the three of a run about 340.
