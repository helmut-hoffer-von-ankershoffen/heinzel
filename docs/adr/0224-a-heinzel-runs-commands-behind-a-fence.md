---
status: proposed
date: 2026-12-26
implementation: built
decision-makers: owner (behaviour), architect (shape)
related: 0162, 0180, 0193, 0194, 0199, 0214, 0218
---

# 0224: A Heinzel runs commands behind a fence

## Context and Problem Statement

A Heinzel can read and talk, but it can't sort a folder, count lines in a thousand notes or keep a list under version
control, although every Mac has the programs for it. An AI that runs commands is also the widest door there is: what
it has read may pose as an order, and a command reaches everything its person can reach. How does a Heinzel get
hands, and what can they never touch?

Some work needs more than that: a project somebody wants looked after every night needs its tests run, its packages
fetched and its changes pushed. This record says for both what a command may do, and how a chat, a job and a job with a
folder differ. There is one fence and one record of what ran and changed.

## Decision Drivers

- Several things at once, and long ones without anybody waiting.
- No key, no password, no file of the person that they did not give, whatever the AI was talked into.
- Nothing runs that nobody knows of, and everything can be ended.
- What a command changed can be seen, and taken back.

## Considered Options

- **A list of allowed commands.** `git` alone can start any program, so a list that is useful protects nothing.
- **A virtual machine or a container.** Safer still, but it needs a download of gigabytes, starts in seconds instead of
  milliseconds, and doesn't have the Mac's own programs.
- **pydantic-ai-harness.** Its shell runs commands as the person, without a fence, and ends with the turn. The fence,
  the background and the waking would still be ours.
- **The commands of Claude Code or Codex.** They exist only with that AI, and hz could neither fence nor list them.

## Decision Outcome

1. **Two tools.** `run` takes up to eight commands and runs them side by side; each gets its own answer. `processes`
   shows what runs and what it printed, and ends it. A command that is meant to take long, or takes longer than two
   minutes, goes on in the background. When it ends, hz wakes the Heinzel with what came out.
2. **The fence is closed by default.** macOS holds it (`sandbox-exec`), and hz tries it once in each of its processes
   before the first command. A command may use the shared folder `~/Heinzel` (`Files` to change, `Notes` to read), a
   folder its person gave with the plus in the chat when it begins in it, and the programs of the Mac. It reaches no
   service of the Mac: no keychain, no clipboard, no ssh agent, no program somebody is signed in to. Its home folder is
   its own and goes when it ends. Where there is no such fence, there are no commands.
3. **Network and private things never meet.** A command with the network sees neither notes nor given folders, and none
   runs beside one that does. What a command with the network wrote or printed counts as a stranger's words.
4. **A stranger's words stay marked.** A file from the web, or written by a command that had seen such words, carries a
   mark. Marked files and notes are closed to a command unless it asks for them; then it has no network, and the turn
   counts as one that has read a stranger and private data (ADR 0193). A file's mark doesn't say which of the two it is,
   so asking for a saved page also closes the chat's web search. Two kinds are open unasked: all of them to a chat that
   has read private data already, and to any chat that has heard a stranger the files its own commands made without
   private data, as long as nobody else changed them. In a folder its person gave, a marked file is closed in the same
   way, and where hz can't see all files a command begins only with `marked`. The name of a closed file stays readable, and a name can say
   something private; that is accepted. What a command prints carries the same mark as soon as another command with one
   ran beside it, or a marked file came into its folders, since it began. Such a turn, and one nobody watches, has no
   network and only the shared folder. If it asks for more in a chat, the command waits on a card, word for word (ADR
   0162). One press runs exactly that in the background, and what it prints counts as a stranger's words. At most three
   wait at once. A run of a job leaves no card: what it lacks, it says in its report.
5. **Everything ends.** Each command has a keeper, a small process of its own. It ends the command with all it started
   when its time is up, when hz ends, or when it goes over a limit: 200 MB of output, 4 GB in one file, 8 GB of memory
   or half of what the Mac has, 500 more programs, or a disk that runs full. Because a program can leave its group, its
   session and its parent, but not its fence, hz finds what is left by the fence. A Heinzel that is retired or moves to
   another computer has its commands ended, and hears it.
6. **Changes are noted and can be taken back.** hz looks at the shared folder before and after each command and notes
   which file changed and whose command ran then. The line stays for good; what a file was before goes after 30 days,
   and a file over 10 MB is only noted. Whoever looks, also for an undo, hz asks each time which commands run, so what
   one has written by then keeps its mark. Of a folder that may only be read hz keeps no copies, but while a command
   runs that may change it.
7. **Output stays.** After a week it is packed, and it goes only with the chat. When a chat is deleted for good, its
   commands are ended first, then everything hz kept of them is removed, and their names in the list of changes. The
   files stay: they are their person's. What hz's own tools write, or a person brings back, stands in the same list and
   is held to point 3: nothing marked or private is written while a command with the network runs.
8. **It is on, and its person can switch it off** (`heinzel_hands`), and the network by itself
   (`heinzel_hands_network`). Until 28 December 2026 both were off; then the owner decided that everything built is on
   for everybody, with a plain switch in Settings (ADR 0115). The fence, the marks and the cards are the same as
   before. While commands are off and could be on, a Heinzel says so when it is asked for one, and names the switch;
   it never switches it itself. When commands are switched off, none starts any more, also not in an answer that is
   at work, and what still runs is ended within a minute. When only the network is switched off, what runs with it is
   ended the same way. Settings that can't be read let nothing start, but end nothing. The list, the notes on changes
   and the way back stay, whatever is switched off.
9. **Skills** (ADR 0237). A command finds in `$SKILLS` a copy of its own of those it may read, made when it starts:
   what is brought in or changed later never reaches it. One that was written after reading something private is closed
   to the network only: its person has read it and said yes to it for every chat.
10. **Code is worked on in a copy.** In a given folder everything hidden is closed, so there is no git in there. For a
    folder under git, `code_copy` makes a clone of the branch that is checked out, with a branch of its own
    (`heinzel/NAME`), in `~/Heinzel/Code`. Only what is committed comes along, and that is more than the given folder
    shows: hidden files that were committed, and every older version, so also what was deleted since. hz says so before
    the press that gives such a folder, and beside it in the list of given folders. The person's folder stays as it is.
    Every copy closes as soon as they take that folder back. While commands are off none of this is there, also not in
    an answer that is at work.
    - A command that begins in the copy sees that copy, what its Heinzel's commands printed, its own copy of the
      skills (point 9), and nothing else: no network, no `Files`, no notes. So it runs there also after a stranger's
      words, unlike in a folder of the person, but only in a turn that somebody watches. What it prints is marked as
      that turn is.
    - It reads whatever is called `.git` and never writes it. Else a git that hz starts, or the person at the top of the
      copy, would run what a command wrote into its settings. hz commits (`code_commit`), with no hook and nobody's
      settings, and only while no command runs in there. `code_change` replaces words that stand in a file exactly once.
    - Nothing leaves the Mac without a press. `code_send` leaves a card with the commit, the address, the text, and the
      files that are different, also those that one commit changed and a later one put back. It names them up to 20,000
      characters, and says first how many there are and how many it does not name. Of a commit it shows the first line
      of the message, and says so if there are more. At most three such cards wait at once.
      The press looks at the commit, the address and the folder again, pushes that commit to the copy's branch, never
      with force, and opens a pull request with the person's own `gh`. An address hz can't use is not repeated, for a
      password may stand in it. The person's own hooks don't run at that push, for one could obey a file that a command
      wrote.
    - A push takes along every older commit the other place lacks. So no card is made for work on commits that are only
      on this Mac by what the person's folder remembers of its origin, nor for a folder that gets from one place and
      sends to another. That memory can be wrong: git keeps it when the address of origin changes, also after a fetch.
      So the press asks the place itself, before anything is pushed: if no branch and no tag there leads to the commit
      the copy began with, or the place can't be asked, nothing is sent and the person reads why. To count, hz gets
      commits it doesn't know into a folder of its own that goes at once; the copy and the person's folder stay as they
      are.

    ADR 0192 hosts the person's own coding program instead; both can stand side by side.
11. **A job can work in one folder its person chose.** The folder stands on the card of what the Heinzel may use (ADR
   0194), beside nothing else, and a yes to it needs the person themself (ADR 0199). Without a folder a job stays as it
   is. With one, each run of its jobs works there by itself and asks nobody:

   | | In a chat | A run of a job | A run with a folder |
   | --- | --- | --- | --- |
   | Reads and changes | `Files`; a given folder; reads `Notes` | `Files`; reads `Notes` | The whole folder, hidden files too, and nothing the Heinzels share |
   | Network | With a clean turn, or one press | None | Web servers |
   | Sign-ins | None | None | git's, at the servers the folder's remotes named at the yes |
   | The person's own programs | None | None | Those in `~/.local/bin` and the like, to read |
   | The limit of a command | Its own time, also in the background | Its own time | The time of the run; nothing goes on without it |
   | A run may take | | 5 minutes, 12 requests | 60 minutes, 60 requests, 3 million tokens where they are paid |
   | Other tools of hz | All | Those for its data and places | One notice; no notes, no messages, no web tools |
   | Hears what the person wants of every Heinzel (ADR 0218) | Yes | Yes | No |
   | Hears the town and device of its person and the town of its Mac (ADR 0251) | Yes | Yes | No, only the clocks |
   | The command asked before a run (ADR 0194) | | In `Files` | In the folder, also without network; its person hears of the folder before |
   | Who gives the orders | The person | The person, and the Heinzel with an undo | The person, by the job as it stands at the yes and what they change later |

   **git signs in outside the fence.** A small program beside the keeper answers for two things only: the password of an
   `https` server and a connection by `ssh`, both only to the servers that stood in the folder's git settings when the
   person said yes. The card names them, and one that comes in after they looked makes it another card, for which the old
   press does not count. A server that comes in later gets no sign-in, and the report of the run says so; the person allows
   it by giving the folder again. No key and no agent is in the fence, but the password of an `https` server is, once
   git has asked for it: the card says so.

   **From the yes on the words of such a run are its person's**: no chat changes its job or what the Heinzel is there
   for, it goes by no skill whose newest steps somebody else wrote, and what a Heinzel set itself to do runs without the
   folder. Before the yes a Heinzel may have changed its job in a clean chat, as every Heinzel may; the run follows
   those words, the card of a Heinzel that is there already names its jobs by their titles, and so does the notice of
   the first run.

   **The run is a process of its own**, so that the background service stays free, and at most four go on at once. hz's
   own update waits for them, three hours at most. Stop, taking the folder back and pausing the job each end it, also
   while the command asked first runs; when commands are switched off, none starts any more.

12. **A rehearsal can send nothing.** If the person wants to see first what a Heinzel would do, each run works in a copy
   of the folder. Its commands have no network and no sign-in, which the fence holds and not the AI. The copy shares its
   blocks with the folder, so it is there in a moment; the newest one stays to be looked at. The AI itself still hears
   what the commands print, as in every run.

13. **No command reaches launchd.** The keeper takes the way to it away before the fence closes, so a command starts,
   ends, disables and changes no background service and no login variable. Tried on macOS 27.2 with a service made for
   it: every order of `launchctl` ended with an error, and the service ran on.

### Consequences

- Good: a Heinzel does real work on files with the programs everybody trusts, and its person sees and stops it.
- Good: an order hidden in a page finds no network, no keys and no private folder.
- Bad: Apple calls `sandbox-exec` outdated. If it goes, commands go with it until another fence is built.
- Bad: only on a Mac.
- Bad: what a run with a folder reads there can go to any web server. The card says that hz does not check it.

Known limits:

- With the network a command also reaches devices at home, and can send away what lies unmarked in `Files`.
- The limits for the disk and the memory are looked at once a second; a command can go over them for that long.
- `diff <(a) <(b)` does not work: Apple's `diff` copies to a folder that all programs share, which stays closed.
- Two commands that run at the same time both stand behind a change that one of them made.
- In a folder, no command reaches a server on this Mac, not even one that another command started, so tests that need
  one start it themselves in a form that needs no port.
- With the sign-in of `https`, git inside the fence sees the password it uses. A command could keep it, and could send it;
  the card says so.
- What a run changes in the folder, such as a script or a git hook, runs with all rights when somebody starts it later;
  the card says so.
- Tools that keep their sign-in in the Keychain or in a hidden folder, such as `gh`, are not signed in there.
- While a run with a folder goes on, the chat with that Heinzel waits. Stop ends the run.
- In a copy of code, programs that lie in the person's home folder (`uv`, a virtual environment, `node_modules`) are not
  there, and nothing can be downloaded into it. Git can't rebase, switch or stash there.
- A command can make a folder inside the copy that looks like git's own data under another name. A git that the person
  starts inside that folder obeys the settings in it. At the top of the copy it does not, and hz starts none in there.

### Confirmation

`tests/unit/modules/heinzel_command_test.py`, `tests/unit/modules/heinzel_command_fence_test.py`,
`tests/unit/modules/heinzel_command_beside_test.py`, `tests/unit/modules/heinzel_command_off_test.py` and
`tests/unit/modules/heinzel_command_card_test.py`; for code `tests/unit/modules/heinzel_code_test.py`. For a folder:
`tests/unit/modules/heinzel_folder_space_test.py`, `tests/unit/modules/heinzel_job_folder_runs_test.py` and
`tests/unit/modules/heinzel_job_person_test.py`; for launchd `tests/unit/modules/heinzel_folder_launchd_test.py`, whose
real orders run only on a throwaway Mac.
