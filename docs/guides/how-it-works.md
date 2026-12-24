---
title: How hz works, cut open
description: A cross-section of the hz house, from the chimney where your day comes in to the gate that only you open.
template: house.html
hide:
  - navigation
  - toc
---

# How hz works, cut open.

<!-- hz:house-full -->

## The way of a draft

1. **Chimney.** A contract names what it reads: your calendar, your tracker, a chat. hz fetches that and nothing more, with your logins.
2. **Shelf.** A connector from the shelf does the reading. Which one serves which capability is your setting.
3. **Kernel.** It finds the connector and hands it over, limited to what the contract asked for.
4. **Workshop.** One Heinzel gets the contract as its instructions and the readings as data. It writes one draft.
5. **Cellar.** The draft and its record are files on your machine. The draft stays there until you read it, change it and
   use it where you like.

## The way of an action

1. **Workshop.** You chat with a Heinzel, and it proposes to do something: post the report, decline a meeting, open a
   ticket.
2. **Gate.** You see exactly what would go out, and you answer: yes, no, not yet, or how you would rather have it.
3. **Signpost.** After a yes it goes out once. The record stays in the cellar.

## Small print, in normal size

- **The gate has one key, and you hold it.** You may let one plugin's writes pass without asking, and take that back:
  `hz system write allow PLUGIN` and `hz system write allow PLUGIN --revoke`. `hz system write list` shows what ran and
  what waited for you.
- **The browser works by itself until it counts.** In hz's built-in browser a Heinzel opens pages and fills in forms
  without asking. Sending, buying, posting or deleting waits for your yes.
- **The workshop talks to the AI you chose.** What the contract reads goes to that provider, and nowhere else for
  drafting. Pick it in **Settings → AI**.
- **Not built yet:** Heinzels that work with each other, publishing a draft, writing into shared documents beyond
  release drafts, and waking a contract on any change but a tracker issue's. The full list is in
  [your Heinzelmännchen](../HEINZELMAENNCHEN.md#not-built-yet).

[Install Heinzelmännchen](install.md){ .hz-button } [Read the architecture](architecture.md){ .hz-button .hz-button-quiet }
