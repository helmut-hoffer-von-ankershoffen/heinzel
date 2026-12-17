---
status: proposed
date: 2026-12-17
implementation: planned
decision-makers: owner (product), architect (technical shape)
related: 0003, 0019, 0065, 0094
---

# 0187: A plugin view may ask a declared read by key

## Context and Problem Statement

A plugin view has one data source: a read-only operation without arguments, which the app polls every `refresh`
seconds and hands to the view as `data` ([0065](0065-plugins-may-ship-versioned-react-views.md),
[0094](0094-plugins-own-features-and-independent-delivery.md)). A view cannot ask for one item. A page that lists
seventy things and opens one of them in full must therefore carry every detail in its one answer, or load all details
through a second, hidden view.

Measured on one installed plugin with 18 page views (hz 0.9.98, one Mac, real data): a list answer that carried its
details was 4,010 KB and took 14 s; after moving the details to a hidden background view the lists are under 300 KB,
but that hidden view's answer is 1,296 KB, fetched in full at every full page load and again every 300 seconds, to open
at most a few of the seventy items. Opening one item needs a few KB. How does a view ask for the one thing a person
opened a moment ago, without a write path, a new credential or a way to call anything it likes?

## Decision Drivers

- A click opens what it names in under 200 ms; a page's first answer stays small.
- A view still never holds the session credential and never chooses a URL.
- Only reads; no new way to cause an effect, and no new way to reach another plugin's data.
- Plugins already installed keep working unchanged, on an old and on a new app.
- One cache: the app's query cache, with its existing sign-in, origin and private-data rules.

## Considered Options

- **Declared keyed queries: the view names read-only operations of its own module, the SDK offers `query` and
  `prefetch`** (chosen)
- **Several fixed sources per view**: removes the hidden view, not the size; all details still travel at once.
- **Let the view call any read-only operation by name**: no declaration to review, and a view could read another
  module's private reads.
- **Hand the view `fetch` with the credential**: breaks the rule that a view never holds the token
  ([0065](0065-plugins-may-ship-versioned-react-views.md)).
- **Leave it to plugins (the hidden background view)**: works today, costs 1,296 KB per load in the measured case and
  grows with the data.

## Decision Outcome

Chosen option: **declared keyed queries**, because they give a view exactly the reads its module declared for it and
nothing else, through the cache and the checks the app already has.

- `module.view(..., queries={"detail": "character-detail"})` maps a short name to an operation of the same module.
  Declaration fails at import when the operation is missing, belongs to another module, is not `read_only`, or takes a
  parameter that is not a scalar (string, integer, boolean or an enumeration). At most 8 queries per view.
- The SDK gains `query(name, args)` (a hook: `{data, loading, error}`) and `prefetch(name, args)`. Both go through the
  app's own client, so the request carries the session exactly as the view's source does; the view sees neither the
  token nor the address. The cache key is `["view-query", view id, name, args]`; an entry is fresh for 30 seconds and
  dropped after 5 minutes, as view data is.
- Arguments are validated by the operation's own model, as on every head ([0003](0003-heads-are-views-on-operations.md),
  [0019](0019-mcp-and-rest-heads.md)). Each argument value is capped at 256 characters, the encoded arguments at 2 KB,
  and an answer at 1 MiB; over the cap the query fails with a plain error and the view shows its fallback.
- Who may call: the signed-in person's browser on the app's own origin, for a view that is active. `private`
  operations stay private: the answer is not logged, not cached on disk and not offered to agents. A keyed query is
  never run for an agent, the CLI or MCP through this path; those heads keep calling the operation directly.
- Rate: at most 4 keyed requests in flight per view and 60 per minute; `prefetch` is dropped first when the limit is
  reached. A plugin's reads run in the server process, so a view must not be able to queue work without bound.
- Feature detection: `sdk.features` lists `keyed-queries`. A plugin that declares `queries=` on an app without the
  feature must still load: the declaration is passed only when `"queries"` is a parameter of `Module.view`, and the
  view falls back to its one source. A view that declares none behaves exactly as today.

### Consequences

- Good: a list answer carries a card per item and a click fetches a few KB; the hidden store view and its 1,296 KB
  answer can go. `prefetch` on hover or on coming near the screen makes the open feel instant.
- Good: plugin authors write one more read-only operation with typed arguments; it is also a CLI command, a REST
  route and an MCP tool at no extra cost.
- Bad: one more thing in the view contract to keep stable (ABI 1 gains two functions; nothing is removed).
- Bad: more requests than one poll; the limits above bound them, and the cache makes a second open free.
- Bad: a plugin can now build a page that waits on a click when its read is slow; the 200 ms budget becomes the
  plugin's to keep, with `prefetch`.

### Confirmation

Unit tests of the declaration (another module's operation, a write, a non-scalar parameter and a ninth query are each
refused) and of the route (an undeclared name, an inactive view, a foreign origin and an oversized argument answer 404
or 422; a private answer is absent from logs). A browser test of the plugin template opens one item with `query`,
asserts one small request and none on the second open.

## More Information

Cost: the declaration check, one route, two SDK functions and the template's example; no change to operations, the
kernel or other heads. Build first: the declaration and the route with their refusals, then `query`, then `prefetch`.
Compression and validators for the existing sources are separate, smaller changes and do not replace this: they
shrink the transfer, not the work of producing and parsing every detail. Change-driven refetch is proposed
separately; with it, a keyed entry can be invalidated together with its view's source.
