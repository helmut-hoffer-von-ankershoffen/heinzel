# Plugin extension guide

A plugin owns its operations, interface, assets, tests and release. The host renders typed data contributions and
versioned local views through public contracts, without imports or named branches for concrete plugins.
[ADR 0094](adr/0094-plugins-own-features-and-independent-delivery.md) defines the 0.9 boundary and independent delivery.

Follow [Create and ship a custom plugin](PLUGIN_AUTHORING.md) for the complete standalone public/private or
collection workflow. Start with `hz system plugin new --help`, then scaffold a plugin with the CLI. Use the generated
repository's `make setup`, `make preview`, `make check` and `make acceptance`. These use an installed compatible core artifact. A distribution is named `heinzel-<name>`, its Python package
`heinzel_<name>`, and its entry point belongs to `heinzel.modules`. See [the architecture](ARCHITECTURE.md#plugins).
The name in `Module("<name>", ...)` must be the plugin's own: if Core or another plugin already has a module of that
name, yours is skipped with all its submodules until you rename it, and `hz system doctor` says so.

## Choose the smallest extension

| You need | Use today | Rich-view plan |
| --- | --- | --- |
| A command or a tool | `@module.operation`, with typed parameters and a serializable result | Same operation remains the source of data |
| A footer indicator | `@module.status`, a `StatusItem` with detail and actions | Keep the generic accessible icon and detail pane |
| A header action | `module.action` and a checked effect | Keep the generic button for ordinary actions |
| Settings or sidebar navigation | `module.nav`, checked icons and existing effects | Rich custom views remain separate |
| How many things wait, on the sidebar entry | `module.nav(..., source=, waiting=, waiting_label=)` | One number, counted from kept state |
| A Today card | `@module.widget` and a supported widget shape | Keep data shapes for common views |
| A colour palette, logo or fonts | `module.theme` | Optional theme figure sets, with core fallbacks |
| Background work | `@module.job` | Persisted triggers and wake scheduling need their own implementation |
| A specialist interactive page | `module.view(..., abi=1, slot="page", route="/plugins/<module>/<view>")` | Local versioned bundle with fallback |
| An interactive answer in chat | Text or structured tool output | A declared renderer, with text fallback and the same approval gate |

The public Python API is exported from `heinzel` and `heinzel.kernel`. Plugins do not import private kernel files,
heads, built-in modules or another plugin implementation. Shared interfaces belong in the public SDK or an implementation-free contract package. [Import contracts](CODING_STANDARDS.md#architecture-rules) enforce this.

## Navigation and Settings

A plugin declares its title and semantic icon, and groups only its own Settings sections. Sidebar links use the
existing checked effects; a declaration does not add a renderer or make an unknown route exist.

```python
from heinzel import NavSettings, Navigate

module.nav(
    title="Harbor",
    icon="cloud-sun",
    settings=NavSettings(sections=("harbor",), group="customize"),
    sidebar=Navigate(path="/?settings=harbor"),
)
```

`hz system ui navigation --json` lists the same metadata the authenticated app uses. Disabled/uninstalled providers
are absent. An invalid declaration has a diagnostic and no executable target. Explicit valid entries replace the
generic Settings compatibility entry, so the app needs no plugin-name map. [ADR 0072](adr/0072-plugins-declare-navigation-and-settings-as-data.md)
records the ownership rules. Declare the core range that supplies this additive API when publishing a plugin.

### A number on the sidebar entry

A sidebar entry may carry one small number: how many things wait for the person there, such as drafts to read. Name a
read-only operation of the module that lists or counts them, and a function that turns its result into the number:

```python
module.nav(
    title="Harbor",
    icon="inbox",
    sidebar=Navigate(path="/plugins/harbor/drafts"),
    source="drafts",  # an operation of this module: what its own folder keeps
    waiting=len,  # from that operation's result to a number; 0 or None shows nothing
    waiting_label="to read",  # said after the number: "Harbor, 3 to read"
)
```

- **Count only what waits for the person** and goes away when they deal with it, never a total, a score or news.
- **From kept state only.** The app asks about once a minute while it is open, for every plugin in one request, and
  again at once after a write it made. The operation reads what the plugin already keeps (a file or a database of its
  own) and never asks a service: one with `requires=` is refused, and `hz system doctor` names it. Let a job fetch,
  and count what it stored.
- **Where it shows:** on the entry in the open navigation, in the rail of icons, in a phone's navigation and, for an
  entry in use there, in its bottom bar. The app draws the number; above 99 it shows 99+.
- **How it is said:** a screen reader hears the title, the number and `waiting_label`. Choose words that fit one and
  many ("to read", "to approve"); left out, it is "waiting".
- A count that fails shows no number, and the entry works as before. `hz system ui waiting` lists every number, or why
  there is none.

An older core refuses the three arguments, so raise the plugin's lower bound of `heinzel` to the release that has them.

Repository badges describe the installed source: the official core and plugins repositories are **First-party**, the contrib repository is
**Community**, and other repositories are **Custom** when public or **Private** when private. Package names and
catalog routes do not establish provenance. When visibility was not reported, the app says so rather than guessing;
repository visibility is recorded during installation or returned by the catalog, without a network request for each
badge. Catalog metadata discovers configured repository directories and external repositories with the `heinzel-plugin` topic. No central plugin list is required.

## Python, CLI, MCP and REST

| Surface | Status | Declaration and limits |
| --- | --- | --- |
| CLI command, argument, option, help and JSON | Available | `@module.operation`; public parameter types and `Field(description=...)`; `audience` controls discovery, not authorization |
| CLI presentation | Available | `render=` supplies text presentation; operations return results and never print |
| MCP tools | Available | The head exposes operations using their declarations and `heads=` restrictions |
| MCP prompts and resources for skills | Available | `module.skill`; stdio MCP serves checked content outside chat |
| Arbitrary MCP prompts and resources | Proposed | No general plugin declaration; do not claim every MCP feature is an extension point |
| REST endpoints | Available | Operation exposure and read/write rules apply; inspect the generated reference for each operation's heads |
| Setup and onboarding steps | Available | `@module.setup`, `Prompter`, `ConfigEditor` and `Credentials`; web/chat onboarding adapters remain proposed |
| Health and doctor | Available | `@module.health`, including explicit live checks; failures say what to do next |
| System information | Available | `@module.info`; publish useful metadata, never credential values |
| Settings, defaults, schema and environment variables | Available | `@module.settings` and `ModuleSettings`; follow [SETTINGS_UX](dev/SETTINGS_UX.md) |
| Credentials | Available | `module.credential`; injected `Credentials`; never put a secret into a setting or result |
| Capabilities and adapters | Available | `@module.provides` and declared requirements; bindings select adapters and mode-gated handles restrict writes |
| Agent runners and AI access | Available | Public capability/service contracts; see ADRs 0029, 0050 and 0057 |
| Services and dependency injection | Available | `module.service`; dependencies supplied by type, without imports between implementations |
| Company, organisation, site and team layers | Available | `module.layer`; general-to-specific recommendations, accepted by the person |
| Playbooks and artifact types | Available | `module.playbook`; types, discovery hints and contract templates; [PLAYBOOKS](PLAYBOOKS.md) |
| Artifact document templates | Proposed | A document starting point is distinct from a contract template; no public template API yet |

An operation is not automatically safe to run from every surface. Declare its heads, capabilities and write status;
test the refusal paths as well as the successful call. Never put a private operation behind an unauthenticated head.

## App layout and interaction

| Surface | Status | What a plugin can contribute |
| --- | --- | --- |
| Left sidebar top icons | Proposed | No general plugin slot; Home and Search are host controls |
| Left navigation pages | Available | `module.nav` links to an owned page route or registered panel |
| Left sidebar bottom stack | Available, limited | Status contributions may name the `sidebar` slot; player and account layout remain host-owned |
| Left sidebar account row | Host-owned | No plugin injection; identity and account actions stay consistent |
| Header actions | Available | `ActionLet`, checked icons and effects; no independent left/right placement contract |
| Header left and right placement | Proposed | Explicit slots, with responsive priorities and overflow; never position with arbitrary CSS |
| Footer status icons and panes | Available | `StatusLet`; state uses colour plus shape, details are keyboard reachable, actions use the host gate |
| Footer left and right placement | Proposed | Current ordering is not a stable left/right extension API |
| Right sidebar panels | Available | `module.view(..., slot="panel")`; open `/?panel=<module>:<view>` |
| Full pages | Available | `slot="page"` with the owned `/plugins/<module>/<view>` route |
| Today | Available | Card, whole text, list, metric, progress and graphic widget shapes; ids identify contributions and avoid duplicates |
| Settings fields | Available | JSON Schema chooses the control; slot switches belong with the contributing module |
| Settings and sidebar metadata | Available | `module.nav`, `NavSettings`, checked `Icon` and existing effects; only active owned Settings sections |
| Custom Settings panes | Available | `slot="settings"`, claiming only the owning module section |
| Connectors | Available, limited | Capability providers appear through the host's connector management; no arbitrary connector-card renderer |
| Search | Available, limited | Host navigation, settings, contracts and artifact types are searched; generic operation search and plugin result providers are proposed |
| Share and export | Proposed | Pages declare export data; design must exclude tokens, device links, private paths and secrets |
| Chat slash commands and mentions | Proposed | Data declarations name an operation or skill; no command string evaluated as code |
| Interactive chat results | Proposed | Tool result selects a registered view with validated data and a plain-text fallback |

For a crowded footer, `StatusItem(footer_priority=...)` sets retention priority from 0 to 1000; the default is 40.
Higher values stay visible before lower values when space allows. Warning and error states receive a host-owned boost;
equal effective priorities are resolved by contribution ID in locale-independent order. Overflow remains accessible
through More. This is a priority, not a guarantee that an item fits on every screen.

A `GraphicWidget` may add a second line (`detail`, up to 160 characters; `caption` stays one line of 80) and up to
five compact `GraphicRow` entries under its value, for example the next days of a forecast or a few time zones. Each
row has a `label` and `value` of up to 16 characters, an optional `detail` and `hint` (its tooltip), and an optional
`icon` that needs `icon_label`, its words. A row may carry a `Timeline`: a thin 24-hour strip of one local day with
ordered `TimelineSegment`s (`start_minute`, `end_minute`, `kind` of `work`, `off` or `night`), an optional
`now_minute` and a required `summary`, its text alternative. Kinds differ in shape as well as colour. The rows sit
side by side while they fit and wrap on a phone; the CLI, MCP and the web head return the same data.
With `GraphicWidget(row_layout="stacked")` the rows sit one below the other: each row's text is one line and its
timeline or sparkline spans the card below it, so the strips of all rows share the same left and right edges. The
default is `columns`. An older Heinzel refuses the unknown field, so a plugin that also runs there passes it only when
`"row_layout" in GraphicWidget.model_fields`.

A graphic that shows the time names the zone too: `GraphicWidget(value="12:00", clock_zone="Europe/Berlin")`, and the
same on a `GraphicRow`. The app then shows the time now there from its own clock, never the minute of the last reading;
a row on another day than the graphic's zone has its weekday in front, and the now mark of every timeline moves along.
`value` stays for the CLI and MCP. Pass it only when `"clock_zone" in GraphicWidget.model_fields`: an older Heinzel
refuses the unknown field.

A `GraphicWidget` may also carry `shares=ShareBar(summary=..., segments=[...])`: one full-width stacked bar of how a
whole divides, with a legend, e.g. where a process spends its CPU time. Up to six `ShareSegment(label, share, detail)`
(`label` and `detail` up to 80 characters, `share` 0 to 1, the shares adding up to at most 1, each label once), the
largest first; the `summary` (up to 160 characters) is the bar's text alternative. Send whole, readable names
(`Calendar reminders`, not `org:calendar-re…`) and say in `detail` what kind of part it is (`scheduled job`): the legend
wraps a long name onto a second line and keeps it whole in the tooltip. A Heinzel before 0.9.78 refuses a label over 16
characters. The app colours the parts in order from five series colours
and draws a part named `N others` and any sixth part in neutral grey, so keep the part that folds the rest last. An
older Heinzel refuses the unknown field, so pass it only when `"shares" in GraphicWidget.model_fields`.

A `CardWidget` holds up to 280 characters. For a text that must be read whole, such as a report or a post that waits for
a yes, return `TextWidget(title=..., text=...)`: up to 4,000 characters of small Markdown (paragraphs, bold, lists,
links; pictures and HTML are left out, and a code block gets no buttons). A link shows the place it leads to behind its
words, and one into Heinzelmännchen itself is only its words, since a stranger may have written them. Today draws it as high as it is, with nothing
to scroll. A text much longer than a page of a phone shows its start, and all of it on a press; one with `actions` always
stands whole, since a press answers for all of it. `made_at=LiveTime(at=...)` says when it was made ("today at 07:00"), and
`heinzel=WidgetHeinzel(session_id=..., name=..., look=HeinzelLook(...))` puts the Heinzel that wrote it on the card; a
press on it opens its chat. It takes up to three `actions`, as a card does; give each an `icon`, since only the first
shows its words. The server sends it as a card with the title and the first 280 characters that carries the text in
`whole`, so an app that doesn't know the kind still shows its start; only the server sets `whole`. An older Heinzel has
no `TextWidget`: a plugin that also runs there uses `getattr(heinzel, "TextWidget", None)` and falls back to a card.

A card may offer several views the person flips between (swipe, dots, arrow keys). Return `WidgetViews` instead of a
single widget: up to six `WidgetView(id=..., label=..., widget=...)`, each any widget shape, each `id` once. Older
apps show only the first, so make it the one that stands alone. The choice is remembered per card
(`hz system ui select`). All views come from one call of the source, and the app redraws only the one showing.
A `GraphicRow(spark=Sparkline(summary=..., values=[...]))` is drawn as a tile with a big value and a sparkline.
`ChartWidget(strips=[ChartStrip(label=..., values=[...])])` draws a heat strip (values 0 to 1, one per point of
`series`, up to 64 rows) in place of the line. `None` in a series, strip or sparkline is a gap. Summaries are required,
and say in words what a tone shows in colour. A plugin that also runs on an older Heinzel imports `WidgetViews` only
if it is there (`getattr(heinzel, "WidgetViews", None)`) and otherwise returns the plain widget, without `spark`,
`strips` or `None` values.

### Say where a number comes from

A person who sees "1,488 views" asks: whose views, since when, and is that all of them? Answer it on the card. Every
widget kind, a `StatusItem` and a page or panel (`module.view(..., about=...)`) take the optional field `about`:

```python
About(
    where="The shop's own order list, read through its API.",
    what="Every paid order since midnight, refunds left out.",
    how="The sum of the orders, each at the exchange rate of its day.",
    missing="Orders of the last ten minutes may not be there yet.",
    read_at=result.read_at,
)
```

The app then shows a small (i) at the end of the title, in the same corner on every card, pane and page. Pointing at
it, pressing it or Enter opens the lines (a sheet on a phone); Escape and a press beside them close them. The names
of the lines are the app's: Where from, What is counted, How it was worked out, What is missing, Last read. The CLI
prints them under the widget (`hz system ui widgets`), MCP and `--json` carry them, and "Ask <Name>" on the card
sends them along, so a Heinzel can answer for the number too.

- **Give what is true and needed:** every line is optional, at least one is required. Each is one line of plain text
  of at most 100 characters, without Markdown or links.
- **Read the code that computes the number,** then write the line. Never guess it from the title.
- **Each line stands alone.** If it needs a second sentence to be understood, write it again. No word that only the
  service or its programmers use.
- **`missing` is the honest one:** what a person would think is in there and is not.
- **`read_at` is when the source was last read,** not when the card was drawn. Leave it out if you don't know it.
- **No (i) where the title already says it all.** "3 mails waiting for you" needs none, nor does a clock or a report
  that says who wrote it and when. A sign that only repeats the title teaches people not to press it.
- **In a card with several views** each view's widget has its own `about`.

| | A good line | A bad one |
| --- | --- | --- |
| Where from | The video site's own statistics for your channel. | Analytics API v2 |
| What is counted | Times one of your videos was played for at least 30 seconds, in the last 28 days. | Views |
| How it was worked out | The sum of all your public videos, each day counted once. | Aggregated via `sum(rows)`, see docs |
| What is missing | The last two days, which the site has not counted yet. | Data may be incomplete. |

A chart or table that your own page draws takes the same sign from the SDK: `sdk.AboutNumbers`, right after the title
or as the `chrome` of `PaneTitle`. It is there when `sdk.features?.includes("about-numbers")`:

```tsx
<PaneTitle chrome={sdk.AboutNumbers && <sdk.AboutNumbers about={data.about} />}>Views by day</PaneTitle>
```

An older Heinzel has no `About` and refuses the field. One that has it takes it in every place above, so a plugin that
also runs on an older one asks once and gives the field only then:

```python
About = getattr(heinzel, "About", None)
said = {"about": About(where="The shop's own order list.")} if About else {}
return MetricWidget(label="Orders today", value=str(result.orders), **said)
```

A Mac or phone widget outside the app's window (Swift) leaves the lines out for now. Sidebar lines, Settings views
and background views have no title to stand beside, so they take no `about`.

### Open the page behind a widget

A widget whose subject has a page of its own names it with `detail`, an in-app path:
`@module.widget(source="sample", detail="/?panel=example:inspector")` (a panel) or `detail="/plugins/weather/forecast"`
(a page). The card then shows an Open button (an arrow) in its top-right corner, left of Hide, the same place on every
card; it is a real button, reached by Tab and named "Open <card title>". A card of several views may send one view
elsewhere: `WidgetView(id="compute", ..., detail=Navigate(path="/doctor/activity?show=compute"))`; the view showing
wins over the card's `detail`. A widget without a page leaves `detail` out and shows no Open button. A Heinzel before
0.9.78 refuses the argument, so a plugin that also runs there passes it only when
`"detail" in inspect.signature(Module.widget).parameters`; the Example plugin shows how.

### Rename or merge a widget

To rename or merge a Today widget without losing what the person chose, declare the old names on the new one:
`@module.widget(source="forecast", replaces=("forecast-today",))`. A choice stored under `weather:forecast-today`
then applies to `weather:weather-today`, the old id still works in `hz system ui show|hide` and `--item`, and the next
write moves the choice to the new id. A replaced name may not belong to a current widget or to two replacing ones.

Existing UI contribution models, limits and exposure rules are specified in
[ADR 0056](adr/0056-modules-contribute-status-items-actions-and-widgets-as-data.md). A richer view must not silently
replace the generic footer, hide a confirmation or make a read operation write. Registered bundles load through
the versioned SDK and the owning declaration; plugin browser code shares the trusted host realm.

## Theme, sound and character

| Surface | Status | Contract |
| --- | --- | --- |
| Themes, variants, backdrop, fonts and logo | Available | `module.theme`; validated assets and a checked palette; [THEMES](THEMES.md) |
| Time-of-day and weather signals | Available | `@module.signals`; closed signal vocabulary; plugins supply weather, degrees and the town's name |
| The world of a workspace | Available | `@module.world` returns a `World`: a title, at most 120 words by language, and the operation that has the whole; one for each module |
| Soundscapes and earcons | Available | `module.soundscape`; checked assets, an allowed stream provider or tracks on an allowed media host (preview); [ADR 0058](adr/0058-soundscapes-are-data-a-plugin-ships-chosen-like-a-theme.md), [ADR 0166](adr/0166-soundscapes-may-play-native-tracks-from-an-allowlisted-media-host.md) |
| Avatar accessories in graphic widgets | Available | Checked accessory data; the host draws the character |
| Dressing the user's own avatar | Proposed | A policy for selecting accessories across plugins, separate from a widget's own avatar |
| Avatar palette and seasonal decorations | Available | Optional checked theme data, for example snow, retaining the person's look choices |
| Original avatar SVG layers | Available | Optional per-age hat/outfit files, checked like logos; missing slots fall back to core; [ADR 0073](adr/0073-themes-supply-safe-avatar-layers.md) |
| Full avatar and face icon sets | Proposed | Per-state assets need an explicit supported-look/fixed-choice contract |
| App, PWA and notification icon sets | Proposed | Validated source assets and generated required sizes; no remote asset URLs |
| Splash artwork and dance | Proposed | A declared theme asset with reduced-motion fallback; no arbitrary startup JavaScript |
| Terminal artwork | Host-owned today | Generated core art; a plugin artwork API needs a separate contract |

A fictional winter theme can add a snow cap, falling snow and a scarf. It must preserve a readable face and accessible
state labels. Supported personal choices remain age, beard, hat colour, shirt colour and build; a fixed artwork set
must say which choices it cannot represent. Themes cannot supply executable SVG, scripts or uncontrolled CSS.
The full asset-set contract remains proposed in ADR 0065. Semantic avatar layers are available through ADR 0073.

## Background work, observability and content

| Surface | Status | Contract |
| --- | --- | --- |
| Scheduled jobs | Available | `@module.job`; daemon bounds, receipts and catch-up rules apply |
| Compiled contract jobs | Available | `CompiledJobs`; contracts are recompiled as jobs are listed |
| Event and polling triggers | Proposed | Persistent trigger data, staging and a bounded wake loop; not arbitrary background threads |
| Notifications | Available | `Notifications` policy decides delivery, deduplication and history; a plugin never bypasses it |
| Telemetry records | Available, limited | Read checked entries through `TelemetryLog`; writes use report operations; consent and sink policies still apply |
| Arbitrary telemetry streams | Proposed | A versioned metadata schema, retention, redaction and explicit consent before a team sink |
| Graph nodes and relationships | Available, limited | Team promises and recorded reads/writes feed the host graph; arbitrary plugin node renderers are proposed |
| Artifact discovery | Available | Playbook hints and declared capabilities; reads obey the contract's permissions |
| Skills and skill files | Available | Checked `module.skill` content; explicit exports and MCP representations; engine use is being built |
| Skill scripts and coding handoffs | Proposed | Bounded runner handoff, separate from loading reference text |
| Translations | Proposed | No general plugin translation-catalog API yet; supply plain labels and accessible fallback text |
| Generated plugin documentation pages | Available | `hz system plugin docs build`; the starter carries scoped page/site tooling |
| Documentation snippets | Available | Own scenes and recordings, built with the generated project’s documentation commands |

## Local view packaging and independent work

The `--preset contributions` starter has a small static view, SDK types, status, navigation, a Today widget and an explicit
notification operation. It needs no JavaScript bundler. A richer plugin supplies its own frontend build and packages
the resulting ES module and assets in its wheel. Export current SDK definitions with
`hz system plugin sdk <new-directory>`. The host supplies one React runtime; bundles use the exported React bridges
and must not bundle another copy.

```python
from pathlib import Path

module.view(
    Path(__file__).parent / "views",
    abi=1,
    name="inspector",
    source="read",
    title="Harbor",
    fallback="Run hz harbor read.",
    slot="panel",
    order=500,
)
```

The source is an owned read-only operation requiring no user arguments. Slots include `panel`, `page`, `sidebar`,
`settings` and `background`; a page owns `/plugins/harbor/inspector`, and a Settings view claims only its own module.
Common representations use status, action and widget declarations with explicit priorities. Views receive source
data, loading/visibility state and declared named actions through the host's ordinary confirmation gate. Missing or
incompatible bundles show the declared fallback while Python operations remain usable. No remote bundles or eval
are permitted. This is an interface boundary; installed JavaScript is trusted code in the host realm.

A view's files are served at `/plugin-assets/<module>/<fingerprint>/<file>`, where the fingerprint is the SHA-256
over the bundle directory's files. The address follows the content, not the view: several views declared on one
directory share each file's one address, so a module they import is fetched and evaluated once, whichever route
loads it first. Keep per-view state in the component, not at module level. The former per-view address
(`/plugin-assets/<module>/<view>/<fingerprint>/<file>`) still answers for one release, so an open tab survives a Core
update.

The host serves a view's files at `/plugin-assets/...` without the session token, because a module script or an
`<img>` can't carry one; only the exact-origin guard stands in front. Put nothing private in a view bundle: a view gets
its data from its source operation, behind the token. Each address names the bundle's fingerprint and is answered only
while the file still has the digest it was fingerprinted with, so assets are sent `Cache-Control: private,
max-age=31536000, immutable`: the browser loads each once per installed version, and no shared cache in front may
keep one. The fingerprint covers every file's name and digest.

A view bundle holds at most 400 files and 24 MiB, each file at most 4 MiB. The host sends `.js` as JavaScript, `.css`
as CSS, `.jpg`/`.jpeg`, `.png` and `.webp` as pictures, and everything else as `application/octet-stream`, always with
`X-Content-Type-Options: nosniff`. Films are mp4 only: `.mp4` goes out as `video/mp4` and `.m4a` as `audio/mp4`, each
at most 32 MiB, all of a bundle's films together at most 128 MiB (apart from the 24 MiB); a larger one refuses the
bundle and names the file. A film carries `Accept-Ranges: bytes` and answers one byte range with a 206 (416 past its
end), so a `<video>` can seek; it is cached like the other files. The page's CSP has `media-src 'self'` for them and
widens nothing else. Like every view file, a film is answered without the session token, behind the exact-origin
guard and `Cross-Origin-Resource-Policy: same-origin`: no other site can load it, but it is no secret on the machine.
Other video and audio containers (WebM, MOV, Ogg, MP3) stay `application/octet-stream` and get no ranges. SVG is not served as a picture, since it can carry script: draw icons with
`plugin_icon`, which the host checks first. A refused bundle (over a limit, at most 400 folders too) is read again only
after an entry of its top directory changes; a fix deeper down needs a change at the top or a restart.

A view's JavaScript, CSS and its source's JSON answer go out gzipped above 1 KB when the browser asks for gzip.
Each file of a view bundle also carries an ETag, and a request that names an unchanged one gets a 304 without a body.
The source's answer is an authenticated read and keeps `Cache-Control: no-store`, so it has no ETag and is never
written to the browser's disk. Only the source call the app itself makes qualifies (a `GET` without a query); every
other API answer and every event stream is sent as before, uncompressed and unbuffered. Pictures are never compressed
again. A source whose answer could carry a secret (a token, a key) must not be a view source.

### Save on click

A view's write opens the confirmation dialog. A small private change the person makes for themselves and can undo, such
as saving their choices on a review page, may instead save on their click, with a toast ("Saving", "Saved", or "Not
saved" with the reason and Retry) instead of a dialog ([ADR 0186](adr/0186-a-small-private-write-may-save-on-the-click-that-asked-for-it.md)).
The operation declares it; the view's code does nothing special and keeps calling `submit` or `run`:

```python
@module.operation(read_only=False, private=True, agents="never", reversible=True, consent="click")
def save_choices(choices: Annotated[str, Field(description="The choices, as JSON.")]) -> int:
    """Save your choices."""
    ...


module.view(..., actions={"save": RunOperation(operation="save-choices", inputs=("choices",), confirm="Save")})
```

Registration refuses `consent="click"` unless the operation writes, is private, has `agents="never"`, is declared
`reversible=True`, is not declared `destructive=True`, requires no capability at all (no `requires=` on either the
operation or its module, not even a read such as `ai-access:read`, which could hand the person's text to a model
provider: only the plugin's own data), has a name of lowercase words joined by `-` or `_` and no word in it that
removes or sends (`delete`, `clear`, `reset`, `send`, `publish`, `mail`, `share`, `archive`, ...; with a `re`/`un`
prefix, plural `s` or trailing digits, so `send_mail`, `resend` and `send2` count). A harmless name that is refused
anyway (`set-email`, `archive-note`) is renamed (`keep-address`, `stow-note`) or keeps the dialog. `reversible` and
`destructive` are claims: review reads them. At run time the kernel also refuses every capability call a click makes,
through another module's service too, and every such call from work the click started: a thread or timer it starts
and a task it gives to a thread pool stay refused after the click returned. A click operation returns plain JSON data
(a model arrives as a dict, a date as text; hz up to 0.9.99rc57 hands the operation's own `render` and `exit_code` that
dict too, a later one the declared type again); a generator or awaitable is refused. This catches mistakes, it is no
wall: data a service already holds, work a click hands to a thread that was already running (a queue of its own), and
a thread pool's initializer or a future's done-callback are not covered. Nothing that does not descend from a click is ever refused.
`system.ui` decides each time, from the declaration and the person's choice, and sends
the app `call.consent`: `click`, `offer` (the first time: the dialog, with "Save on click from now on" checked) or
nothing (the dialog). The app saves on click only after the person pressed a control (a button, checkbox,
`role="button"`; never typing in a field) inside the visible view within 1.5 s, and one press saves one write; otherwise
it asks. Do not put `role="button"` on a wrapper around fields: every click inside it then counts as a press. The write
goes to the same endpoint as a confirmed one. Status items, header actions and widgets always ask. The check is in the
app, not on the server: it keeps a view from saving by mistake, not a hostile view, which is trusted installed code
either way.

The toast says "Saving", "Saved" or "Not saved" with the reason. An action that saves nothing, such as asking a
question, names its own words beside `confirm`: `saving`, `saved` and `not_saved`, each optional, one line of plain text
of at most 40 characters, with `{name}` for what the person typed into the input `name`. An hz up to 0.9.99rc33 does not
know them and refuses the action, so a plugin that also runs there adds them only when they are known:

```python
words = {"saving": "Asking", "saved": "Asked", "not_saved": "Not asked"}
known = words if "saving" in RunOperation.model_fields else {}
module.view(..., actions={"ask": RunOperation(operation="ask", inputs=("question",), confirm="Ask", **known)})
```

`submit` settles once the save is over. While the toast offers Retry it is not: the promise stays open, and ends with the
result of the retry, or with the error once the person closes the toast, saves something else or leaves the view. So a
page shows its control as busy until the promise settles and offers no second "Try again" of its own; where
`sdk.features` lacks `save-retry` (up to 0.9.99rc33) the promise is rejected at the first failure and never hears of the
retry. "Saving" and "Saved" take no press: what lies under the toast can be pressed at once. The toast also moves away
from the control that was pressed.

A press is a click on a control, or Enter or Space on it. A page that people walk through can also give a button a key
of its own: name it in `aria-keyshortcuts` and act on it in the page's own `keydown` handler. The key counts as a press
of that button while the focus is in the page, the button is on show and switched on, and no second one names the same
key; typing in a field and a key held down never count. Show the key on the button, and give the focus to the page
after each step (`tabindex="-1"` and `focus()`): in Safari and the apps a click on a button does not. Where
`sdk.features` lacks `key-press`, let the key put the focus on the button instead, so that Enter presses it:

```jsx
<button aria-keyshortcuts="A" onClick={approve}>Approve <kbd>A</kbd></button>
```

The person decides: the plugin's page in Settings lists which actions save on click and which ask once first, and its
switch turns saving on click off (`hz system ui saves-on-click`, `hz system ui save-on-click PLUGIN on|off`). Adding or
enabling a plugin says that such actions ask once first. When such an action asks, the dialog shows its headline, the
values it sends as labelled rows, and the exact command behind a closed "Show the exact command"; every other write
asks as before, with the command shown.

A view that words its button by what the press does asks for it while it draws. `pressDoes(action)`, a prop beside
`submit` and `run`, answers for a write the view declares: `"saves"` (at once, on the press) or `"asks"` (the confirmation
comes first, whether or not it offers to save on click from then on). Any other name, a read or a link among them, gets
`undefined`:

```javascript
const words = pressDoes?.("greeting") === "asks" ? "Save greeting…" : "Save greeting";
```

The app draws the view again when the answer changes: at once after the person keeps "Save on click from now on" or
turns the switch in the same window; after a change in another window or on the command line when they come back to this
one, else with the app's regular look at its views, within a minute. The answer is no consent and no promise: the app
decides anew at the press, and still asks without a genuine one. An older Heinzel has no `pressDoes`, and its
`sdk.features` lacks `press-answer`; `save-on-click` there says only that the app knows such actions, not what this press
does.

On an older Heinzel, `Module.operation` refuses `reversible` and `consent`. Pass only those two where it takes them, and
keep `agents="never"` unconditional so an older Heinzel keeps every restriction:

```python
SAVES_ON_CLICK = (
    {"reversible": True, "consent": "click"} if "consent" in inspect.signature(Module.operation).parameters else {}
)

@module.operation(read_only=False, private=True, agents="never", **SAVES_ON_CLICK)
```

The plugin template's `set-greeting` shows all of it: the declaration, the write and the button's words.

`make preview` uses isolated configuration/state. Restart its backend after rebuilding already-loaded view assets.
`make check` tests this plugin against an installed compatible core; `make build` packages only this plugin. The
[public plugins repository](https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins) adds per-plugin
hash-enforced locks, selected consumer checks, installed-wheel browser tests and independent release tags/provenance.
Its release command previews artifacts; publishing is explicit through the protected release workflow.

## Shared interfaces without provider dependencies

A required injectable interface subclasses the public `ServiceContract` marker in the SDK or a neutral contract
package. A provider implements it and registers `module.service(ReadingContract, Reading)`. A consumer imports only
`ReadingContract`, then declares a parameter of that type. If no implementation is installed or it is disabled, only
operations requiring it become unavailable, including dependencies through service factories. CLI/MCP/API still
build and unrelated operations work. Ordinary user data models are never guessed to be injected services.

For optional integration, inject `Kernel`, test `kernel.provides(ReadingContract)` and resolve it only when available.
Existing capability protocols use `module.provides` and declared requirements/bindings. Declare versioned
`requires`/`provides` identifiers in the owning project metadata to select affected consumer compatibility checks.

## Quality checklist for a change

1. Verify the declaration and public imports against the installed core version.
2. Give every setting one obvious home, with plain labels and help; keep CLI, MCP, REST and app wording consistent.
3. Test capability refusal, missing credentials, offline operation and a failing contribution without exposing secrets.
4. Test keyboard access, reduced motion, narrow layouts and meaningful loading and empty states.
5. Run the generated references and required checks; review the actual output in every affected head.
6. Keep private plugins and their names out of public examples, documentation, commits and reviews.

The generated [module catalog](MODULES.md), [CLI reference](CLI_REFERENCE.md) and [configuration reference](CONFIGURATION.md)
are the authority for the operations and fields present in a particular version. A proposed extension in this guide
does not make an unavailable operation callable.
