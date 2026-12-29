---
status: proposed
date: 2026-12-29
implementation: built
decision-makers: owner (behaviour), architect (shape)
amends: 0218
amends-0218: a note also links the shared files, and shows the pictures among them
related: 0193, 0214, 0224, 0246, 0257
---

# 0266: A note links files and shows pictures by where they are, never by a copy

## Context and Problem Statement

A Heinzel saved a photo in `Files` and could only write its name into a note, for a note had links to notes and to
nothing else ([0218](0218-heinzels-share-notes-as-linked-markdown-files.md)). How does a note link a file or show a
picture, so that it also reads well in other editors, and nobody gets a file by it that they may not have?

## Considered Options

- **A link to the shared file, written in the brackets notes already have** (chosen)
- **A copy of the file beside the note**: it would go along to other Macs, but then the same photo is there twice, one
  of them grows old, and deleting it for good has one place more to miss.
- **An address of hz in the text**, such as `picture:f-1`: easy to draw, but nothing in any other editor.

## Decision Outcome

Chosen option: **a link**, because there is one file and one place that says who may open it.

**How it is written**

1. `![[Photo.jpg]]` shows a picture and `[[Offer.pdf]]` links any file, from a Heinzel and from a person.
   `[[Trip/Offer.pdf]]` names one in a folder, `[[Offer.pdf|the offer]]` says other words. hz keeps both as Markdown
   links with the way to the file, `![Photo.jpg](../../Files/Photo.jpg)`, as it does with links to notes. Code is left
   alone.
2. **The ending decides between a note and a file.** A name that ends as only files do is a file, also when a note has
   that title; `[[Files/Node.js]]` says it for any other ending, and `[[Photo.jpg.md]]` means the note.
3. In double brackets a mere name leads to the file at the top of `Files`, else to the only one of that name in any folder. If there are
   several, hz takes none: the link stays as written, the page names them, and the Heinzel that wrote it hears it at
   once. So it does of a name that no file has. A link that has the way to a file means that place alone, never
   another file with the same name.
4. It is a line of a note like any other: done at once, with the versions and the Undo of 0218.

**How it is seen**

5. The page of a note shows a picture where it stands, no wider than the page. Any other file is a button with its sign
   and name. A press opens either as files open in a chat, with Save.
6. In the editor “Put a file in” picks one from `Files`. Dropping or pasting a picture is not there: it would need a
   second way for files into the folder.
7. In lists, the net, the page of a Heinzel and what was noted, a file is only its name.
8. **What is not there says how it is**: renamed (the new name is followed if the content is the same), deleted (with
   “Bring back”), no longer there and not to be brought back by hz, never there, several of that name, only in iCloud, or on another Mac. hz looks for a
   file as it is at that moment. It looks for 200 files of a note at most. The list of changes of
   [0224](0224-a-heinzel-runs-commands-behind-a-fence.md) knows what became of a file; a link to a file that is
   not in it yet makes hz look once, when a Heinzel writes the note or its page is shown.

**Who gets what**

9. Only the signed-in person opens a file from a note, no agent, and only a plain file in `Files`: no link is followed
   and nothing hidden is opened. A picture is drawn anew behind the fence of
   [0214](0214-files-and-pictures-are-things-a-heinzel-has.md).
10. **An AI hears the name a link has and how the file is, never what is in it.** To read it a Heinzel uses its tool for
    files, with the rights and marks that has.
11. In a note from another Mac hz looks for nothing here and names that Mac. A file here with the same name is another
    one. When files go over between Macs ([0246](0246-files-and-skills-are-the-same-on-all-macs-of-a-person.md)), this
    point changes.
12. A picture from a web address in a note is not loaded; it is a link.
13. Where notes go elsewhere as a bundle, only the words of such a link go along.

### Consequences

- Good: a note stays a small text, and the file is there once.
- Good: an editor that has `~/Heinzel` open shows the pictures as well.
- Bad: a file that is renamed and changed at once is not found again, nor is a renamed one over 10 MB, of which hz
  keeps no copy to compare.
- Bad: hz draws JPEG, PNG and WebP. A HEIC or GIF picture is a button, and a press says why it can't be shown.
- Bad: on Linux hz opens no pictures yet; the button and the reason stand in its place.

### Confirmation

`tests/unit/modules/heinzel_note_files_test.py`, `web/src/notes/NoteFiles.test.tsx`,
`web/src/notes/fileLinks.test.ts` and `tests/e2e/web_note_files_test.py` (a browser at 390 and 1280 pixels, light and
dark).
