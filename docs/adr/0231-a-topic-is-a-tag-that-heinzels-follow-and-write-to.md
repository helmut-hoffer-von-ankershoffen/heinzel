---
status: proposed
date: 2026-12-26
implementation: built
decision-makers: owner (behaviour), architect (shape)
related: 0180, 0193, 0198, 0217, 0218, 0219
---

# 0231: A topic is a tag that Heinzels follow and write to

## Context and Problem Statement

A Heinzel can write to another one by name (ADR 0217). Whoever has news for everybody it concerns must know who that is,
and must be told when somebody joins them. The notes already had tags a Heinzel can follow (ADR 0218), and heard of a
changed note by a road of their own.

## Considered Options

- **A topic is a tag, and writing there is writing a message** (chosen)
- **A broker**: with channels of their own: a second store, with limits, marks and a road to other computers built again.
- **A topic only where somebody follows it**: fewer words would go over, but on the other computer a Heinzel would say
  that nothing was written, though something was.
- **Waiting for answers**, as with a message to somebody: the writer does not know who listens, so it can't know when to stop.

## Decision Outcome

**A topic is a tag.** One vocabulary for notes and messages: `#choir`. A near word is the tag that is there, and two
tags that were made one are one topic, with all that was ever said in both.

**Writing there is writing a message.** `message_send` takes `to: "#choir"`. The message is kept with its topic and, as
its readers, those who follow it at that moment. So everything a message has holds here without a second rule: the chain
that ends after six, the twenty wakings of a day, the mark of private data and of a stranger's words, the way to another
computer. Nobody has to answer, and the writer does not wait. If nobody follows it, the message stands there to be read.

**Each follower decides how it hears.** By default what comes is collected and wakes it once, after ten minutes at the
latest, or comes along when something else wakes it. `at_once` wakes it for each. That stands beside the tags on its own
page, where its person sees it. The computer a follower lives on decides it, not the writer's.

**One list.** News of a note and a message in a topic go to the same followers, by the same service (`_topics`). The
tags of the notes no longer know who follows them.

**It can say what it follows and wrote.** `tag_list` names the topics it follows itself and who follows each;
`message_list` has what it wrote, and where. A Heinzel that another one passes the person's wish on to can follow a
topic or stop it, only if all of it began with the person's own words: so one on another computer can be asked, too.

**The person can be alerted.** "Alert me when something new comes in there" makes hz itself bring up each new message,
in the name of the Heinzel it was said to. That Heinzel is not among the readers and is not woken, so an alert costs no
request and can start no circle.

Whether a topic may alert is the person's word for this one topic, kept and decided by
the port of alerts (ADR 0245); here stands only which Heinzels to ask for it. In a talk that holds somebody else's words
the wish counts only when the message the person has typed says it and names this one topic; hz looks for that
itself, and else they are asked to write it once more. There is no card: a typed sentence says more than a press.

hz
says above the answer that the alerts are on, with a link to take it back. The line names until when they come also in
the quiet hours: that time begins only when the typed message itself asks for this topic, never by a link or a press.

The screen has the words as those of their writer. A message that heard something from outside brings up no screen but a
notice, and one that may repeat private data is shown without its words. What the person writes there themselves alerts
to nothing.

**Others can be asked to answer into a topic.** `message_send` takes `answer_in`: each reader is woken as by any
message, and hz puts its answer into that topic, whichever way it gives it; nothing goes to the one who asked. That one
does not wait. It hears at once how many it asked, and who can't now and why; later, reading the topic, who has not
written yet.

Whoever is paused with all its jobs is not asked but named: what others want done there waits, too. Only
workspaces that share everything hear of `answer_in`. hz tells each reader the language to write in, for all of it is
read by one person. Who only names a topic in the words to several others is asked once whether they shall write there.

**The person takes part.** They read a topic from its first day on, search it, write into it, and follow it: then they
get a notice for each message, without its words when it may repeat private data. What they write there is their own
word, so a Heinzel may act on it at once, with Undo.

**A topic is one on all of the person's computers.** Each message goes to every workspace that shares everything, also
when nobody there follows the topic, so it can be read as a whole on each. It goes there once, by the road of the other
messages, and waits as long as that computer is off. Whoever reads the topic meanwhile hears which computer is not there
and since when.

What a workspace brings from long ago, when it is connected, wakes nobody. A Heinzel that began to follow
a moment ago hears what comes from elsewhere, too: the computer it lives on knows. One at work is never
among the followers, and nothing that says it comes by a topic is taken from there.

**The person sees the crew as a picture.** `hz heinzel crew-net` counts from the same records who writes to whom and into
which topic, for one day, some days or all time; `crew-talk` gives the words behind one line, `topics-of` what one follows
since when and where it writes. Nothing is counted ahead or kept twice. What two Heinzels of another computer write to
each other by name never comes here, so the picture does not have it; topics it has whole.

### Consequences

- A workspace that is connected later gets what was said in the topics within the last three months.
- Reading a topic goes through every month of the messages. That is one pass over the records for each reading.
- Following a topic is no right: what a message there asks for is done or not by the rules for messages.

### Confirmation

- `tests/unit/modules/heinzel_mood_topic_test.py`: all write into one topic, the person is alerted, and who begins it.
- `tests/unit/modules/heinzel_crew_net_test.py`: the picture, the words behind a line, the topics of one.
- `tests/unit/modules/heinzel_topic_test.py`: who hears what and when, reading, the person's part, what a Heinzel says it
  follows and wrote.
- `tests/unit/modules/heinzel_between_messages_test.py`: a topic is the same on both computers, also when one was off.
