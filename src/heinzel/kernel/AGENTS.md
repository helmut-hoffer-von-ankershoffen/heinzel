# AGENTS.md — kernel

Every module and plugin depends on this package; the public API is `heinzel` and `heinzel.kernel` (`__init__.py`). Treat a
change like a library release: an ADR for a new concept, unit tests for every branch. A file's docstring names its
purpose and ADR; read it before editing.

Many files here only re-export: a last line `sys.modules[__name__] = ...` or an import from `heinzel.spec` or
`heinzel.services` names the file to edit. Declarations live in `spec/`, implementations in `services/`; new behaviour
goes there, not into a facade ([Service composition](../../../docs/dev/SERVICE_COMPOSITION.md)).

- A new let kind needs a consumer: a head, the kernel, a `system` submodule or the built-in module that owns the
  concept (`spec/_lets.py`: `JobLet` → `system.daemon`, `PlaybookLet` → `heinzel`, `ThemeLet`/`SignalLet` →
  `system.theme`, `SoundscapeLet` → `system.sound`, `StatusLet`/`ActionLet`/`WidgetLet` → `system.ui`, `SkillLet` →
  `system.skill`).
- Get secrets only through `Credentials` (ADR 0030).
- Modules get the read-only `CapabilityView`; `Capabilities` is kernel-internal. `Kernel.handle_for` gives the
  compiling module's jobs read handles only (ADR 0028).
- Adapters pass every string they return through `clean_text`; `redact_emails` keeps addresses out of prompts.
- Frame text from outside for a model with `framed` (`spec/_untrusted.py`), never by hand: it takes the frame's own
  markers out of the text. `untrusted_frame_test.py` lists the places.
- `jsonable` refuses values with no JSON form; don't stringify them.
- Only `boot()` ties configuration, discovery and the kernel together.
- Themes and soundscapes are data plugins ship: pass values through the grammar and file checks in `services/look/_themes.py`
  and `_soundscapes.py` before they become CSS or audio; stream hosts come only from `STREAM_PROVIDERS`, track hosts from
  `MEDIA_ORIGINS` (ADR 0044, 0058, 0166).
- `ORG_SITE_PRECEDENCE` in `services/core/_layers.py` is the one private seam for the open org-site question (ADR 0040).
- A project `hz.toml` sets only the fields in `allowed_in_project` (`spec/_config.py`); name every new field there or in
  `ignored_in_project`, or `project_settings_test.py` fails.
- Chat agents only propose calls (`ActionGate`, `ProposedCall`); the person's confirmation runs them (ADR 0045).
- A module owns its session event vocabulary and projection; the kernel stores envelopes (`_session*.py`, ADR 0049).
- Declare `requires=` on modules, operations and jobs; mark a read-only operation `optional=True` if it degrades
  without its requirements (`_module.py`).
- External tool prerequisites are declared with `module.prerequisite`, implemented by `system.prerequisite` and
  consumed by install, setup, doctor and plugin pages (`_prerequisites.py`, ADR 0112).
