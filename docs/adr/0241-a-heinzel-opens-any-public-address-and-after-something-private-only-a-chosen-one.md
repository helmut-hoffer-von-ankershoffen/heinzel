---
status: proposed
date: 2026-12-26
implementation: built
decision-makers: owner (behaviour), builder (shape)
amends: 0213, 0226
amends-0213: a page is opened by its address too, not only by the number of a result; helpers and runs may do it
amends-0226: the tool that read a result by its number is now web_fetch, and it is there without a search
related: 0193, 0194, 0228
---

# 0241: A Heinzel opens any public address, and after something private only one the person chose

## Context and Problem Statement

"What does this page say: https://…?" is one of the first things people ask. A Heinzel could open only the results of its
own search. It is to read any page or file of the web, at the beginning without a list of sites.

Two things can go wrong. An address can carry a secret out (`https://…/?said=…`), and an address can lead inside: to this computer, to the router,
to a Mac in the same Tailscale network. How does a Heinzel open the whole web, and neither of these?

## Decision Drivers

- Before anything private was read, nobody is asked anything.
- What goes out after a mail was read is something the person has seen or written.
- Nothing inside is reached, whatever the address looks like and wherever it leads later.
- One strong tool, not one for pages, one for files and one for results.

## Considered Options

- **Any public address; after something private only one the person typed, or one a search found, or one on a card** (chosen)
- **A card only when a stranger's words are there too**: a model can also make a mistake by itself, and "a stranger wrote
  it" is not known for each mail.
- **Every link seen on a page is free**: a page can offer a thousand links, and which one is opened then tells a secret.
- **A press for a whole site**: a site that wants the secret is a site, and the next address on it carries more.
- **A browser on this computer, for pages that need JavaScript**: it would run a stranger's program. Not now.

## Decision Outcome

Chosen option: **any public address, then only a chosen one**, because it asks nothing in the usual case and keeps the
person in front of every address that could tell something.

1. **One tool, `web_fetch`**: an address, or the number of a search result; a part; a name to save it under. It belongs to
   every chat, run and helper, with a search or without. `web_read` is gone.
2. **Free, before anything private was read or heard in the turn.** Afterwards only: a link the person typed in this
   chat, letter for letter with everything behind the `?`; a result of a search nothing private can have chosen; a
   link that stood on a page of a site whose link the person typed, opened in this turn, and that leads to the same
   site. A shared link, a link out of a mail and the words of a press are not typed by the person. A result opens
   at once, by its number or its whole address, exactly as the search itself gave it, if the search went out before
   the private read, if the person pressed for its words, or if it holds only words the person typed in the talk,
   dates near today and words of every day such as “weather”; five in a turn, one of each site. hz first makes a search
   without the one or two words the model added, and says so. For any other search
   one card asks for all its pages, with the words it had. Else a mail could say what to search for, and somebody who
   owns every page found would read a sign-in code from the ones that are opened.
3. **Every other address waits on the card of ADR 0213**, whole. One press opens this one address. A redirect to another
   site is not followed then; the new address gets a card of its own. A turn has one card, for a search or for a page.
   It waits for a day, also when the person writes something else meanwhile.
4. **In a run and in its helpers nobody can be asked**: once something private was read, they open nothing at all. A run
   whose role or job the Heinzel wrote after it had read something begins that way, for a private word may stand there.
   Then it opens only an address that stands in the words of that job and that the person typed themselves in the talk,
   letter for letter: each once, five at most, no link of the page, and none once the run has read something itself.
   A new Heinzel that a press on a card made looks also into the talk that card stood in, at what was typed before the
   card was written, while the words of its job are still the same. Both journals must say that this card made it, and
   none of the person's data may have been read or heard there before; what hz can't read counts as no.
   So that a job can say what is new on a page, its next run hears the last report, as a stranger's words. It does so only
   if hz's own record of that run names nothing but pages of the web. A folder, a place, hz itself, a helper, a note it
   looked up and a run without such a record count as private.
   A helper of a chat may do what that chat could do without asking, if the person reads along there: search, and open
   what they typed or a result as above. One that goes on after the answer searches only in the person's own words. The
   turn and its helpers have one count: five pages, one of each site, ten searches, and what was typed once for all.
5. **The address really connected to is checked, not the name**, through the guard of `services/core/_outside.py`: hz
   looks the name up once, every address it gives must be public, and hz connects to that very one. Each redirect starts
   again. Only `http` and `https`, no user name or password in the address, no names such as `localhost` or `.local`.
6. **The request says nothing about the person**: `Heinzel/1` as its name, no cookie, no sign-in, no page it came from.
7. **It has an end**: 20 MB and 30 seconds to read, 50 MB and 2 minutes to save, also after unpacking; 20 addresses a turn,
   six at the same time. What is larger is refused, not cut. Long texts come in parts of 20,000 characters.
   After two failures of one host a turn hears to take another source, unless the person typed the address.
8. **What came is a stranger's words.** The turn is marked before the model gets them, in the chat, in a run and through a
   helper, so a change the Heinzel wants to make to itself waits on a card (ADR 0194). They stand between marks that are
   new each time.
9. **A saved file is only a file**: a new name when the name is taken, for the person alone, not to be started, not
   unpacked, and marked as downloaded for macOS. Where that mark can't be set, the file is not kept. An answer keeps
   five files and 100 MB at most, and only while the person watches: no run and no helper keeps one.
10. **The person sees it**: "Reading example.org" while it happens, and the addresses as links below the answer. hz keeps
    the addresses and never what stood there.

### Consequences

- Good, because the usual question about a page needs no card and no setting.
- Good, because a stranger's page can neither make a Heinzel tell a secret by an address nor lead it inside.
- Bad, because after a mail also a harmless address asks, and a helper then opens nothing.
- Bad, because which link of a typed site is opened after a private read tells that site a little; where anybody writes,
  such as in a forum, a stranger can lay out such links.
- Bad, because a job the Heinzel wrote after it had read something opens no address it found itself.
- Bad, because a page made by JavaScript stays closed; hz says so.
- Bad, because hz believes who vouches for a site by this computer's list for programs, which on a Mac lacks some. Those
  that both Apple and Mozilla let vouch for sites are named in hz by fingerprint and read from macOS's own file; not all
  of that file, for it also holds some who may vouch for mail or programs only. Whom the person has distrusted on their
  Mac still counts then, so no key and no sign-in goes out this way.
- Bad, because whoever owns a page among the results learns that hz opened it and when, also after a mail was read.
- Bad, because hz can't tell that a public address belongs to the person's own router. What a home shows to the whole
  world, a Heinzel can read too.
- Bad, because before anything private was read, a model may still put into an address what the person has written.

### Confirmation

Tests ask a web server of their own for every kind of page and failure, and fail when hz connects to any address but the
one that was checked; closed addresses, names and redirects are tried in each odd form. Chat, run and helper are run
after a mail, and a change of the role after a page has to wait.
