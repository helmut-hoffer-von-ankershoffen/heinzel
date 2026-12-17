---
status: proposed
date: 2026-12-17
implementation: planned
decision-makers: owner (product), architect (technical shape)
related: 0003, 0019, 0039, 0056, 0065, 0068, 0094
---

# 0187: A plugin view may ask a declared read by key

## Context and Problem Statement

A plugin view has one data source: a read-only operation without arguments, which the app polls every `refresh`
seconds and hands to the view as `data` ([0065](0065-plugins-may-ship-versioned-react-views.md),
[0094](0094-plugins-own-features-and-independent-delivery.md)). A view cannot ask for one item. A page that lists
some dozens of things and opens one of them in full must therefore carry every detail in its one answer, or load all
details through a second, hidden view.

Measured on one installed plugin with 18 page views (hz 0.9.98, one Mac, real data, 73 items):

| What | Measured |
| --- | --- |
| A list answer that carried its details, before any work | 4,010 KB, 14 s |
| Where the 14 s went | producing the answer in the plugin; fixed there, a list is now produced in about 0.6 s |
| The same list as cards only | 133 KB (29 KB gzipped) |
| The hidden view's answer with every detail | 1,872 KB; built in 17 ms and serialised in 12 ms from kept state |
| That answer gzipped | 432 KB, 71 ms to compress |
| Parsing it (`JSON.parse`, one run of seven, median) | 6 ms |
| One detail | 17 KB median, 38 KB largest; all details are 1,402 KB of the 1,872 KB |

So the slow answer was slow to produce, which was the plugin's fault and is repaired there. What remains is size: about
1.9 MB fetched at every full page load and again every 300 seconds, to open a few of 73 items. On one Mac over
loopback that costs tens of milliseconds, not seconds. It matters on a paired device over a network
([0046](0046-an-installable-web-app-with-paired-devices.md)) and it grows with the data. Not measured: how many items
a person opens in a sitting, and the transfer time on a paired device.

How does a view ask for the one thing a person opened, without a write path, a new credential or a new route?

## Decision Drivers

- A page's first answer stays small as the data grows; opening an item fetches that item.
- Nothing new on the wire and no second way to dispatch an operation.
- Plugins already installed keep working unchanged, on an old and on a new app.
- One cache: the app's query cache, with its existing sign-in, origin and private-data rules.
- The smallest change that removes the cost comes first.

## Considered Options

- **Response compression on the web head, nothing else**: the web head sends answers uncompressed today. Gzip takes
  the measured answer from 1,872 KB to 432 KB and needs no plugin change. It removes about three quarters of the
  bytes and none of the growth; every detail still travels.
- **Declared keyed queries over the operation's existing web route** (chosen, after compression): a source is already
  fetched as `GET /api/<operation path>`, built by the server and validated by the operation's own model. A keyed
  query is the same call with scalar query parameters filled in by the app.
- **Declared keyed queries over a new route**: adds a second dispatch path that must repeat the head, privacy,
  availability and identity rules of the first. What it would add is a server-side check that the asking view is
  the declared one, and server-side limits; neither is a boundary (see Trust), so it is not worth a second path.
- **Several fixed sources per view**: removes the hidden view, not the size.
- **Let the view call any read-only operation by name, or hand it `fetch`**: no declaration to review, and against
  the interface a view is given ([0065](0065-plugins-may-ship-versioned-react-views.md) point 4).
- **Leave it to plugins (the hidden background view)**: works today; with compression it costs 432 KB per load in
  the measured case.

## Decision Outcome

Chosen option: **compression first, then declared keyed queries over the existing route**. Compression is a separate,
small change and should be measured before this one is built: if 432 KB per load is acceptable to the owner, this ADR
can wait. Keyed queries are the answer to growth: the list stays a card per item and a click fetches about 17 KB.

**Trust.** A view is trusted installed code in the app's own realm, not a sandbox
([0065](0065-plugins-may-ship-versioned-react-views.md) point 4,
[0094](0094-plugins-own-features-and-independent-delivery.md)). The person's token is in the browser's storage
([0039](0039-a-web-head-a-react-app-served-by-the-api-head.md)) and every operation on the web head is callable on
its own route with it. The declaration and the limits below therefore keep an honest view from a mistake and make a
plugin's reads reviewable in one place. They do not stop a hostile plugin, and nothing here claims to. What still
holds, unchanged and enforced by the server: another origin cannot call (no cookie, bearer only), `/api` accepts the
credentials it accepts today and no other ([0068](0068-human-approval-proofs-and-head-parity.md)), arguments are
validated by the operation's model, and every authenticated answer is `no-store`.

**Shape.**

- `module.view(..., queries={"detail": "item-detail"})` maps a short name to an operation. The declaration checks
  shape only (at most 8 names, each a short identifier), as view metadata is checked today. The operation is checked
  when the view is projected, as `source` is: it must belong to the same module, be `read_only`, be exposed on the
  web head, be available (its module not turned off), and take only scalar parameters (string, integer, float,
  boolean, enumeration); optional parameters keep their defaults. A failure becomes the entry's `problem` and a
  doctor finding, and never hides the module's Python operations.
- The projected view entry gains `queries: {name: {path, parameters}}`, built by the server as the source's path is.
  The view never sees or builds an address.
- The app sets a context around each view's component. The SDK gains a hook, `useViewQuery(name, args)`, which
  returns `{data, loading, error}` and reads the view from that context, so one view cannot ask another view's
  queries by passing an id. Each view also receives a `prefetch(name, args)` prop beside `run` and `submit`, usable
  in an event handler.
- Cache: key `["view-query", view id, name, args]`, fresh for 30 seconds, dropped after 5 minutes, in memory only.
  A confirmed `submit` invalidates the view's keyed entries together with its data; a change of the signed-in
  identity drops them all.
- Limits, enforced in the app: each argument value at most 256 characters, the encoded arguments 2 KB, an answer
  1 MiB (a larger one is refused after receipt and not cached), 4 keyed requests in flight per view and 60 per
  minute. A refused `prefetch` is silent; a refused query is an error the view shows as its fallback. The server's
  own bound is unchanged: its worker threads. No total across tabs is enforced.
- `prefetch` is opt-in per query (`prefetch=("detail",)`), because it runs reads nobody asked for. A keyed query
  must be a local, idempotent read; an operation that calls a connected account or a rate-limited service must not
  be prefetched, and the plugin guide says so. `read_only` is the author's flag; the kernel does not prove it.
- A keyed read is an ordinary operation: also a CLI command, an MCP tool and, unless `private=True`, a route on the
  REST head. Detail reads should be `private=True`; each one adds an entry to an agent's tool list.
- Compatibility: `sdk.features` lists `keyed-queries`, and a view decides by that at run time, never by what Python
  accepted, since an app shell can be older than its server. `queries=` is passed only when it is a parameter of
  `Module.view`. On an app without the feature the list still works and the details do not, unless the plugin keeps
  its old path. Recommended: keep the old path for one release, then declare the minimum core version
  ([0094](0094-plugins-own-features-and-independent-delivery.md)).

### Consequences

- Good: a list answer carries a card per item and a click fetches one detail; the first load no longer grows with
  the number of items.
- Good: no new route, credential or dispatch path; the server change is one projected field.
- Bad: for the measured case on one Mac the gain is small once compression is on; the owner may decide this is not
  worth a new part of the view contract yet.
- Bad: ABI 1 gains a hook, a prop and a context to keep stable.
- Bad: more requests than one poll, and a page that waits on a click when its read is slow. Whether an open stays
  under 200 ms is then the plugin's to prove; this ADR does not prove it. The measured detail is produced from
  kept state in under 30 ms for all 73 together.
- Bad: the limits are app-side discipline, not server enforcement.

### Confirmation

Unit tests of the projection: another module's operation, a write, an operation not on the web head, a module
turned off, a non-scalar parameter and a ninth name each give a `problem` and leave the module's operations in place.
App tests: a view asks only its own queries; an oversized argument and a sixty-first request in a minute are refused;
`submit` and an identity change drop keyed entries; an old app loads a plugin that declares `queries=`. A browser
test of the plugin template opens one item, asserts one small request and none on the second open. The existing
tests of the operation's route cover the credential (no token 401, a foreign origin refused).

## More Information

Order: measure compression on the web head first and decide again. If keyed queries are built: the projection of
`queries` over the existing route, the context and hook, then `prefetch` last. Change-driven refetch is proposed
separately in the next ADR; its map of changes must know keyed queries, so it follows this one.
