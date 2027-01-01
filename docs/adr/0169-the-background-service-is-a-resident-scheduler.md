---
status: accepted
date: 2026-11-28
implementation: partial
decision-makers: owner
amends: 0020, 0126
amends-0020: the unit keeps one resident supervisor running instead of a five-minute tick; jobs gain intervals and resident tasks
amends-0126: reminders are the resident task org:calendar-reminders; the separate reminder unit is migrated away
related: 0116, 0133
---

# 0169: The background service is a resident scheduler

## Context and Problem Statement

[ADR 0020](0020-daemon-head.md) runs `hz system daemon tick` at wall-clock slots: launchd's `StartCalendarInterval`
or a systemd timer starts a short process that runs the due jobs one after another, and a timeout only abandons a
thread. Jobs can only be cron. Calendar reminders need a deadline the tick cannot meet, so
[ADR 0126](0126-calendar-reminders.md) gave them a second per-profile unit with its own setup. The owner decided
(0.9.59, round 3 and 5) that the background service becomes resident, runs many tasks in parallel at arbitrary
frequencies and schedules, runs reminders as one of them, and is the default. A reminders-in-the-tick draft (a child
lane per tick, drafted as 0147 on the unmerged branch `docs/reminders-in-daemon`, c735f8b0a) was overruled by that
decision and is superseded by this record; it was never merged, so no number is renumbered.

## Decision Drivers

- One background service and one consent per computer; reminders without a second unit.
- Tasks at any cadence (cron, interval, always running), in parallel, with a cap.
- A crash, a hang or a memory spike in one task never takes another down.
- New code runs after an update, and an update never interrupts a run halfway without a drain.
- Existing 0.9.57 and 0.9.58 installs keep working until they are migrated, and a changed unit is never replaced.

## Considered Options

- **One resident supervisor per profile that runs every task run as its own child process** (chosen)
- **Threads in one resident process**: a thread can be neither killed nor isolated.
- **A child lane per tick for reminders only** (the superseded draft): overruled by the owner; it still has no
  general scheduler.
- **Keep the tick and add a second resident unit per feature**: two things to install, show and repair.

## Decision Outcome

Chosen option: **one resident supervisor**, because it is the only option that runs arbitrary tasks in parallel and
isolates each run.

1. **Process.** The existing label runs `hz system daemon serve`. launchd: `RunAtLoad`, `KeepAlive`,
   `ThrottleInterval` 10, Background, Nice 10, `LowPriorityIO`, `ExitTimeOut` 90. systemd: `Type=simple`,
   `Restart=always`, `KillMode=mixed`, `TimeoutStopSec=90`, `MemoryMax=768M`; the timer stays as a watchdog that starts
   a stopped service at login and every five minutes. One supervisor per profile holds `supervisor.lock`.
2. **Runs are children.** The supervisor never runs job code. Each run is `hz system daemon run-job ID --slot ISO` in
   its own process group at Nice 10. A timeout kills the group; a child that holds over 512 MB is killed and recorded.
   The memory of the child and its known descendants is read every second, so one of them over the limit is killed
   within about 2 s. Looking for new descendants lists every process, so that happens 1 s after the start and then after
   twice as long each time, at most 15 s, and at once when the known ones grew by a quarter of the limit: a new
   descendant that grows alone is found after up to 15 s. The time limit stays exact.
   What counts is what the processes hold (amended 24 December 2026): macOS's physical footprint, on Linux RAM plus
   swap. RAM alone misses a job that grew and then sits still: a Mac short of memory moves 400 MB out within seconds.
   The time limit doesn't count how long a run was ready and waited for a processor (amended 24 December 2026): at a
   load of 90 a job of three seconds got 0.3 s in five minutes and was killed as if it hung. The system says how long
   that was (`_process_use`), but adds a stretch only when it ends, and a run that gets no processor at all has none
   that ends. So a process that is ready at two looks and had no turn in between counts as waiting for all that time.
   A run that hangs on a connection or a lock isn't ready, so it ends at its limit as before, and after an hour of
   waiting every run does. The child's own limit counts the same way, also for the programs the job started.
   Loading every plugin is half of what a run costs, so the supervisor, which has them all, tells the child of a slot
   when the job's plugin may be loaded alone: neither the job nor its module requires a capability, and its
   distribution neither needs another plugin's nor is needed by one, shares no service type and loaded without a
   problem. Everything else starts in full. This is not a promise the child relies on: its kernel answers alone only
   what Core or the job's plugin provides, and any other question loads every plugin first, through the same source
   checks. A child that finds other plugins installed than the supervisor starts in full, and one that can't load the
   plugin alone starts again in full before any job ran. While one thread loads the others, an import of one of them
   on another thread fails with an `ImportError` instead of waiting or going around the source checks. A plugin that
   relies on another one without declaring it can still behave wrongly, so `daemon.load_all_plugins` switches this off
   for every job and `daemon.load_all_plugins_for` for the jobs of the modules it names. The heartbeat lists the jobs
   that start this way, and the doctor names the setting when one of them fails.
3. **Triggers.** A job has exactly one of `schedule` (cron, as before), `every` (an interval, slots on a fixed grid) or
   `resident=True` (started again whenever it exits). It has `max_parallel` (default 1) and `overlap` `skip` or
   `queue`. An explicit `daemon.max_children` caps normal starts. When unset, four children can run.
   Active listeners can grow that budget to six listeners plus two scheduled children. Further listeners wait.
   An explicit Start now request can exceed either limit (see 11). The background service reads the setting when
   it starts, from its own environment or the configuration file.
   Slots, `catch_up`, idempotency and receipts stay as in 0020; the scheduler's last slot per task is durable in
   `scheduler.json`, seeded from the ledger.
4. **Crashes.** A failed or killed run backs off from 1 s, doubling, to at most 15 min. After 5 failures in a row the
   task is quarantined until another version of hz or of the job's plugin runs, or `hz system daemon resume-job ID`.
   A run that was ended for its memory waits a minute first, one for its time as long as its limit, at least a minute
   (amended 24 December 2026): at once it would take the same again from a computer that is short of it.
   (Amended 22 December 2026: a task whose failures in that row were all timeouts is tried again, one run of its newest
   slot, at most once an hour. A trial that finishes in time lifts the quarantine, one that times out leaves it for the
   next trial, and one that crashes or takes too much memory ends the trials. A child ends itself when its job used up
   its time and says so with exit code 124. Children run at background priority, so a busy machine stretches runs of ten
   seconds to minutes; before, five of those stopped a job for days. An error in one task's bookkeeping never ends the
   scheduler: that task waits a quarter of an hour.)
5. **Loop.** The supervisor sleeps until the next due slot, look at a child or time limit, at most 30 s, and writes
   `heartbeat.json` every loop. The end of a child (SIGCHLD) or a stop signal ends the sleep at once,
   and so do pause, resume and `resume-job`, which send the supervisor a SIGCHLD.
   A pause starts nothing and asks the resident tasks to stop, as a drain does (amended 24 December 2026): they never
   end by themselves, so meeting reminders popped up for up to five minutes after it. One still there after 60 s is
   killed; neither counts as a failure. A run at a slot that is under way finishes. After the resume each resident task
   starts again and each other task runs its newest missed slot, as `catch_up` says. Of the notices that the app or a
   command recorded meanwhile the newest pops up and says how many more are in the list.
   One that ends or resolves by itself isn't gathered: nobody might see it, and with it none of the others.
   A wall clock that moved further than the monotonic clock is logged as a wake from sleep; slots are wall-clock, so
   missed ones follow `catch_up`.
6. **Update handover.** SIGTERM drains: no new runs, running children get 60 s, then are killed, and the supervisor
   exits 0 so the manager starts the new version. A handover request restarts the resident unit
   (`launchctl kickstart -k`, `systemctl restart`); the new process passes 0020's birth-after-request check and commits
   the handover as a manager-bound tick did. `tick.lock` is held while any child runs, so quiescence checks hold.
   The proof of a new version's start reads the whole tool, which takes seconds and on a busy computer far longer. It
   runs beside the jobs, after the first round has started: no job and no meeting reminder waits for it. Only writing
   it down takes the locks (amended 23 Dec). `hz system daemon status`, the doctor and the menu bar say when no job has
   run for some minutes though some are due, or the supervisor is silent, with why and what to do: loaded is not
   running.
   A resident job that the supervisor's own shutdown ended with SIGTERM did not fail; one that crashes or has to be
   killed then did.
7. **Status.** `DaemonStatus` gains `mode`, `supervisor{pid,since,version}`, `tasks[{id,trigger,next,running,last,
   failing,rss_mb}]`, `keeping[{label,memory_mb,since}]` and `overdue`; the Background service pane shows why it keeps
   running. A quarantined job has no next run anywhere, only its next trial if it gets one: the doctor, the job list and `failing` name it with since when,
   why and what lifts it, read from the heartbeat, as a killed run leaves no receipt.
8. **Default.** `install` writes the resident unit unless `--mode tick` is given; `daemon.mode = "tick"` keeps the
   tick. A changed unit is never replaced; status and doctor report it.
   [ADR 0180](0180-updates-start-from-0-9-66-or-later.md) removed the automatic move of an installed tick unit.
9. **Reminders.** Reminders are the resident task `org:calendar-reminders`, wrapping 0126's worker cycle under its
   consent and maintenance locks. The task removes the profile's 0126 unit only when it runs itself (so the resident
   service owns the profile) and only if that unit is byte-identical to what Heinzel wrote; a changed one is kept and
   reported. Without the resident service, the 0126 unit keeps working.
   What a tick ended with, showing the notices that wait, is the job `system.notify:notices` (0043).
10. **Nothing due (added 24 December 2026).** Nearly all of a run's cost is its start. A job may answer `NothingDue`:
    when something is due next, and which of hz's own files could make that earlier. Its slots then go by without a
    run, counted as `passed` in the heartbeat, so the doctor doesn't take them for a standstill. The child tells it
    through a pipe as it ends; nothing is written, and none of the job's code runs in the supervisor, which only
    compares times and files. It believes only what it can check: a time at most an hour ahead, at most eight files
    below the state and data folders, none behind a link, none changed since the run began. Anything else, a failed
    run or no answer, and the next slot runs as before. A slot less than a minute before the time runs too. Every job
    is asked again after an hour, a change of the settings or of what is installed, a pause, `resume-job`, a wake from
    sleep, and by every new supervisor. A job that makes up for every missed slot (`catch_up` all) gets every slot.
11. **Asked for (added 25 December 2026).** Whoever wrote what a job waits for can ask for it (`_start_now.ask`): an
    empty file with the job's name in `daemon/start-now/`, and SIGCHLD to the supervisor, which wakes it. The
    supervisor takes the file away and starts the job at once: before the queue, beyond the cap on children, and
    although the job said nothing is due. Asked for during its run, it runs once more after it. A backoff, a
    quarantine and a pause hold it back as they hold a slot back. A supervisor that starts later finds the file.

### Consequences

- Good: any cadence and parallel tasks; reminders meet 0126's deadline without a second unit; runs are killable.
- Bad: one process stays resident (budget: at most 60 MB RSS and about no CPU when idle).
- Neutral: `interval_minutes` stays in the install record, read-only, for jobs' `max_tick_interval`; resident installs
  record 1.

### Confirmation

Unit tests drive the scheduler with a fake clock and spawner (cron, interval, DST, overlap, cap, backoff, quarantine,
drain, `nothing_due_test.py`), real children (a crash or hang leaves other tasks running; a timeout kills the group;
what one tells through its pipe), byte tests for the
unit texts, and the migration with a fake service manager in an isolated home. Live launchd and systemd runs on a test
profile are still to be done.

## More Information

Design: owner round 3 and 5 for 0.9.59 (jvry, e9g0, isjn).
