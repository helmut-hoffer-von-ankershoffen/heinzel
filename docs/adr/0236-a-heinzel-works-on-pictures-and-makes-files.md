---
status: proposed
date: 2026-12-26
implementation: partial
related: 0193, 0198, 0211, 0214, 0218, 0232
---

# 0236: A Heinzel works on pictures and makes files

## Context and Problem Statement

A Heinzel can look at a photo and read a file (ADR 0214), but it can't give one back: no straightened receipt, no
blacked-out number plate, no letter as Word or PDF, no table with a sum. With commands (ADR 0224) a skilled model gets
some of it done, but a small one needs many tries, and what a Mac has installed differs. How does a Heinzel make and
change pictures and files so that a small model gets it right at once, nothing of the person's is lost, and a file from a
stranger can do no harm?

## Decision Drivers

- The smallest model hits the tools: few of them, few parameters, one call for one wish.
- What a person gave is never changed or lost.
- What is blacked out is gone. Place and camera of a photo go nowhere.
- A picture or document from outside is opened only behind the fence, and what hz makes loads nothing and runs nothing.
- No new library if macOS has it already.

## Considered Options

- **Two tools of hz's own, with macOS's frameworks behind the fence** (chosen)
- **Commands only**: every task becomes a small program that the model writes; it is slow, and differs on each Mac.
- **One tool for each task**: twenty tools fill the context, and a small model takes the wrong one.
- **Pillow, python-docx, openpyxl and a PDF library**: about 20 MB more and one more parser for files from outside.

## Decision Outcome

Chosen option: **two tools of hz's own**, because one takes a list of steps and the other knows by the ending of a name
what to make, and both need nothing that is not there.

`picture_change` works on a picture:

- It takes the steps turn, mirror, straighten, crop, size, light, contrast, gray, circle, arrow, words, black_out and
  together, done in order in one call. The ending of the name says JPEG or PNG.
- Every place is given in pixels of the picture as the Heinzel saw it; hz follows it through each turn and crop. A place
  on a picture it has not seen yet does nothing: it gets the picture first. One that lies outside is refused with the size.
- Without an angle or a box hz finds the slant and the sheet of paper itself.
- The result is drawn anew from its pixels, so no note of the file goes along, and what was below black_out is gone.
- It paints nothing new into a photo. The Heinzel says so and may offer a drawing.

`file_make` makes a file, changes one, or brings an earlier version back:

- It makes .txt, .md, .csv, .xlsx, .docx, .pdf, .html, .ics, .svg and .png. The Heinzel always writes text: Markdown for a
  letter, CSV for a table, SVG for a drawing, numbers for a chart, a list of dates for a calendar.
- hz writes Word and Excel files itself, as XML in a zip. It works each formula out as well, with a short list of
  functions that read nothing from outside; another one is refused.
- A time in a calendar file is the moment that the clock shows it in the person's time zone, so summer time moves nothing.
- A web page or drawing is taken apart and written anew with a list of what may be in it: no script, no loading. A page
  also carries a rule for the browser that forbids both.

For both:

- The original stays. The result lies beside it in `Files`, or in a folder given to look and change (ADR 0232). A second
  try in the same answer, and each change of a file that this talk made, is a new version in the same place; all versions
  are kept.
- hz replaces a file only if it still is what this talk saw of it last. It takes no name that is taken, and no folder
  that was not given. After a stranger's words, or while nobody watches, it writes only in `Files`.
- Pictures, PDF pages and drawings are made in a process of their own behind the fence of ADR 0214: no network, no
  file of the person, nothing to write to, 40 seconds of work, 1.5 GB. Word, Excel and calendar files are only written, never
  read, so hz makes them itself.
- The Heinzel gets each picture, drawing and first page back, small, and looks before it says that it is done. Of a web
  page it gets none, and hears that.
- A result keeps the mark of what it was made from: a stranger's words stay a stranger's. Every tool that
  reads a file of a given folder takes the higher of the mark it carries and the one hz noted.
- A file is known by its name on the disk, however it is written. A name that fits two files is asked about, and `Files`
  is always the shared folder.
- `file_read` and `file_find` take that name too, in `Files` and in a given folder, not only an id. A folder in `Files`
  goes by its name alone. A way in a given folder never leads to `Files`.
- A turn that goes without earlier answers, such as one from another chat, takes ids only, and the names of what it made
  itself. This holds for every tool, for a name is refused where names are looked up. With an Always for any of the
  person's data such a turn has its earlier answers, and names too.
- What was read marks the turn as the file is marked. A file's name is its writer's words as well, so a list of names
  gives the turn the highest mark of the files in it. A Heinzel of somebody else than the owner sees nothing of `Files`.
- The record of a turn names what a step made, wrote or ran, and nothing else of its arguments or answer (ADR 0162);
  of a note the id, for that record can't be changed when a note is deleted for good. So an
  answer that was stopped says which files, notes and messages are done, and the next one does them no second time.

### Consequences

- Good: a receipt, a number plate or a letter takes one or two calls.
- Good: no new dependency, and nothing to install.
- Bad: only on a Mac so far; elsewhere the tools are not offered.
- Bad: hz cares for a layout of its own for PDFs. It is plain: A4, one typeface, headings, lists, tables.
- Bad: behind the fence macOS opens a HEIC photo as a white sheet without an error, for that needs services of the Mac. So
  the page turns it into a JPEG when it is added, where the browser can (Safari and the app); else hz refuses it and says
  what to do.
- Bad: a photo that was taken at an angle is turned, but its perspective stays.

### Confirmation

`heinzel_make_picture_test` and `heinzel_make_file_test` hold the steps, what is gone from a file, the versions, the names
and the folders, and that the process reaches no file and no network.
`heinzel_make_where_test` and `heinzel_make_mark_test` hold which file is meant and whose words are in it,
`heinzel_read_by_name_test` that a file is read by its name and no other is,
`heinzel_turn_done_test` what a stopped answer names. The cases of the crew test (pictures and files) are
done by the smallest model in a workspace of their own.

## More Information

The fence is that of ADR 0214, the record of `Files` that of ADR 0224, the cards and the way back those of ADR 0232.
