# Heinzelmännchen

Your **Heinzelmännchen** are what hz is: one Heinzel for each contract you have. `hz heinzel list` shows them, and so
does the web app's Heinzelmännchen page.

A **contract** keeps one thing true. It is a `<name>.prose.md` file: YAML frontmatter says what it reads and when it
runs, and the Markdown body says what the asset must be. You write it, `hz heinzel check` checks it, `hz heinzel wake`
drafts it, and your daemon drafts it on its schedule. A contract's drafts stay on your machine; nothing is published
by itself.

There are no workflow files. Contracts make the workflow together: one that reads another's output depends on it, and
`hz heinzel graph` draws the result.

This page walks from nothing to a scheduled Heinzel, then lists the reference. Every command is in
[CLI_REFERENCE.md](CLI_REFERENCE.md#hz-heinzel), every setting in [CONFIGURATION.md](CONFIGURATION.md#heinzel). The
reasoning is in the [workflow contracts decision](adr/0021-workflow-contracts.md).

## What is built

Released: contracts, daemon schedules, named Heinzels with their own chat, a reviewed check-in that posts a local
notice, jobs you approve once, a reviewed schedule that the daemon runs, waking on a moved tracker issue, and a
[release-draft workflow](RELEASE_DRAFTS.md) that adds to a shared document once you approve it. Not yet run with real
providers: the scheduled model turn and the release drafts. The rest is under [Not built yet](#not-built-yet).

## The journey

### 1. See what exists

```bash
hz heinzel list      # your contracts, the directories searched, what to run next
hz heinzel check     # every problem by file and line
```

### 2. Write your first contract

```bash
hz heinzel new weekly-digest
```

This writes `weekly-digest.prose.md` into your workflows directory. The starter is valid, commented and has no inputs,
so it dry-runs on a fresh install. Uncomment inputs, publishes and the schedule as you go.

For a complete contract, use a plugin's **playbook**: `hz heinzel playbooks` lists them and
`hz heinzel new <name> --template <plugin>:<template>` writes one ([Playbooks](PLAYBOOKS.md)).

Edit it, then:

```bash
hz heinzel check --path ~/path/to/weekly-digest.prose.md   # after each edit
hz heinzel show weekly-digest                              # is it ready? what does it require?
```

### 3. Try it without spending

```bash
hz heinzel wake weekly-digest --dry-run
```

A dry run fetches the inputs and prints what the model would get: your body as instructions, the inputs as data.
Nothing runs and nothing costs. When it reads right:

```bash
hz heinzel wake weekly-digest        # drafts it now; costs at most `[heinzel] max_usd` (default 1 USD) or the contract's cap
```

### 4. Bind what it requires

`hz heinzel show <name>` lists each requirement, its adapter, and a command for each unmet one:

- An installed adapter: `hz system config set capabilities.tracker <adapter>`.
- No adapter installed: `hz system plugin search --text tracker` finds a plugin that provides the capability.

`hz system capability list` shows every binding. The runner that drafts is a capability too (`agent-runner`, bound to
`claude-code` by default); `hz system doctor` checks it.

### 5. Read your drafts

```bash
hz heinzel drafts                                  # every draft, newest first, with its path and record
hz heinzel drafts --name weekly-digest --latest    # the newest draft of one contract, as text
```

A manual run leaves a record. A daemon run also leaves a receipt with hashes and the runner's report, not the draft's
text.

### 6. Schedule it

Uncomment `schedule:` in the frontmatter: five cron fields in local time, such as `"0 7 * * MON"`. `hz heinzel show`
then names the daemon job, `workflow:me-<name>`.

```bash
hz system daemon status                                # is the daemon installed? If not:
hz system daemon install                               # launchd or systemd runs `hz system daemon tick` every 5 minutes
hz system daemon tick --job workflow:me-weekly-digest  # run it now as the daemon would, with a receipt
```

An edit counts at the next tick. A contract without a schedule or a `recheck` input runs only by hand. [SECURITY.md](../SECURITY.md) says
what runs unattended.

### 7. Keep drafts as long as you need

Drafts and records are deleted 90 days after rendering. Receipts stay.

```bash
hz heinzel prune --dry-run                          # what would be deleted now, deleting nothing
hz heinzel prune                                    # delete it
hz system config set heinzel.retention_days 30      # keep them 30 days; 0 keeps them forever
```

With the daemon installed, the daily job `heinzel:prune` does this for you.

### 8. Measure whether it pays off

```bash
hz heinzel sent weekly-digest --file ~/sent/digest.md --edit-minutes 5   # how much of the newest draft you changed
hz heinzel sent weekly-digest --ref <document>        # or the approved version where it lives, through `documents`
hz heinzel show weekly-digest                         # drafting time, cost and share changed per draft
```

`sent` compares what you sent with the draft and saves the share of words changed, both word counts and the sent
text's hash, not the text. It stays local and is about the draft, never about people.

### 9. Link contracts into a workflow

A contract can read another contract's newest draft, by namespace, name and output:

```yaml
hz:
  inputs:
    digest: {read: "contract:me/weekly-digest#digest", stage: draft}
```

`stage: draft` is required. Then draw the workflow:

```bash
hz heinzel graph            # each contract, what it maintains and what it reads
hz heinzel graph --mermaid  # the same as a Mermaid flowchart, for a document or a pull request
hz heinzel graph --json     # nodes, edges, cycles and inputs nobody maintains
```

A cycle is an error and the contract does not run (`HZC030`). An input nobody maintains is a warning (`HZC031`) and
its runs fail until someone writes it. A team contract cannot read a personal one (`HZC032`).

### 10. Share a contract with your team

```bash
hz team join https://github.com/acme-example/hz-team-payments.git --yes   # or: hz team adopt /path/to/checkout
hz heinzel new retro-agenda --team      # writes <checkout>/workflows/retro-agenda.prose.md
```

`hz team join` clones your team's repository ([TEAMS](TEAMS.md)). Commit the contract on a branch and open a pull
request; CI can gate with `hz heinzel check --path workflows`. Once merged, everyone sees it as `team:retro-agenda`
and can run it by hand. It runs on your daemon only when you say so:

```bash
hz heinzel show team:retro-agenda      # prints the SHA-256 and the approval entry
hz system config set heinzel.schedule_team '["retro-agenda"]'                  # run whatever the file says
hz system config set heinzel.schedule_team '["retro-agenda@sha256:<hex>"]'     # run exactly this content
```

A pinned contract whose file changed does not run until you approve the new content.

### 11. Create a Heinzel with a name and a look

A personal Heinzel has an identity before it has a contract. Create one with a stable request id, then use the
returned `session_id` to reopen it or change its look:

```bash
hz heinzel new-chat create-helper --name "My Heinzel" --appearance '{"hat":"blue"}' --json
hz heinzel sessions --json
hz heinzel session <session-id> --json
hz heinzel profile <session-id> change-look 1 --appearance '{"hat":"teal","accessories":["scarf"]}' --json
```

A profile change names the revision you saw; if another change arrived first, reload before saving. Repeating a
request id with the same payload returns the first result; a different payload is refused. An empty appearance object
restores the defaults. In the web app, a Heinzel's own page changes its name and look, with a preview.

Retire a Heinzel you no longer need. It leaves your list and never wakes (no check-in, schedule or draft workflow
runs), and it takes no new message, not even one sent before you retired it; its whole history stays. Retiring
pauses everything that ran on its own: its check-in, its agent schedules and its draft workflows. Restore brings it
back with its history and all of those still paused; each runs again only after you approve it again, the same way as
a resume after a pause (missed slots are not caught up). Only you retire or restore it, through the CLI or the app;
an MCP client cannot:

```bash
hz heinzel retire <session-id> retire-1 --json
hz heinzel restore <session-id> restore-1 --json
```

To remove a Heinzel for good, open the menu at its name in the chat, or the end of **Customize** inside it, and press
**Delete … for good**. One question names what goes: the chat, what it remembers, its files here, its jobs, its widgets, its page and its diary.
All other notes, files and skills stay, also those it made. There is no way back, so the question also offers to retire
it, which you can undo. What it does at that moment is stopped first, its commands and sub-Heinzels too. What was said
about it in other chats stays in them, and so does what it and other Heinzels or outside agents wrote to each other. A
task from outside that is still open is stopped, and nothing more of its answers goes out. A copy of its page on
another Mac of yours goes as soon as hz reaches that Mac. hz keeps a line that a Heinzel was deleted, without its name:
its number, the time, and what it cost; `hz ai usage` counts that under "deleted Heinzels". Messages it already
sent, notifications your system already showed, drafts it placed in documents and your backups stay as they are. Only
you can do this, in the app: no Heinzel, no job and no command has it. A program that runs as your user with a shell,
such as a coding agent, can still reach what the app reaches. Parts of hz that run meanwhile may hold some of its words
in memory, at the longest until hz is started again.

If a damaged chat can't be read, hz can't tell whose it is. It stays, and hz tells you: it may hold words of the Heinzel
you deleted, or be another one's. You can delete each such chat with a press of its own. Later, `hz system doctor` names
it and where it lies.

### 12. Chat with it

```bash
hz heinzel chat <session-id> <request-id> <message> --json
```

This queues your message. A queued receipt means it arrived, not that the Heinzel has answered. Repeat the same
`request_id` after a lost reply and you get the same message back, not a second one.

Ask your own Heinzel what is open for you, what came by mail, or tell it to file a bug. Before it reads your work items,
calendar, mail or documents for the first time, a card in the app's chat asks you: *For an hour*, *Always* or *No*. *For an hour* covers only reading, only in this chat, and ends by itself or when you say "stop reading my mail". It says what the Heinzel
then sees and which AI gets the text. Only your press on the card counts, never a sentence in the chat, and without it
nothing is read. A Heinzel that works on a schedule reads what *Always* covers and says what it had to leave out. Once
it has read there, it uses nothing that could pass your data on, such as web pages, and "Inside NAME" tells you, under Customize, when it
left such a step out. Without an *Always*, its scheduled work is told no answer that may repeat your data and goes on as
before; what you wrote yourself it still hears, quotes included. The same holds in the chat you connected: there it can't
go back to such an answer and says so.

A yes to read covers no change: a work item is filed only when you press *File the work item* on the card that shows its full text.

"Inside NAME" lists under Customize what it may always read, since when, and takes it back, also while it is answering.
From the CLI:

```bash
hz heinzel data-rights <session-id>
hz heinzel take-back-data <session-id> work-items
hz tracker list                    # what the Heinzel would see: the open work items of your projects
hz mail new                        # what it would see of your mail: who wrote, about what, and how it begins
hz mail show 3f9a0c21d4e7          # one of them in full, by the sign that `hz mail new` gives it
```

`[tracker] projects` names the projects; the tracker itself is the one you [bound](#4-bind-what-it-requires).

`hz mail new` reads the inbox of the mailbox you bound, at most three days back. It names the people who wrote and the
place their mail comes from, never their addresses, and says what it left out.

Ask it how it is. A Heinzel is happy when its work is done, when you talked with it or when another Heinzel answered it,
a bit down when some of its work failed, a bit restless when a question has been open for hours, calm when nothing
happened, a bit bored when that goes on for a whole day, and asleep in the quiet hours when nothing is due. When
much was to do, all of it got done and you took a suggestion or said thank you, it is overjoyed. hz works this out from
what really happened, and it fades within two days. Say "cheer up" and it may move one step, no further than that. Its
face shows it in the list, in the chat and in "Inside NAME", with the word beside it. A mood changes nothing about its work
and asks nothing of you ([why](adr/0221-a-heinzel-has-a-mood-made-of-what-happened-to-it.md)).

Write once how you like things. In the account menu, **My profile** has a text for it: how to talk to you, what you like,
what to leave out. Every Heinzel goes by it from its next answer on, in chats, jobs and when it wakes by itself, and so
does its AI. Only a job that works in a folder does not hear it. It gives no Heinzel a right, and hz refuses what would send its words out. You can also say it, "from
now on, all of you, short answers": hz checks that you typed what the Heinzel goes by, the Heinzel words the line, and
the line above its answer shows it, so you can say "undo". Where hz does not find it, or the chat holds somebody else's
words or private data and the line is not word for word yours, a card asks you first. The page shows what single
Heinzels noted about you, to move what all of them shall know, and one switch stops it without losing the
text. From the CLI:

```bash
hz heinzel person-profile          # the text, its file and who changed it last
hz heinzel person-profile-undo     # take the last change back
```

A note can show a picture and link a file. Say "put the picture in the note" or "link the offer there", or write it
yourself: `![[Photo.jpg]]` shows a picture from the shared `Files` folder, `[[Offer.pdf]]` links any file in it, and the
paper clip in the note's editor picks one for you. The Heinzels' AI hears only the name
([why](adr/0266-a-note-links-files-and-shows-pictures.md)).

It knows in every turn which model, version and effort it runs on, and can look up how its turns went on each
(`hz heinzel turns-compare` shows you the same). It also senses where it lives: when it was born, its Mac, how busy and
how warm that is, how fast its fan turns, and since when it runs and is awake, how many others live there, your name,
role and team, the device you write from, and the weather if a plugin tells it. It hears of these with your message, and
only what is different; it brings them up when they matter or when you ask. To read exactly what it hears, press "Look
inside" above the chat, then the line under "What Helmi senses", then "Word for word, as its AI reads it"
([why](adr/0229-a-heinzel-senses-its-surroundings.md)).

**Look inside it.** "Look inside" above the chat opens "Inside NAME" at the right of it, and it goes along while you
talk. *Now* says what it does, how full its room is and what your next question costs; *Done* what it did; *Crew* whom it
talks with; *Customize* is where you change its name, its look, what it does by itself and what it works with. A press on
its picture opens Customize. "Make it large" puts the same view in the place of the page, and "Put it beside the chat"
brings it back ([why](adr/0242-everything-about-a-heinzel-can-be-seen-in-one-place.md)).

### 13. Schedule a check-in

A check-in posts a local notice every five minutes. It calls no model. Proposing it starts nothing:

```bash
hz heinzel propose-check-in <session-id> check-in-v1 --timezone Europe/Berlin --json
hz heinzel schedule-control <session-id> pause-v1 2 pause --json
```

Pausing is direct. Activating or resuming needs your approval of the exact schedule. In the web chat, choose "Review
activation in chat" and confirm. From the CLI, pass `--approval-proof -` and enter the proof on hidden input or stdin,
never as an argument. Stdio MCP asks for a typed challenge on the terminal. MCP over HTTP cannot reach these controls.

Check-ins need a daemon that ticks every five minutes or faster:

```bash
hz system daemon status --json     # installed, loaded, paused, interval_minutes, version, installed_version, version_mismatch
hz system daemon install --interval 5m
hz system daemon resume            # if it is paused
hz system daemon restart           # if it is unloaded or its version does not match
```

Without a daemon, an approved schedule stays dormant. Approval needs the daemon's version to match your install; only a
tick run by launchd or systemd proves that. After `restart`, wait until `version` equals `installed_version`.

### 14. Give a Heinzel a job

A job is work a Heinzel does for you at certain times, also when you are not there. Say it in any chat, or in the box
on the Heinzelmännchen page. With no Heinzel yet, your first message makes one, with a name and a look you can change
later. "New Heinzel" opens the same box for another one, and nothing is made before you send:

> Create a Heinzel that pushes a notification with the current time, once an hour.

A card shows the new Heinzel: its name and look, what it is there for, when it works, how it tells you, and what it may
use. Whatever you did not say, the Heinzel chose, and says so. One press creates it, and its first run starts at once.

In an existing chat, try **"Send me a push notification hourly with a joke."** Each hour the Heinzel writes
a fresh reply. A job that can read personal data keeps the details in the chat. On your iPhone or iPad, open
**Settings → Notifications → Push to this device** in the same workspace and allow notifications. If registration
stopped halfway through, retry it there. With no phone available, the Mac can show the notice instead.

For a one-time alert, try **"Alert me in 90 minutes that my focus time is up."** The Mac checks for due alerts
each minute. Leave it awake with the background service running. The alert needs no new AI response. Say
**"Cancel my timer"** in that chat to stop it, or use the Heinzel's page to choose among several timers.
**Later** postpones an alert by ten minutes. Quiet mode suppresses the popup. Locked devices get a private notice.

Every Heinzel knows how it looks: ask it for the colour of its hat or its boots. "Make it blue", "take the glasses off"
or "surprise me" changes that at once, and "undo" brings the old look back. Every open window shows it within a second or
two, wherever you said it: in the chat, inside it, in a terminal or on your phone.

It also knows how it is set: its AI, its limits and what is used of them, what it may read or alert to, its folders and
topics, and what is switched off for it. Ask "what may you read?" or "how much may you spend?", and it says the value.
What only you may change, it leaves to you and says where that is.

A job is words and a time, so you change it by saying so in its chat, "make it every two hours", or in "Inside
Helmi", under Customize: press its picture beside the chat, then the time and pick another one, or switch the job off and on. That counts at once. A
new Heinzel has three examples there; a press on one sets it up, and Undo takes it back. What it is there for counts at
once too: "from now on answer me in German" holds for every answer and every run.

A job can come on days of the month too: "on the first of the month", "on the last Friday". Where a late run is of no
use, say so: "if you miss it, not after nine". Then it is left out, and the chat says so.

For a job that runs programs of your own, ask the Heinzel to set a few words for each of its runs, such as `REHEARSAL=1`
or `RUN={run}`, hz's own name for the run, and one command that is asked first: if it says no, the run is left out at no
cost, and you read why. hz sets the words, not the AI, and only after your press on a card; each other value is a new
press, and so is taking one back: press Undo on its page. They are plain text and no place for a password.

You can say it to any other Heinzel too: "Anton should only come every two hours, and never at night". A card shows how
Anton's job would be and how it is, and one press changes it. Pausing Anton, starting him again and retiring him are
such cards as well. If nobody or more than one is called so, you are asked whom you mean.

A mail, a web page or an answer of another service may hold a stranger's words. Once such words are in the chat, also in
what the Heinzel told you there, a change is a card with the old words beside the new. Two things
still count at once when you type them: a time that you name yourself, "make it 06:30", and how this Heinzel looks and
nothing else, "make your hat blue". A link that opens a chat with a text counts as a stranger's words, for anybody can
write one. While you are not there, a Heinzel changes nothing, not even its own job.

**Every change can be undone.** "History", under Done in "Inside NAME", lists what you or the Heinzel changed about its jobs, what it is
there for, its name and its look: when, who, why, before and after. Undo stands beside each one, and below the answer in
its chat. It brings back only what that change made different. If later changes of the same thing would go too, hz names
them first and says how it is then. Undo never gives back what a Heinzel may use.

If you and the Heinzel write the same words at the same time, the later text is not saved. hz shows both, and one more
press puts yours in place.

**What it may use** is a list of its own, and empty at first; one sentence under Customize says it. A Heinzel asks when it needs more, and only your press in
the app is a yes. It can be given your calendars, your new mail and your work items to read. Documents follow. Instead of
reading, it can work in one folder by itself: name the folder in its chat. The card says what it may do there, and your
Mac asks for your finger or password. You can take all of it back at any time. For a brief in the morning, say:

> Create a Heinzel named Helga who reads my new mail and all my calendars every morning and shows a summary on Today.

The card names what Helga will read, such as your mailbox and each calendar you have switched on, and says so when no
mailbox is connected yet. The latest report stands on Today then, with its time. What was not read, such as one calendar
of several or a second mailbox, stands before it in hz's own words. Other programs you connect over MCP get neither
these reports nor `hz mail new`.

**At night it dreams.** After a day on which you talked with it, a Heinzel thinks back on that day once: it keeps what
will still help in a month in its notes, joins notes about one thing, learns from what went wrong and goes on with the
story of its life. Each line names the day and the message it is from. Its page shows in the morning what it did, with
Undo for each part. It waits while your Mac runs on battery or you work, and has a small limit for what it may use of
your AI: 60,000 tokens a night, and 5 cents where hz knows the price. With a dear model that is less of a long day.
"Dreaming at night" in Settings, under Heinzels, switches it off for all; "Pause" in its own schedule for one.

**A folder you give it can say how work is done there.** Give a folder with the plus beside your message, and put an
`AGENTS.md` into it: how to build, how to test, how things are named. A `CLAUDE.md` counts as well, and a `GEMINI.md` where
there is neither. A file further down counts for what lies below it, and a line `@docs/style.md` takes in another file of
the folder. The Heinzel gets the text as soon as it works in the folder, before it changes anything. What you say in the
chat counts more, and such a file never gives a right.

What you change in it counts at once. If a Heinzel changed it, or it came from the web, the text from before goes on
counting until you say yes to the new one. Under Customize, "What Helmi goes by" lists your profile, hz's rules, its task,
what it learned, its skills, and each of these files: a press shows the text word for word, and a switch turns a file
off. Only you see this and decide it, in the app.

**Answers to your mail** it can write, too, and send none by itself:

> Draft an answer to every enquiry in my mail, and send only what I approve.

It reads each of these mails in full. Each answer waits on a card in its chat and on Today, the whole text as it goes
out, with whom it goes to. *Approve* sends exactly this text. *Amend* asks you what should be different, and the Heinzel
writes it anew, on a new card that needs your yes again. *Reject* leaves it unsent. A mail gets one answer. A text that
a tool would send elsewhere, such as to a channel, stands on the same kind of card. The mailbox has to be one hz can
send from.

**Tools** are the other thing it can use: those of hz itself, of each plugin, and of the MCP servers you set up in Claude
Code or Claude Desktop, switched on from Codex, or added by their address. You name the place, not each tool, and Customize lists what there is here. For a book you wait
for, say:

> Look every morning whether the town library has "Emma" on the shelf. If it has, get the reservation ready for me.

The card says what it looks up there and which changes it may prepare. For an MCP server it names the tools that run
without a press: that these only read is the server's own word, which hz can't check. In a job a tool that says of itself
that it deletes, sends or pays waits for a press all the same, and so does one that the server got after your yes. Under
**What exactly** stands how the server is started, with dots for what may be a key; one press shows it to you, and the AI
never gets any of it. If another program or address stands behind the name one day, the Heinzel needs a new yes; tell it
in the chat to ask you again.

hz starts an MCP server when it is first needed and keeps it for all your chats and jobs, until nobody used it for 30
minutes. It remembers what a server offers, so a slow one holds up no answer; it asks again once a day. A server you
switch off for one chat stays out of its next answers; its jobs go by what you allowed them. A place you add to one message
is where your Heinzel looks first for that message.

While you are not there it changes nothing: each change stands on a card in its chat until you press **Do it**, and the
report says that something waits. A newer card for the same thing takes the place of the older one, and after a week
without a press a card is gone. If you take back what the Heinzel may use, the cards from there are gone as well.

If two places stand on a card, what the Heinzel finds at one it may use at the other. After it has read your mail or
calendar in a run, or asked hz itself, it looks nowhere outside hz any more. The connectors of the Claude app are not
among the places, for only Claude itself can use them. hz has connections of its own, in **Settings** under
**Connectors**. Another service may have an MCP server: add it by its address, and hz signs in there itself.

Some servers want a sign-in. Connect opens the page of the service on the computer hz runs on, you say yes there, and
your Heinzels can use it. hz keeps the sign-in in the keychain and sends it to that server only. Disconnect forgets it
and tells the service. A service that lets in only apps it knows, such as Slack or GitHub, says so in the list.

Any spending, deleting for good and every email always wait for you, whatever it may use.

Each run stands in the Heinzel's chat as one line with its time and the report below it. A failure stands there too. The
latest report can also stand on your Today page: say so, or switch it on in the job. Several jobs share one card there. If
your computer slept, the newest missed time runs once, late. A notification you ordered from every run comes at its
time, also at night and at weekends; quiet mode holds it. If a Heinzel may use your data, its notification says only
what waits: a report, a run that did not get done, or something that may need you.

From the CLI:

```bash
hz heinzel save-job <session-id> "Say what time it is now." --every-minutes 60 --tell every-time
hz heinzel save-job <session-id> "Look at my day and remind me of one thing." --title "My morning" --at 07:00 --today
hz heinzel save-job <session-id> "Say that the rent is due." --at 06:00 --of-month 1 --not-after 09:00
hz heinzel job-reports                          # the reports that stand on Today
hz org calendars                                # the calendars it reads, by name
hz heinzel jobs <session-id>                    # its jobs with their ids and next times, and what it may use
hz heinzel job-places                           # hz, the plugins and MCP servers whose tools it could use
hz heinzel tool-places                          # every MCP server hz knows, what each needs, and its id
hz heinzel add-place https://mcp.example.org/   # one more, by its address
hz heinzel switch-place <place> false           # no Heinzel uses it; --session-id: not in this one's chat
hz system connector connect <place>             # sign in there; disconnect signs out
hz heinzel run-job-now <session-id> <job-id>    # and wait for the report
hz heinzel job-runs <session-id> <job-id>       # the latest runs
hz heinzel pause-job <session-id> <job-id>      # resume-job lets it go on, remove-job ends it
hz heinzel take-access <session-id>             # take back all it may use
hz heinzel changes <session-id>                 # what changed, and the command that takes each change back
hz heinzel undo-change <session-id> <change-id>
```

Jobs need the background service (`hz system daemon install`). A new one counts within half a minute. Heinzels work
through Claude Code or a plugin's models: while another AI is chosen in Settings, their jobs wait and say so.

#### Let Claude Code or another agent give it a task

An agent of yours, such as Claude Code, can find your Heinzels, give them tasks and hear what came out. Connect it once;
the same command stands in **Settings**, **MCP**, with the switch and the list of the agents:

```bash
claude mcp add --scope user heinzels -- hz system serve mcp --crew --as "Claude Code"
```

From another Mac of yours it goes over ssh, with the whole path of `hz`, for a command over ssh does not find it by its
name. `mini` is the name by which ssh reaches the Mac with the Heinzels without a password:

```bash
claude mcp add --scope user heinzels-mini -- \
  ssh -o BatchMode=yes mini '~/.local/bin/hz system serve mcp --crew --as "Claude on the Pro"'
```

An agent that has only a shell uses three commands. `task-wait` ends when the task is over or wants something, also if hz
restarts meanwhile, so the agent's AI does not have to ask again and again:

```bash
hz heinzel task-give "Which tree is the oldest?" --to Birch --named "Claude Code" --program claude-code --json
hz heinzel task-wait <task-id> --named "Claude Code" --program claude-code --json
hz heinzel task-say <task-id> "The one in front of the house" --named "Claude Code" --program claude-code --json
```

If two of your Heinzels have the same name, `--to` also takes the id of a chat, which stands in its address
(`?chat=hz-...`).

`task-wait` ends with 0 when the task is done, with 1 when it failed, was declined or stopped, with 2 when it asks the agent
something or needs you, and with 75 when its time is over (`--most`, in seconds).

What a Heinzel would change or send for an agent waits for your own press. If you say no, the agent hears that too.

An agent can say six things in one task, the task itself included. Then hz takes no more from it until you answer a card
of that task or write to the Heinzel yourself, in the app or on your phone.

### 15. Schedule a Heinzel that thinks

Older than jobs, and still there for the schedules you have. For something new, give it a job.

A reviewed schedule can run your instructions on a timer. You record the terms, review them and approve them
separately; the daemon then runs the schedule.

```bash
hz heinzel propose-scheduled-agent <session-id> <request-id> <contract> <max-usd> <timeout-seconds>
hz heinzel scheduled-agent-proposal <session-id> <request-id> --json    # the exact terms and their preview hash
hz heinzel amend-scheduled-agent <session-id> <request-id> <expected-revision> <contract> <max-usd> <timeout-seconds>
```

A proposal changes nothing by itself, and amending it asks for a new review. The budget in a proposal is not enforced
yet. The scheduled model turn is proven only with fakes: no live provider has run one end to end.

### 16. Show a Heinzel how you want it done

A skill is a page of steps for work that comes again, such as your weekly report. All your Heinzels can go by it.

You need not ask for one. Correct a Heinzel twice, lead it through the work, or say how it shall be from now on, and it
writes that down as a skill, or changes the one that is there. The answer says so in its first line, with **Undo** below.
Where hz is not sure that it is what you want, a card asks you first.

Or say it in the chat:

- "Make a skill of that", "Which skills do you have?", "Show me the one for the weekly report"
- "Change it: the figures come first", "Undo", "Put it in the trash"
- "Don't use this skill any more": only this Heinzel stops, the others keep it
- "Don't make a skill of this", or "Never make skills by yourself"

To have no Heinzel write any unasked, switch off *Make skills from what you say* in Settings, *Heinzels*. When your
whole message is a plain wish, like "Make a skill of that" or "Change the skill", it still writes one. With more in the
message you get a card.

```bash
hz heinzel skills                               # which there are, who made each, and how they did
hz system config set heinzel.learn_skills false # skills only when you ask
```

A skill opens no data and no place: what a Heinzel may use stays as it is
([why](adr/0237-a-heinzel-has-skills-makes-them-and-changes-them.md)).

## The figures

![Seven Heinzelmännchen, each showing a state: at rest, working, thinking, waiting for you, asleep, blocked and done](assets/meet.svg)

In the web app each Heinzel shows what it is up to: **working** on a draft, **thinking** it over, **waiting for you**
to approve, **asleep** when there is nothing to do, **blocked** until you fix something, **done** with a happy smile.

![A terminal: hz prints three pixel-art Heinzelmännchen above the name, version and tagline](assets/terminal-art.png)

On a colour terminal `hz` greets you with three of them, a walking one keeps you company during long work and a small
one marks a finished line. They are garnish, never a replacement for words: `hz system config set hz.playful false`
(or `playful` in Settings) turns them off, and they stay away from JSON, pipes, CI and `NO_COLOR` anyway.

## What happens to a contract

```mermaid
flowchart LR
    You(["you, or your team's repository"]) -- "<name>.prose.md" --> Check["hz heinzel check"]
    Check --> Run["hz heinzel wake<br/>or the daemon on its schedule"]
    Run -- "inputs, through capabilities" --> Session["one bounded model session<br/>(no hz tools)"]
    Session -- "draft + .record.json" --> Drafts["hz heinzel drafts"]
```

The model session fetches inputs through the capabilities the contract names, never vendors. It has read-only tools
and never gets hz tools. The draft and a `.record.json` land under `<data dir>/workflow/drafts/<namespace>-<name>/`.
Nothing is published.

## Reference

### Fix an error

`hz heinzel check` prints each problem as `file:line  CODE  field  message`, with a hint on the next line.

| Code | Means |
| --- | --- |
| `HZC001`, `HZC005` | The file can't be read, has no frontmatter, or holds control characters |
| `HZC002`, `HZC003`, `HZC004` | A frontmatter key is invalid, or the YAML is missing or refused |
| `HZC010`, `HZC011` | The file name and `name` disagree; the schedule can't become a daemon job |
| `HZC012`, `HZC013` | A `publishes` operation is missing (warning) or read-only |
| `HZC023` | A key or section that is not built yet |
| `HZC024` | A tool the runner doesn't accept as read-only (warning) |
| `HZC025` | A playbook's `{{asset:<type>}}` placeholder is still in an input's arguments |
| `HZC030`, `HZC031`, `HZC032` | A cycle; an input nobody maintains (warning); a team contract reading a personal one |
| `HZC101`, `HZC107` | `### Goal` or `### Done when` missing or empty |
| `HZC103` | `### Requires` or `### Maintains` don't match `hz.inputs` or `hz.outputs` |
| `HZC105`, `HZC106` | An unknown section (warning); a retired OpenProse section |

### The file

`<name>.prose.md`: YAML frontmatter between `---` lines, then a Markdown body. UTF-8, at most 256 KiB. HTML comments
in the body are your notes; the model never sees them. The schema is
[schemas/contract-frontmatter-1.json](schemas/contract-frontmatter-1.json). The tests use
[tests/fixtures/workflows/weekly-digest.prose.md](../tests/fixtures/workflows/weekly-digest.prose.md).

### Frontmatter

Everything Heinzelmännchen reads is under `hz:`.

| Key | Required | Meaning |
| --- | --- | --- |
| `name` | yes | Lowercase words joined by single dashes, at most 64 characters; equals the file stem |
| `kind` | yes | `responsibility` |
| `description` | yes | What the workflow keeps true, and for whom (at most 1024 characters) |
| `version`, `id`, `x-*` | no | Author's version, OpenProse id, keys other tools use |
| `hz.schema` | yes | `1` |
| `hz.title` | yes | Display name, at most 80 characters; the daemon job's summary |
| `hz.schedule` | no | Five cron fields in local time, or `@daily` and friends; without one or a `recheck` input, only by hand |
| `hz.requires` | no | Capabilities read, `<capability>:read`; never an adapter, never `write` |
| `hz.inputs` | no | By name: `read` (`<capability>.<method>`), `args`, and `window` (`7d` back from the run, or `next 7d`; at most 366d). Each needs its capability in `hz.requires`. Or `read: "contract:<namespace>/<name>#<output>"` with `stage: draft`. On `tracker.issues_updated`, `recheck` (`5m` to `7d`) wakes the contract when an issue moved |
| `hz.outputs` | yes | Exactly one, by name: `format: markdown` (default) or `json` |
| `hz.publishes` | no | Where the draft is meant to go: `action` and `output`; recorded, never run |
| `hz.agent.tools` | no | Read-only tools the model may use, in the runner's naming; empty for the runner's default |
| `hz.agent.max_usd` | no | Most one run may cost; `[heinzel] max_usd` caps it whatever it says |
| `hz.timeout` | no | Session limit, default `10m`, at most `2h` |
| `hz.retries` | no | 0 to 3 retries within a daemon tick, sharing the cost cap |
| `hz.catch_up` | no | Missed slots: `latest` (default) or `skip` |
| `hz.scope` | no | `personal` (the only value) |

Keys such as `owner`, `tags`, `freshness`, `on`, `concurrency` and `scope: team` are not built yet; `HZC023` refuses
them. The runner and model are configuration, never part of a contract (`[capabilities] agent_runner`, `[system.runner]`).

### Body

| Section | Required | Content |
| --- | --- | --- |
| `### Goal` | yes | What is true once the draft is accepted |
| `### Requires` | with inputs | One ``- `name`: ...`` item per key of `hz.inputs` |
| `### Maintains` | yes | One ``- `name`: ...`` item per key of `hz.outputs`: what the output must be |
| `### Done when` | yes | The postconditions, one `- [ ] ...` per line; the model checks them before answering |
| `### Steps`, `### Continuity`, `### Invariants`, `### Description` | no | Guidance and context |

The body, minus comments, is the model's system prompt. The inputs arrive as data in `<input-…>` elements, never as
instructions; each ends at a random mark of its own, which hz names first and nothing in the input can know.

### Where things are

| What | Where | Setting |
| --- | --- | --- |
| Your contracts (`me`) | `<user config dir>/workflows/` (`hz heinzel list` prints it) | `[heinzel] user_dir` |
| Team contracts (`team`) | `<team checkout>/workflows/` | `[team] checkout` (`hz team join`), `[heinzel] schedule_team` |
| Drafts and records | `<data dir>/workflow/drafts/<namespace>-<name>/` | `[hz] data_dir`, `[heinzel] retention_days` |
| Cost cap | 1 USD a run by default | `[heinzel] max_usd` |

A project `hz.toml` can't set any `[heinzel]` key, so a repository someone else controls can't choose which prompts
your daemon runs; `hz system doctor` names the keys it ignored. A bare name in both namespaces is an error that asks
for `me:` or `team:`.

### Who can reach chat and schedule operations

Local CLI, stdio MCP, paired web and the authenticated private API. The unauthenticated REST API and network MCP do
not expose them. A failed check-in notice is retried twice within its tick, then recorded as failed.

### Not built yet

- Approval in place, where the draft lives.
- Writes into shared documents beyond the release drafts, and publishing a contract's draft.
- Lessons from your edits feeding back into a contract.
- Auto-approval.
- The team sink and team scope with leases.
- Waking a contract on any change but a tracker issue's.
- An always-on runner.
- Documents in a job, an amount of money for its runs, and a Heinzel that makes another one or moves.
