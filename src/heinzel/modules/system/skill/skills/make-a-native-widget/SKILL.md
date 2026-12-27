---
name: make-a-native-widget
description: Design a native widget of your own for the person's iPhone, iPad, Lock Screen or the Mac's desktop - numbers, charts, gauges, clocks, lists, pictures, buttons that count. Use before writing small, medium or large in `native` of the tool widget, and when hz says that a design does not fit.
---

# Design a widget for the person's devices

First ask whether you need a design. Without one hz makes good faces itself: a number with its chart, a list, a
countdown, a counter with a plus button. Then `place` is `device`, and `native` is left out or holds only this:

- `paint`: another colour for a value: `[{"value": "merged.count", "below": 2, "color": "bad"}]`
- `memory`: what its buttons count: `{"glasses": {"goal": 8, "anew": "day"}}`; `anew` is when it begins again
- `goals`: a ring that fills up, with its number in it: `{"merged": 10}`
- `zero`: words instead of a large 0: `{"merged": "Nothing merged yet"}`; what comes next then stands first
- `ticks`: true, and each row of its list can be ticked off there

One widget can show several things: give each its own entry in `data`. hz puts a number and up to three lists together.

Write a design only for a look that hz does not make by itself. Then give at least `small` and `medium`, each a tree
of parts. hz puts the values in, checks it, and tells you in one line what to mend.

## Values

- `{"$": "merged.count"}` is the last row of the column `count` of the data `merged`. More: `"of"` = first, sum, average,
  min, max, count or change; `"before"` and `"after"` put words around it.
- In a text: `"{$merged.count} merged"`.
- A widget that is no page has one value: `value`, `lines`, `points`, `notes`, `dates`, `report` or `file`.
- `waiting.count` is how many cards and questions wait for the person, `waiting.first` the Heinzel that waits longest.
  Both are there in every widget.
- Rows: `{"each": "dates", "most": 4, "part": {…}}` as one of the parts. In it `{"$": ".text"}` is a column of its row.
- A condition, for a colour, a word or a whole part:
  `{"when": {"value": "merged.count", "below": 2}, "then": "bad", "else": "ink"}`. Also `above`, `equals`, `missing`.
- `opens` beside the root of a face is what a tap on it opens: chat, waiting or a fixed address.
- An address in `to` or `opens` is always fixed text, never a value.

## Parts

| Part | What it takes |
| --- | --- |
| `column`, `row` | `parts`, `gap`, `align` = start, center, end |
| `layers`, `grid` | `parts`; a grid has `columns` |
| `space`, `rule` | room that grows; a thin line |
| `text` | `words`, `role` = hero, title, body, note, small; `lines` 1 to 4 |
| `number` | `value`, `unit`, `digits`, `change` = up, down, same; `role` |
| `clock` | `at`, `shows` = until, since, timer, time, date; it runs by itself |
| `icon` | `name` of an SF Symbol, like drop.fill, `role` for its size |
| `gauge` | `value`, `low`, `high`, `form` = ring, arc, bar |
| `progress` | `from`, `until`: it fills by itself |
| `chart` | `form` = bars, line, area, dots; `series` = `[{"name", "data", "x", "y", "color"}]`; `goal`, `axes` = none, x, xy |
| `days` | `values` = `{"$": "runs.count"}`, `rows` = 7: a square for each day |
| `list` | `rows`: shows what fits and counts the rest |
| `picture` | `file` in Files, `words` that say what it shows, `fit` = fill, whole |
| `button` | `press` and `parts`, with an icon or words in it |
| `link` | `to` = chat, waiting (the card that waits longest) or a fixed address, `parts`; not in small |

Every part may have `color` (ink, quiet, accent, good, warn, bad), `ground`, `pad`, `corner`, `wide`, `tall`, `grow`,
`weight`, `say` for people who listen. Colours are roles, so that they follow the theme, light and dark.

A press: `{"do": "add", "to": "glasses", "by": 1}`, or `set`, `turn` (the next of `by` views), `tick` (inside `each`),
`look` (read again now). It changes only the widget's own memory; whatever sends or spends is a `link` to the chat.

## Room

Small holds a title, one large number and one line or small chart. Medium is as tall and twice as wide: put things side
by side. Large is as wide as medium and holds a chart and a list. One idea in each; leave the rest out.
A face takes 100 parts, 5 deep. No list or grid stands inside another. In a button or link stand only words, icons,
numbers, gauges, pictures and shapes, also in rows and columns.

## Six examples

A number with its week, red below 2:

```json
{"small": {"is": "column", "gap": 4, "parts": [
  {"is": "row", "parts": [{"is": "icon", "name": "arrow.triangle.merge", "role": "note", "color": "accent"},
    {"is": "text", "words": "Merged today", "role": "note", "color": "quiet"}]},
  {"is": "number", "value": {"$": "merged.count"}, "role": "hero",
   "color": {"when": {"value": "merged.count", "below": 2}, "then": "bad", "else": "ink"}},
  {"is": "chart", "form": "bars", "grow": true, "series": [{"name": "Merged", "data": "merged", "x": "day", "y": "count", "color": "accent"}]}]},
 "medium": {"is": "row", "gap": 16, "parts": [
  {"is": "column", "gap": 2, "wide": 100, "parts": [{"is": "text", "words": "Merged today", "role": "note", "color": "quiet"},
    {"is": "number", "value": {"$": "merged.count"}, "role": "hero",
     "color": {"when": {"value": "merged.count", "below": 2}, "then": "bad", "else": "ink"}},
    {"is": "text", "words": "{$merged.count.sum} this week", "role": "small", "color": "quiet"}]},
  {"is": "chart", "form": "bars", "axes": "x", "grow": true, "goal": 4,
   "series": [{"name": "Merged", "data": "merged", "x": "day", "y": "count", "color": "accent"}]}]}}
```

A counter, with `"memory": {"glasses": {"goal": 8, "anew": "day"}}`:

```json
{"small": {"is": "column", "gap": 6, "parts": [
  {"is": "row", "parts": [{"is": "gauge", "form": "ring", "value": {"$": "glasses"}, "low": 0, "high": 8, "color": "accent", "wide": 56, "tall": 56},
    {"is": "space"}, {"is": "icon", "name": "drop.fill", "role": "title", "color": "accent"}]},
  {"is": "row", "parts": [{"is": "text", "words": "{$glasses} of 8", "role": "body", "grow": true},
    {"is": "button", "press": {"do": "add", "to": "glasses", "by": 1}, "say": "One more glass",
     "parts": [{"is": "icon", "name": "plus", "role": "title", "color": "accent"}]}]}]},
 "medium": {"is": "row", "gap": 16, "parts": [
  {"is": "gauge", "form": "ring", "value": {"$": "glasses"}, "low": 0, "high": 8, "color": "accent", "wide": 90, "tall": 90},
  {"is": "column", "grow": true, "parts": [{"is": "text", "words": "Water today", "role": "note", "color": "quiet"},
    {"is": "number", "value": {"$": "glasses"}, "unit": "of 8", "role": "title"}]},
  {"is": "button", "press": {"do": "add", "to": "glasses", "by": 1}, "say": "One more glass",
   "parts": [{"is": "icon", "name": "plus", "role": "title", "color": "accent"}]}]}}
```

The next dates:

```json
{"small": {"is": "column", "parts": [{"is": "text", "words": "Next", "role": "note", "color": "quiet"},
  {"is": "text", "words": {"$": "dates.text", "of": "first"}, "role": "body", "weight": "bold", "lines": 3},
  {"is": "text", "words": {"$": "dates.when", "of": "first"}, "role": "note", "color": "accent"}]},
 "medium": {"is": "column", "parts": [{"is": "text", "words": "Next dates", "role": "note", "color": "quiet"},
  {"is": "list", "grow": true, "rows": [{"each": "dates", "most": 6, "part": {"is": "row", "gap": 8, "parts": [
    {"is": "shape", "form": "capsule", "wide": 4, "tall": 16, "color": "accent"},
    {"is": "text", "words": {"$": ".text"}, "role": "body", "grow": true},
    {"is": "text", "words": {"$": ".when"}, "role": "small", "color": "quiet"}]}}]}]}}
```

A countdown that fills up:

```json
{"small": {"is": "column", "parts": [{"is": "icon", "name": "airplane", "role": "title", "color": "accent"}, {"is": "space"},
  {"is": "text", "words": "Lisbon", "role": "body", "weight": "bold"},
  {"is": "clock", "at": "2027-03-01T09:00:00+01:00", "shows": "until", "role": "title"},
  {"is": "progress", "from": "2026-12-01T09:00:00+01:00", "until": "2027-03-01T09:00:00+01:00", "color": "accent"}]},
 "medium": {"is": "row", "gap": 16, "parts": [{"is": "icon", "name": "airplane", "role": "hero", "color": "accent"},
  {"is": "column", "grow": true, "parts": [{"is": "text", "words": "Lisbon", "role": "title"},
    {"is": "clock", "at": "2027-03-01T09:00:00+01:00", "shows": "until", "role": "title"},
    {"is": "progress", "from": "2026-12-01T09:00:00+01:00", "until": "2027-03-01T09:00:00+01:00", "color": "accent"}]}]}}
```

A habit, a square for each day:

```json
{"small": {"is": "column", "parts": [{"is": "text", "words": "Runs", "role": "note", "color": "quiet"},
  {"is": "number", "value": {"$": "runs.count.sum"}, "unit": "runs", "role": "title"},
  {"is": "days", "values": {"$": "runs.count"}, "rows": 7, "color": "good", "grow": true}]},
 "medium": {"is": "row", "gap": 16, "parts": [{"is": "column", "wide": 90, "parts": [
    {"is": "icon", "name": "figure.run", "role": "title", "color": "good"},
    {"is": "number", "value": {"$": "runs.count.sum"}, "role": "hero"},
    {"is": "text", "words": "runs in 12 weeks", "role": "small", "color": "quiet", "lines": 2}]},
  {"is": "days", "values": {"$": "runs.count"}, "rows": 7, "color": "good", "grow": true}]}}
```

A picture with words on it:

```json
{"small": {"is": "layers", "align": "bottomStart", "parts": [
  {"is": "picture", "file": "Pictures/lake.jpg", "words": "A lake in the morning", "fit": "fill", "grow": true},
  {"is": "text", "words": "Good morning", "role": "body", "weight": "bold", "pad": 8, "ground": "card", "corner": 8}]},
 "medium": {"is": "layers", "align": "bottomStart", "parts": [
  {"is": "picture", "file": "Pictures/lake.jpg", "words": "A lake in the morning", "fit": "fill", "grow": true},
  {"is": "text", "words": "Good morning", "role": "title", "pad": 10, "ground": "card", "corner": 10}]}}
```
