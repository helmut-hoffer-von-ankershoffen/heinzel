---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: owner (behaviour), builder (shape)
amends: 0194, 0198
amends-0194: a new Heinzel that needs nothing of the person's data is there at once when the person asked for it in this chat, with Undo; with any other it is still a card
amends-0198: a name, a look, and every change of another Heinzel count at once under the same condition, instead of waiting on a card
amended-by: 0255
related: 0193, 0202
---

# 0220: One Heinzel knows, changes and makes Heinzels at its person's word

## Context and Problem Statement

"Wear a blue hat." "I need three more: one for water, one for good night, one for Sundays." "The water one only until
15:00." A person says such things to whichever Heinzel is open, one after the other, and expects each to be so when the
answer is there. Until now a new Heinzel, a look and a change of another one each waited on a card
([ADR 0194](0194-a-heinzel-has-jobs-and-you-approve-what-it-may-use.md),
[ADR 0198](0198-a-heinzel-changes-itself-and-every-change-can-be-undone.md)): three new helpers were three presses, and a
Heinzel knew neither its own name nor what it had done. What may happen at a word, and what keeps a stranger's word out?

## Decision Drivers

- The person has said it this moment. A card that repeats their sentence teaches them to press yes.
- A card still has to come when it says something they have not: a right to their data, or a wish that may be somebody
  else's.
- The model must not decide which of the two it is.
- Few tools: each is read by the model in every turn, and a wish that fits two of them goes to the wrong one.

## Considered Options

- **At once with a line and Undo where the person asked for it, else the card** (chosen)
- **A card with one press for all of them**: one press instead of three, and still a question about what was said a moment ago.
- **Always at once**: a mail that asks for a new helper would get one.
- **The model says how sure it is that the person wants it**: a stranger's text can say that it is very sure.

## Decision Outcome

Chosen option: **at once with a line and Undo where the person asked for it, else the card**.

1. **hz decides when it counts at once.** All of these hold, or it is a card: the turn answers a message the person
   typed themselves (not one a program, an agent or hz sent, and not a text they passed on from elsewhere); the turn and
   what it hears of the conversation hold no words a stranger may have written, and no private data was read; and no new
   right to the person's data goes with it. A run nobody watches has none of these tools.
   Of its own look less is asked: a call that says nothing but that counts at once whenever the turn answers a message
   the person typed themselves, also after a page or a mail was read. It is a few drawn parts from a closed list and no
   words, so it leaks nothing and gives no right; the person sees it at once and has the Undo. "Make it blue" brought a
   card, for the talk had read something an hour before. The reason the model gives is not kept then. With a name, a
   contract, a job, a pause or tags in the same call, for another Heinzel, and in a turn that somebody else's words
   began, it is a card as before.
2. **Four tools instead of five.** `heinzel_list` tells who is there, `heinzel_read` one of them word for word,
   `heinzel_change` changes one, itself too, and `heinzel_make` makes up to six in one call. They take the place of
   `job_list`, `job_change`, `role_change` and `heinzel_propose`; the profile tools of before still work and are no
   longer offered. For a change of its own words after a stranger's, the card of ADR 0198 stays as it is. With a time
   ("what did Tom do last week?") `heinzel_read` tells from hz's records what one did then: its runs, what changed about
   it and through whom, what it did with others, its messages and its notes. What was written after a read marks the
   turn that is told it. Of one in another workspace only its messages are known here, and the answer says so.
3. **It knows itself.** Before each answer a chat hears its own name, what it is there for and its jobs, and "nothing
   yet" where there is nothing. `heinzel_read` without a name adds what it may use, how hard it thinks here,
   and its latest runs with their reports. It adds how it is set, each part with the value now and the place where the
   person changes it: its AI, the limits and what is used of them, the data it may read without asking and until when,
   its folders, its topics, what it may alert to, whether notifications are on, what is switched off for it, who speaks
   for the calendar, and when the talk is summed up. Reading is all that is: no value there is a yes, and a part that
   can't be read says so instead of a guess.
   How it looks it knows without a tool. Beside the first message of a talk hz says every part as the person sees it, "a
   red pointed hat, brown trousers", also the parts nobody chose, each of those with a star; and again only once it is
   different, so that the talk before a question stays as it was
   ([ADR 0203](0203-what-a-heinzel-costs-is-seen-kept-small-and-limited.md)). The red of a hat nobody chose stands in
   the drawing alone, so a test reads `heinzel.ts` and holds hz's words to it. Where the app's theme draws the hat or
   the shirt otherwise, that is what it hears, and that the theme has a picture of its own.
   Every open window hears of each change by whatever way it comes, and how the Heinzel stands now
   ([ADR 0255](0255-every-change-of-a-heinzel-is-told-once-with-a-number-and-seen-everywhere.md)).
4. **Nothing is private between the Heinzels of one person.** `heinzel_read` tells all of another one. Whose words they
   are stays known all the same: a report of a run that could read anything marks the turn that hears it, so what comes
   after it waits on a card. The list of all holds only what nobody else can have written (names, contract, times, and
   what a run said that could read nothing), so "who is here?" marks nothing. Each entry names its workspace, for the
   ones of other computers.
5. **A wish names a part, and the rest stays.** A look is its parts: hat and kind of hat, hair and how it is worn,
   beard, shirt and its pattern, trousers, boots, age, build and what it carries. The tool lists what can be drawn, and
   names what can't, such as a skirt; the Heinzel takes the nearest and says in one sentence what is missing. A part
   nobody chose is not stored, so an older hz still reads every look that has none of the later parts; `usual` takes a
   choice away again. What it carries is put on and taken off one by one, so "take the glasses off" leaves the scarf. A
   colour is also understood as people say it, in English or German. A new one gets a
   hat and a shirt that nobody here wears together, unless the person said something about it.
6. **A name belongs to one.** A new Heinzel, or a new name, that somebody living has already is refused, for the next
   wish names whom it is for.
7. **One line for each Heinzel, and it is hz's own**, as in ADR 0198 point 12: who is new and when it works next, who is
   called or looks different, who is retired. A changed look is named by what somebody sees: "a blue hat", never "another
   look", in the line, on the card, in the list of changes and on the Undo. It says how it stands when the answer is
   done, not each step on the way. Where the app's theme puts on a scarf or draws over hat and clothes, the line says
   that too, so it names nothing that nobody sees.
8. **Undo stands below the answer, where it was said.** The chat keeps a record of what each answer did with others, by
   their ids. Undo of a new one retires it; Undo of retiring brings it back, its jobs paused; every other change is taken
   back from the list of the other Heinzel, where it says through whom it was said. Two wishes about the same thing in
   one answer are one change there. A change of tags is recorded in the same way; its Undo refuses once the page has
   other tags than it left there, and names them.
9. **A Heinzel does not retire itself.** The person does that on its page, where they see what ends.
10. **Everything of one wish is looked at before the first thing is saved.** Of several new ones, one that can't be made
    doesn't hold the others back, and the model hears which one and why.
11. **A pause can have an end.** "Pause Tom until Monday" stands in the same record as the pause; at that moment the job
    is on again by itself, without a run for the time that passed. The card says the end too, and so do the page and the
    list. A pause without an end is told to the model as one, for it makes up an end otherwise.
12. **After a stranger's words a start is a card, never a dead end.** Then a Heinzel can still pause its own job at once,
    since less work needs no yes. To start one again, or to give a pause another end, stands on a card in its own chat,
    one for all its jobs, marked as written after a read. So "ask Mina to start again" from a chat that read the web ends
    in Mina's chat with one button.
    The same holds for a name, a look (its own alone is point 1), and a job that comes or goes, of itself or of another
    one: one card with how it is and how it would be, the look as two figures. A second wish joins the card that waits.
    What the person changed in between stays, and where they changed that very thing the card is another one. What is so
    already is no card, and a card goes when a later wish takes back all that stood on it.
13. **Undo in this chat is told to the model of this chat**, so it does not do again what its person has taken back.
14. **"Undo" can be said.** Alone it is all that the last answer or the last pressed card in this chat did, with this
    Heinzel or through it with others, and not older than a day; with a word ("undo funnier") it is the newest change that
    the word fits. hz finds it in its records and takes it back as the page does, with whatever goes along, and says
    what is so again; the model only passes the words on. Where hz can't tell, the model hears the latest five. One
    message takes back one thing. A named part of a look ("undo the glasses") goes alone, whatever came after it; where
    more would go along, hz asks first. "Undo that" stops at a change that has no Undo and says so, instead of taking an
    older one. An "undo" right after an undo takes back nothing older: hz names what was done before
    it, the Heinzel asks, and hz notes in the journal that it was to ask: the next message is the answer, in any words.
    Unasked an older one goes only when the person names it. A person says "undo" twice also because they did
    not see that the first one worked. Once a stranger's words are in the chat nothing is taken back in words: a page
    could ask for one Undo after the other, and so start a job the person stopped.
    Then hz puts one Undo button under the answer. hz picks the change from its records: the last one that was made or
    pressed in this chat and still stands, or one that hz has named to the model in this answer. The button says what it takes back
    and how it is then in hz's own words, with the Heinzel's name on one short line and of a look only what hz can draw;
    nothing a model wrote stands on it. There is none for what would give more than now: a job that was paused or
    removed, another time or depth of a job, a Heinzel that was retired. There is none either for words that were
    written after a read and would come back, nor where hz can't tell: the person looks at those first. For all these,
    and where something came after the change, the Heinzel names its page. The model hears the name on the button only as
    this chat may hear it. Only a message the person typed brings one. It is worked out anew whenever the page asks and
    once more at the press, which names what it said; so it goes once the change is undone or followed by another. It
    takes no press in its first moment, and its place stays as high as it was, so that a second tap meets nothing else.
    It speaks in sentences, in the language of the chat at that moment, as hz's line above an answer does: the
    language of the message, and where its words tell none, that of the answer itself. The press writes no message, and the Heinzel
    hears of it from hz. After an Undo, by the button or in words, a second "undo" hears first that it is undone
    already: a Heinzel said here that it had never happened. A button for the change before may stand then, for it says
    what it is about and nothing goes without a press.
15. **No time of its own stands in a task.** hz knows when a job runs, and a run hears the time. "Every Sunday at 18:00,
    ask Mira" would say the old time once the job is moved. So hz takes out of what a Heinzel writes the job's own days
    and times, and with a move those it had before. Any other time stays ("say that the train leaves at 18:05"), and so
    does what the person types on the page until a Heinzel moves the job. hz knows the words of English and German for it.

What a stranger wrote may ask for all of this. What stops it is the table of ADR 0198, and:

| Way in | What stops it |
| --- | --- |
| A mail that was read in this chat asks for a new Heinzel, or for another look of one | A new one is a card, marked as written after a read. A name, a look, a contract or a job that comes or goes is a card too, marked the same way. Only its own look alone counts at once, and only in an answer to what the person typed. |
| The report of another Heinzel, read here, asks for it | The same: reading it marks the turn. |
| A message that hz, a program or another agent wrote into the chat | It is not the person's word, so all of it is a card. |
| A page tells the Heinzel to undo something | After a page no Undo is said in words. At most hz puts its one button there, which says truly what it does and never gives more than now; nothing is undone without the press. |
| A name made to look like an order | A name is at most 100 letters and stands in quotes of JSON. It can lure, and nothing it lures to gives a right. |

### Consequences

- Good, because three helpers in one sentence are one answer, and each has an Undo.
- Good, because the same rule holds for itself, for another one and for a new one, and hz holds it in one place.
- Bad, because hz can't tell the person's wish from an idea of the model's own in a clean turn: it is told to say its
  ideas in words, and an Undo stands below each answer.
- Bad, because a page that says "wear a red hat" can get one put on in an answer to something else the person typed:
  they see it, hz's line names it, and one press takes it back.
- Bad, because a chat that once read a mail makes and changes through cards from then on; the person begins a new
  chat to be rid of them.
- Bad, because a look with a later part, or a card about a pause with an end, a name, a look or a job that comes or
  goes, is not readable for an hz of before it.

### Confirmation

`tests/unit/modules/heinzel_crew_test.py` holds each point, `heinzel_own_look_test.py` what it knows of its look and when
that changes at once, `heinzel_look_words_test.py` the words and the drawing together; `tests/unit/gates/crew_test.py`
turns each condition of point 1 off and must fail. `web/src/heinzel/jobs/Elsewhere.test.tsx` holds what stands below the answer.
