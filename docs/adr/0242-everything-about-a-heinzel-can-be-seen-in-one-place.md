---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: owner (behaviour), architect (shape)
amends: 0203
amends-0203: the context stands there in numbers at once, in more parts, a person chooses when a talk is summed up, and what the next question costs is said there once, in cents, with the reason when it is more
related: 0039, 0193, 0224, 0228, 0229, 0231
amended-by: 0252
---

# 0242: Everything about a Heinzel can be seen in one place

## Context and Problem Statement

A Heinzel works beside its talk, sends sub-Heinzels, writes files, hears about its surroundings and talks with other
Heinzels. Each of these has a record, and each new part brought a block of its own: to the panel beside the chat, to the
Heinzel's page, or to neither. How full its AI's memory is stood behind "Details for the curious". Where does a person
look, and what do they find there?

## Decision Drivers

- One place to look, the same beside the chat and in the place of the page. Never two of it on the screen.
- Nobody scrolls through ten blocks, and what nobody looks at reads nothing.
- No number is invented. What the AI counted is exact, what hz works out from it says "about", what nobody knows says so.
- What takes room says what it is, and what can go is taken out where it stands.

## Considered Options

- **One view with four tabs, Now, Done, Crew and Customize, small beside the chat or large in the page's place** (chosen)
- **Three tabs, as parts that serve a panel, a window over the message field and a page of the Heinzel's own**: what this
  record said until 28 December. The same things stood in all three, up to three times on one screen, and nobody knew
  which of them to open.
- **One long page with a block for each thing**: ten blocks, read all at once, and the panel is 288 pixels wide.
- **A page for each kind of record**: files, commands and messages would each be somewhere else.

## Decision Outcome

Chosen option: **one view of parts that are built once, in two sizes**. The owner decided on 28 December 2026 that the
panel at the chat stays and goes on while one talks, at the right of the chat; that it can be made large; that the window
over the message field goes; and that a tab "Customize" takes the place of the Heinzel's own page.

**The frame**

1. **It is mounted once** (`InsideHost`), and its element is moved: into the chat's column, or into the page. So it
   never stands twice, and the open tab, the place one reads at and half-written words stay when its size changes.
   Closed, it is gone; only while a form in it holds unsaved words it is kept off the screen, so that they are there
   when it opens again, however it was closed and whichever Heinzel or tab was looked at in between. A reload does not
   keep them, so an update reloads the page by itself only once there are none. Each tab is one part that gets the
   session and a size. Beside the chat stands what is now and the latest few, large all of it. A part is loaded and
   reads its data only while its tab is open or holds such words; Customize stays once it was open.
2. **Small, it stands at the right of the chat**, 360 pixels wide. The page gives way first, and steps aside where it
   would keep less than its least. On a phone, and on a tablet beside a narrow chat, it is a sheet from below, in one size.
3. **Large, it stands at `/heinzel/ID`**, which opens Customize; `?inside=` names another tab, and `?open=` one thing of
   Customize, opened. Every older link still arrives. Making it large is one step of the history. A tab is none, and
   neither is a link to a part of the Heinzel that is open large already, so one Back leaves it after these. What opens
   something else on top of it, such as the settings or another Heinzel, is a step of its own. The large view and the
   chat are always about the same Heinzel.
4. **What is pressed says what opens**: "Look inside" the tab one read last, the picture of the Heinzel Customize, the
   sign in the message field "What NAME has in mind". The same press closes what it opened, and gives the focus back.
5. **Now**: what it does, how full its room is, what the next question costs or that a subscription pays for it
   (`chat-context` says who pays with the AI chosen now, whoever paid for the last answer, and is read again when that
   is changed), what is at work, what comes next, what it senses. **Done**: files, tasks and
   sub-Heinzels that have ended, tool calls, its nights, its life and what was changed. **Crew**: whom it talks with,
   and its topics. **Customize**: who it is, what it does by itself, what it works with, may use and costs, and
   retiring it. A retired Heinzel shows Done.
   What a chat cost says too what came from the token cache of its AI, and until when that holds. An AI that never
   names a figure of its cache is left out of the share, and no money saved is told.
6. **What keeps it from working is said once**, above the tabs, with the one press that helps, and not at all where the
   chat beside it says it already. One writes in the chat: the view has no message field.

**The context**

7. **At the top stand the share and the tokens**, then one bar in the colours of its parts, then a line for each part, the
   largest first, then what is kept free for the answer and what is free. The parts and these two add up to what the
   model holds.
8. **The AI's own count is told as it is, with its time.** How it is split hz works out from the length of each part, so
   that is "about". Before the first answer all of it is called a guess.
9. `chat-context` tells hz's own tools, other apps' connectors, the rules, its task and its surroundings apart. What
   was said beside a message (ADR 0229) takes the talk's room and counts there.
10. **What is only fetched when needed has a line of its own with a size and a dash**: it takes no room until then. The size
    comes from the list of tools hz remembers of a server. A server that was never asked has no size, and the sum a plus.
11. **A person chooses when a talk is summed up**: by itself, or at 24, 48, 96, 160 or 240 kB of talk, offered in tokens and
    only as far as the model holds it. "By itself" stores nothing, so hz's setting (`chat_history_kb`) goes on counting. The
    choice is a record in the Heinzel's journal (`talk.length`) and bounds the turn and the page alike.
12. "Until it sums up" counts to the full length. That hz prepares a summary earlier changes nothing a person sees.

**The surroundings**

13. They come from the function that tells the Heinzel (`sensed`) and from the lines it was told, never from a second
    source. Where the two differ, the page says what it last heard. A thing the page has no words for is shown under its
    own name, so nothing that is told is hidden. The lines can be read word for word.

**What is done**

14. **A file stands there once**, with its newest change, who made it for which question, and how often it changed before.
    It opens to all its changes. What hz's own file tools made stands there too, with commands off as well. Where
    several commands ran at once hz names all of them, for it can't tell which it was.
15. **What looks like a key is hidden before anything is cut, searched or sent**, by its name, its place or its look. A
    checksum looks like a key in hex, and a password in a table like any word, so these stay visible; the page says that
    hz hides what looks like a key, not that none is there.
16. **Of a sub-Heinzel one copy is kept, of its calls alone**, written when it has ended and without keys. None is kept
    if it searched the web, was told of its person or read the notes, if the answer that sent it had searched, or if a
    run sent it (ADR 0226). The copy lies only in the chat's own control journal: no index and no second file holds its
    words. It has no end date, as the copy of an answer has none, and retiring the Heinzel keeps it. The last few copies
    a person looked at are held in memory; `_done_copies.forget` drops those of a Heinzel that is deleted for good.

**Going back in a talk**

14. **A person can take a talk back to before any message of theirs.** Its words and files stand in the message field
    again. From then on nothing after that point counts: not for the AI, its summaries, the search in the talk or the sum
    of the talk. A question about private data or a search that was asked there can't be answered any more, for the
    Heinzel would get a yes to something it no longer knows. The money spent still counts, for it is spent.
15. **Nothing is erased.** Going back is one line in the journal (`talk.rewound`) that names the first message that no
    longer counts; taking that back is a second line (`talk.rewind-undone`). One place (`_rewind.gone`) says which
    messages these are, and whoever reads the talk asks it. A summary that knew a part that is gone, or was written while a
    part was gone that is back, is not used.
16. **What the Heinzel did stays done**, and the question before says so and names it: the steps of that part that did more
    than look, and what was done since after a yes on a card, also on one from before. It names a card that nobody knows
    the end of as such. When the file of a card is damaged, can't be read or is from a newer hz, it names the cards that
    can be read and says that others can't, and so does "What it changed". Files, jobs and sent things have ways back of
    their own. A message that an answer took in while it was written belongs to that answer's question.
17. Going back waits until nothing is being answered, and can be undone until the person writes again. No agent has it: a
    Heinzel that could make its person's talk forget would hide what it said.

**What an AI had before it, word for word**

18. **Every thing in the context opens and is read as the AI gets it**, in one view: a rule, a tool, a message, what was
    sensed, a job, a file. The view says its size and where it comes from, and the exact form is one press away. The
    same view serves the next question and an answer of long ago. Messages are listed in the order of the talk, everything
    else by size.
19. **What an answer had is kept by reference.** After each answer hz writes one list into the chat's journal
    (`interactive.had`): for each message its place there, its length and a fingerprint. hz's own words and the tools are
    kept once under their fingerprint (`interactive.had-words`), and the answers that had them name them. There is no
    second copy of the talk, of a file or of a note. Of the line with both places
    ([0251](0251-two-places-and-two-clocks-the-persons-and-the-workspaces.md)) not even a fingerprint stays. The copy of an
    answer's steps holds neither that line nor the profile.
20. **Nothing is passed off as what the AI got that isn't.** When somebody reads an old message, hz writes it again as it
    does for the AI and compares the fingerprints. The view says when these are only the words, when it is as it is
    today (a note, or a connector that was never fetched), when it is gone and when hz has not kept it. A run of a job
    keeps no such list, for it holds what the run read. An answer from before says "not recorded".
21. **Only its person reads it**, in the app: no agent, no other Heinzel and no command. What looks like a key is hidden,
    as in point 12, also in the exact form: it is taken out of each value before that is written as JSON.
22. **"About this answer" says what hz has recorded and nothing else**: when, how long, by whom, what was done, changed and
    used. Closed it reads nothing and speaks of no money. New in the record are the time to the first word, where
    somebody read along, and the version of hz.

**What it goes by** (28 December 2026)

23. **Customize lists all that says how a Heinzel works, in the order it counts**: the person's profile, hz's rules, what
    it is there for, what it learned, its skills, then the instruction files of each folder it was given (ADR 0214). What
    the person says in the chat comes before all of it, and that stands above the list. The list writes nothing, and to
    look at a file takes none.
24. **Each file says how it stands**: how large it is, who changed it last as far as hz can tell, whether the last answer
    had it, all or a part, whether it waits for a yes, or in plain words why hz does not take it. Each has a switch, on by
    default. A file is read in the view of point 18, and what is different from the text that counted before is one press
    away. A yes names the text that was read; hz refuses it for any other.
25. **The profile and the files stand by themselves in what an answer had.** Of the profile the record keeps its length and
    fingerprint and no copy: the versions of the profile itself say how it was, and where none fits the view shows the one
    of today and says so. The text of an instruction file is kept once by its fingerprint.
26. A changed file that waits is also one quiet line below the answer that met it first, and no card.

### Consequences

- Good, because a new part of a Heinzel has a place: a tab and a size, no page of its own.
- Good, because a number stands in one place: what the next question costs, how full its room is, what it may use.
- Bad, because beside a chat and a page there is room for it only on a wide screen; else the page steps aside.
- Good, because the numbers explain a slow or dear chat without a question to anybody.
- Bad, because a talk of 14,000 tokens in a room of 200,000 has two measures: how full the AI is, and how long the talk may
  get. Both stand there, the second one beside the choice.
- Bad, because a longer talk makes each question dearer. The choice says so.
- Bad, because an hz from before going back existed shows and tells the whole talk again when somebody returns to it.
- Bad, because each answer adds a list of its messages to the journal, about 100 bytes for each.
- Bad, because a note is shown as it is today: a copy from then would outlive a note its person has deleted.

### Confirmation

`tests/unit/modules/heinzel_context_test.py` holds that the parts add up, that unknown sizes stay unknown, and that turn
and page go by the same length. `heinzel_done_test.py` puts a made-up key into calls, outputs and the kept copy and looks
for it, also in the files on disk. `InsideHost.test.tsx` holds that there is one view at any time and that it keeps what
was written; `Inside.test.tsx`, `Tabs.test.tsx` and the walks `web/e2e/chat-inside.mjs` and `heinzel-page.mjs` hold both
sizes, the tabs, the lines, the addresses and what is read when. `heinzel_rewind_test.py` asks what the AI hears, what a
search finds and what the sum says after going back and after Undo; `Rewind.test.tsx` holds the row, the question and what
comes back. `heinzel_context_text_test.py` compares every line of an old answer with what the model was sent, and
`About.test.tsx` holds the rows and that a closed one reads nothing. `heinzel_goes_by_test.py` and `GoesBy.test.tsx`
hold what it goes by.

## More Information

Amended 2026-12-28: the calls of one answer open in the chat as well, by the same rows, while they run and afterwards
([ADR 0252](0252-an-answer-shows-its-steps-and-each-of-them-opens.md)).
