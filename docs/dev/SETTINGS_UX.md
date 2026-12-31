# Settings that need no explaining

The web app's Settings is built from each setting's JSON Schema: the title is the label, the description is the line
of help under it, and the type, `enum`, `format` and `x-` keys pick the control. A module or plugin that describes its
settings well gets a good control for free; one that doesn't gets a text field, and nobody wants to type into it.

These are the rules a reviewer applies to every setting. The mechanical ones are tests
(`tests/unit/settings_ux_test.py` for the schemas, the web app's settings tests for the controls).

## Principles

1. **Never make people type what can be chosen.** Known values are a choice: a `Literal` (an `enum`), an `x-options`
   source the app resolves (installed modules, adapters), a time zone picker, a toggle. A free-text field is only for
   values nobody can know in advance: a name, a handle, a search.
2. **Pick, don't parse.** Times of day are chosen in the viewer's own clock (9 AM in the US, 09:00 elsewhere), not
   typed as 9 or "09-18". Durations are a number and a unit ("36 hours"), not "36h". Amounts show their unit
   ("$0.25", "60 seconds", "30 days").
3. **Order means something, so let people order it.** In a list where the first entry is special (your own time zone
   first), the list can be reordered, the first is marked, and adding "my own" is one click.
4. **Group by what people think about, not by where the code lives.** Every setting lives in exactly one place:
   Preferences (appearance, World Clock, notifications), What Heinzels use (AI, connectors, plugins, skills), Organisation
   (you, team) and This computer (daemon, files, From Claude, updates). A module gets its own entry only where it adds a
   page of its own; settings of a plugin that connects a tool belong with that connector; a section is called by its
   title ("Notifications"), never by its TOML table (`[system.notify]`). Every entry has an icon of its own, and every
   module's page opens with the same header: its name and kinds on the left, where it comes from and its version on the
   right. A "show in …" setting is a row with the placement in words, a live preview of how it looks there and a switch.
5. **Show only what matters now.** Deprecated settings are never shown (doctor names the fix when one is still set);
   expert settings (`x-expert`) only in expert mode; use `x-when` when a setting only applies for some choices.
6. **Plain words.** A title is a short label in sentence case ("Log folder", not "Log Dir"); the description is one
   or two sentences without backticks, ADR numbers, TOML snippets or environment-variable syntax. Examples go into
   `examples`, where they become the field's placeholder, not into the prose.
7. **Say where a value comes from.** A value set by an environment variable says so and can't be changed here; a
   module's settings show which plugin brings them, its kind and its source, with a link.
8. **Secrets never sit in a text box.** A secret (`SecretStr`, `writeOnly`) shows whether it is set and how to set it
   (the keychain, or the environment variable), never its value.
9. **Paths can be opened.** A file or folder setting (`format: path`) has Show in Finder (or the desktop's file
   manager) next to it.
10. **Every change can be taken back.** Changes save at once, with an Undo for a few seconds and Reset to go back to
    the default, which is shown.
11. **Errors say how to fix them, where they happen.** A value that doesn't validate is refused under the setting,
    with what would be accepted.
12. **Search finds settings by what they are called and what they do**, not only by their key.
13. **Installed providers own their navigation.** Read `system.ui.navigation` for the provider's title, checked
    semantic icon, settings prefixes and sidebar effect. Uninstalled or disabled providers contribute no entry;
    leftover configuration alone must not create one. A new plugin needs no core routing/name/icon table. Generic
    legacy settings metadata stays on an existing host page when that page already owns the section. Each provider
    page offers the placement switches for that declaring module.
14. **Only claim provenance the application knows.** First-party and catalog-confirmed Contrib/private sources can
    be named. When the catalog or plugin detail has not loaded, say "Plugin" and omit an unknown version rather than
    showing the core version or inferring "Private".
15. **Private actions use the shared JSON wire.** A contribution forwards its server-built flat parameter object as
    a JSON request body, including validated nested values. Sensitive parameters never fall back to query strings.

## Navigation acceptance checks

- Without the clock provider installed, Settings has no World Clock entry. Old clock configuration does not create
  a blank page.
- An arbitrary installed provider can declare its own settings title/icon and a sidebar route. Full and collapsed
  navigation use the same declaration; disabling/removing it removes both entries after the runtime refresh.
- A provider's settings controls and all of its declared placements appear together. The app does not choose a
  provider by a hardcoded display name.
- Existing host settings remain in their conceptual groups when generic legacy metadata is returned.
- At narrow widths, the same declared pages remain available in a labelled native page selector. Search stays
  visible and reachable by keyboard; selecting a page clears the current search.
- A private contribution mutation is confirmed first, then sends the same validated JSON shape as a direct private
  operation. Its parameters do not appear in the URL.

## The schema keys Settings reads

| Key | Where | What Settings does |
| --- | --- | --- |
| `title=` | `Field` | The label. Without it the field name is turned into one. |
| `description=` | `Field` | The help line; plain words (principle 6). |
| `examples=` | `Field` | The first example is the placeholder of an empty field. |
| `Literal[...]` / `enum` | type | A choice. |
| `x-labels` | `json_schema_extra` | What each choice is called: `{"DEBUG": "Everything, for debugging"}`. |
| `x-options` | `json_schema_extra` | Choices the app looks up: `{"source": "modules"}` (installed modules), `{"source": "adapters", "capability": ...}`; or names the field lists itself, `{"source": "values", "values": [...], "labels": {...}, "free": true}`, a select whose "Other…" opens a field for a name not listed (older apps show text); more than 12 with `free` are one searchable field instead. On a list (`list[str]`) the values are suggestions under its chips, or a switch each for at most 12 without `free`. `{"source": "provider", "free": ...}` says a lookup gives the values: a module registers it with `@module.options("section.key")`, a function that may ask for injected services and returns the values or each value with its label; the config report writes them in as `source: "values"` (a nested property or table column by `section.key.property`). A lookup that fails, finds nothing or takes over two seconds leaves the field text. |
| nested model | type | A model with properties is a group of its own controls, saved as one inline table; a dict of objects stays JSON text. |
| `format: iana-timezone` | `json_schema_extra` or a type | A searchable time zone picker. |
| `format: path` | `Path` | A path with Show in Finder. |
| `format: duration` | `json_schema_extra` | A number and a unit, stored as `90m`, `36h` or `2d`. |
| `format: uri`, `format: email` | `json_schema_extra` | Checked as you type. |
| `writeOnly` | `SecretStr` | Set or not set, and how to set it; never the value. |
| `x-unit` | `json_schema_extra` | What a number counts: `seconds`, `minutes`, `hours`, `days`, `weeks`, `usd`, `per hour`; `hour-of-day` for hours of a day, shown in the viewer's 12- or 24-hour clock. |
| `x-expert` | `json_schema_extra` | Listed only in expert mode. |
| `x-hidden` | `json_schema_extra` | Never listed: another control edits it. |
| `x-when` | `json_schema_extra` | Show this row for matching values of a sibling setting, for example `{"key": "tracker", "values": ["beads"]}`. |
| `x-live` | `json_schema_extra` | Saved at once, with no restart: the running server reads it again itself. Without it a change waits with the others for one Restart now. Every setting is listed in [SETTINGS_RESTART](SETTINGS_RESTART.md) with why. |
| `deprecated` | `json_schema_extra` | Never listed. |
| `section_title` | ClassVar on the settings model | The section's heading. |

An `x-when` rule names one other field in the same TOML section. The controlling field must have a scalar schema
(string, number, boolean or null). Its value is compared exactly against the listed JSON scalars. A choice waiting
for a restart counts as soon as it is selected. An invalid rule, such as a path, secret, self-reference or another
conditional controller, leaves the setting visible under its usual rules. Expert mode also shows inactive settings
with configured values or pending changes. Visibility affects Settings and its search. Saving, validation and the CLI
continue to use the same schema and values.

A stored value the list doesn't have (an older version's, a hand-edited file, a plugin that is gone) is always shown
and selected, marked as not offered; nothing is saved until the person picks another. `tests/unit/settings_ux_test.py`
fails for a new word or list-of-words setting until it declares its values, an `enum` or a `format`, or is added to
`FREE_TEXT` with the reason nobody can list its values.

A list of objects (`list[Zone]`) becomes a table: one row per item with a control per property, buttons to move a row
up or down and to remove it, and Add.

## Walking a setting

Ask of each one what someone using it for the first time would say:

- Would I know what to put here without reading the code? If not: a choice, a picker, an example, or better words.
- Is there a value I would always want first? That is the default, shown, and Reset brings it back.
- Do I need to see this at all? If only to debug or for one rare setup: `x-expert`.
- Would a typo break something silently? Then the schema should refuse it, and the error should say what fits.
