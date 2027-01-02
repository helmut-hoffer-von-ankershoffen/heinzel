---
status: proposed
date: 2026-12-06
implementation: partial
decision-makers: owner (always on, with a kill switch), architect (shape)
related: 0055, 0169
---

# 0184: The process shows where its time goes

## Context and Problem Statement

A person sees hz use a lot of CPU and cannot tell why: the operating system shows one Python process, not which
connector, job or head keeps it busy. Doctor can say that something is slow, but not what. Most work runs on a few
threads and an asyncio loop inside the web, daemon and MCP processes; scheduled jobs run as child processes
([0169](0169-the-background-service-is-a-resident-scheduler.md)). We need a breakdown of each long-lived process's CPU
time over the last 60 seconds, 5 minutes and 60 minutes, by connector, job, internal area and head, plus plain process
facts, cheap enough to leave on.

## Decision Drivers

- Always available when the problem happens, not after a restart with a debug flag.
- Attribution that counts CPU, not time spent waiting on the network or a pipe.
- Negligible cost: the observer must never become the hot spot.
- Nothing private leaves the process: no frames, file names, arguments or command lines.

## Considered Options

- **A sampling thread that reads boundary labels and scales them by per-thread CPU clocks** (chosen)
- **Pure stack sampling**: counts a thread blocked in I/O as busy, and turns frames into names only by guessing.
- **Boundary deltas only** (CPU clock read at the start and end of each labelled call): reports nothing until a long
  call returns, and leaves unlabelled time unexplained.
- **An external profiler** (py-spy and the like): a new dependency, needs elevated rights on macOS, and nobody runs it
  at the moment the problem shows.

## Decision Outcome

Chosen option: **a sampling thread plus boundary labels scaled by per-thread CPU clocks**, because labels name the work
exactly where hz already knows it (a connector call, an operation, a job, a head request) and the CPU clocks make the
shares measure CPU rather than wall time.

- Boundaries set a label (kind, name, plugin) and a head per thread in a plain dict keyed by thread id; context
  variables cannot be read from another thread. Setting and restoring a label is two dict operations, because
  `Kernel.call` is hot.
- A sampler thread reads the labels about ten times a second and charges each thread's CPU-clock delta to its label.
  Unlabelled threads, including the asyncio loop, are attributed by walking their current frames to the first `heinzel`
  or plugin module, of which only the module name is kept. Time no thread explains is `native/unattributed`; the
  sampler's own time is its own bucket.
- Per-thread CPU clocks: on Linux through `clock_gettime` with a numeric thread ID. A thread can exit between
  samples, making its POSIX handle unsafe to read. On macOS psutil returns thread indexes, so hz uses `ctypes`
  (`pthread_mach_thread_np` and `thread_info`). When the clock is unavailable the shares are scaled to the process CPU
  and marked `estimated`. On Linux, threads outside the Python thread registry contribute to `native/unattributed`.
- Scheduled jobs are children: the supervisor credits each child's process-tree CPU to that job's bucket.
- Results are kept in a ring of ten-second slots (one hour), at most 32 buckets per slot and 256 names. Each
  long-lived process writes its own owner-only snapshot under the state folder; one-shot CLI runs are not sampled.
- Privacy: only bucket kinds, names (connector, job, operation, head, module or package), plugin names, counts and
  process facts leave the process. No frames, file names, arguments, command lines or host name.
- Overhead guard: the sampler measures its own thread CPU. Above 1 percent of a core over 60 seconds it halves its
  rate (100, 200, then 500 ms); above 2 percent at the slowest rate it pauses and says so. Process facts keep working.
- On by default, with a permanent kill switch `[hz] activity_sampling` (`HZ_ACTIVITY_SAMPLING=false`) that turns the
  sampler off; labels then cost only their dict operations. No feature flag: the feature ships whole.
- Surfaces: an operation `hz system doctor activity` (CLI, MCP, REST), a Doctor check that degrades above half a core
  over 5 minutes, a Doctor page section, and a Today widget.

### Consequences

- Good: a person, or a Heinzel, can answer "what is hz doing" from Doctor without a profiler.
- Good: one typed report (`heinzel.spec._activity`) is shared by the sampler, Doctor, the web app and tests.
- Bad: a `ctypes` call into the Mach kernel is new to the core and must be tested on macOS, with the estimated path
  tested as a first-class result.
- Bad: CPU in C extensions that release the GIL lands in `native/unattributed`; async handlers on the loop thread are
  attributed only as finely as their frames.
- Bad: a short process started every few minutes is invisible to the sampler; only the per-process rows show it.

### Confirmation

Unit tests of the shared model reject unknown kinds, heads and states, and a fixture report validates against it.
The sampler's tests check attribution on synthetic stacks, the overhead guard's slowing and pausing, and the kill
switch; a `perf` test keeps the sampler's own cost under the guard's limit.

## More Information

Built so far: the shared report model, the recorder interface, the kill switch setting, the sampler with its per-thread
clocks, ring, overhead guard and snapshots, and the label sites. Not built: the child crediting, the operation, the
Doctor check and page, and the Today widget.

Amendment: the Today widget shows only while hz is at work (10 percent of one core or more over the
window, once a minute of it is covered) or its sampler had to stop itself; quiet is no news. Doctor always shows it.
