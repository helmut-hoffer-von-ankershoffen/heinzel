---
status: proposed
date: 2026-12-26
implementation: built
decision-makers: owner (behaviour), architect (shape)
related: 0162, 0180, 0193, 0214, 0216, 0217, 0218, 0224
---

# 0232: A person points with an @, and a Heinzel works on a copy

## Context and Problem Statement

A person could add a file to a message by uploading it. But most files they mean are on the Mac hz runs on already, in
the shared space or in a folder they gave. And a Heinzel could read a file and not hand back a changed one. How does a
person name a file, a note, a Heinzel or a connector in the middle of a sentence, and what happens to a file a Heinzel
works on?

## Decision Drivers

- The list follows each letter, also with 20,000 files, and opens none of them.
- Naming a thing gives no right to it, and a name in a text nobody chose is only text.
- The file a person gave stays as it was, and every result can be opened, saved and undone.

## Considered Options

- **A reference beside the text** (chosen)
- **The path in the text**, as terminal programs do: the model reads a path, and so would any text that was pasted.
- **The file's words with the message**: old as soon as the file changes, and paid for although nobody may need them.
- **A rich text field**: every other part of the message box, such as dictation, pasting and drafts, would change.

## Decision Outcome

Chosen option: **a reference beside the text**, because hz then knows what was chosen and the text stays text.

1. **`@` opens a list** of what this Heinzel may use anyway: files and folders of the shared space, of its given folders
   and of the talk, notes, the other Heinzels, and connectors that work. Only the signed-in person asks for it.
2. **hz keeps names in memory, never contents.** A folder is listed again only when its time on the disk is another one.
   Hidden names, the Library and links stay out. An answer waits 80 ms at most and says when more is to come.
3. **A message carries what was chosen**: a reference and the place of its `@`. hz refuses one whose name doesn't stand
   there. The journal's line names the folders meant, and the paths stay in the private body.
4. **Pointing opens nothing.** The Heinzel hears the name and reads the file with `file_read`, as it is then. Whether
   the folder is given is asked at each read. Naming marks nothing; reading marks the turn as before (0193, 0214).
5. **A file of the chat is changed as a copy.** `file_work` puts it into `Files` under a free name. The copy carries the
   mark of its words, so a command that sees it has no network. In a folder to look and change, the file itself changes.
6. **What the commands of an answer made or changed stands beside it**, as long as the talk: hz keeps each file as the
   answer left it, up to 20 MB and ten for each command, also one it can't look into, such as a Word file.
7. **Undo is the one of the record of changed files** (0224), in the shared space and in given folders. It goes back to
   before the answer. What stands there now is kept too.

### Consequences

- Good, because a file on the Mac is asked about without a copy, and the newest state counts.
- Good, because the message box stays a plain text field for all its other parts.
- Bad, because a question about a file costs one more request than one about a file that was added.
- Bad, because the names of files of a given folder are in the memory of hz for as long as it runs.
- Bad, because two commands that run side by side can't be told apart: each file counts to the one that ends first.
- Bad, because a file that only a program writes, such as a cache, also stands beside the answer.

### Confirmation

`heinzel_point_list_test.py`, `heinzel_pointing_test.py`, `heinzel_made_files_test.py`, and `web/src/chat/at/`.

## More Information

Ideas come from the public pages of terminal agents, where `@` opens a search and puts a path into the text. No code was
taken.
