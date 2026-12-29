---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: owner (behaviour), builder (shape)
amends: 0213
amended-by: 0241
amends-0213: a search service of the person's own choice searches first, what a search found is no longer kept anywhere, and after a private read a topic goes out without a card while the person reads along
related: 0193, 0202, 0203
---

# 0226: Who searches the web is a plugin, or else the Heinzel's own AI

## Context and Problem Statement

A Heinzel searches with the AI it runs on (ADR 0213). An AI without a search of its own finds nothing, and nobody can
choose who gets the words. Search services answer faster and bring the passages of a page that matter, but they want a
key, take money for each search, and some forbid keeping what they found. How does such a service join in?

## Decision Drivers

- Without a key everything still works.
- The person sees who got their words.
- The key is nowhere but in the keychain, and no bill surprises anybody.
- What a service forbids to store is not stored.

## Considered Options

- **A capability `web-search`, served by plugins as Mail and Calendar are** (chosen)
- **One service built into Core**: Core would know a company, and a second one would mean building it again.
- **Only the AI's own search**: some AIs have none.
- **A connector over MCP**: hz could neither count its searches nor keep its results off the disk.

## Decision Outcome

Chosen option: **a capability with plugins**, because Core then knows no service and keeps all the rules in one place.

1. **The contract** is `service()`, which asks nobody, and `search(words, count, country, language, since)`. A plugin that
   needs a key also has `keep_key` and `forget_key`. It says by one code why it did not search; hz has the
   sentences, and takes a code it does not know for no answer. A wrong key and a plan without this search are two codes,
   and a refusal nobody can explain blames neither. In Settings a person can try the kept key: one paid search for fixed
   words, counted like any other, whose answer is dropped. No agent presses that.
2. **Order.** The bound plugin, or the only one there is; else the AI's own search; else one plain sentence. A service
   without its key is passed over while the AI can search, and Settings says so. When a service fails, the AI does this
   search and the line below the answer says why, once however many searches heard it.
3. **After a press on a card** the words may go to the service the card named. If that one fails, the AI the Heinzel
   already runs on may search for the same words.
4. **Nothing found is written down.** The record holds the words, the time, how many results and who searched. Once a turn
   has searched, hz makes no restart point of it: one cut off by a crash begins anew.
5. **Money.** 1,000 searches a month on each computer until the person raises it, counted by hz itself, and each counts
   against the Heinzel's limit in dollars. A search without an answer counts, because it may be on the bill; a refused
   one does not.
6. **Tools.** `web_search` and `web_read` belong to the turn, for a key as for Claude Code. A helper has its own five
   searches.
7. **Brave Search is the first plugin** (`heinzel-brave`). It asks for Brave's "LLM context", which costs the same as a
   plain search and brings passages. It is one request with Python's own HTTP client: no library that was looked at on
   26 December names that address, and they bring many others along. Its host stands in the code, it follows no redirect
   and asks no proxy.
8. **After a private read** (the owner, 26 December) a search goes out at once while the person reads along, unless its
   words hold a number, an address or a key. Such words wait on the card of ADR 0213, except what the person typed in
   this talk themselves: a message they passed on, a page, a mail and hz's own sentence after a press don't count as
   typed. A date within 60 days, and last year, this one and the next, are no such number. The switch "Ask me before a
   search when the Heinzel has read something private", off at first, brings the card back for every search. Runs,
   helpers and turns nobody reads along with keep the card either way.

### Consequences

- Good: a second service is a second plugin, and Core does not change.
- Good: a wrong key or a used up month costs a sentence, not the answer.
- Bad: "nothing is kept" also means that a later question searches again and pays again.
- Bad: two computers each count their own month; only the service knows both.
- Bad: a topic out of a mail, such as a name or an illness, can reach the search service, and a number written as words
  or Roman numerals, or an address spelt out, is not noticed. Under each answer stands who searched, and for what.
- Not yet: searching in the run of a job, and typing the key behind "+".

### Confirmation

Tests run a chat with a made-up service and look for its results in every file of the run; others count money and
searches over a restart, and give each refusal its sentence. The plugin is tested against a made-up Brave on this
computer that answers as Brave's documentation says. The real Brave has not been asked yet.
