---
status: proposed
amended-by: 0065, 0072, 0084, 0094, 0157, 0186
date: 2026-10-24
implementation: built
decision-makers: maintainer
related: 0002, 0003, 0018, 0026, 0027, 0028, 0039, 0041, 0044, 0045, 0047
implemented-by: 140, 147
---

# 0056: Modules contribute status items, header actions and Today widgets as data, viewed from their own operations

## Context and Problem Statement

Three parts of the web app ([ADR 0039](0039-a-web-head-a-react-app-served-by-the-api-head.md)) are hard-coded: the
status bar under the screen (the version, `hz org agenda`'s meeting now or next, and a clock that reads the clock
plugin's `GET /api/clock`), the buttons on the right of the header (refresh, terminal, chat) and the "Today" strip on
Home (cards from notices, the doctor, the daemon's jobs and the profile). The maintainer asked that any module can add
to all three "by implementing some new let". A plugin must not ship JavaScript or HTML: the app runs under a CSP that
allows this origin's own scripts only, and a plugin's code in the page would see the session token. Themes showed how
a plugin contributes to the app without code ([ADR 0044](0044-themes-are-data-a-plugin-ships.md)): typed data, checked
when the plugin is imported, rendered by the app. The questions are what a contribution is, where its values come
from, how one that acts (opens, runs, writes) stays safe, and which head serves them.

## Decision Drivers

- No plugin code in the browser; the app renders a closed set of shapes itself.
- Heads are views on operations ([ADR 0003](0003-heads-are-views-on-operations.md)): what the web shows, the CLI and
  MCP can show too, and capability gating ([ADR 0028](0028-integrations-are-capability-adapters.md)), `optional=True`
  and an operation's `heads=` apply unchanged.
- Private data (meetings, profiles) stays behind the web head's token, never on the unauthenticated REST head.
- One failing contribution never breaks the bar, the header or the strip.
- Nothing that writes runs silently; what the person confirms is built from what runs, never from a plugin's label
  ([ADR 0045](0045-a-chat-that-acts-through-hz-with-confirmation-in-code.md), [ADR 0047](0047-plugins-are-managed-from-the-web-app-after-a-confirmation.md)).

## Considered Options

- **Three let kinds, each a pure view over one of the module's own read-only operations, consumed by `system.ui`**
  (chosen)
- **Plugin JavaScript or HTML** (a web component, an iframe): the most flexible; code in the page sees the token,
  needs a CSP exception and is a supply-chain path into the person's browser. Refused like free-form CSS in ADR 0044.
- **Provider functions the kernel injects**, like `module.health`: the kernel registers only operations, jobs,
  services, adapters, info, health and setup functions as requesters of capabilities, so a provider that asks for
  `Calendar` would be refused or act without the operation's `requires` and `optional`; it would also bypass `heads=`,
  so a value the CLI may not show could still reach the web. A view over an operation inherits all of that.
- **A hint on `OperationLet`, like `render=`**: one operation feeds several contributions (the clock's status item,
  badge and widget), and a header action may need no data at all.
- **One let kind with a `slot` field**: the three differ in shape (a status item and a widget are viewed results, an
  action is static data with an optional badge), so one model would be a union checked by hand; a future slot would
  widen an enum silently instead of getting its own record.
- **Contributions as one operation per item** (`hz clock status`): a command per item clutters every head with
  fragments that only make sense on one screen.

## Decision Outcome

Chosen option: **three let kinds, `StatusLet`, `ActionLet` and `WidgetLet`, each a pure view over one of the module's
own read-only operations, consumed by a new `system.ui` submodule**, because every value shown is then an ordinary
operation's result, gated, validated and limited to its heads like any other, and the app only ever renders typed
data.

- **Declaration** (`heinzel.kernel.look._contributions`, data only): `@module.status(source=..., order=, refresh=)` and
  `@module.widget(source=..., order=, refresh=)` decorate a view function `view(result) -> StatusItem | None` or
  `-> Widget | None`; `module.action(name, label=, icon=, effect=, order=, source=None, badge=None, refresh=)`
  declares a header action whose optional `badge(result) -> int | str | None` views `source`. `source` names an
  operation of the same module that takes no required argument; the view takes nothing injected and returns None to
  show nothing. Names are lowercase and dashed; a module offers at most 3 status items, 2 actions and 4 widgets.
  `order` (0 to 1000, default 500) sorts within a slot, ties by id; `refresh` is 15 seconds to a day for status items
  and badges (default 60 s), 60 seconds to a day for widgets (default 5 min).
- **Values.** Every text is cleaned (`clean_text`, newlines become spaces) and length-limited: a status item's `text`
  80, a detail line, label or title 80, a body 280. `Tone` is `neutral`, `ok`, `warn` or `bad`; `Icon` is a closed
  list of icon names the app maps (a Literal, so the generated schema makes the app's map exhaustive). A link is
  either `https://` with a valid host, no user information and no whitespace, or an in-app path:
  `/` and dash-separated lowercase segments, with at most one `?name=value` of the same characters; `//`, `\`, `..`
  and control characters never pass. A badge is an integer (0 shows none) or at most 4 characters.
- **Shapes.** `StatusItem {text, detail: [{text, tone}] (at most 8), tone, icon?, live?, effect?, actions (at most
  4)}`, the actions shown with the detail, where `live` is
  rendered by the app in the person's locale and ticks: `{kind: "clock", zone}` (the time now in an IANA zone),
  `{kind: "time", at}` (an aware moment as a local time) or `{kind: "until", at}` (relative: "in 12 min"). `Widget`
  is one of `card {title, body, tone, actions (at most 3)}`, `list {title, items: [{text, detail?, tone, effect?}]
  (at most 8)}`, `metric {label, value, delta?, tone}` and `progress {label, done, total, tone}` (`0 <= done <=
  total`, `total >= 1`). The app adds "Ask about it" (since [ADR 0157](0157-one-kind-of-chat-every-chat-is-with-a-heinzel.md)
  "Ask <Name>", typed into the default Heinzel's composer; it hands the widget's text to the chat, framed as what module
  `<qualname>` shows, never as the person's words; it is data an agent reads, so ADR 0045's gate still confirms
  anything the chat would change) and dismiss to every widget.
- **Slots.** Each contribution names where it may show and whether it does by default: a status item in `footer`
  (the status bar) and `sidebar` (the bottom of the navigation, above the account line), `{"footer": true}` unless
  it says otherwise; an action in `header`; a widget in `today`. The person turns each slot on or off: `hz system ui
  show|hide <id> [--slot <slot>]` writes `[system.ui.contributions."<id>"] <slot> = true|false` to the user file
  (`HZ_SYSTEM_UI__CONTRIBUTIONS`), user scope like the theme (`ignored_in_project`); a slot not named keeps its default.
  `hz system ui restore [--slot <slot>]` (default `today`) brings back every contribution hidden from a slot in one
  step. It runs on the CLI and MCP heads only (`heads={"cli", "mcp"}`), not on the web head: the app lists each
  hidden widget and restores it one by one through `show`, so the person sees what comes back; a bulk restore there
  would bring back cards without naming them.
  Every entry carries `slots`, the effective choice, and `hz system ui list` lists them without running anything, so
  the app's Settings shows "Show in footer", "Show in sidebar", … on the page of every module that contributes, with
  no code per plugin.
- **Effects**, exactly one per action, at most one per status item or list entry: `navigate {path}` (an in-app path),
  `open {url}` (an https link, opened with `noopener noreferrer`), `operation {operation, arguments}` (an operation
  of the same module with scalar arguments) and `command {command}` (`hz` followed by plain words or single-quoted
  arguments without control characters, the grammar the terminal panel runs as is; the panel also drops control
  characters from anything it types, since a terminal acts on Ctrl-C or Enter even inside quotes).
- **Consumer.** `system.ui` (ADR 0018: about Heinzelmännchen itself) lists them: `hz system ui status`, `hz system ui
  actions` and `hz system ui widgets`, each with `--item <id>` for one, read-only and on the CLI, MCP and web heads
  only (`heads={"cli", "mcp", "web"}`), never the REST head. Each entry is `{id: "<qualname>:<name>", module,
  plugin, order, refresh (seconds), <value>, problem}`. `system.ui` runs the source through the kernel like a head
  does, so validation, injection, capability handles and `optional=True` behave as for a call from the CLI, then
  calls the view; each entry is isolated: a `HeinzelError` becomes `problem` with its cleaned message, any other
  exception or a view returning the wrong type becomes `"<id> failed: <ExceptionType>"`, never a traceback or the
  exception's text. A declaration that can't work (no such source, a source that writes, takes a required argument
  or leaves out the web head, an effect naming an operation that doesn't exist) is an entry with `problem` and a
  degraded check in `hz system doctor`, so its author sees it.
- **Server-built calls.** For an `operation` effect the list adds `call {method, path, query, command, summary,
  read_only}`, built from the operation's path, its docstring's first line and the arguments validated against its
  signature; the app runs a read-only one directly and shows success or the error, and asks before a write, showing
  `command` and `summary`, never the contributor's label. For a `command` effect the list adds `runs`: true only when
  the command names a read-only operation the CLI exposes; the app presses Enter only when `runs` and its own
  `runsAsIs` both hold, otherwise the person reads it and presses Enter. ActionGate stays the chat's: it holds an
  agent's proposals, while here the person clicked a fixed, checked button.
- **The web app** fetches each list once for the first paint, then each entry by `--item` at its own `refresh`, so a
  slow or failing one neither delays nor breaks the others. Built-in parts (version, refresh, terminal, chat,
  notice cards) stay in the app. The status bar keeps drawing the clock's zones panel and the agenda itself for now,
  richer than the shapes (a pinned panel, translated text); it follows those two items' footer choice, renders the
  generic item everywhere else (the sidebar), and leaves both ids out of its generic row.
- **First users.** The clock plugin's status item shows the live time in the first of `clock.zones` (the person's
  primary zone) with the other zones and whether they are at work as detail lines; its header action opens `hz clock`
  in the terminal with the number of zones at work as the badge; its widget is the metric "At work now 2/3". `org`
  shows the meeting now or next as a status item, with the join link as its effect. `system.daemon` shows whether the
  daemon runs (ok, with its next tick), is paused (warn), is not installed, or fails, isn't loaded or stopped ticking
  (bad), with its jobs, last tick and failing jobs as detail, and buttons: Install and Uninstall are confirmed
  calls (see the 2026-10-31 amendment), Pause and Resume are confirmed calls, Logs runs `hz system daemon logs`; other platforms say unsupported. The clock shows in the footer by default
  and in the sidebar once the person turns it on. `hz clock` and `hz org agenda` stay as they are.
- **Public API**, additive ([ADR 0026](0026-plugin-api-versioned-with-semver.md)): the shapes, effects, `Tone`,
  `Icon`, the three lets and decorators in `heinzel`; `operation_path`, the path every head gives an operation, in
  `heinzel.kernel`.

### Consequences

- Good: a plugin adds to the footer, the header and Home with a few lines of Python and no code in the browser; the
  CLI and agents see the same items (`hz system ui status`).
- Good: a contribution can't reach data its operation couldn't, can't run a write without the person reading the
  exact call, and can't link outside https or an in-app path.
- Bad: contributed text is English, outside the app's catalogue (`web/src/i18n.ts`); only `live` values are
  localized. The org agenda's footer text loses its translation keys.
- Bad: every refresh runs the source operation (the agenda already read the calendar every minute).
- Bad: the icon list and the shapes are a contract between plugins and the app: adding is additive, removing or
  renaming one is breaking.

### Confirmation

- `tests/unit/kernel/contributions_test.py`: links (protocol-relative, backslashes, `..`, user information, http),
  text cleaning and limits, zones, badges, widget shapes, refresh bounds and the caps per module.
- `tests/integration/contributions_test.py`: a failing view becomes a
  problem without the exception's text, a source that writes or leaves out the web head is refused and reported by
  doctor, server-built calls for read and write operations, `runs` only for read-only commands, an optional source
  that degrades, the lists through the CLI and the web head behind its token, and nothing on the REST head.
- In heinzel-plugins, `plugins/heinzel-clock/tests`, and `tests/integration/org_agenda_test.py`: the first users above.
- `web/src/components/Contributions.test.tsx`: an isolated failing item, a live clock, the confirmation of a write.
- `tests/unit/public_api_test.py`: the new names.

## More Information

- Amendment, 2026-10-25: every widget may carry a `size` hint (`small`, `medium`, `wide`) that the Today grid maps to
  columns, with a default per kind; and a fifth shape, `GraphicWidget`: a big value, a caption and an icon or an
  `Avatar` (a Heinzelmännchen dressed by a closed list of accessories: umbrella, sunglasses, scarf). Still data only.
  Any plugin may use it, for instance a commute time beside an icon.

- Amendment, 2026-11-28: `GraphicWidget` may add a `detail` line (up to 160 characters; `caption` stays 80) and up to
  five compact `GraphicRow` entries (label, value, optional icon with required words, detail, hint), each with an
  optional generic `Timeline`: a 24-hour strip of `work`, `off` and `night` segments with a now marker and a required
  summary. A `WidgetLet` may declare `replaces`, earlier names of its module's widgets: `system.ui` reads a choice
  stored under a replaced id as the new widget's, resolves the old id in `show`, `hide` and `--item`, and moves it on
  the next write. Still data only; no new let kind.

- Extension, not decided: a `page` slot (a navigation entry with a screen composed of the same widget shapes),
  translations of contributed text, and the status bar drawing the clock and the agenda generically once the shapes
  carry what their panels show.

- Amendment, 2026-10-31: a button never types an `hz` command into the terminal to change something. A write the app
  confirms (`RunOperation`) runs through `POST /api/stream/<path>` and the dialog shows the real steps the operation
  reports as `phase` events (`{id, label, state, detail?}`, planned first as `pending`, so "step 2 of 5" is a count and
  never an invented percentage), then how it ended, with the cause and the next step when it failed. `system.daemon`
  installs and uninstalls this way (its operations are on the cli and web heads, ADR 0020), checks first that macOS puts
  the process in the desktop session (Aqua) and says so when it does not, and puts the unit file back when loading
  fails. The status item says "starting" with the time of the first check until the first tick, and asks for a restart
  only on a real version mismatch.

- Amendment, 2026-11-07: a `RunOperation` may name `inputs`, parameters the person types in a plugin view's form (a
  report's text, for instance) instead of fixed arguments. Only a private mutation takes them, in its JSON body;
  `system.ui` refuses inputs on any other operation, inputs that are also fixed, and inputs the operation does not
  take. The view calls `submit(action, values)`; the app sends only the declared inputs, still asks first, and its
  dialog shows the command built from the values that will run, never the view's label. The promise settles with the
  operation's result, or fails when the person cancels or the operation fails.

- Amendment, 2026-11-14: a typed value longer than 2,000 characters is shown in the dialog as its first 200
  characters and its length; the call still sends all of it. A "Show all" disclosure, built by the app from the
  body that will be sent (never from text a page supplies), reveals each shortened value in full in a scrollable,
  read-only block, so nothing is sent that cannot be read first. A view can so send a file as text (a screenshot
  with a report, base64) without filling the dialog. The view SDK names what it can do beyond the first ABI 1 release in
  `sdk.features`; `form-long-values` is this, and a view offers a file only where it finds it.

- Amendment, 2026-11-28: `hz system ui restore` runs on the web head too, as `POST /system/ui/restore`. The app
  still lists every hidden widget by name; its Restore all now brings them back in one write instead of one `show`
  per widget, so it can't stop half done. Restoring one widget still goes through `show`.

- Amendment, 2026-12-05: a widget view may return `WidgetViews`, up to six named widgets of one card that the person
  flips between. The wire entry keeps `widget` (the first view) and adds `views` and `selected`, so older apps and
  plugins are unaffected. The choice is a write, `hz system ui select <id> <view>`, kept in `[system.ui] views` in the
  user file beside the shown and hidden choices. Existing shapes grow instead of new kinds: a `GraphicRow` may carry a
  `Sparkline`, a `ChartWidget` may carry heat strips, a chart point may be `None` (a gap), and a chart holds up to 60
  points, an hour at one a minute. A `GraphicWidget` may set `row_layout` to `stacked` (default `columns`): rows one
  below the other, each strip at full card width, so strips of different rows can be compared.

- Amendment (0.9.73): a widget may ask for a section of the Mac's menu bar window: `@module.widget(...,
  menu_bar="small" | "medium" | "wide")` (the same sizes as the Today grid; none by default, so the widget is not
  offered there). The size is not a slot: whether the section shows, and in which order, is the person's choice on that
  Mac. `today=False` makes a widget made for the menu bar start hidden on Today (`slots={"today": False}`). A `ListEntry`
  may carry a `live` value, so a world clock ticks. The wire `WidgetEntry` grows `menu_bar` and `title` (the widget's
  own title, else its name in words) and `hz system ui widgets` shows a "Menu bar" column. All additions are optional.

- Amendment, 2026-12-12: a plugin may ship its own icons as `<package>/icons/<name>.svg` and name one as `plugin_icon`
  on a `StatusItem`, a header action, a navigation entry or a view. The closed `Icon` list stays, as the fallback and
  as what the field `icon` carries; `plugin_icon` is a second field, so no existing value changes type. The server alone
  says where an icon loads from (`icon_src`), after the same SVG policy theme logos pass (ADR 0044) with a 64 KB limit,
  and only for a file that is no link. The web head serves it outside `/api` at a URL that names the content's digest,
  under a sandboxing policy that loads and runs nothing; the app draws it as an image, never as markup. Refused: inline
  SVG (markup from a plugin in the page), recolouring through a CSS mask (it would lose the colours asked for), and a
  union in `icon` (every reader of `icon` would have to handle a new shape).

- Amendment, 2026-12-25: a `DetailLine` may name a `plugin_icon` too, and an `effect`: the line is then one button over
  its whole width, with the effects an action may have and no new one. A source of music that is offline, or a job that
  waits, is pressed where it is read, not looked for in the row below. Both fields are optional; an older app shows the
  words as before. In front of a line stands its icon in the line's tone, or a coloured dot for a tone without an icon;
  a neutral line has nothing there, because a dot before every line said nothing.

- Amendment, 2026-12-22: a `GraphicWidget` and a `GraphicRow` may name a time zone as `clock_zone`. The app then shows
  the time there from its own clock, with one timer for the page that rests while it is hidden; the time of the last
  reading was up to five minutes old. `value` stays required: the CLI, MCP, an older app and a browser that doesn't
  know the zone show it. An optional field, so existing plugins are unaffected.

- Amendment, 2026-12-25: a seventh shape, `TextWidget`, for a text that must be read whole: up to 4,000 characters of
  small Markdown, when it was made, the Heinzel that wrote it (name, look and chat, never a picture's address) and up
  to three buttons. Its limits are the chat's or tighter: no pictures, no HTML, no code block that runs, no link into
  the app (one with `#chat=` would write to a Heinzel in the person's name), and beside every other link its host, for
  the report may quote a stranger's mail. It is a new
  kind, because a longer `body` would have changed every card. An app that doesn't know a kind draws an empty card, so
  on the wire `system.ui` sends a `CardWidget` with the title, the first 280 characters without their marks and the
  same buttons, and the text itself in `whole`, which only the host sets. The same holds inside `WidgetViews`. The
  Mac's own widgets read no Today widget; the workspace gallery reads only the computer's graphic and calls any other
  kind unsupported. A long text without buttons shows its start and unfolds on a press, so one report never pushes the
  rest of Today away; a text with buttons is never folded, since a yes covers all of it.

- Amendment, 2026-12-25: whatever shows numbers may say where they come from. The optional field `about` (`About`:
  `where`, `what`, `how`, `missing`, each one plain line of at most 100 characters, and `read_at`) is on every widget
  shape, on a `StatusItem` and on a view in the `page` or `panel` slot. The names of the lines are closed and the app
  words them, so a person learns them once; there is no free list, no Markdown and no link. The app draws one small (i)
  after the title, always in the same corner; the CLI prints the lines and MCP carries them. A contribution without
  `about` looks and reads as before: a sign everywhere, or one the app fills with "from plugin X", would say nothing
  and teach people not to press it. An older app ignores the field on the wire; an older hz refuses it from a plugin,
  which asks for `heinzel.About` first. The view SDK gains `AboutNumbers` (feature `about-numbers`) for a chart or
  table that a page draws itself. The Mac's own Swift widgets don't show it yet.
