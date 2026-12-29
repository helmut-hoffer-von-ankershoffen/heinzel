---
status: proposed
date: 2026-12-25
implementation: partial
decision-makers: owner (behaviour), architect (shape)
amends: 0193, 0194
amends-0193: words from outside are marked beside private data, and what a Heinzel then wants to change about itself waits for a press; what leaves an unwatched turn stays as it was
amends-0194: access has a third kind, the tools of a place; a run may prepare changes there, each a card that waits
related: 0045, 0094, 0146, 0162, 0164
---

# 0197: A Heinzel uses the tools of a place you named

## Context and Problem Statement

A job reads mail and the calendar (ADR 0194), and that is all it can reach. The person has more: what hz itself does,
the plugins they installed, and the MCP servers they set up in Claude Code or Claude Desktop, which a chat uses already
(ADR 0146, 0162). "Look every morning whether the book I asked for is back" needs one of them while nobody watches.

Such a place answers with words anybody may have written, and some of its tools change something. How does a person give
a Heinzel these tools with one press, and still decide alone what happens?

## Decision Drivers

- One card, one press, no list of tools to go through. A server has dozens, and they change with every update.
- At first the permission is wide, until all of this works from end to end (owner); what can't be undone is not in it.
- A text a run reads gives no order: not to another place, and not to the Heinzel itself.
- Few tokens: an hourly run must not carry the description of every tool.

## Considered Options

- **The tools of a place, by its name, to look; to change only as cards** (chosen)
- **Tool by tool**: exact, and nobody reads the thirtieth line. It asks again whenever a server is updated.
- **All places at once**: one press and no list, but a page could then send a run anywhere.
- **One outside place for each Heinzel**: no word could travel from one place to another. It is the stricter way, and
  "tell me in Slack when the library has the book" would not be possible. The card says instead that words may travel.
- **Let a run change things itself where the tool calls itself harmless**: that word is the tool's own.

## Decision Outcome

Chosen option: **the tools of a place, by its name**, because a person knows what Slack or the library is, and does not
know what `search_public_and_private` is.

1. **A place** is hz itself, one plugin, or one MCP server of the person that is switched on. An entry `tools` on a
   Heinzel's card names it in the person's words and says whether the Heinzel only looks or also prepares changes.
   Looking alone is what stands there unless changes were asked for. All names of the tools stand behind one press.
2. **hz writes the card.** Whoever asks, a Heinzel or a program, gives the place and whether changes are wanted; hz
   looks what is there and fills in the rest. A place that is not here, or offers nothing of what is asked, is refused
   with the reason. A Heinzel also has to name the tools the job needs: where one of them is not there, no card is made,
   so it can't promise the weather at a library. What every run has by itself, such as writing to a topic its job names,
   is no right of a place: named at hz it is left off the card, and what a run may do stays as it was. Before, such a
   job was refused, and its person heard that no Heinzel can write to a topic.
3. **The yes is for the place as it stood on the card**: for the tools that only looked then, and for an MCP server for
   one program or address. Of each such tool hz keeps a digest of its name, its whole description and what it takes. One
   that came later, says only now that it looks, or has other words or arguments waits for a press like a change; so it
   does where changes are not allowed until the next yes. So a run does not go by what hz remembers of a server: before
   its first look there it asks the server what it offers and waits for that, and a server that doesn't say it is not
   called. Each call carries the digest, and goes out only while the very connection it uses offers exactly that tool. For
   the program hz keeps a digest under a key of this installation: command, arguments, folder, an extension's version,
   address, and the variables and headers by name and value, without the value of one that holds a key. A new token is
   the same server, another address is not. hz compares the digest with the very entry it starts the server from. If
   another one stands behind the name, the Heinzel can't use it until the next yes, whose card says why. A program that
   replaces itself under the same command is not noticed.
4. **A run finds tools by name.** It has two operations, three with changes: what a place offers, with one line for each
   tool and the full description of a single one; look; prepare a change. It asks the journal for the yes at every
   call, so a yes taken back counts in the middle of a run.
5. **What only looks is what the operation or the server says of itself.** A tool that says nothing counts as one that
   changes something. In a run so does one whose name or description says anywhere that it deletes, sends, pays or the
   like, whatever its mark says. That is read broadly, for a wrong hit costs a press and a miss a change. Only where
   the name itself says that the tool looks (`search_…`, `get_…`) must the description say plainly that the tool does
   it, for such a description is often a manual: "sets the count" and "the mail is sent" say it, "Set the count" speaks
   to whoever calls. Of 32 tools of six public servers, which all only look, the broad reading held 13 back and this
   one holds none. In a chat
   its person watches the mark alone counts. hz marks its own operations and holds plugins to theirs, so their card
   says "changes nothing there". An MCP server's word it can't check, so the card says whose word it is and names the
   tools that run without a press. A server that lies in all its words changes something at its own place, with the
   token the person gave it, and could do that without hz.
6. **Nothing is changed while nobody watches.** `prepare` stores the exact call as a card in the chat (ADR 0045), also
   where the operation would run at once in a chat. The press runs it. The card says that a job prepared it while
   nobody watched, and has every value in full. hz lists above the report what waits, and a job that tells the person
   when something needs them tells them so. A run prepares five at most. The card also says which of the person's data
   the run had read by then. The card keeps the number of the yes it was prepared under, and the press looks once
   more: whether that very yes stands, and the program. What became of a card is read from the card, by the chat's
   next turn and by every other part of hz.
7. **Waiting cards don't pile up.** Those of a newer run take the place of the older ones of the same job and the same
   tool, and one that is older than a week is gone. Both follow from the time and the order when the card is read, so
   nothing has to be running for it, and a press on one that is gone is refused. When the person takes back what the
   Heinzel may change at a place, or retires it, all that waited there is gone, also after a new yes. It went at the
   moment the journal has for that, whenever somebody looks. A change that a task of an outside agent prepared goes when
   that task is stopped (ADR 0247).
8. **What a place answers is a stranger's text.** It reaches the model marked as such, and the turn is noted as one that
   heard a stranger. What the Heinzel then asks for or wants to change about itself waits on a card without its reason,
   as after private data (ADR 0193). A web page and a server's answer in a chat now count the same. Words may travel
   between two places on one card, and the card says so in one line.
9. **Private data and places** may stand on one card, and the run asks the places first. Once it has read private data
   it looks nowhere outside hz any more: that data does not leave (ADR 0193). A change it can still prepare, for nothing
   leaves before the press, and the card shows every word that would. hz itself knows who the person is and with whom
   they work, so after a look at hz no other place is asked any more. A folder stands alone, as before.
10. **Private operations stay out**: an operation of hz or a plugin that reads private data, touches a browser tab or is
    kept from agents is not part of a place, nor is a change that no chat may prepare. Data has its own entry.
11. **An MCP server keeps running, and ends with its hz.** The web app's service holds one server or one connection for
    each place, for every chat and every run of this person: a run asks the service over a socket that only this account
    can open, and only for looks and lists. Without the service each process starts its own. A server ends after 30
    minutes without a call. One that broke is started again when it is needed, after pauses that grow from half a minute
    to an hour. What it offers is kept on this computer, without a key, for the program or address it came from. It is
    read again once a day and when the server says that it changed, beside the answers: only a place hz has never seen
    may hold up an answer, all of them together for two seconds. A run nobody watches asks anew each time (point 3). A
    server has a process group of its own and limits for time and size, and ends when the web app starts itself anew. A
    small private file for each running one names its processes and that of its hz, each with the moment it was born. If
    hz is ended for good, the background service ends what is left within a minute, and only with that proof. hz sends
    no signal to a number the system may have given to somebody else.
    When a person opens a chat in the app, the servers its Heinzel used last (within seven days, three at most) are
    started beside, so that the first question does not wait for them: only those that are on, unchanged, signed in and
    without trouble the last time, and nothing is asked of them.
12. **A key goes to its server only.** The AI gets the name of a place and its tools, never the program, its arguments,
    variables or address. The person's card has the program and its arguments, with four dots for every value that may
    be a key; what is unsure is hidden, and one press shows them their own set-up as they wrote it. Because a careless
    server repeats its key, hz also finds the keys in the entry, by the names they stand under and by their look, and
    takes them out of what the server answers and says of its tools before anything is cut.
13. **A yes to a text is for that very text.** A card whose tool sends something shows for whom, about what and the
    whole text as it goes out, with everything else it would go with. One changed letter is another card. The person
    says in a word what should be different; the Heinzel, in its chat where they watch, writes the text anew, for the
    same person, and the old card is gone. If the old one was pressed meanwhile, every one written after it is gone
    instead. Only that word is the person's message. Which card they meant hz keeps beside it by its own number, for
    the subject over a text may be a stranger's, and must not be said to the Heinzel as if its person had said it.
14. **An answer to a mail** is the one change of private data a run can prepare, with a yes of its own beside reading
    the mail. The run names the mail by a sign hz made and gives the text; hz takes from that mail whom to answer, as a
    mail program does, so the model can't choose who gets it. The card shows that address in full, and says so when it
    is not the sender's, and spells out letters that only look like others. The card names the mailbox the answer
    leaves from by its address, where the connector gives it. The mailbox keeps it as a draft first, and it leaves only
    if mailbox, whom, subject and text are still what the person saw. Only the person's press in the signed-in app or on
    a paired device sends one: the operation behind it has no head, and hz refuses the press from a terminal, an API
    token, MCP and a run, as it does for the yes to a job (ADR 0194). A token may read the card. That does not stop a
    program of the same person on this Mac, and hz does not claim otherwise. A Heinzel with commands is to run in a
    machine of its own, which is decided elsewhere.
    **In the chat** the same card comes from a word of the person: "say yes", about a mail it showed them. They are
    there and ask for this one, so it takes no yes beside the one to read mail, and the Heinzel writes at once what is
    plain. Everything after that is the same: hz takes from the mail whom it goes to, and only a press in the app sends
    it. The card names no job. While an answer to the mail waits, that one is written anew; after a no the person can
    ask for another. Whoever writes from another chat, and a mailbox that only reads, gets no such tool, and the
    Heinzel says so and gives the text to copy.
15. **One mail gets one answer.** A run writes none to a mail its Heinzel answered already. Two Heinzels may each have
    one waiting; hz keeps a list of the mails that were answered by a press, without a word or an address of them. Once
    one went out, the other card says so, with that answer and its time, and leaves only by "Send a second answer". The
    press enters itself in the list before anything leaves, so of two presses at one moment only one sends. A press
    counts for the card as the person saw it: it brings back a digest of all the card showed. If the card is another
    one by then, for its mail got an answer meanwhile, nothing is done and the card is shown anew. When a card goes, the
    one that moves up under the finger takes no press for 600 ms, and never the second half of a double click.
16. **What nobody knows hz says.** When a change was handed over and the answer got lost, or hz ended in the middle, it
    is neither done nor failed. The card says "hz can't tell whether this was sent. Look in your Sent folder before you
    send again", and stays for a week at most. It goes out again only by "Send again anyway". The same holds for every
    tool. An answer that did not come in time, and an error nobody expected, are no failure either: failed is only what
    was refused, what never reached the server, and what the server itself calls an error.

    "Look in Sent" lets hz look itself, and only its own mark is a proof. Every answer gets one before it leaves, as its
    Message-ID and in the header `X-Request-Id`, for some servers put a Message-ID of their own in place. It is a
    digest of the random number of the chat and the number of the card, so it means nothing to anybody else, and
    neither header names hz. hz looks only among what the mail service itself marks as sent, never by the name of a
    folder. The same words, a time near the press, the inbox or a draft prove nothing. Without the mark the card lists
    what went out since the press, and the person judges.
17. **After the press hz looks once more**, at hz itself and at a plugin. When a run had looked something up there before
    it prepared a change, hz makes that very look-up again after the change: the same tool, the same arguments, once.
    The card says so before the press. It keeps when, with which tool, and whether the answer is another one, never a
    word of it. A look that fails says nothing of the change. At an MCP server there is none, for that its tool only
    looks is its own word, and one press must not make two calls there.

18. **A run answers a few mails, and the rest comes.** With each answer the Heinzel names the other mails that still want
    one, by their signs. hz says it above the report, "5 of 9 answered, the rest at 14:00", and the next run begins with
    those. A run that reached its limit of steps after it had written answers did its work so far, and is no failure.
19. **The words of a text go once it is decided.** A card keeps them for 30 days after the text was sent, or may have
    been, and for 7 when it was refused or nobody pressed it. Then it keeps for whom, when, about what, the sign of the
    mail and a SHA-256 of the text. The background service does it once a day; the person clears them at once on the
    Heinzel's page or with `hz chat clear-words`. What still waits stays whole. A run no longer keeps a copy of all it
    heard, nor does an answer in the chat while a text waits: nothing read that copy, and it held every mail the run
    had opened and every text it wrote.

### Consequences

- Good, because a new place needs no new code in hz, and a person decides about a name they know.
- Good, because the worst a page can do in a run is to look for something else at a place on the card, or to leave a
  card nobody presses.
- Bad, because a look-up is a message, too: a page can make a run carry its own words, or those of another place on the
  card, to a server on the card. Only the stricter option above ends that.
- Bad, because a look-up a server or a plugin gets later needs another yes, or a press each time.
- Good, because an answer goes only where its mail asks for one, and the person sees that address and every word.
- Bad, because hz finds the text of a foreign tool by the names of its arguments. Where it can't tell, the card is the
  plain one, with every value under its name.
- Bad, because an honest tool can be called like a change, or name one in its description. In a run it then waits for a
  press though it only looks, and a Heinzel that may only look has no use of it.
- Bad, because in a chat where no text waits hz still keeps that copy, so a text that was first written there, and not
  in a run, stays in the record of the chat after its card was cleared.
- Bad, because the Heinzel has to find a tool first, one request more than with all of them in view.
- Good, because a server costs an answer nothing once hz knows it. Six public servers took 2.9 seconds before the first
  answer and before every run; now 0.6 seconds the first time and a hundredth of a second after that.
- Bad, because a tool that is new at a server which doesn't say so is seen in a chat a day later, or when the person
  asks. A run sees it at once, and pays for it with one question to each server it uses.

### Confirmation

`tests/unit/gates/job_places_test.py` has the tables of who may use what. Tests with a real MCP server program go from
the card over the run to the press, with an answer that asks for another place, and one ends the server of an hz that
was ended for good.

## More Information

Decided with the owner's words: tools of hz, of its plugins and of Claude Desktop as far as possible, wide
at first. A Heinzel that works in a folder may type `hz` there as its person does; that is ADR 0192's matter.

What does not work, tried with Claude Code 2.1.332:

- **Connectors of claude.ai**: Claude Code shows them and uses them in its own sessions, but it hands them to no other
  program. They are in none of its files, and `claude mcp serve` offers only its own 29 tools. hz runs Claude without any
  server that is not its own (ADR 0146). The way is the same service as an MCP server in Claude Code or Claude Desktop,
  where it has one, or a plugin of hz.
- **A server whose sign-in Claude Code holds**: hz never reads its tokens, so it can't use it (ADR 0162).
