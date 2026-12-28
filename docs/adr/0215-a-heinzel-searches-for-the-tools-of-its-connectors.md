---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: owner (behaviour), architect (shape)
amends: 0164
amends-0164: the four-step gateway gives way to one search wherever hz knows a server's tools
related: 0045, 0146, 0162, 0193, 0197
---

# 0215: A Heinzel searches for the tools of its Connectors

## Context and Problem Statement

Every request of a chat carries the operations of each plugin with their schemas, and an MCP server is reached in four
steps (list servers, list tools, read a schema, call). Both grow with what a person connects: tokens in every request,
or requests for every use. How does a Heinzel reach hundreds of tools for the price of a few?

## Considered Options

- **hz searches, and hands over what fits** (chosen)
- **Anthropic's server-side search** (`tool_search_tool_bm25`): one way of three; Claude Code and ChatGPT have none.
- **Embeddings**: a model or a service to run, and another answer on another day.

## Decision Outcome

1. **When.** The tools of MCP servers are always searched, however few they are: a server's own description is a
   stranger's text, and it reaches the AI only in a turn that looks for it. The few operations of plugins stay loaded;
   with more than 10 tools of places, or about 10,000 tokens (characters of name, description and schema, divided by
   four), theirs are searched too. hz's own tools are always loaded.
2. **One search for every AI.** Pydantic AI's tool search with hz's own ranking. On Anthropic's API the tools go with
   `defer_loading`, and a hit is a `tool_reference` block: the request's tools never change, so the prompt cache holds.
   Where a model has no such thing, what was found is added to the next request of the turn.
3. **The ranking** is BM25 over the place, the words of the tool's name, the first 300 characters of its description and
   the names of its arguments. A word counts once a field, so repeating it gains nothing. A small table gives German
   words their English ones; the Heinzel is told to search in English. No AI, no network, at most five hits. With
   them come the other tools of their places that only read, ten in all at most, first those of a place that was named:
   one tool of a server often gives only numbers, and another one opens them.
4. **Rights stay.** A found tool is the same object as before: a change waits on its card, a server's answer and, once
   found, its description count as a stranger's words. A tool nothing found can't be called by its name.
5. **What hz knows is what is searched.** No question starts a server for its list. One hz has not listed yet keeps the
   gateway beside the search. It is asked beside when hz starts, when its page is opened, and when a Heinzel searches.
6. **The person** reads "Looked for a tool: …" among the turn's steps, and then which server's tool was used. What was
   searched for is kept, in at most 60 characters.
7. **A run of a job** keeps its three tools for places (ADR 0197): it carries no place's tools in its requests.
8. For trials, `HZ_TOOL_SEARCH=all` loads every tool and `=search` searches the plugins' few operations too.
9. **A tool of hz's own that needs what nobody has connected** is searched too, also when there is no server at all. Such
   a tool can do nothing, and one in sight was called before the one that had the answer. What is found says so
   at the beginning of its description and comes behind everything that works. The search tool itself does not name what
   is missing: a model that read it there said so and did not search. hz looks anew for each turn, so a new connector counts from the next message on.
   A read that is called all the same is refused with the advice to look elsewhere first, and only then to tell the
   person what is missing.

### Consequences

- Good, because a request's size no longer grows with what a person connects.
- Good, because a use costs one search and one call, not four requests.
- Bad, because a Heinzel may search with other words than a tool is described with, and then not find it.
- Bad, because without Anthropic's mechanism each search changes the tools of the next request, which the provider's
  cache reads anew from there.

### Confirmation

`tests/unit/modules/heinzel_tool_search_test.py`.
