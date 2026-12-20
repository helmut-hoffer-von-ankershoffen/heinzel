---
status: proposed
date: 2026-12-17
implementation: planned
decision-makers: owner (product), architect (technical shape)
related: 0003, 0039, 0056, 0065, 0094, 0169
---

# 0188: A view refetches when its source says it changed

## Context and Problem Statement

A plugin view learns of new data by polling: the app calls the view's source every `refresh` seconds
([0056](0056-modules-contribute-status-items-actions-and-widgets-as-data.md),
[0065](0065-plugins-may-ship-versioned-react-views.md)). One case is already handled: after a write the person
confirmed through `submit`, the app refetches that view's data at once. Not handled: a write through `run`, other
views of the same module that show the same data, and every change made outside the web server's process: by the
scheduler and its jobs ([0169](0169-the-background-service-is-a-resident-scheduler.md)), by a CLI or MCP call, or by
another program or machine writing the data the plugin reads.

Measured on one installed plugin with 18 page views (hz 0.9.98, one Mac, real data), from its configuration and its
answers: a visible page polls every 15 seconds, 240 requests an hour, with answers between 8 KB and about 250 KB,
which is up to 60 MB an hour uncompressed; its background view polls every 300 seconds with 1,872 KB, 22 MB an hour.
An unchanged answer is produced from kept state in about 2 ms, so the cost is bytes, not server time; the web head
sends no compressed answers and the app handles no validators today. The data changes a few times a day. Nearly all
of those changes are made outside the web server's process; the few made on a page go through `submit`. Not
measured: how long a tab is visible per day, and the bytes on a paired device.

How does a view get new data when there is some, and little or nothing when there is none?

## Decision Drivers

- A change a person makes on a page shows on every open view of that module at once.
- A change made by any process of the installation can reach an open page, not only one made through the web head.
- No new long-lived connection per view and no new credential path.
- Plugins already installed keep working unchanged; polling stays the repair for a missed signal.
- The smallest change that helps comes first, and what it does not cover is said plainly.

## Considered Options

- **Step 1: the app invalidates declared views after a write** (chosen, first): a write operation declares
  `changes=("operation-name", ...)`, sources of its own module; the projection carries it, and when the write
  returns without error the app invalidates the views (and keyed queries) fed by those sources. No stamp, no poll,
  nothing new on the wire. Covers `run`, `submit` and sibling views in this tab; not other tabs, devices or
  processes.
- **Step 2: a change stamp per source in shared state, read by the app in one small poll** (chosen, second, only if
  still needed after step 1 and compression).
- **The same stamp, sent on the app's existing notice stream**: the app already reads an authenticated event stream
  with `fetch` and the bearer header, with no ticket and no cookie; it reconnects by itself and already carries an
  event named `changed`. A `views-changed` event there needs no new connection and no request every 2 seconds.
  Against it: that stream exists only when a module provides notifications, and data invalidation would depend on
  an unrelated feature. A fair alternative transport for step 2; the stamp and what a module calls are the same.
- **A stamp in the web server's memory**: rejected. The scheduler, its jobs, a CLI call and a stdio MCP call are
  other processes; a mark made there would die with them, and those are most of the changes.
- **Compression and validators only**: compression is a separate, small change and removes most of the bytes
  (the 1,872 KB answer is 432 KB gzipped). A validator needs the app to keep it and to handle 304, since
  authenticated answers are `no-store` ([0039](0039-a-web-head-a-react-app-served-by-the-api-head.md)); the stamp
  of step 2 would be a cheap validator, because the server need not produce the answer to compare it.
- **Shorter intervals**: what plugins do today.

## Decision Outcome

Chosen option: **step 1 now; step 2 only after measuring again**. Step 1 is a few lines in the app and one projected
field, and it completes what `submit` already does. With compression on, the measured plugin may need nothing more:
the owner should decide step 2 from numbers taken then.

Step 2, if built:

- The stamp is a counter per operation, kept where every process of the profile can raise and read it: one small
  file or row under the state directory, written atomically. It survives restarts and serves several workers.
  Nothing is kept in one process's memory.
- A module marks its own source after its write is durable: `module.changed("operation-name")`, from an operation,
  a job or a service in any process. A mark before the data is committed would make a reader fetch the old state
  with no second signal. That a module marks only its own sources is a rule for trusted code, checked by name, not
  a boundary ([0065](0065-plugins-may-ship-versioned-react-views.md) point 4). A read-only operation may not carry
  `changes=`.
- The server reads the stamp before it runs a source or a keyed query and sends it with the answer in a header. The
  app reads `GET /api/_web/views/changes` every 2 seconds while the tab is visible, once on becoming visible, never
  while hidden: a map of view id to `{source or query name: stamp}`, a few hundred bytes. The route sits on the
  bearer-guarded API app, with the credential rules of every other `/api` call. It lists every view projected
  without a `problem`; the server cannot know what is mounted. The map tells a reader when something changed, which
  the one owner of an installation may know.
- When a stamp in the map differs from the one an answer came with, the app invalidates that source or query, no
  sooner than the larger of 5 seconds and twice the duration of its last read; the last change wins. The server
  answers the map from one read of shared state per second at most, however many tabs ask.
- A view opts in with `refresh_on="change"`. Its declared `refresh` stays as written and is used as it is on an app
  without the feature; on an app with it, the interval is raised to 300 seconds as the repair for a missed signal.
  The author does not branch. `sdk.features` lists `change-signal`; `refresh_on` and `changes=` are passed only
  when they are parameters of `Module.view` and `Module.operation`.
- Known limits: a mark names an operation, not an item, so one changed item drops every cached key of that query.
  A source fed from outside every hz process (a file another program writes, a repository another machine pushes
  to) is not marked by anyone: such a plugin needs its own watcher that calls `changed`, and one that opts in
  without it moves from seeing a change within 15 seconds to within 300. The measured plugin is of this kind for
  most of its data.

### Consequences

- Good (step 1): a save shows on every view of the module in the tab at once, with no new wire and no poll.
- Good (step 2): an idle opted-in page costs a few hundred bytes every 2 seconds instead of a full answer per view
  per interval, and a job's change reaches an open page within about 5 seconds.
- Bad (step 2): a shared stamp, a route, a poll and a declaration to keep stable, for a gain that compression may
  already have taken; and a plugin without a watcher trades freshness for bytes.
- Bad: one more thing an author can get wrong: a forgotten `changed` shows as stale data for up to 300 seconds.

### Confirmation

Step 1, app tests: a `run` and a `submit` of a write with `changes=` refetch the named views and keyed queries once,
and not after an error; a write without it behaves as today. Projection tests: `changes=` naming another module's
operation, an unknown name, or on a read-only operation is a `problem`. Step 2: a mark made in another process is
seen through the route; a change during a read is seen (the header's stamp is older than the map's); a burst of marks
gives one refetch; no poll in a hidden tab and one on return; a restart loses no mark; an old app with a new plugin
polls at the declared interval; the route refuses a missing and a foreign credential. A browser test of the plugin
template saves a value and asserts both of the module's views show it without waiting for a poll.

## More Information

Order: step 1; compression on the web head (separate); measure requests and bytes per hour again; then decide step 2
and its transport (the poll above or the notice stream). Keyed queries are proposed in the previous ADR; this one
follows it, since `changes=` and the map name keyed queries too.
