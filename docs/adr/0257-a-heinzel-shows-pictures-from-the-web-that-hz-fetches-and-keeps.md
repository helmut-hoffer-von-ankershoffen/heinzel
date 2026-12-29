---
status: proposed
date: 2026-12-28
implementation: built
decision-makers: owner (behaviour), builder (shape)
amends: 0213
amends-0213: the one card of a turn may ask for all pictures of an answer together, by their names and addresses
related: 0214, 0226, 0236, 0241
---

# 0257: A Heinzel shows pictures from the web that hz fetches and keeps

## Context and Problem Statement

"Show me the most popular cars in Germany, with photos" got a list without photos, and the sentence that this chat can't
show any. The browser may not load a picture from any site it likes (`img-src`), and that is to stay: every picture in a text would
tell its site that somebody reads it now. How does an answer show pictures all the same?

## Decision Drivers

- One question brings the pictures with the first answer, without a card in the usual case.
- The page of hz asks no strange site for anything.
- What a stranger sends is never opened as it is, and never kept as it is.
- A picture is there tomorrow, on the phone, and when the page is gone.

## Considered Options

- **hz fetches them for a tool call, draws them anew and keeps them with the chat** (chosen)
- **Allow pictures of other sites in the browser**: each one tells its site who reads what and when, and a word of a
  mail fits into an address.
- **hz fetches every `![](https://…)` that stands in an answer**: writing an address would then send it out, with
  whatever is in it, and no rule could ask before.
- **A search for pictures at a company, with a key**: another key and other terms for what Wikipedia answers without.

## Decision Outcome

Chosen option: **a tool call, hz's own copy, kept with the chat**, because it keeps both rules, the browser's and the one
for what goes out.

1. **One tool, `web_pictures`**, for a chat, not for a run or a helper. One call names everything, up to 20 pictures an
   answer; hz looks for them side by side and stops after 25 seconds.
2. **A name goes to Wikipedia**, whose public interface names the picture of each article, in one question for all, and
   then to Wikimedia Commons. **An address** gives the picture the page names for itself (`og:image`), else its first
   large one. What can't be had is told in a few words, with the true reason: a search that does not work is not “there
   is none”. Then the other photos of the article stand in.
   Wikipedia often begins a town with its arms and a company with its logo. Then a photo goes first: the one Wikidata
   names, else one in the article whose name or words say that it shows the thing. If there is none, the drawing stands
   there and the AI hears that it is one. Who asks for a flag gets the flag.
   Wikimedia counts the questions, so one is for all things of a call, and hz names itself with the address of its own
   page there, `Heinzel/1 (https://heinzel.team/)`; other sites get `Heinzel/1`. A host that wants hz to come less often
   has one pause for all chats, as long as it says; if that is longer than there is time, hz doesn't ask it.
3. **What goes out follows the rules there are.** A page is let out as `web_fetch` lets it out, a name as the words of a
   search. After something private was read, all that needs a press stands on **one** card, with the names, the
   addresses and the sites; the press lets out these, to these sites, and no others. Of an entry with an address only
   the address goes out then, never the words beside it. Each name counts as a search; more than ten need the press,
   too. A name goes only to a Wikipedia of a fixed list. Everything goes through the guard of ADR 0241.
   A page may keep its picture at another site, and hz fetches it there, also after something private was read: the
   page wrote that address, not the AI, so nothing private goes along. Neither the card nor the record names that site.
   “Wikipedia” on the card and in the record means Wikimedia with its Commons and Wikidata; the record names the language
   of the Wikipedia that was asked. Wikidata gets only the number of a thing.
4. **hz tells the kind by the first bytes** (JPEG, PNG, WebP, GIF, AVIF; no SVG) and draws the picture anew behind the
   fence of ADR 0214: at most 1,280 pixels, no notes in it. So it needs a Mac; elsewhere the tool is not there.
5. **It is a file of the chat**: it goes when the chat goes. One that stands in no answer goes after 30 days. How much
   they take in a chat is a setting, 200 MB; 0 switches it off.
6. **The answer names it** as `![Robin](picture:f-abc234/1280x853 "https://…")`. The size keeps its place free, the
   title is where it is from. hz writes the title itself and takes away what names no picture of this chat. The page
   gets it from hz, for its signed-in person only. A terminal, Slack, an agent and a copy get the words and the link.
7. **The source stands below**, for Wikimedia also who made it and its licence. The AI gets no picture, only the words
   of the site, marked as a stranger's; it can look at one later as at any file of the chat.

### Consequences

- Good: pictures cost the AI only a few words.
- Good: a picture lasts longer than its page.
- Bad: Wikipedia shows a thing as it knows it: a new car may stand there in its older shape. The words of the site help
  the AI to leave a wrong one out.
- Bad: each picture takes about 200 KB on this computer.

### Confirmation

`heinzel_picture_find_test.py` and `heinzel_picture_turns_test.py` fail when a picture is taken by its name instead of
its bytes, when something goes out before a press, or when somebody else gets one. `Picture.test.tsx` fails when the
page loads any other address, and the test of the web head's policy when `img-src` allows one.

## More Information

A plugin for searching the web could bring a search for pictures of its own (Brave has one). It would stand beside
Wikipedia in `_picture_find.Finder` and be asked first; the service `web-search` does not have it yet.
