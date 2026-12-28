---
status: proposed
date: 2026-12-26
implementation: partial
decision-makers: maintainer (product), architect (technical shape)
related: 0044, 0060, 0238
---

# 0244: A page of a Heinzel is built from parts that hz draws

## Context and Problem Statement

A Heinzel can make a page with a script of its own, shut in a frame ([ADR 0238](0238-a-heinzel-makes-artifacts-and-the-first-kind-is-a-widget.md)).
Everything in it was up to the model: each page had other colours, letters and spaces, a chart was drawn by hand from
rectangles, a table could not be sorted, and nothing followed the theme the person had chosen. Pages have to look as
one piece with hz, in every theme, also after the theme changes, and the smallest model has to get them right at once.

## Decision Drivers

- One look: a table in a page is the table in an answer.
- The theme decides about colours, letters, sizes and corners, whatever the page says.
- A small model writes it from one sentence, without a second try.
- Nothing is loaded and nothing new gets out of the frame.
- Everybody can use it: by finger, by keyboard, and without seeing the chart.

## Considered Options

- **Parts of our own, as elements the frame draws** (chosen)
- **A style sheet with classes only**: easy, but charts and tables stay the model's work, and that is where it fails.
- **A known library for charts and one for tables**: several hundred kilobytes in each frame, a look of their own, and
  code of others inside the one page whose script we vouch for by its hash.
- **React and the components of the app inside the frame**: the same look for free, but React alone is larger
  than all our parts, and every change of the app would change the frame's hash.

## Decision Outcome

Chosen: **parts of our own.** A page is HTML with these elements in it: `hz-number`, `hz-chart` (line, bar, area,
share), `hz-table` (sorts, searches, filters, sums, turns pages), `hz-tabs`, `hz-choice`, `hz-progress` and `hz-note`. Each
takes its rows by name (`data="NAME"`) or from what is written inside it, as people write a small table.

- **Where it lives.** The source is `web/src/made-kit`. `web/made-kit.build.mjs` writes it into `web/public/made-frame.html`,
  between two marks, and the hashes of the page's two scripts into its policy. A test says when they are stale. It is
  about 16 kB packed, with no library in it; 60 kB is the limit.
- **The theme.** The app hands the frame its variables at the start and at every change (`look` in `MadePage.tsx`). What
  a page says of colours, letters and sizes is turned into the nearest of the theme's variables: a dark text into its
  ink, a light ground into its card, a red into its red, 11 px into its small letters. A page can't set hz's names.
- **Words stay words.** Parts are made with `createElement` and `textContent`, names of data are kept in a map, and what
  stands inside a part goes through the frame's own list of elements. They count for the limit of elements in a page.
- **What a person did stays.** Sorting, words searched for, the open tab and the place of the keyboard stay when the
  script draws the page anew or new data come.
- **A missing value is missing.** It is a gap in a line and “no value” in words, never 0. A reading that failed says so,
  with the time of the values that are still shown.
- **What a model has to know** is ten lines in the tool; the rest, with an example, is the skill `make-a-page`.

### Consequences

- Good: ten pages of a small model look like one hand made them, and like hz.
- Good: the part for a chart can become better later, and every page made before has it.
- Bad: a page can't have a look of its own. That is what was asked for; a drawing can still be made with SVG, in the
  colours of the theme.
- Bad: letters a theme brings as a file can't be loaded in the frame, which has no net. The next one in the theme's
  list is used there.
- Bad: charts and tables exist twice, here and as components of the app. The walk over the parts and the pictures of both
  keep them alike; one source for both is a later step.

### Confirmation

`web/src/made-kit/kit.test.ts` for what the parts do, `tests/e2e/web_made_kit_test.py` for how they stand in the real
frame with its real policy (Chromium and WebKit, 390 and 1280, every theme, light and dark, axe, by keyboard, 2,000 rows, one,
none, a failed reading, words with code in them), and `tests/unit/heads/made_frame_test.py` for the policy.
