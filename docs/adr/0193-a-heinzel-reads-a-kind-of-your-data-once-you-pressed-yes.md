---
status: proposed
date: 2026-12-24
implementation: built
decision-makers: owner (behaviour), architect (shape)
amends: 0045, 0162
amends-0045: the approval card says in plain words who wants to do what, the command moves into its details
amends-0162: a private operation that names its kind of data is offered to the owner's Heinzel, a read after the person's yes and a write as a proposal
amended-by: 0197, 0214
related: 0049, 0068, 0099, 0115, 0141, 0146, 0160, 0186, 0192
---

# 0193: A Heinzel reads a kind of your data once you pressed yes

## Context and Problem Statement

"What are you working on for me?" and "file this as a bug" fail today: every private operation is left out of a Heinzel's
tools, so it sees no work item, mail or meeting. ADR 0099 lets it read a source after a review of the exact account,
arguments and cadence, which fits one recurring read and no conversation. How does a Heinzel get to the data its owner
is talking about after one clear question, when the words around it (a page, a mail, a work item) may lie?

## Decision Drivers

- One question, in the person's words, where the person already is.
- Only a person can say yes. Text is never a yes, whoever wrote it.
- Reading and changing stay two rights.
- Nothing about the data leaks before the yes, and the yes can be taken back at any moment.

## Considered Options

- **A stored question for each kind of data; the press answers it and the Heinzel goes on in a new turn** (chosen)
- **The tool call waits for the press**: it holds the turn's time and the conversation, dies with the process, and its
  time limit would have to decide something. ADR 0192 decided the same for a coding session.
- **Review every exact read** (ADR 0099): a conversation would ask at each step, and people learn to press yes.
- **Switches on the Heinzel's page only**: the person has to know beforehand what a question will need.
- **Accept "yes" typed in the chat**: hz cannot tell the person's words from words the person pasted, and a model
  would be the judge of it.

## Decision Outcome

Chosen option: **a stored question for each kind of data**, because a press on hz's own card is the one thing that no
text can imitate.

1. **An operation names its kind.** `@module.operation(private=True, data="work-items")`; the kinds are `work-items`,
   `mail`, `calendar`, `documents` and `messages` (what people write in chats such as Slack; no capability maps to it). A private
   operation without it stays as private as today, also a plugin's. The
   name is the plugin's word, so hz bounds it: one that asks for the capability `tracker`, `mail`, `calendar` or
   `documents`, itself or through its module, can only name that capability's kind. One that names none is treated in a Heinzel's turn by what it asks
   for, and the conformance kit (ADR 0159) warns its author. A new kind is a change of this record.
2. **It is offered to the owner's Heinzel only**: in the turn that runs inside hz, for the installation's owner. For the
   command line, MCP, the tool pipe, other agents, plugins and a chat without a Heinzel a kind changes nothing: what
   they could call they still can, what was private stays private. A turn whose answer leaves hz, such as the draft a
   published workflow writes into a document, has no rights either: it gets no tools of hz at all, and is told no
   exchange whose answer may repeat what was read. Only a chat answer, an answer from
   the connected chat and an approved schedule can read.
3. **The first read asks.** hz looks up the right before the operation runs. Without one nothing is read, the question
   is written into the conversation's journal, and the model hears only that the person is being asked. A missing
   connector is said before the question, for it is no secret and a yes would be wasted.
4. **The card is hz's.** "Pip wants to read your work items.", one line that says what the Heinzel then sees and which AI
   gets it, and *For an hour*, *Always*, *No*, none of them preselected. The journal keeps the kind; every word comes from
   hz. A question is open until it is answered or the person writes something else in hz; at most one for each kind.
5. **The answer is a press.** One operation takes it, from the signed-in app (`web-session`, `web-device`) and nowhere
   else: not over MCP, not with an API token, not on the command line, never from an agent. It names the question, and
   a second, different answer is refused. What the person writes in their connected chat (ADR 0160) is no answer to it:
   the question stays open, and the Heinzel says there that it is answered on the card in the app.
6. **Then the Heinzel goes on.** hz writes the press into the conversation as the person's message ("Yes, you may read my
   work items this time.") and answers it. Several questions of one turn go on together, after the last one.
   *Always* holds until it is taken back, and *No* for that answer, so that the Heinzel does not ask twice for the same
   thing; a later message may bring the question again. *This time*, which the card offered first, held in exactly that
   answer: the same question came with nearly every message, and people pressed *Always* to be rid of it. What was
   pressed then keeps its meaning.
   *For an hour* covers reading one kind in one chat for 60 minutes from the press, in answers to what the person wrote
   at the app. It covers no run, wake, helper, other Heinzel or connected chat, no text that was passed on to the chat,
   and no change; a helper that such an answer waits for reads with it, one that goes on alone doesn't. The journal
   keeps when it began and ends, what AI the question was asked for, which company gets the text, and which connectors
   could serve the kind then: another AI, another company or a connector that came later asks anew, and so does a clock
   that stands before the press. An account that came later inside the same connector is a new source too (ADR 0200,
   point 6). It ends early when the person takes it back on the page, says so in the chat, or retires the Heinzel. It is
   looked up at every read, as *Always* is.
7. **Always is shown and taken back on the Heinzel's page**, with its date. The right is looked up at every call and once
   more before the result is handed over, so taking it back also ends it for a running turn. What the model has read by
   then stays read. Retiring the Heinzel ends *Always* too, as it ends the approval of its schedules; once restored it
   asks again.
8. **Nobody at the desk, nobody to ask, and reading ends sending.** A scheduled turn and one that nobody watches read
   what *Always* covers and ask nothing; the card says that *Always* covers them. No time limit answers a question.
   - What such a turn was refused for want of a yes stands on the Heinzel's page, and the model is told to say it in
     its answer: a brief is never short without a word.
   - Nobody sees the tab there and nobody can press Stop. So once something of a kind was read, every tool that could
     carry the model's words out of hz is refused for the rest of that turn, with a plain sentence: opening an address,
     typing into a page, a tool of a found server, a search in a connected service.
   - The journal keeps which turn read which kind, and which one heard such an answer: its own may repeat it, so the mark
     passes on with every answer. The same holds from its start for a turn that nobody watches while its history holds
     a marked answer, of a watched turn or not; a summary counts for all it sums up.
   - While no *Always* holds, a turn that nobody watches can read nothing. It is then told the person's words but no marked
     answer and no summary that may repeat one, and keeps its tools: one *This time* does not stop a schedule's look-ups.
   - A tool such a turn went without for this rule is noted on the Heinzel's page as well, until the person decides
     again. The card and the guide say the rule in one sentence.
   - One of hz's saved drafts was made from such data, so reading one counts as having read. It needs no press.
   - When its answer ends with a question to the person, that question still goes to their own connected chat (ADR 0160)
     and as a notice to their own devices, like every other; to nobody else.
   - An operation says that it carries nothing out with `contained=True`: no text from its arguments leaves hz, except
     a choice from what hz already holds. One that does not say so counts as sending. A proposal is no sending, for it
     waits for the person. The provider of the Heinzel's AI is not meant.
9. **A yes to read never covers a change.** A write with a kind is offered as a proposal without any question, since
   it shows the Heinzel nothing, and waits on the approval card whatever its `agents=` says. A write that may save on a
   click (ADR 0186) is the person's own click and never an agent's.
10. **The approval card speaks plainly, and what it shows is what is kept and sent**: "Pip wants to file a work item in
    your tracker.", every value in full with its name, a press that names the act, such as *File the work item*, and *Not
    now*. hz makes the sentence from the operation's declaration, or takes one of its own where that only describes the
    command line. A found server's tool whose whole name is a plain one, such as `create_event`, is called by what it
    does, and the card says through which server; for what hz has no word for, the press is *Do it*.
    Command, ids and the names of operations and tools are in the details, which are there when the card itself doesn't
    say all of it.
    - What can't be carried out has no such press: a mail that nobody would get says so, in place of the empty field,
      and asks for whom it is.
    - What a found server did hz can't take back itself. For the calendar one press asks the Heinzel to, which makes a
      card of its own; a sent mail says beforehand that it can't be taken back.
    - Every argument is there, an empty one as "empty" and null as "nothing", in a look that no value has. Only a
      field that nobody filled in, and that the operation leaves empty by itself, stands in the details alone.
    - Characters nobody sees are taken out once, when the change is proposed, also in nested values, and so are blanks at
      a line's end; an emoji keeps what joins it. A found server gets its arguments unchanged, so there the card writes
      such a character out. A list says how many entries it has, so that no text with line breaks passes for one.
    - What the person's settings decide is settled and shown when it is proposed, such as the project of a new work
      item. A setting changed in between sends it nowhere else.
    - A value the person never said is marked, such as the end of an appointment or its address (`guessed`). The Heinzel
      names what it assumed, and hz adds each field with a time, a day, an address or a name that stands neither in a
      message of the person in this chat nor in anything read in it; an answer that only repeats what was asked proves
      nothing. It compares plainly and adds nothing in a turn with a picture, which it can't read. A new Heinzel's card
      marks only when and how it reaches the person: its name and its place on Today are suggestions. A mark changes
      nothing about what is kept and sent.
11. **What was read is data.** The model gets it in the frame for foreign text, like a found server's answer (ADR 0146),
    and what a failed read says as well.
    Logs and diagnostics hold the kind and the outcome, never the arguments, the result or the text of an error.
12. **Core brings `hz tracker`**: list, show, file and note over the capability `tracker` (ADR 0141), for the projects a
    setting names. The calendar and documents operations that exist get their kind. `hz mail new` reads mail: the
    inbox of the last hours as one list, asked with a number and no word, so that a run nobody watches may use it too.
    It gives the people's names, never their addresses.
13. **No preview flag** (ADR 0115): without a press nothing is read, and the press is the switch.

### Consequences

- Good: a Heinzel can answer about the person's own work, and a plugin gets there with one word in its declaration.
- Good: a stolen yes needs the person's signed-in app, not a sentence.
- Bad: marking text as data asks the model, it does not bind it. A mail can still talk a Heinzel into a wrong answer, or
  into carrying what it read to a website it opens or to a found server's reading tool, for both run without a question
  (ADR 0162). In a turn the person watches, the kinds, the visible tab and Stop limit that; they do not prevent it.
- Bad: the rule for a turn that nobody watches also stops harmless steps: the weather at the place of a meeting has to
  be looked up before the calendar is read, or not at all. A recurring task that reads and looks something up on the web
  can do both only in its first run, for the next one hears the answer. Two Heinzels, one for each, can.
- Bad: hz can't tell whether an answer repeats what was read, so after the first read every answer that heard one before
  it counts as if it did. A published draft and a schedule without an *Always* are told none of them, only what the
  Heinzel answered before; the schedule still hears what the person wrote, so also a quote they pasted.
- Bad: in a turn the person watches, a Heinzel that has read can put words down inside hz, as the name of a new contract
  or in the address of a tab, and a later schedule without an *Always* can find them there and pass them on. It could
  have passed them on in the watched turn itself (above); a published draft can't, for it has no tools.
- Bad: what was read goes to the provider of the AI and stays in the conversation's private record, as every tool
  result does.
- Bad: a plugin's page is trusted code in the app (ADR 0186) and could press for the person; so could an agent with a
  shell and the app's session. Plugin review and the shell stand there, not this record.
- Bad: every question costs one more turn, and a "no" can come back with the next message.

### Confirmation

Unit and integration tests hold each statement and fail without its code: the paths that must not answer, the turn a yes
is valid in, a right taken back in the middle of a read, the unwatched turn that may not ask and, after a read, may not
send, also many answers later and through a tool that says nothing about itself, the schedule that goes on after one
*This time*, and the published draft that holds nothing of what was read or repeated. One table compares what the card shows with what the operation and a found server get. A test refuses
a core operation that reads one of the four capabilities for agents and names no kind, another a card's sentence that
does not say what the press does, and a browser journey walks through No, This time, Always and taking it back.

## More Information

ADR 0099 stays for a reviewed, recurring read with fixed arguments and its evidence. Such a read does not start the rule
of point 8, or tasks that work today would stop; whether it should is open. No scheduled task loses the calendar or the
documents by this record: those operations are for experts, and no Heinzel's turn was offered them. Two kinds of task do
change: one that uses a plugin's everyday operation with such a capability goes without it until *Always* is pressed,
and one that reads a saved draft can no longer look something up on the web after that. Open too: a kind for chat
messages and code hosts, and a permanent "never ask again".
