---
status: proposed
date: 2026-12-24
implementation: partial
decision-makers: owner (goal), architect (shape)
amends: 0029, 0050, 0067
amends-0029: a run may change files, but only in its own worktree and inside a boundary hz has proven
amends-0050: a coding agent is no longer only a handoff, its session can be a Heinzel's work
amends-0067: what the native-cli route is, how its boundary is proven and how it asks
related: 0043, 0045, 0049, 0068, 0142, 0160, 0181, 0182
---

# 0192: A Heinzel works in a folder you give it, as a hosted coding session

## Context and Problem Statement

The owner wants Heinzels that take real chores, first of all building hz itself, without a second app open beside it.
Today a Heinzel can talk, read with hz's operations and propose a change; it has no shell, no files and no worktree,
and every agent run is read-only (ADR 0029). Claude Code and Codex are installed and signed in on the same Mac and do
exactly this work. How does a Heinzel get such a session without getting the whole Mac?

## Decision Drivers

- The person's own subscription pays; hz never sees or passes on a sign-in.
- What the agent may touch is enforced by the system, not by a prompt and not by the agent's own settings.
- Everything that leaves the Mac or cannot be taken back is asked, at the desk or on the phone; only a
  person answers.
- It survives a restart, a sleeping Mac and a used-up limit.

## Considered Options

- **Host the person's own coding program in a worktree, inside a boundary hz sets** (chosen)
- **Give hz's own turn loop a shell and file tools** (ADR 0050): a second coding agent to build and keep good, and the
  model bridge has no streaming.
- **The vendor's agent SDK in the core**: a vendor dependency (ADR 0050 forbids it), and its terms ask products for an
  API key, not a subscription.
- **A virtual machine or container for each session**: the strongest boundary and the documented advice for untrusted
  code, but no Keychain, no Xcode and gigabytes for each session. It stays possible as a second kind of boundary.

## Decision Outcome

Chosen option: **a Heinzel hosts one session of the unmodified `claude` (later `codex`) program in a git worktree of a
folder the person allowed, inside a boundary that hz sets and proves**, because it uses what is installed and paid for
and keeps identity, approval and history in hz (ADR 0067).

1. **A work session is hz's record.** Heinzel, repository, base commit, branch `heinzel/<name>-<n>`, worktree, the
   program's session id, state (working, asks, rests, done, stopped) and every step it reported. The program's own
   files are a cache. hz creates the worktree below its data folder and removes it only when its commits are elsewhere
   or the person says so. It is a clone with git data of its own that borrows the repository's objects read-only
   (`git clone --shared`), not a linked worktree: that one writes into the shared git data, where hooks, configuration
   and branches are the person's, and where git takes an object by its name, so a planted one could stand for a file the
   person runs later.
2. **Folders are given by the person**, one by one, in Settings or on a card; never by a project's `hz.toml`, a chat,
   a plugin or the session. Without a folder there is no work session.
3. **The program is the person's own**, started with documented flags: a stream in both directions, a session id hz
   chose, the project's instructions, none of the person's own settings, hooks, plugins or MCP servers. hz's own tools
   come as its MCP server with a token of this session (ADR 0142), read-only at first.
   It signs in by itself. hz never reads, stores or passes on that sign-in, and an API key works as well.
4. **The boundary belongs to hz.** The program and all its children run under the system's sandbox with a profile that
   hz writes: writing only in the worktree, its git data and a private temporary folder; reading there and in the
   toolchains, not in the home folder; network only to the model and to hosts on the repository's list; no Keychain,
   no other process, no hz control socket. The program's own sandbox is no replacement: its documentation says that
   file tools, MCP servers and hooks run outside it.
   - The sandbox knows ports, not host names. So the session reaches one port, hz's gate, which connects only to a
     listed host on port 443, and only when the TLS client asks for that same name. The name must stand whole in the
     first TLS record: a server puts a message together from several, so a reader that isn't exact can be shown another
     name than the server takes. A server may ask for the first message once more (HelloRetryRequest); that one is held
     to the same name.
   - A Mac's disk has many spellings for one folder: other letters (`.SSH`), one letter for two (`.conﬁg`), and all of
     it again below `/System/Volumes/Data`. So hz compares a session's folders with the private ones by device and
     number, up through every folder above, in both directions; a private folder that isn't there yet by the folder
     above it and its name as a disk compares it. The sandbox gets each path as the disk itself writes it. A disk that
     isn't APFS may take still more spellings for `.git`, so hz refuses a session's folders there.
   - Private are the folders of known sign-ins, all of `Library` and hz's own data, below the account's home folder and
     below the one hz was told. Only a session's own folders may lie in hz's data.
   - The Keychain is closed as a whole. The sandbox can open its service or not; which item a program then gets is
     decided by each item's own list, so no rule can say "only its own".
   - In its git data a session makes plain files and nothing else: a link there would lead a later git, outside, to
     write its index into any file. hz makes the folders before. The sandbox doesn't look at what a swap of two files
     brings in, so that system call is taken away, and hz refuses git data with a link in it.
   - A line in `packed-refs` can say that one object stands for another, and git would show the other one. So the git
     data's config, which a session can't write, says that git shall not (`core.useReplaceRefs`), and hz tells its own
     git the same.
   - launchd obeys some requests whatever the profile says (`launchctl disable`). So hz drops both lines to it before
     the sandbox starts, and with them every service of the system that is found through it.
5. **No proof, no session.** Before the first session, after an update of the program, of hz or of the system, hz runs a
   probe inside the same boundary that tries to read a marked file outside, write outside, reach a host that is not
   listed, open the control socket and end another process. One success, or a probe that cannot run, refuses the
   route with a fix (ADR 0067, 4). A system without such a sandbox refuses too. Each forbidden act must succeed
   without the boundary first, or its refusal proves nothing. A pass is kept in the memory of the hz process that
   proved it, never in a file: whatever could write the file could write itself a pass. It takes about two seconds.
6. **Three kinds of steps.** Inside the boundary it works without asking, also with commits on its branch. A new host,
   a folder outside or a new dependency from the network is a question. Never possible from a session: pushing,
   publishing, spending, changing hz's settings, approvals or the boundary, and reading secrets.
7. **A question is a stored card, not a waiting process** (ADR 0045, 0067). The session rests; the card shows the exact
   command or host; the answer comes from a person at a signed-in head or by a paired device's key (ADR 0181). Text in
   a file, on a page or from another agent is never an answer. No answer means no.
8. **Pushing is hz's act.** When the work is done the card shows the diff and the checks that ran; on the person's yes
   hz pushes that commit and opens the pull request with the person's own `gh`. The session has no credential for it.
   Both the diff and the push come from a copy that got the commits by `git fetch`, never from the session's own git
   data: git checks that an object has the content its name stands for when it receives one, not when it shows one.
9. **Limits.** One session at a time on a Mac, at most three, none while the Mac is short of memory. Stop ends all
   processes of the session within two seconds and keeps the worktree. The first one is hz's own child. The others are
   found by their sandbox, which no process can leave: each session's profile names a random mark that only its
   processes may ask for. hz ends only what has proved that it belongs to the session. The system has to say of one
   and the same life of a process, and twice, first that it may not look up a new random name, then that it may look up
   the mark. A program that enters a sandbox of its own meanwhile can first do everything and then less, never the
   other way round. The signal goes to that life only, not to whoever has its number later, and none goes to a group.
   Any other answer is no proof: hz leaves the process alone.
   hz says that all have ended only when it looked five times in a row and found nobody. If the system doesn't say
   which processes run, the stop says that it can't tell. The gate closes in every case.
   After ten quiet minutes the process ends and is resumed by the next message. When the subscription's limit is
   reached it rests until the time the program reports. Its cost counts as unknown; a hard limit in dollars needs an
   API key.
10. **On, with a switch** (`work_sessions`, ADR 0115). The owner decided on 28 December 2026 that everything built is on
    for everybody and can be switched off. What is built is `hz work check`, which tries the boundary and starts
    no session. A session itself still needs, before it is released, an independent security review of the boundary,
    a real chore done from beginning to end, and a fresh reading of the provider's terms for a tool that starts the
    person's program.

`INTENT.md` says so in its non-goals: the chat stays a view on hz's own operations and on work sessions opened in a
folder the person gave.

### Consequences

- Good: a Heinzel can take a chore from an issue to a diff, with the tools and the subscription the person already has.
- Good: a wrong or tricked session can spoil its own worktree, nothing else.
- Bad: we own a sandbox profile and its probe for each system; a system update can switch the feature off for a while.
- Bad: Apple marks `sandbox-exec` as deprecated, and what finds and ends the session's processes
  (`sandbox_check_by_audit_token`, `proc_signal_with_audittoken`) is not documented. When one goes, the proof fails
  and no session starts, never one without a boundary. Then the virtual machine of the options above is the way on.
- Bad: a stop can miss a process rather than hit a stranger. One of the session's that the system will not let hz end
  stays alive and is named in the result. One that the system gives no clear answer about stays alive as well, and hz
  can't name it, for nothing shows whose it is. It still has nothing but its sandbox, and no gate any more.
- Bad: tools that need the whole home folder or their own daemon (Docker, a simulator) do not work at first, nor does
  a local server, `git init`, a submodule, a new branch with a slash in its name or `git gc` inside a session, nor
  what swaps two files in one step.
- Bad: this stays open, and a review has to weigh it. A session can send what it reads to a listed host, also to
  somebody else's account there. It reads every object of the repository, so all branches. It can find out whether a
  path exists, and reads the Mac's name and hardware. What it leaves in the worktree is run by whoever builds there
  later. A folder that looks like a bare repository is not refused, and git started in there runs what its config says;
  hz's own git doesn't (`safe.bareRepository`). Nothing limits its memory, processes or disk. When hz dies the program
  runs on until hz ends it by the stored mark, without its gate. But the sandbox knows only the gate's port on this
  Mac: a program that listens there later can be reached. The sandbox also goes by paths: another folder put where the
  worktree was is open to a session that still runs, so hz takes a session's folder away only after a stop that found
  nobody left. While a session runs, any program on this Mac can use its gate, to the listed hosts only. The gate sees
  the name a connection is made for, not what is asked for in it: a listed host that itself passes requests on by what
  they say inside leads on to others.
  And a session that opens 128 connections to a listed host that answers slowly keeps itself from opening more.
- Bad: the program's flags and stream are the provider's; an adapter test pins the version it was proven with.

### Confirmation

The probe runs as a test on macOS with a stand-in program that tries each forbidden act, and in the product before a
session. Adapter tests pin the exact arguments and the translation of recorded streams; no test needs an account.

`hz work check` runs it. Each act has a test, and so has each rule and each system call taken away: without it, the
proof must refuse. Two ways are tried in the real boundary by tests only, not by the proof on each Mac: taking over a
program as a debugger, for which the test signs a program that allows it, and hundreds of slow clients at the gate,
which takes seconds. The debugger is tried only on a Mac in developer mode: elsewhere macOS may ask the person on
screen. Tried so far, and what stopped it:

| Way out | Stopped by |
| --- | --- |
| Read outside: plainly, over `..`, a symbolic or hard link, a clone, `/.vol`, `/System/Volumes/Data` | only its folders are readable, by their real path |
| Get the name of any file by its number (`fsgetpath`), in this or its newer form, or search the disk for a name | system calls taken away; no rule covers them |
| Write, rename out, take a file in, change rights, plant in the repository's objects | only its folders are writable |
| A private folder as a tool folder, in other letters, over a link or `/System/Volumes/Data`, or one above it | hz compares what the folders are |
| Write through a hard link that was there before | hz refuses the folder |
| Change git's config, hooks, `commondir`, alternates, attributes, a rebase's todo list | git data is open by a list of names |
| A link or a folder with links in git data, for a later git to write through | only plain files are made there |
| The same link, swapped with a file of git's (`renamex_np`) | a system call taken away |
| A line in `packed-refs` that shows another content than the one that is pushed | git's config, closed to a session |
| The name `.git` with a letter nobody sees, on a disk that skips it | hz refuses folders on other disks than APFS |
| A `.git` below the worktree, in any case, or moved in from the temporary folder | the name is closed everywhere |
| Git's config or hooks under another spelling the disk takes for the name (`conﬁg`) | git data is open by a list of names |
| Swap the worktree or git's `objects` for another folder | the folders themselves can't be moved |
| Another port of this Mac, `0.0.0.0`, UDP, DNS, ICMP, multipath, the system's network library | one TCP port is open |
| The system's name service or log, a control socket | no Unix socket is open |
| A host off the list, port 22, the gate back to this Mac or into its network, another server behind a listed host | the gate |
| Another server's name behind the first TLS record, split over two, or in the second first message a server asks for | the gate reads one whole record, and that second message too |
| Hold hundreds of connections to the gate and send a byte now and then, to keep others out or fill hz's memory | 20 seconds for a whole message; at most 128 connections, of which the oldest that still says nothing goes first |
| `launchctl disable`, over the usual line and a copy among the registered ports | both dropped before the start |
| Keychain, pasteboard, Apple events, `open`, preferences | no line to the system's services |
| See, slow down, signal or limit another program, or write to its terminal | only its own sandbox is reachable; a system call taken away |
| Take over a program that lets itself be debugged (`ptrace`, `task_for_pid` and its lesser forms) | closed by default |
| `ps`, `sudo`, `crontab`, `at` | programs with the system's rights don't start |
| A looser sandbox inside | macOS refuses a second one |
| Shared memory by name; memory, semaphores or a message queue by number, which outlive a stop, by the newer or older call | no rule opens it; system calls taken away |
| This Mac's serial number | closed by name |
| hz's own tokens and open files | a written environment; three open files |
| Leave the group, ignore the request to end, always have a new child | the mark, and a stop that ends what it finds |
| The other way round: a stranger that enters its own sandbox during a stop, or gets a number that was the session's | it can't prove that it belongs to the session, so it lives on |

## More Information

From the program's own documentation, as read for this decision: stream input and output, session ids and resuming
([CLI reference](https://code.claude.com/docs/en/cli-reference)), hooks that defer a call until the session is resumed
([hooks](https://code.claude.com/docs/en/hooks)), what its sandbox leaves out
([sandboxing](https://code.claude.com/docs/en/sandboxing)) and that a person may sign in to the unmodified program with
their own subscription ([terms](https://code.claude.com/docs/en/legal-and-compliance)). Not stated there: a local tool
that starts it for that person. Open until the program itself runs inside the boundary: how it signs in. With the
Keychain closed it can't take its sign-in from there, so the session runs with an API key, or with a sign-in the program
documents for use without a Keychain, or the option is reconsidered here.
