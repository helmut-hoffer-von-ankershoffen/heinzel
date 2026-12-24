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
5. **Gate.** When something should leave the house, you see exactly what, and you answer.
6. **Signpost.** After a yes it goes out once. The receipt stays in the cellar.

## Small print, in normal size

- **The gate has one key, and you hold it.** You may let one plugin's writes pass without asking, and take that back:
  `hz system write allow PLUGIN` and `hz system write allow PLUGIN --revoke`. `hz system write list` shows what ran and
  what waited for you.
- **The workshop talks to the AI you chose.** What the contract reads goes to that provider, and nowhere else for
  drafting. Pick it in **Settings → AI**.
- **Not built yet:** Heinzels that work with each other, writing into shared documents, waking a contract when something
  changes. The full list is in [your Heinzelmännchen](../HEINZELMAENNCHEN.md#not-built-yet).

[Install Heinzelmännchen](install.md){ .hz-button } [Read the architecture](architecture.md){ .hz-button .hz-button-quiet }
