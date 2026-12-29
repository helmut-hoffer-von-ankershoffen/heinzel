---
status: proposed
date: 2026-12-28
implementation: built
decision-makers: owner (only the person's own computers, one press, no new sign-in), architect (shape)
related: 0046, 0180, 0193, 0219, 0224, 0234, 0242, 0249
---

# 0243: A chat with a Heinzel on another own computer is carried through the connection

## Context and Problem Statement

Heinzels of connected workspaces stand in the list with the name of their home
([0219](0219-two-workspaces-of-one-person-are-connected-directly.md)). A press led to that home, where this browser is
not signed in. The person wants the normal chat where they sit, with the work and the data staying where the Heinzel
lives.

A connection may hand over messages, ask who is there and fetch notes. Acting as the person is far more than that, so
this is a decision of its own. It amends points 2 and 8 of 0219.

## Considered Options

- **The chat is carried through the connection and shown here** (chosen): the page stays the same, a phone that can't
  reach the other computer has it too, and what was written while that one is away can wait here.
- **The browser goes there with a key for chats only**, an earlier draft of this record: nothing to carry, but a second
  page, no cards, nothing kept for a computer that is away, and a browser that can't reach it has no chat.
- **A normal device key from the connection**: whoever controls one computer has all of the other.

## Decision Outcome

Larch is where the person sits, birch is where the Heinzel lives.

1. **One press at birch**, for each connection that shares everything, off for old and new ones: "Open my chats from
   larch". It counts only in the signed-in app of birch and only for what was shown. No Heinzel, tool, job, command line,
   MCP client or chat that is open from elsewhere can press it. Larch has a switch of its own to not show them.
2. **One door more, `chat`.** Each thing the person does is one request, signed as in 0219: connection, door, time, nonce
   and body, once and for five minutes. The answer comes in parts. Each part is signed over the nonce of the request, its
   number and whether it is the last, so a part that is forged, moved, repeated or played again is no answer, and one
   that is cut off never counts as whole. There is no link, code or token that opens a chat, so none can be stolen. The
   door refuses whatever carries `Origin`, `Cookie` or `Sec-Fetch-Site`.
3. **A short list says what goes** (`_between_reach.py`), and larch and birch both check it: reading the chat, what is
   shown in it and what an answer changed, writing, stopping, and a press on a card of this chat for this once. Each
   entry names its parameters and whose chat it is about, and only the Heinzel the request is for counts. A new
   operation is refused by itself. Larch asks only for a Heinzel that birch lists. One that lives at larch, or did, is
   never birch's, whatever birch says, and of two workspaces that name the same one the first has it. The page holds to
   the same.
4. **At larch only the person's own window or paired device asks**, `/api/there/...`, behind the API's token. A command
   of a Heinzel has no such token, and the window that takes pictures for `hz shot` is refused.
5. **A card is answered here and done there**, once. A yes names what was shown (`seen`); birch compares it with the card
   as it is now. "Always", "for an hour", undo and files from larch stay at birch.
   - **A yes from larch does one thing, once:** reading a kind of data this time, one search or page, an answer to a mail,
     a work item, a step in the browser, a call of a plugin or a connected server.
   - **A card of hz itself is pressed at birch:** a command, a setting, an update, a plugin. Each part of hz is on one
     of two lists, and a test fails for a new one until somebody decides.
   - **Every question a Heinzel stores for its person is about something that stays,** so its yes is pressed at birch:
     what it may use, another Heinzel, a job, a wake time, what it is there for, a skill, the model of the talk and the
     money of a day. A new kind of question is refused with them.
   - A no gives nothing away and can come from larch. The page says where the yes is.
   - **A wish in words makes no difference.** At home hz carries out what the person wrote in that message
     ([0220](0220-one-heinzel-knows-changes-and-makes-heinzels-at-its-persons-word.md)). On a message from larch it leaves the card
     instead: for a new Heinzel, a job, a time, a name or a look, a skill, the profile
     ([0218](0218-heinzels-share-notes-as-linked-markdown-files.md)), the money of a day, how hard it thinks, what a job runs on, and a
     page that stands on Today, calls by itself or tells the person. The card says that the wish came from another computer. Nothing is
     taken back in words either, and no Heinzel moves to another workspace
     ([0225](0225-a-heinzel-moves-between-connected-workspaces.md)). A skill or a line of the profile that rests on
     words from larch waits for the press too, also when the Heinzel thinks of it later.
   - **Words from larch stay words from larch.** They stand in the talk, so a later answer could carry them out when the
     person writes something harmless at birch. While such a message, or an answer to one, is in what the model hears,
     each of these wishes waits on a card, unless the message typed at birch names the wish itself: "Make a Heinzel that
     ..." does, "Good morning" does not. The thing has to be what the order is about: "Make a list of my tasks" names no
     job, and "Make a Heinzel picture" no Heinzel. The name of a new Heinzel or of a skill is chosen by the model, so it
     counts only beside the word: "Create Pia" waits, "Make a Heinzel called Pia" does not. "A Heinzel" is one, however
     many the answer wants to make; new skills, jobs and wake times are counted over the whole answer in the same way,
     and "Remind me at 7" is for one, with one clock time or those it names. **The wish is compared with what stands
     there.** An order for a new Heinzel, skill, job or wake time counts only for a name that was not there when the
     answer began, or for what this answer has made itself. An order to change, rename or retire counts only for one
     that was there and is named; "your job" and "your wake time" name one only when there is no other. So "Make a skill
     for the plants" leaves the skill "mail" as it is, and "Update the plants skill" makes none. An undo of a skill, and
     the end of a job, always need the press. A clock time counts in an order about the job or a wake time, such as "Make
     it 9", and what is paused goes on when it is named: a bare "Continue" may be about an answer. All that would be different
     has to be named, in one plain order in English or German; whatever hz does not understand is one press more. A command then has the network or a given
     folder only with a press, and an address that was typed at larch opens like any other address. One file
     (`_came_through.py`) says whose words count, and whoever reads the history asks it. The mark goes along when such an
     answer writes to another Heinzel, and it goes when the person goes back in the talk to before those words.
     A move of a Heinzel and what a job runs on have no such words yet: the first is pressed on its page, the second
     waits on a card. A line of the profile counts at once when the very words in it were typed at birch.
   - What still counts at once is what a chat is for: notes, its checklist, files in the shared folder and in folders
     that were given to change, what it shows, where a page stays in the chat, and which topics it and the others
     follow. A small tile that hz draws itself, such as the count of notes or a countdown, stands on Today or in the top
     bar at once: unlike a page it only shows, and calls and tells nothing.
   - **What only stops something counts at once, too,** and the switch says so: a pause of its own job, and a pause or an
     end of its own wake times. A wake time goes on again at once, unless the person paused it at birch. A job goes on
     again, or ends, only with a press at birch, and so does each change of the job of another Heinzel.
   - **An alert over the person's screen** begins only by words that were written at birch, whoever asks for the answer:
     birch's own queue may answer a message from larch, too. Asked from larch, hz begins none and says at which computer
     to write it. An alert can be ended from larch.
6. **A message that came this way** says so in its record. Its answer has no commands and no tools for code of
   [0224](0224-a-heinzel-runs-commands-behind-a-fence.md), makes nothing that could run some later (point 5), and has
   nothing given for an hour at birch
   ([0193](0193-a-heinzel-reads-a-kind-of-your-data-once-you-pressed-yes.md)). It does not join an answer that was begun
   at birch.
7. **When birch is away** what the person wrote waits at larch, in order, and can be taken back. It goes under the id it
   had from the first press on. Birch knows every id, so it counts once, also when only the answer was lost. After 14
   days it does not go, and larch says so. Before each message, and before it asks for the answer, larch looks again
   whether the message still waits: one taken back while another goes over is not sent. An answer goes on at birch without anybody who listens.
8. **Off is off at once.** Birch looks at the switch twice a second while an answer goes over, larch at its own. Either
   switch or a cut ends what is open and takes the conversation from the screen. Larch keeps no part of a conversation
   but the messages that wait, and drops those when its own switch goes off or the connection is cut. An answer that has
   not begun after ten minutes counts as birch being away. A cut that birch makes drops them, too. What is dropped is
   overwritten in the file.
9. **Birch can't hold up larch.** Each part of an answer, its first lines and a refusal have 30 seconds as a whole,
   however slowly the bytes come, and what is shown at once has 60; larch looks at its switch meanwhile. Eight threads
   of their own read what one connection says. Larch hands on that something was done or why not, never a status about
   signing in or about another place.

### Consequences

- Good: a chat has one place and one record, and its own computer works and answers.
- Good: without the press at birch the door is a 404.
- Bad: **whoever controls larch has the person's chats at birch, can press their cards, and reads all that Heinzels there
  may read, while the switch is on.** No check at birch can tell the person from it. The switch says so.
- Good: a wish from larch begins no turn with commands. It makes no Heinzel, job or time without a press at birch, and a
  Heinzel that is woken by a message of another one has no commands. Such a message does not count as begun by the person,
  so what its reader changes for it waits on a card too.
- Bad: of two workspaces that name the same Heinzel the first keeps it, so one that is connected can name a Heinzel of a
  third before that one is connected. It then stands in the list under the name of the first, and is missing under its
  own home until the first is cut or names it no more. What is written to it goes to the home the list shows.
- Bad: a wish of the person that is written at larch takes one more press than at home, and the press is at birch.
- Bad: there is no limit of its own on how many messages come from larch or what their answers cost. The limits of birch
  hold, for each day and Heinzel, and a press at larch can't raise them.
- Bad: some ways stay open to words from larch: a note an answer to them wrote is a note like any other, the page a
  Heinzel writes at night has read them, and when the person names a kind of wish at birch, details of it can come from
  the talk, such as the steps of a new skill or how often a new wake time comes. What was made is shown right below the answer, with an undo.
- Bad: a job that stands at birch already reads the notes and files it always reads, also those that were written from
  larch.
- Bad: files can't be added from larch yet, and undo, jobs and settings open at birch only. So do the view inside a
  Heinzel with what an answer had in mind, going back in a talk, its search and its days
  ([0242](0242-everything-about-a-heinzel-can-be-seen-in-one-place.md),
  [0234](0234-a-chat-is-walked-by-its-time-and-its-sections.md)), and the press that puts a widget on the person's
  devices or takes it off
  ([0249](0249-a-native-widget-of-a-heinzel-is-data-that-one-widget-of-the-app-draws.md)). The page at larch says where
  that press is.

### Confirmation

`tests/unit/modules/heinzel_from_elsewhere_test.py` (each wish from larch leaves a card, also when
the next message is typed at birch, and counts at once when that message names it),
`tests/unit/modules/heinzel_between_chats_test.py` (forged answers, replay, who may press, the list against every
operation, whose Heinzel it is, what is left on the disk), `tests/integration/web_between_test.py` (answers that come
byte by byte), `tests/integration/web_between_chats_test.py` (two real servers and a wire that is cut) and
`tests/e2e/web_between_chats_test.py` (the same in Chromium and WebKit).
