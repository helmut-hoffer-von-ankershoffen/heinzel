---
status: proposed
date: 2026-12-28
implementation: built
decision-makers: owner (behaviour), architect (shape)
related: 0180, 0193, 0197, 0218, 0222, 0224, 0228, 0239, 0242, 0248
---

# 0259: A Heinzel says what it did from hz's record

## Context and Problem Statement

Asked "what did you do today?", a Heinzel answered from what was said in its chat. Its person sees the whole record
under Done (ADR 0242): files, commands, sub-Heinzels, every call. That record is closed to a Heinzel on purpose, for a
call may hold private data that its other answers must not hear. How does a Heinzel know what it did, and what failed?

## Considered Options

- **A tool of its own that tells kind, time and outcome of everything, and a name only where nothing was read** (chosen)
- **Open the operations of Done to a Heinzel**: they give what went into a call and what came back.
- **Tell every name and mark the turn that asks**, as a look into the transcript does (ADR 0222): a question about the
  day would then close the network and the shared files to the rest of the chat.
- **Only counts**: its timeline has them already, and nobody learns from them which command failed.

## Decision Outcome

1. **`deeds_list` lists a time**, today if none is named: changes of files, commands, sub-Heinzels, runs of jobs and
   changes of notes, by day and time, each with how it ended. The first line counts all of it. `failed` leaves only
   what failed. What it did in its person's calendar and in Drive (ADR 0248) stands there as well, from the record that
   Undo uses, at once or by a press on its card. What was taken back says so, and a suggestion is called one. A record
   that can't be read is named as missing, so "nothing" is never said for it. A long time is cut to the newest, with the exact words to ask for the rest.
2. **A name is told only of what was done in a clean turn**: one in which nothing private and nobody else's words were,
   from the journal's own marks (ADR 0193, 0197). The mark counts for the whole turn, also for what came before the
   read. A command, file, note or sub-Heinzel that carries a mark itself has no name either, nor has a run whose job,
   role or own schedule was written after a read. Where hz can't tell, the name is left out.
3. **Never what went into a call or came back**, no command line and no text. A name that holds a key is told without it.
   So the turn that asks takes on no mark.
4. **Only its own deeds.** Of a file that changed while another Heinzel worked there too, it hears only that.
5. It is there in every chat and when a Heinzel wakes itself. It changes nothing. The operations of ADR 0242 stay closed
   to agents.

### Consequences

- Good, because the answer agrees with what the person sees under Done, and says what failed.
- Bad, because a chat hears its earlier answers: once one of them had read mail or a page, all later turns count as
  having read it, and what they do has no name here. The list says so and points to `transcript_search`, which tells
  what was said at that time and marks the turn.
- Neutral, because an answer that says "I made ..." in a turn that only looked may be given back once by the check of
  ADR 0239. That costs one short request.

### Confirmation

`tests/unit/modules/heinzel_own_deeds_test.py` and the case in `tests/unit/gates/data_test.py`.
