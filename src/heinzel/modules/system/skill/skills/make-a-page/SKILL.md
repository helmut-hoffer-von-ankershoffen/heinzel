---
name: make-a-page
description: Build a page for the chat or Today from hz's own parts - numbers, charts, tables that sort and filter, tabs, choices, progress, notes - so that it looks like hz in every theme. Use before writing a page with more than one part, and when a page did not come out as wanted.
---

# Make a page from hz's parts

Write plain HTML and put these parts into it. hz draws them, in the person's theme, on a phone and on a desk, and says
in words what a chart shows. Close every part: `<hz-chart …></hz-chart>`.

## Where the values come from

- `data="NAME"` shows data you gave the page a name for. New values appear by themselves; a reading that failed is said.
- Or write them inside, one a line: `Rent: 1200`, or a table with a first line of names: `Item | Price | Shop`.
- Never invent a value. If one is missing, leave it out or write `–`; it is shown as missing and not as 0.
- Name columns exactly as they are in the data. `Name: Title` gives one another title.

## The parts

| Part | What it takes |
| --- | --- |
| `<hz-number>` | `label`, `value` or `data` and `column`; `of` = last, first, sum, average, min, max, count; `unit`, `was` (the value before), `good` = up or down, `note` |
| `<hz-chart>` | `kind` = line (over time), bar (to compare), area (an amount over time), share (parts of a whole); `title`, `x`, `y` (several with commas), `unit`, `goal` (a line to reach) |
| `<hz-table>` | `title`, `columns`, `sort` = `Column` or `Column desc`, `filter` = columns to choose from, `sum` = columns to add up, `page` = rows on one page (10), `search` = yes or no |
| `<hz-tabs>` | one `<section title="…">` for each view; the first is open |
| `<hz-choice>` | `name`, `label`, `options` with commas, `value`; the script hears `on(name, value => …)` |
| `<hz-progress>` | `label`, `value`, `max` (100), `unit` |
| `<hz-note>` | `kind` = info, good, warn, bad; `title`; the text inside |

`class="row"` puts what is in it beside each other and below each other on a phone. `class="card"` is a box around
something. A `<button data-do="NAME">` is heard by `on(NAME, () => …)`; `class="main"` is for the one that matters most.

## An example

```html
<h2>Spending in December</h2>
<div class="row">
  <hz-number label="Spent" data="spending" column="Amount" of="sum" unit="€" was="1840" good="down"></hz-number>
  <hz-number label="Purchases" data="spending" of="count"></hz-number>
</div>
<hz-chart kind="share" title="Where it went" unit="€">
Rent: 1200
Food: 412
Trains: 96
</hz-chart>
<hz-table title="Every purchase" data="spending" columns="Date, Item, Amount" sort="Date desc" filter="Item" sum="Amount"></hz-table>
```

## What makes a good page

- The answer first, as one number or one sentence. Then one chart that shows why. The table last.
- One chart, one question. Two series at most in one chart, of the same unit.
- Titles and labels in the person's language, and short.
- No colours, letters or sizes of your own: hz replaces them by the theme's. No outside pictures, fonts or libraries.
- A script only when something has to happen on a press, or has to be worked out. It draws with `show(html)`, with the
  same parts; what the person sorted, searched or opened stays.
