---
status: proposed
date: 2026-12-17
implementation: planned
decision-makers: owner (product), architect (technical shape)
related: 0003, 0065, 0094, 0169
---

# 0188: A view refetches when its source says it changed

## Context and Problem Statement

A plugin view learns of new data only by polling: the app calls the view's source every `refresh` seconds
([0065](0065-plugins-may-ship-versioned-react-views.md)). The author must choose between a short interval, which
re-reads and re-sends an unchanged answer all day, and a long one, which shows a change late. After a person saves
something on a page, the page shows the old state until the next poll unless the plugin fakes the new state itself.

Measured on one installed plugin with 18 page views (hz 0.9.98, real data): its pages poll every 15 seconds and its
background view every 300 seconds; the background answer is 1,296 KB and the largest page answer about 250 KB, sent
whole each time although the data behind most of them changes a few times a day. With a 15 second interval a change
is seen after 7.5 seconds on average; the page's own budget for reacting to a click is 100 ms. How does a view get new
data when there is some, and nothing when there is none?

## Decision Drivers

- A change made on this machine shows on an open page within a second or two; an unchanged source costs almost
  nothing.
- No new long-lived connection per view and no new credential path.
- Only the code that owns a source may say that it changed.
- Plugins already installed keep working unchanged; polling stays the fallback and the safety net.

## Considered Options

- **A change stamp per source, set by the owning module and read by the app in one small poll for all views**
  (chosen)
- **Validators only (ETag and 304 on each source)**: saves the bytes, not the request per view per interval, and the
  server still computes the whole answer to compare it.
- **Server-sent events**: a browser `EventSource` cannot send the bearer header the app uses, so it needs a second
  credential path; one more long-lived connection to keep alive through sleep and restarts.
- **The existing browser bridge socket**: it serves another purpose with its own session rules; mixing data
  invalidation into it couples two features.
- **Shorter intervals**: what plugins do today; it multiplies the cost shown above.

## Decision Outcome

Chosen option: **a change stamp per source, read in one small poll**, because it needs nothing new on the wire but
one cheap request, and keeps who may signal a change inside the module that owns the data.

- The kernel keeps, per read-only operation that is a view's source or a declared keyed query, a stamp: a counter
  that only grows, in memory, starting at the process's start time.
- A module marks its own source changed: `module.changed("operation-name")`, callable from that module's operations,
  jobs and services. The call is refused for an operation of another module and for a name that is no source. A write
  operation may also declare `changes=("operation-name", ...)`; the kernel then marks those sources after the write
  returned without error. Nothing outside the process can mark a source: there is no route for it.
- The app reads `GET /api/_web/views/changes` every 2 seconds while a tab is visible (not at all while hidden): a map
  of view id to stamp, for active views only, a few hundred bytes, with the session as every other call. When a
  stamp differs from the one a view's data was read at, the app invalidates that view's query (and its keyed
  queries), which refetches once.
- A view that opts in declares `refresh_on="change"`; its `refresh` interval then becomes the fallback (not below
  300 seconds), so a missed signal is repaired by the next poll. A view that does not opt in polls exactly as today,
  and stamps are not kept for it.
- A stamp says only "read again": it carries no data and no reason. The answer is fetched through the source, with
  its usual private-data rules; the stamp map names view ids the signed-in person can already list.
- A source that changes very often is bounded: a view refetches at most once per second per source, the last change
  wins.
- Feature detection: `sdk.features` lists `change-signal`; `refresh_on` is passed only when it is a parameter of
  `Module.view`, so a plugin built for a new app loads on an old one and polls there.

### Consequences

- Good: a save shows on the page within about two seconds without the plugin faking state, and an idle page costs one
  request of a few hundred bytes every 2 seconds for all views instead of a full answer per view per interval.
- Good: together with validators (a separate, smaller change) an unchanged fallback poll costs a 304.
- Bad: a module must call `changed` where its data changes; a source fed from outside the process (a file another
  program writes, a repository another machine pushes to) still needs the module's own watcher or the fallback poll.
- Bad: a stamp is per process: with more than one server process a change marked in one is not seen through another.
  Today there is one; the scheduler's child processes ([0169](0169-the-background-service-is-a-resident-scheduler.md))
  must report through the parent. This is the first thing to revisit.
- Bad: one more poll; it replaces many larger ones only for views that opt in.

### Confirmation

Unit tests: marking another module's operation or an unknown name is refused; a write with `changes=` marks after
success and not after an error; the changes route lists active views only and needs the session. A browser test of
the plugin template saves a value and asserts that the view shows it within three seconds with `refresh` at 300, and
that an idle minute makes no source request.

## More Information

Cost: a stamp table in the kernel, `Module.changed`, the `changes=` declaration, one route, the app's poll and
invalidation, and the template's example. Build first: the stamp, `Module.changed` and the route with the app's
invalidation for opted-in views; `changes=` on writes second. Server-sent events can replace the 2 second poll later
without changing what a module calls. Keyed queries are proposed separately; a keyed entry is invalidated with its
view's source.
