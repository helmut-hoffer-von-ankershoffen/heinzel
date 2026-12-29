---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: owner (behaviour), architect (shape)
related: 0061, 0180, 0193, 0194, 0198, 0218, 0220, 0223, 0224
---

# 0237: A Heinzel has skills, makes them and changes them

## Context and Problem Statement

A scheduled job often does nothing but go by a skill: a folder with a `SKILL.md` that says how a piece of work is done.
hz read such skills (ADR 0061), but no Heinzel knew of one, could write one down after a talk, or had a job that names
one. Their person could not see which skills there are and how they did. And who shows a Heinzel how work is done does
not think of asking for a skill, so what they said was lost with the talk. The form is open
([agentskills.io](https://agentskills.io/specification)), and Claude's skills have it too.

## Considered Options

- **A folder for each skill in the shared space, in the open form, with hz's own records beside it** (chosen)
- **A skill as a kind of note**: one store, but a note has no files beside it, and Claude's skills would have to be rewritten.
- **A skill for each Heinzel**: nothing to share and nothing to switch off, but what one learned the others would not know.
- **The text of the skill in the task of the job**: no second thing, but five jobs would hold five copies to mend.
- **hz's own fields in `SKILL.md`** for writer, versions and uses: all in one place, but no longer the skill that was brought in.
- **Skills only when the person asks**: nothing unexpected, but few would ever ask.
- **A second request to the AI after each answer**, whether it was worth a skill: a cost on every answer, and the person is gone by then.
- **Asking “shall I make a skill of this?”**: one more question, where Undo is one press.

## Decision Outcome

**One kind of skill.** `~/Heinzel/Skills/<name>/SKILL.md` with text files beside it, as ADR 0061 reads them. A skill of
Claude's comes in unchanged; keys hz does not use stay and are shown. What a skill asks for stands in its head as
`metadata.heinzel-needs`. All else (who wrote it, every version, every use, for whom it is off) is kept beside, in hz's
own folder.

The folder counts: what a person changes there with an editor is the skill from then on, as a version of
theirs. No link is followed, and what hz leaves out of a folder is named.

**Three tools.** `skill_open` looks at the list, with one's own uses, or opens one. `skill_write` makes, changes,
renames and takes back. `skill_retire` puts one in the trash, for 30 days. A run of a job has the first two.

**The list goes along, the steps do not.** Each talk hears a name and a line for each skill, 1,500 letters at most, cut
evenly. It stands before the talk and has no dates or counts, so it is the same letter for letter until a skill is
another one, and the AI's cache holds.

A job can name its skill, and so can what a Heinzel sets itself (ADR 0206). Then
the run has the steps in its message instead of the list. If that skill is gone, waits, or is off, the run fails and
says so; it never guesses. The page says it before that, beside the job, with a way to the skill. A skill that is renamed takes its jobs along, and its old name stays with it: no other skill can take that name.

**At once in a talk, on a card otherwise.** What the person asks for counts at once, and hz says it above the
answer. In a run, which nobody watches, and in a turn that holds private data or a stranger's words, all of the skill
stands on a card, beside what stands there today.

**It makes and changes skills by itself.** When its person corrects recurring work a second time, leads it through some,
or says how it shall be from now on, a Heinzel writes that down in the same answer, without asking. If a skill
describes that work, one correction is enough, and that skill is changed. The words of the tool say so.

A line from hz behind the last message says when it may be the moment: the last answer went by a skill, was stopped or
stepped into, or the same job was changed twice within 14 days. It says only what happened; the AI judges the words.

What counts is for hz to decide, never for the AI. For an idea of its own the Heinzel names one to three pieces of what its
person said, letter for letter. hz looks for them in the messages the person typed in this chat, without quotes, code,
links and forwarded text.

A mail put into a message is known by its head, and from there on nothing is the person's. hz knows these heads where
they begin a line: those Gmail, Outlook, Apple Mail and Thunderbird write above an answer or a forwarded mail in English
and German; in any language a line with an address in <> and a colon; two lines like “From:” and “Subject:” in English,
German, French, Spanish, Portuguese, Italian or Dutch; a line with only a name and an address in <>, maybe with the time;
and a name, a time and “to me”, as a mail copied out of an open one begins.

No list holds them all, so an idea counts at once only with pieces from a message that is surely the person's own: at
most 1,000 letters, in one line, with no address in <> and no ruled line, and with one colon at most, in its first
sentence, with no number before it and nobody who said something. Any other message may hold something pasted, and gives
a card. What is pasted into such a short line without any of these signs, like a sentence from another chat, can't be
told from the person's own words.

A name alone before that colon is not recognised: “Otto: from now on four lines” in one line is read as the person's own.

A limit holds beyond its message. After “change the skill, but ask me first”, or any message with the word skill that is
no plain wish, nothing said in it or before it is a source that counts at once: hz makes a card. While a card about the
same skill waits, only what they say after it counts at once, and only if it shall hold. A plain wish always does.

hz looks up the pieces and does not judge what they or the message say. “From now on four lines, but ask me first”
without the word skill is for the AI to understand. After “leave the skill alone” or “ask me first”, a later message
without that word is a source again where no card waits. If the AI writes all the same, Undo takes it back.

| | What happens |
| --- | --- |
| The whole newest message is a plain wish for a skill, and only the person's words are in the turn | at once |
| It speaks of making or changing a skill in any other way | a card, also where it is switched off or they said no here |
| Own idea, while the newest message has the word skill in it | what stands below, but never at once: a card |
| Own idea, with a piece from such a message or from before it, or while a card about that skill waits, unless all pieces are from after it and one says that it shall hold | a card |
| Own idea: a change, with one piece found | at once |
| Own idea: a new skill, with pieces from two messages, or one that says it shall hold | at once |
| The turn holds private data or a stranger's words, or it is a run | a card |
| Own idea, and one of these: one piece for a new skill; a piece only in a message that may hold something pasted; new needs, also with a new name; a file beside it; a link, an address or a long number the person did not write, or wrote only in such a message; it opened a skill here with the mark below; a skill that was brought in; one with a version the person wrote, unless they say it shall hold; more than one new skill or three changes a day | a card |
| Own idea, and one of these: no piece found; switched off; the person said no here; within 30 days they put that skill, or one near to it, in the trash, took back what was written in it, or turned down a card for it or for a new one near to it, whatever the words | nothing, and the Heinzel hears why |

“Shall hold” and a wish are fixed words, English and German. After a wish nothing else is checked, neither the switch nor
what the person wrote in the skill themselves, so hz does not look for a wish inside a message. The whole message has to
be one of a few plain ones: “make a skill of that”, “can you make a skill of this?”, “save this as a skill”, “change the
skill”, “make the skill shorter”, “remember how we did this”. Beside it may stand only a greeting, the Heinzel's name, a
please and a thanks. A message of over 160 letters is none.

Looking for such a form in each sentence, with lists of what limits it, was tried first and given up: there was always
one more sentence that limits a wish, takes it back, quotes it or gives it to somebody else.

So “make a skill of that, but ask me first”, “tell Nele: update the skill” and also “change the skill: four lines” are a
card. For that, more words are looked for, and they can be read wrongly: then a card is there that nobody wanted, or none,
and the wish has to be said more plainly. “Leave the skill alone”, “as the skill says”, “follow the skill” and “my language
skills” ask for none. What they put in the trash, took back or turned down stays so there, too: only a plain wish brings
it back.

Before a new skill, name and purpose are compared with all there are. One that is near is named to the Heinzel once,
which then changes that one or says, with its name, that its own is about other work.

The words of the tool tell the Heinzel to rename, retire, take back or switch off only when its person says so. hz does
not check that: it says each of these above the answer, and all of it can be taken back.

**Each version says how it came about.** `how` is `asked`, `own` or `night`, and `yes` says whether it had the person's
yes on a card. A session and a cursor open the chat where the person said it. Their words are not copied: not into the
version, `SKILL.md` or MCP. If that chat is gone, so is the way there.

For versions from before, all of it is empty. A change and an own idea need a reason, and it goes along with a card.

**Three ways to say no.** The Undo button under an answer takes back what was written there at once, and so does a bare
“undo” while the skill was the last thing done. It names its version: if the skill was changed since, it takes nothing
back.

“Don't make a skill of this” holds for what was said so far and until the talk rests for an hour. “Never by yourself”
holds for this Heinzel until its person says otherwise. That is read like a wish: their whole newest message has to be a
plain one, like “you may make skills by yourself again”, and with anything else in it the no stays. The Heinzel notes these
two, and hz confirms them above the answer. For all Heinzels it is one switch, `heinzel.learn_skills`, on by default.

**On and off in the chat.** When its person says so, a Heinzel switches a skill off for itself, and on again (`for_me`).
The others keep it. On again is read in the same way: the whole newest message has to be “use the skill again”, the same
with its whole name, or “use it again”. Else it is their press on the page, and the Heinzel gives them the link.

**A skill gives no right.** It opens no data, place or tool, and the Heinzel hears that with it. A card and the page say
what it asks for. Programs beside it are started only as commands inside the fence (ADR 0224), which can read the
skills this Heinzel may use and change none. They, and the person's own AI, read a copy that hz makes of the version
that has the yes, never the folder: there may lie what hz left out, or what came a moment ago.

**Nobody's text becomes a skill by lying there.** A folder hz did not make waits for the person's yes, and so does a
skill whose file was changed by something from the web. One brought in is shown whole first, and the yes is for exactly
that text.

It says for good where it came from. An answer or a run that opens such a skill has a stranger's words in it, and so has
all that hears that answer later (ADR 0193): what needs the person's own wish goes on a card. The one exception is a
change of this very skill in the answer that opened it. The trash gives no yes: what waited before waits again, and only
the person takes it out.

**How it went.** Each use is kept with its version. A run that was done went well, one that failed or was partly done
did not, and a chat says nothing. The night (ADR 0223) does not
look at skills yet; one that went wrong twice is what it could suggest to mend.

**Each Mac has its own yes.** Skills go by themselves only between Macs of one person that share everything, on the way
that shared files take (ADR 0246). What is decided here is what happens when one arrives:

- It comes whole, and it waits. A line tells the person its name and the Mac. The page shows who wrote it, where it comes
  from, all of its text and what it asks for.
- A later version keeps the yes if its text is the one that had it, or if the person alone wrote every version since, in
  hz, and nothing but the words of `SKILL.md` is different. It asks again after a Heinzel's change, a stranger's words,
  a change by hand in the folder, another file, or another wish for data. The marks of what was read before never go.
- The list says "waits" before a byte is written. If hz ends halfway, nothing is on without a yes.
- One that hz itself put in the trash there goes into the trash here, for 30 days, and the person gets a line. More than
  three in a day wait for a press, however they come, and so does one that a Heinzel deleted. A folder that is only missing or can't be read is never taken for deleted.
- Each Mac keeps which text it last had in common with each other Mac. What stands here and is not that text is another
  skill: one that comes takes another name, and a deletion doesn't mean it. When both changed the same skill, the first
  change keeps the name, and the text of this Mac goes on under a second one, with the yes it had.
- Nothing is written over a change made here meanwhile. The other Mac's word for who wrote a version is believed, for it
  is the person's own.

### Consequences

- What one Heinzel writes down, all others can use. A person switches one off for one Heinzel on its page.
- A Heinzel that looked at the web, mail or calendar has a stranger's words in its chat from then on, so its own ideas
  there go on a card. Writing them from the person's words alone, in a request of its own, would spare the card. That is
  the next step if there are too many.
- What a Heinzel writes after it opened a skill with that mark has the mark, too, also in a later answer of its chat.
- A skill that is written after reading private data or a stranger's words needs the person's yes. It keeps that mark
  from then on, and a command with the network can't read it, nor one that was brought in.
- A job by a skill that was brought in is a run with a stranger's words in it: it writes marked notes, and its commands
  have no network. For full use the person writes the steps down as a skill of their own.
- The person's own AI reads them over MCP like their other skills (ADR 0061), but for one that waits. One that a Heinzel
  wrote never takes the place of a skill of hz, a plugin or a team.
- hz's own skills (ADR 0061) are for an AI that runs hz's commands. They are not in a Heinzel's list.
- The older tool that suggested a draft of a skill is offered to no Heinzel any more. Its drafts stay.
- A skill that was renamed is a new one on the other Mac and asks there. With three Macs one may ask once more than needed.

### Confirmation

`tests/unit/modules/heinzel_skill_shelf_test.py`, `tests/unit/modules/heinzel_skill_tools_test.py`,
`tests/unit/modules/heinzel_skill_operations_test.py` and `tests/unit/modules/heinzel_skill_learn_test.py`; the fixed
words in `heinzel_skill_words_test.py`, an hz that updated beneath itself in `heinzel_skill_older_test.py`. Whether an
AI sees the right moment is counted by `scripts/skill_bench.py`, with made-up talks.
