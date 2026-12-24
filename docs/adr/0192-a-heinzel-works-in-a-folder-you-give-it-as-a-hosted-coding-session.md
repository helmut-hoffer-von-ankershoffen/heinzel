---
status: proposed
date: 2026-12-24
implementation: planned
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
   or the person says so.
2. **Folders are given by the person**, one by one, in Settings or on a card; never by a project's `hz.toml`, a chat,
   a plugin or the session. Without a folder there is no work session.
3. **The program is the person's own**, started with documented flags: a stream in both directions, a session id hz
   chose, the project's instructions, none of the person's own settings, hooks, plugins or MCP servers. hz's own tools
   come as its MCP server with a token of this session (ADR 0142), read-only at first.
   It signs in by itself. hz never reads, stores or passes on that sign-in, and an API key works as well.
4. **The boundary belongs to hz.** The program and all its children run under the system's sandbox with a profile that
   hz writes: writing only in the worktree, its git data and a private temporary folder; reading there and in the
   toolchains, not in the home folder; network only to the model and to hosts on the repository's list; no Keychain
   item but the program's own, no other process, no hz control socket. The program's own sandbox is no replacement: its
   documentation says that file tools, MCP servers and hooks run outside it.
5. **No proof, no session.** Before the first session, after an update of the program, of hz or of the system, hz runs a
   probe inside the same boundary that tries to read a marked file outside, write outside, reach a host that is not
   listed, open the control socket and end another process. One success, or a probe that cannot run, refuses the
   route with a fix (ADR 0067, 4). A system without such a sandbox refuses too.
6. **Three kinds of steps.** Inside the boundary it works without asking, also with commits on its branch. A new host,
   a folder outside or a new dependency from the network is a question. Never possible from a session: pushing,
   publishing, spending, changing hz's settings, approvals or the boundary, and reading secrets.
7. **A question is a stored card, not a waiting process** (ADR 0045, 0067). The session rests; the card shows the exact
   command or host; the answer comes from a person at a signed-in head or by a paired device's key (ADR 0181). Text in
   a file, on a page or from another agent is never an answer. No answer means no.
8. **Pushing is hz's act.** When the work is done the card shows the diff and the checks that ran; on the person's yes
   hz pushes that commit and opens the pull request with the person's own `gh`. The session has no credential for it.
9. **Limits.** One session at a time on a Mac, at most three, none while the Mac is short of memory. Stop ends the whole
   process group within two seconds and keeps the worktree. After ten quiet minutes the process ends and is resumed by
   the next message. When the subscription's limit is reached it rests until the time the program reports. Its cost
   counts as unknown; a hard limit in dollars needs an API key.
10. **Behind a flag** (`work_sessions`, ADR 0115) until an independent security review of the boundary, a real chore
    done from beginning to end, and a fresh reading of the provider's terms for a tool that starts the person's program.

`INTENT.md` says so in its non-goals: the chat stays a view on hz's own operations and on work sessions opened in a
folder the person gave.

### Consequences

- Good: a Heinzel can take a chore from an issue to a diff, with the tools and the subscription the person already has.
- Good: a wrong or tricked session can spoil its own worktree, nothing else.
- Bad: we own a sandbox profile and its probe for each system; a system update can switch the feature off for a while.
- Bad: tools that need the whole home folder or their own daemon (Docker, a simulator) do not work at first.
- Bad: the program's flags and stream are the provider's; an adapter test pins the version it was proven with.

### Confirmation

The probe runs as a test on macOS with a stand-in program that tries each forbidden act, and in the product before a
session. Adapter tests pin the exact arguments and the translation of recorded streams; no test needs an account.

## More Information

From the program's own documentation, as read for this decision: stream input and output, session ids and resuming
([CLI reference](https://code.claude.com/docs/en/cli-reference)), hooks that defer a call until the session is resumed
([hooks](https://code.claude.com/docs/en/hooks)), what its sandbox leaves out
([sandboxing](https://code.claude.com/docs/en/sandboxing)) and that a person may sign in to the unmodified program with
their own subscription ([terms](https://code.claude.com/docs/en/legal-and-compliance)). Not stated there: a local tool
that starts it for that person. Open until the first slice: whether the program finds its sign-in inside the profile of
statement 4. If it does not, the session runs with an API key or the option is reconsidered here.
