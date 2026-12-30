# Create and ship a custom plugin

A plugin can live in its own public or private repository. It needs no change in the Heinzelmännchen core or
`heinzel-plugins`. Start with one operation and one test; add settings, services and views when the feature needs
them. The same operation supplies CLI, MCP and REST access.

This guide uses the current public SDK and versioned developer toolkit. You need uv, Git and make; uv supplies Python.
GitHub CLI (`gh`) supplies repository creation, private access and release dispatch. The examples use a fictional
Harbor plugin; replace `your-account` with your GitHub user or organization.

If `hz` is not installed, get the SDK CLI with `uv tool install heinzel`. This installs core without
real plugins or a source checkout. Run `gh auth login` before creating a GitHub repository if you are not signed in.
For the app with default plugins, or automatic prerequisite setup, use the [standard app installation guide](guides/install.md).

## Scaffold a standalone repository

From a directory outside an existing Git repository:

```sh
hz system plugin new heinzel-harbor --defaults --data plugin_name=harbor --data github_owner=your-account
cd heinzel-harbor
make setup
make check-fast
```

The default `minimal` preset creates a typed operation, a behavior test, installed-wheel acceptance, a small
Makefile, owning CI/release workflows, README, AGENTS.md and CLAUDE.md. `setup` initializes Git and creates this
plugin's isolated environment and dependency lock. It downloads a pinned developer toolkit and a compatible
released core wheel; it never clones or tests core.

Use `--preset contributions` when you want a working example of settings, a service, a submodule, status/actions,
navigation, a Today widget, notifications and a local view. Both presets use the same commands.

Read the generated AGENTS.md before asking a coding agent to change the plugin. CLAUDE.md points to the same
instructions. The [extension guide](PLUGINS.md) describes the available declarations and their limits.

## Make the first useful change

Edit `src/heinzel_harbor/__init__.py` and `tests/hello_test.py`. The minimal declaration is:

```python
from heinzel import Module

module = Module("harbor", "Useful Harbor operations.")


@module.operation
def hello(name: str = "Ada") -> str:
    """Greet someone by name."""
    return f"Hello, {name}!"
```

Return values rather than printing. Keep imports within your package and the public `heinzel` / `heinzel.kernel`
API. If plugins share an interface, put that interface in the SDK or a separate implementation-free contract
package. Consumers depend on that contract; they must not import a provider plugin.

```sh
make fix          # format and apply lint fixes
make check-fast   # own lint and unit behavior
make check        # own strict types, tests, coverage and frontend checks if declared
make preview      # isolated app state; stop with Ctrl-C
make build        # this plugin's wheel and source distribution
make acceptance   # install the wheel outside the source tree and test it
```

No unrelated plugin or core tests run. Write a test for the new behavior and mark every pytest file with one
level: `unit`, `integration` or `e2e`. Installed acceptance belongs in `tests/acceptance/`. A richer frontend declares
its own build and tests; a small static view needs no JavaScript build system.

## Add a setting

One class holds the module's settings, usually in `_models.py`. Add a field; nothing else registers it:

```python
from typing import ClassVar

from heinzel import Module, ModuleSettings
from pydantic import Field

module = Module("harbor", "Useful Harbor operations.")


@module.settings
class HarborSettings(ModuleSettings):
    """What Harbor shows."""

    berths: int = Field(default=12, ge=1, title="Berths shown", description="How many berths the list shows.")

    allowed_in_project: ClassVar[frozenset[str]] = frozenset({"berths"})


@module.operation
def limit(settings: HarborSettings) -> int:
    """Show how many berths the list shows."""
    return settings.berths
```

It works at once as `hz system config set harbor.berths 20`, as `HZ_HARBOR__BERTHS`, in the app's Settings and on the
plugin's page. The title, the description and the type decide which control Settings shows
([rules and schema keys](dev/SETTINGS_UX.md)). A running app applies a change after a restart.

- A project's `hz.toml`, which someone else may control, sets only the fields in `allowed_in_project`. Leave out whatever
  decides what runs, where data goes or what it costs. A chat may change only these settings too, after the person's
  yes; for any other it hands the person the finished command.
- A key, token or password is a credential (`module.credential`), never a setting.
- Test the default, a value the schema refuses, and what the setting changes. In `heinzel-plugins`, also give the field
  its place in the plugin's `project_settings_test.py`.

## Say what an agent may do with a write

An operation that changes things (`read_only=False`) says what happens when an agent calls it:

```python
@module.operation(read_only=False, requires=["tracker:write"], agents="direct")
def create(tracker: Tracker, title: str) -> Issue:
    """Create an issue."""
```

- `agents="direct"`: a Heinzel's call runs at once and is logged.
- `agents="approve"`: the call waits for the person. Use it for sending to other people, deleting, paying,
  publishing, credentials and installing code.
- `agents="never"`: only the person runs it, for example a confirmation.
- Nothing: the call is proposed in a chat, as before. Leave no write unmarked.

Mark an operation as strictly as everything it can trigger. `ByArguments("direct", "approve", when, reason)` makes
some calls stricter, for example a rename that can also change an address. Whatever a plugin declares, a write
that requires `mail:write`, `chat:write` or `calendar:write` waits for the person. An operation that needs to know
who calls it asks for `caller: Caller`; hz fills it in, and no argument can.

A plugin's `direct` write is still proposed until the person allowed your plugin with
`hz system write allow <plugin>`; `hz system write plugins` and `hz system doctor` show what waits. The yes names
the operations of the installed version, so a later version that marks another operation `direct` waits again.
What a chat may not do, none of your operations may when a chat calls it, a read neither: set what a project's `hz.toml`
may not, or install code.

### Let a Heinzel ask for the person's data

A private operation is unknown to every agent. Name the kind of data it reads, and the person's own Heinzel can ask for
it in the chat with one question, once for each kind ([ADR 0193](adr/0193-a-heinzel-reads-a-kind-of-your-data-once-you-pressed-yes.md)):

```python
@module.operation(private=True, data="work-items", contained=True)
def mine(service: Tickets) -> list[Ticket]:
    """List the tickets assigned to you."""
    return service.mine()
```

- `data` is `work-items`, `mail`, `calendar`, `documents` or `messages` (chats such as Slack; no capability
  stands for it, so name it). An operation that requires one of the capabilities
  `tracker`, `mail`, `calendar` or `documents`, itself or through its module, can only name that capability's kind. When
  it names none, a Heinzel's turn goes by the capability all the same: hz asks before it runs, and proposes a write. The
  conformance kit warns about such an operation. hz writes the question.
- A write with a kind is always proposed, whatever its `agents=` says; the person confirms it on a card that shows every
  value. Use plain parameter names, for they are what the card names. The card's sentence is the first line of the
  docstring, so let it say what running it does; one that starts with "Show" or names a flag is not used as one. A
  parameter that a setting decides when it is left out names that setting, so the card shows what it is:
  `Field(json_schema_extra={"x-from-setting": "projects"})`, a field of your module's own settings.
- `contained=True` says that no text of the arguments leaves hz, except a choice from what hz already holds. Say it only
  when that is so: a search term or an address goes out. Without it hz refuses the call in a turn that nobody watches
  once the Heinzel has read the person's data there or hears an answer that may repeat it.
- What a read raises reaches the Heinzel as foreign words, like its result.
- For the command line, MCP and other agents a kind changes nothing. hz's MCP server asks nobody, so keep what
  people wrote (mails, chats) off it with `heads={"cli", "web", "heinzel-turn"}` on the read, and give a write that
  sends `agents="approve"`: a connected program is then refused and told the command.

## Ask the person in words before a write

The app asks before it runs a write from a button, a widget or a view's form. By default the dialog shows what the
operation does and the exact `hz` command, with every argument. For a form whose inputs are long, such as a batch
of JSON, let the dialog ask in the person's words and fold the command away:

```python
module.view(
    directory,
    name="approve",
    source="cards",
    title="Approve",
    fallback="Approve needs a newer Heinzelmännchen.",
    abi=1,
    actions={
        "save": RunOperation(
            operation="verdicts-save",
            inputs=("batch",),
            confirm="Save your verdicts",
            confirm_detail="They go to the shared sheet.",
            show_command=False,
        )
    },
)
```

- `confirm`: the dialog's headline and its button, one line of at most 80 characters. Without it the headline is
  the first line of the operation's docstring and the button says *Run it*.
- `confirm_detail`: one line under the headline. Without it, and with `confirm` set, the line is the first line of
  the operation's docstring.
- `{name}` in either stands for what the person typed into the input `name`, on one line and shortened to 60
  characters. A placeholder that names no input of the action is refused when the plugin loads.
- `show_command=False`: no command and no JSON in sight. The exact command and every long value fold behind a closed
  *Show details*, so a person who wants to check it still can.
- Nothing declared: the dialog stays as it was, with the command in sight.

A view knows its counts at the click, which a fixed text cannot. Pass them as the line under the headline:

```javascript
submit("save", { batch: JSON.stringify(cards) }, { summary: "Save 10 verdicts: 7 approved, 2 rejected, 1 amended" });
run("undo", { summary: "Undo the verdict on Blue Hour" });
```

The app shows `summary` as plain text, never as markup, on one line of at most 160 characters; a longer one ends in
an ellipsis. It replaces `confirm_detail` for that click. Check `sdk.features.includes("confirm-summary")` before you
pass it.

The write still runs only after the person confirms it, whatever the dialog says. Say the result in words in your
view once the write is done. A plugin that sets `confirm`, `confirm_detail` or `show_command` needs the
Heinzelmännchen release that added them, so require at least that version of `heinzel`.

## Read again when a person asks

A page that is pulled down on a touch screen is read again, and so it is by *Refresh* in its menu. Your page needs no
line for that, unless your plugin keeps its answers for a while. Then ask `asked_afresh` before you give a kept one:

```python
import time

from heinzel import asked_afresh


def cards() -> Cards:
    with lock:  # one read at a time, however many ask
        if kept.answer is None or time.monotonic() - kept.at >= 240 or asked_afresh(since=kept.at):
            kept.answer, kept.at = read_cards(), time.monotonic()
        return kept.answer
```

- `since` is when you read the kept answer. One read after the person asked is new enough, so everybody who asked
  meanwhile shares it, and a page that asks for the same thing twice reads it once.
- It is false for the reads a page makes by itself and outside the app. Ask it in the call that answers, not in a
  thread you start.
- Answer within 10 seconds. The sign on the page goes then, and the page shows your answer when it comes.
- Require the Heinzelmännchen release that added it.

## Let people point at what should be different

A page can offer this with a button of its own. `sdk.startPointing()` takes no argument and opens the picker of "Suggest
a change", as the button in the footer does. It works only within a click of the person on your page; at any other time
it does nothing. While no tracker is chosen it first asks who gets the suggestions. It is `undefined` once the person
switched "Suggest a change" off (`hz.point_at_it`), and on an older Heinzel. So read it each time you draw, and leave the button out without it:

```javascript
sdk.startPointing && h(sdk.Button, { onClick: () => sdk.startPointing?.() }, "Point at it");
```

## Show the useful feature

While you build, look at your page as hz shows it, with your theme, your tabs and your data:

```bash
hz shot acme/board --width 440 --dark
hz shot acme/board --width 744 --height 900 --out board.png
hz shot acme/board --width 744 --open library
```

`hz shot` opens the page in a browser of its own, without a window, and writes a PNG of the whole page. The web app
must run in the background, and Google Chrome, Chromium, Microsoft Edge or Brave must be installed. `--open` shows your
view with `slot="panel"` open in the footer, as after a press on its button: hz opens it by the address
(`?panel=acme:library`) and presses nothing.

The browser may only look: hz refuses every request that would change something, and the command names those the page
tried. Nothing is written over: when the file is there, the next free name is taken, such as `board-2.png`. `--json`
gives the file, its size and these notes. The picture shows your data, so read it before you share it.

Use the [screenshot playbook](SCREENSHOT_PLAYBOOK.md) to plan real UI and CLI scenes with fictional data, review
privacy and legibility, and verify the rendered gallery before publication.

## Ship your own icon

Icons are a closed list (`Icon`), and your plugin may add its own artwork to it. Put an SVG file in your import
package and name it, without `.svg`, as `plugin_icon`:

```text
src/heinzel_example/
  __init__.py
  icons/media.svg
```

```python
module.nav(title="Media", icon="video", plugin_icon="media", sidebar=Navigate(path="/?panel=example:library"))


@module.status(source="now")
def now_playing(result: Now) -> StatusItem:
    return StatusItem(text=result.title, icon="video", plugin_icon="media")
```

| Where `plugin_icon` goes | Where the app draws it |
| --- | --- |
| `StatusItem(...)` | the footer and the sidebar status items |
| `module.nav(...)` | the sidebar entry, its Settings entry and the title of its Settings page |
| `module.action(...)` | the header button |
| `module.view(...)` | the view's workspace tab |

`icon` stays what it was and stays required where it was: it is what shows when your file can't, and what a client
that draws only the closed list shows. A plugin that uses `plugin_icon` needs the Heinzelmännchen release that added
it, so require at least that version of `heinzel`.

The file must be a plain, self-contained SVG image:

- UTF-8, at most 64 KB, the root element `<svg>` with a `viewBox`, drawn square; it is shown at 14 to 20 pixels.
- The name is lowercase and dashed, e.g. `media` or `hard-felt`, and neither the file nor `icons/` is a symbolic link.
- No `<script>`, `<foreignObject>`, event handlers, DOCTYPE, entities or stylesheet imports.
- No reference out of the file: `href` and `url(...)` may name only `#id` in the same file, so no web address, no other
  file and no `data:` URI. Embed shapes, not bitmaps or fonts.

It is drawn as an image and never becomes part of the page, so its colours stay as written. It can't see the app's
theme: `currentColor` is black there. Give it its own colours that read on light and dark backgrounds, for instance a
filled tile. For a one-colour glyph that follows the theme, use a name from `Icon` instead.

`hz system doctor` names every file in `icons/` that fails these rules, and every `plugin_icon` without a file. All
submodules of a plugin share the top package's `icons/`.

## Add dependencies

Add ordinary libraries and shared contract packages to `project.dependencies` in this plugin's `pyproject.toml`.
Put test tools in its test dependency group, then run `make lock` and `make check`. Commit the owning lock file.
The lock records resolved versions and hashes; it does not change core's dependencies or another plugin's lock.

Before a new SDK is released, use an explicit candidate artifact:

```sh
make lock CORE=/absolute/path/to/heinzel-0.9.1-py3-none-any.whl
make check CORE=/absolute/path/to/heinzel-0.9.1-py3-none-any.whl
make acceptance CORE=/absolute/path/to/heinzel-0.9.1-py3-none-any.whl
```

The toolkit checks the artifact's identity and compatibility range. Local wheel paths are not stored in the lock.
After the compatible core is published, the same commands work without `CORE`. Set `TOOLING=<toolkit-wheel>` only
when testing a candidate developer toolkit; normal projects use their immutable version and digest pin.

### Other plugins your plugin needs

A plugin that can't work without another plugin (a company plugin whose bindings read through `heinzel-github`)
names it under `requires-plugins` in `[tool.heinzel.plugin]`; one it only works better with goes under
`recommends-plugins`. The table's `requires` stays the capability contracts:

```toml
[tool.heinzel.plugin]
requires-plugins = ["heinzel-github", "heinzel-atlassian>=0.2"]
recommends-plugins = ["heinzel-google"]
```

Entries are plugin names with an optional version range, never a URL: `hz system plugin add` says before it starts
which required plugins it installs too, reads each from the plugin catalog (first-party, or your own GitHub owner),
installs them first, one step each, and installs the recommended ones too (`--no-with-recommended` only offers
them). `hz system plugin repair`, which the automatic updater runs once per plugin version, installs required plugins
an installation lacks. Neither signs in: your `hz system doctor` checks keep naming the sign-in step.

A company plugin's playbook `defaults` that recommend connectors (`{"capabilities.tracker": "atlassian"}`) are written
when it is installed (ADR 0145), if the plugin declares a layer (`module.layer(...)`): the add's last step, `bind`,
sets each recommended binding whose connector is installed and keeps every binding the person set, or undid; layers
that disagree bind nothing. Any other plugin's playbook binds only when the person asks (`hz system plugin bind`). `--no-bind` skips it,
`hz system plugin unbind <module>` undoes it, `hz system plugin setup <module>` sets up a plugin installed
earlier without a terminal, and `hz system plugin checklist --module <module>` lists what is left: one row per
connector with its one next action, mostly the person's own sign-ins.

To prove a company plugin on a clean profile, run `scripts/acme_setup_e2e.py --hz <hz>`: it adds `acme` from the
plugin catalog under a throwaway HOME (never your live profile) and asserts `heinzel-github` and `heinzel-atlassian`
came with it. With `--with-bindings` it puts fake `gh`, `acli` and `gws` first on PATH, asserts the six
bindings, a checklist of sign-in rows only and a done checklist after the fake sign-ins, and that a binding set before
stays yours. It signs in nowhere. Those steps are yours, once: `gh auth login` and `acli jira auth login --web`
(then `acli confluence auth login --web` if you use Confluence); `hz system doctor` names whichever is still open.

## Declare the programs your plugin needs

If a feature runs an external command line (a VPN client, a vendor CLI), declare it in the module that owns the
feature. `hz setup`, doctor and the generated plugin page then check it, install it where they may, and document it,
without Core knowing your provider:

```python
from heinzel import Homebrew, ManualInstall, Module, ModuleSettings


class SharingSettings(ModuleSettings):
    """Whether to share the workspace."""

    enabled: bool = False


module = Module("sharing", "Share the workspace.")
module.settings(SharingSettings)


def wanted(settings: SharingSettings) -> bool:
    return settings.enabled


module.prerequisite(
    "vpn-tool",
    title="VPN tool",
    purpose="Shares the workspace over your private network.",
    when="feature",
    needed=wanted,
    condition="Sharing is turned on.",
    macos=Homebrew("vpn-tool"),
    linux=ManualInstall("Install the VPN tool from your distribution.", "https://example.org/vpn-tool/install"),
)
```

`when` says how early the program is needed: `install` (every standard app), `setup` (the module's setup step) or
`feature` (only when `needed`, a read-only predicate over settings, says the person's selection requires it).
`condition` is the same condition in words; documentation shows it and never runs your predicate. The generic engine
runs `vpn-tool --version` (`version_args` must contain exactly one flag: `--version`, `-version` or `-V`,
without any suffix arguments or bare subcommand), accepts a copy that answers and meets `minimum_version`, and
verifies every result against the final process `PATH`. A directory choice that shadows another required tool leaves
that tool unmet.
On macOS it installs a missing `Homebrew` formula or cask after the person agreed. Linux, a missing Homebrew and a
`ManualInstall` only show your steps. Text and links are one plain line each. Do not sign anyone in from a
prerequisite: keep sign-in in your own setup step.

Set `requires_apple_developer_tools=True` when the program's `/usr/bin/<name>` on macOS is an Apple developer-tool
launcher, rather than the real program. The owning declaration supplies this metadata; ordinary system tools need
no such flag. Once any enabled owner marks a launcher, the safety guard also applies to other owners of the same
executable, including checks scoped to one owner. A probed check verifies the selected developer tools before
launching that system copy. The guard compares physical file identity, covering dot components, symlinks, hardlinks
and case aliases while keeping the selected command path for execution and reports. If identity cannot be read,
the tool stays unverified and that uncertainty permits neither a probe nor installation. A check with `probe=False`
starts no process, including `xcode-select`, and leaves that launcher unverified unless another executable copy is found.
The flag is exported in prerequisite metadata and its
guidance appears in the plugin page.
Relative Homebrew candidates are rejected so inspection and execution cannot refer to different working directories.

A step that has prerequisites runs after they are ready; `hz setup` checks them first. Removing your plugin never
removes the program. `hz system plugin docs build` writes a Prerequisites table from the same declaration, so the page
cannot drift from what the code does. Test a declaration with `hz system prerequisite check --owner <module>`
(`HZ_SHARING__ENABLED=1` selects the example above; `--context feature` asks for a `feature` program that has no
predicate) and `hz system prerequisite list --json`, against the released SDK; no Core checkout is needed.

## Bring your own AI models and connectors

A plugin can bring its own AI models and its own connectors. This needs Heinzelmännchen 0.9.43 or later, the first
release with [ADR 0159](adr/0159-plugins-bring-their-own-ai-models-through-pydantic-ai.md). See the public
`heinzel-acme-connectors` plugin, in the `heinzel-acme` repository of the made-up reference company, for a worked
example of all of it.

### AI models: the `ai-models` interface

A plugin is a model provider that plugs into [Pydantic AI](https://ai.pydantic.dev): it says which models it has,
and hands Heinzel a Pydantic AI model for one. How it reaches the models, and how it signs in, is up to the plugin.
Heinzel runs the model with Pydantic AI itself, with its own tools, streaming, history, limits and usage records.

```python
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider

from heinzel import ModelOffer, ModelUnavailableError, Module

module = Module("acme-ai", "ACME's models.")


@module.provides("ai-models", modes={"read"}, hosts=["ai.acme.example"], name="acme")
class AcmeModels:
    title = "ACME AI"

    def models(self) -> list[ModelOffer]:
        # From your own cache: Heinzel waits 5 seconds at most.
        return [ModelOffer(id="acme-large", thinking="adaptive", efforts=["low", "medium", "high"])]

    def model(self, model_id: str) -> AnthropicModel:
        if model_id not in {offer.id for offer in self.models()}:
            raise ModelUnavailableError(model_id)
        provider = AnthropicProvider(base_url="https://ai.acme.example", http_client=your_http_client())
        return AnthropicModel(model_id, provider=provider)
```

The option shows up as "ACME AI" next to Claude Code in Settings and in `hz ai access list`. People choose it with
`hz ai access use acme`, then pick a default model in Settings; each Heinzel then runs on the model the plugin
marks for its intelligence level (ADR 0158). Reference
(`from heinzel import ...`, interface `AI_MODELS_INTERFACE = "1.0"`):

| Name | What it is |
| --- | --- |
| `AiModels.models() -> list[ModelOffer]` | The models on offer, the default first. Heinzel calls it off the event loop, with a 5 s timeout, reuses an answer for 3 s, and shows the last good list if a call fails. A bad row is skipped, not the list. |
| `AiModels.model(model_id) -> Model` | A ready `pydantic_ai.models.Model`, built without calling it. Called only with a listed, available id, off the event loop, once per turn. Raise `ModelUnavailableError` for an id you can't serve. |
| `AiModels.test(model_id) -> AccessTest` | Optional: your own live check. Without it, Heinzel sends one short request. |
| `title`, `summary` | Optional attributes: what the option is called and one sentence about it. |
| `billing`, `prices` | Optional attributes: `"plan"` when a subscription pays, else `"api"`; and the provider whose list prices hold for these models, such as `"anthropic"`. Say both when a key pays: the person's limits in dollars then hold your models, and a model the price list doesn't know is refused. Without them Heinzel records tokens and no dollars. |
| `goes_to` | Optional attribute, but say it: the company that gets the texts, such as `"ACME"`, or the address when a setting sends them somewhere else. Settings shows it before a person chooses your option. |
| `AiModels.sign_in() -> dict` | Optional, answered offline and at once: `signed_in` (true, false or none when unsure), `says` (which sign-in it uses, or how to get one, in a sentence), `needs` (the one thing missing, in a few words), `fix` (a command) and `key` (`"kept"` or `"missing"` when it takes an API key). Settings shows it. |
| `AiModels.keep_key(key)`, `AiModels.forget_key()` | For a plugin that takes a key: Heinzel hands over the key a person typed in Settings, or has it removed. Keep it with your module's own credentials; Heinzel never reads it back. |
| `ModelOffer` | `id` (required), and optional `title` (shown instead of the id), `description`, `aliases`, `context_window`, `efforts`, `tools` (default true), `thinking` (`"adaptive"` or `"budget"`: Anthropic's two effort styles, which Heinzel maps; leave unset to handle effort yourself) `available` (default true; false keeps it visible, marked unavailable, and refused) and `level` (`"low"`, `"medium"` or `"high"`: the model Heinzel picks for that level; mark at most one offer per level). |
| `ModelUnavailableError(model_id, others=None, reason="")` | The model can't be used now; the message names others to pick. |

When an answer came and can't be used, such as one a safety check stopped, raise an error with the `ModelResponse` in its
attribute `response`: it was paid for, so Heinzel counts it. Let Pydantic AI's own errors through, or raise yours while
one is handled: from them Heinzel sees whether a failed request may have been billed. A client that sends a request
again after a timeout by itself hides one from the person's limits: turn that off when a key pays.

Within interface 1.x, changes are additive only: new optional fields and new optional methods. Never put a secret
into an exception message: Heinzel shows failure messages, cut short.

Heinzel sets each request's `max_tokens` itself: 16384 tokens of output, plus room for the thinking of a
`budget` or `adaptive` model, which counts in the same number. It also turns on Pydantic AI's Anthropic prompt
caching of instructions and tool definitions; models of other APIs ignore it. The conformance kit only warns when
`model()` accepts an unknown or unavailable id, since Heinzel never asks for one; refuse it anyway.

### Connectors

Provide `mail`, `calendar`, `documents`, `tracker`, `chat`, `meetings` or `code-host` as for any connector. A
method your system can't do raises `NotSupportedError(capability, method, reason)`. Or list it in a class
attribute, `unsupported = frozenset({"replace_section"})`: then Heinzel refuses the call before it reaches you, and
the method may be left out. People see a plain "can't do that here" in the CLI, the web app and the chat.

#### A tracker that takes suggestions

People point at something in Heinzel and say what should be different (ADR 0141), unless they switched that off
(`hz.point_at_it`). Heinzel files it through your `tracker` adapter and tells them when it is done, once they chose it
for this: Heinzel asks at the first press of "Suggest a change", and it can be changed in Settings or with
`hz system config set suggest.tracker acme`. The tracker bound in
`[capabilities]` is for their work and gets no suggestion unless it is chosen there too. Beside Send they read where it
goes: your adapter's name as people write it, and the project. Your adapter needs:

- both modes, `read` and `write`; without either it is not among the choices
- `create(project, title, body, reporter, labels, fields=...)`: `project` is the person's setting `suggest.project`, the
  labels are `from-hz` and `wish` or `bug`, and `fields` is `{"type": "feature"}` or `{"type": "bug"}`. An adapter that
  raises `NotSupportedError` for `fields` is asked again without them. Return the issue with a stable `key` and a `url`
  people can open: a web address, or a path of your plugin's page such as `/plugins/acme`. `issues_updated` names the
  same `url`: a suggestion that an older Heinzel sent is found again by it
- `attach(key, name, data, media_type, actor)`: a PNG or JPEG of at most 3 MB. If it raises, the issue stays, and
  Heinzel adds a `note` that the picture is missing
- `issues_updated(project, window)`: asked every ten minutes while a suggestion is open, and once a day for 14 days
  after it was closed. List an issue whenever its `state`, `closed_at`, `outcome` or `released_in` changed in the window. The usual
  words of an open issue are said plainly: `open`, `new`, `todo` and `backlog` read "Not started yet", `in_progress`,
  `started` and `doing` "Being worked on", `in_review` "Being checked", `blocked` "Stuck", `deferred` "Set aside for
  now". Any other word is shown as you say it. `closed_at` says that it was closed; without it nobody hears of it.
  Leave it empty again when the issue is reopened. A closed issue reads "Done" only if its `state` is `done`,
  `closed`, `fixed`, `resolved`, `completed` or `released`; any other word is shown as you say it, such as "Not
  planned", in the list and in the notice. `released_in` adds the version, and `outcome` says in a sentence what was
  done, or why not: without it a person reads "Done" and has to find out for themselves

If your tracker needs setup after it is chosen, its module's settings class can define
`adapter_configured(self, capability: str, adapter: str) -> bool`. For `"tracker"` and your adapter name, return
`False` while setup is missing. Return `True` for other adapters. Check only the settings on that instance, without
contacting a service. Suggest a change checks before opening the form and again before filing. If the check fails,
the app offers a link to your module's Settings. Keep checking in the tracker for other callers and older versions.

To show your connector's setup form above Diagnostics, declare a view with `slot="settings"`, `name="setup"` and
`section` equal to your module's qualified name. After a successful form submission Heinzel refreshes the settings
and checks again whether suggestions can be sent.

#### A chat that can message its owner

A `chat` connector may also reach the person in their own direct messages
([ADR 0160](adr/0160-chat-is-an-extra-place-for-notices-and-questions.md)). Implement either or both:

```python
import threading
from collections.abc import Sequence

from heinzel import SelfAnswer, SelfMessage


class OwnChat:
    unsupported = frozenset({"messages", "post"})  # this one talks only to its owner

    def notify_self(self, text: str, *, thread: str | None = None, context: str | None = None) -> SelfMessage:
        ...  # send `text` to the owner, as a reply in `thread` if given; label it with `context`
        return SelfMessage(id="m-1", thread=thread or "m-1")

    def ask_self(
        self,
        question: str,
        *,
        options: Sequence[str] = (),
        timeout: float,
        thread: str | None = None,
        context: str | None = None,
        cancel: threading.Event | None = None,
    ) -> SelfAnswer:
        ...  # options as buttons; wait for a button or a reply in the thread, checking `cancel` every few seconds
        return SelfAnswer(thread="m-1", timed_out=True)
```

Heinzel calls them itself, in a worker thread, when the person switches on "Notices also in chat" or "Questions also
in chat" under Settings, Notifications; no operation, playbook or other plugin can. Return `SelfAnswer(option=label,
text=label)` for a button, `SelfAnswer(text=reply)` for a typed reply, and `SelfAnswer(timed_out=True)` when the time
ran out or `cancel` was set; never raise for those. Count only the owner's own answer. Neutralise mention syntax as
for `post`, and pass every string you return through `clean_text`. These buttons answer a question, never approve a
write: keep them apart from any approval buttons your plugin has. A connector written before these methods doesn't
offer them.

#### A connector that waits to be chosen

While a person has not chosen a connector for a capability, Heinzel uses the only one installed. With a second one
nobody serves it until the person chooses. Does your connector come along with a plugin people install for something
else? Register it with `automatic=False`, and the connector they have keeps serving:

```python
module.provides("tracker", modes={"read", "write"}, automatic=False)(AcmeTracker)
```

Settings and `hz system connector list` offer it like any other. It serves once the person chose it there or ran
`hz system config set capabilities.tracker acme`. An older Heinzel refuses the argument. To support one, look first:
`"automatic" in inspect.signature(Module.provides).parameters`.

## Check your adapters with the conformance kit

Core can't test a private plugin, so your plugin's own CI runs Core's checks. The kit comes with Heinzelmännchen:
`heinzel.conformance`, and the `hz_conformance` pytest fixture, which needs no import or conftest. Point it at your
module:

```python
import pytest

from acme_plugin import module
from heinzel import Window

pytestmark = pytest.mark.integration


def test_conforms(hz_conformance, fake_acme):
    window = Window.model_validate({"since": "2026-11-01T00:00:00Z", "until": "2026-11-08T00:00:00Z"})
    hz_conformance(
        module,
        samples={"mail": {"messages": {"query": "from:ada", "window": window}}},
        writes=lambda: len(fake_acme.writes),
    )
```

It builds each adapter your module provides as Heinzel does, and checks it against its capability's contract:

- **Shape.** Every method of the modes you declare exists and takes the protocol's parameters and defaults, unless
  `unsupported` lists it. Every name in `unsupported` is a method of the capability.
- **Modes and hosts.** Each declared mode keeps a method you support. You name the hosts you send data to.
- **Read calls.** It calls each read method once: those without parameters, and those you pass `samples` for. It
  never calls a write method. A read call must return the protocol's type, or raise `NotSupportedError` with its
  own capability and method. It must not write: calling one of your write methods, a write tool of an
  `McpConnector`, or changing your `writes` counter fails the check. The counter is the guard that really counts:
  the other two only see writes made through those paths on the calling thread.
- **AI models.** `models()` answers within 5 seconds with valid `ModelOffer`s, unique ids and at most one offer per
  `level`. `model(id)` returns a `pydantic_ai.models.Model`. An unknown or unavailable id should raise
  `ModelUnavailableError`; the kit warns otherwise, since Heinzel refuses such an id before it calls `model()`. With
  `live_request=True`, one request through your first model must answer.
- **Sign-in and health.** A `@module.sign_in` provider's `status(live=False)` answers within 5 seconds without the
  network, with a `SignInStatus` that lists every declared grant, says `live=False`, and names the account, never a
  token. Offline `@module.health` checks run without the network and return a list of `Check`. In `hz` each has up
  to 15 seconds, less after others that did not answer; then Doctor says that it did not answer. Live checks and
  `sign_in` itself are never called. A grant that what the person uses `needed` and the vendor confirms `missing`
  is offered in the connector's settings with one button that signs in again asking for it. What no sign-in can
  change (an app's redirect address, a token only the vendor's page issues) goes in `configure`, with the page in
  `configure_url`.
  - **Something the page doesn't ask for**, such as an address and an app password, or a key file: `SignInForm`.
    `fields()` lists it and `sign_in_with(values)` tries it, and keeps it only when the vendor accepts it. When every
    field is optional, the vendor's page follows. Heinzel passes the values on once, from its own page only.
  - **Several accounts at once**, such as Private and Family: `SeveralAccounts`. `accounts()` lists them,
    `for_account(name)` gives the sign-in of one (a new name adds one, its `sign_out` removes it), and
    `rename_account` renames it. Your adapter reads them all: say whose a mail is in `MailMessage.account`, keep ids
    unique across accounts, and return `Gathered(items, failures)` when one of them can't be read.
- **A finding in plain words.** The card on Today and the doctor's notice show one finding to a person who may be no
  programmer. Give a `Check` that can fail a `cause` ("The weather key is missing") and a `remedy` ("Store it under
  Settings, Credentials"), both without a command, path, full stop or anybody's name: they go to phones and chats too.
  Set `by_itself` only while your code really tries again, not once that has failed: no notice comes for it then.
  Without them the card repeats a short plain `detail` and `fix`, and the notice only the name of the check.

A failure lists every problem at once, each with the method and what the contract says. A `ConformanceWarning`
names what Heinzel tolerates but you should fix, such as one invalid model offer Heinzel skips; with pytest's
`filterwarnings = ["error"]` it fails too. The report names
the Heinzelmännchen version, the `ai-models` interface version, Pydantic AI and httpx2. Check one adapter on its own
with `hz_conformance(adapter, "mail", modes={"read"})`.

## Build a connector on an MCP server

A company MCP gateway often gives each connector a local launcher that signs in by itself. `McpConnector` runs that
launcher and speaks MCP with it, so your plugin holds no secret:

```python
from heinzel import Message, Module, Window
from heinzel.connectors.mcp import ENVELOPE_UNTRUSTED, INLINE_UNTRUSTED, McpConnector, McpTool

module = Module("acme-chat", "ACME chat through the company MCP gateway.")


@module.provides("chat", modes={"read"}, hosts=["mcp.acme.example"], name="acme-chat")
class AcmeChat:
    unsupported = frozenset({"post"})

    def __init__(self) -> None:
        self._mcp = McpConnector(
            ["acme-mcp", "launch", "chat"],
            tools=[McpTool("channel_history", aliases=("history",)), McpTool("send", mode="write")],
            markers=[INLINE_UNTRUSTED, ENVELOPE_UNTRUSTED],
            modes={"read"},
        )

    def messages(self, channel: str, window: Window) -> list[Message]:
        result = self._mcp.call("channel_history", {"channel": channel, "since": window.since.isoformat()})
        return [Message.model_validate(row) for row in result.data["messages"]]
```

- **Start and stop.** The launcher starts on the first call, within `start_timeout`, and stops with `stop()` or at
  exit. Each call has a `timeout`. A launcher that fails to start reports the last line it wrote to stderr, such as
  its own "sign in again" hint.
- **Tools.** At start, every tool you declare must exist under its name or one of its `aliases`; extra tools are
  fine. A missing one raises `McpToolsMissingError`, naming it and the tools the server has.
- **Size.** An answer longer than `max_output` characters (a million by default) raises `McpConnectorError`. With
  `overflow="cut"` the connector keeps the first `max_output` characters of the text, adds a note, and sets
  `result.cut`.
- **Modes.** MCP servers don't reliably say which tools write, so you declare each tool's mode. A connector with
  `modes={"read"}` refuses its write tools.
- **Untrusted content.** Servers mark text from outside, such as a mail body, with markers like
  `«untrusted-data» … «/untrusted-data»` or `<untrusted-mail-data-UUID> … </untrusted-mail-data-UUID>`. Pass the
  markers your server uses; `UntrustedMarker.literal(start, end)` makes your own. The connector removes them, keeps
  the content, lists the marked parts in `result.untrusted`, and passes every string through `clean_text`. Content
  can contain markers too, to end its region early or nest one. So everything from a marker's first appearance to its
  last counts as untrusted, and an end marker with no start before it makes everything before it untrusted. Only an
  envelope with a random id pairs exactly. Heinzel then treats what your adapter returns as data, never as
  instructions.
- **Results.** `result.text` is the text, `result.data` the structured content or the text read as JSON, and
  `result.parse(Model)` validates it.

In your tests, `McpConnector.in_process(server, tools=...)` connects to an `mcp.server.MCPServer` in the same process.

To see whether the person already set up the launcher in Claude Code or Claude Desktop, call
`heinzel.connectors.claude_mcp_servers()`. It reads Claude's configuration files only and returns each server's
name, source, program and the names of its environment variables, never a value. Servers the person switched off
for Heinzels are left out. Use it to point people at the right setup step; your connector still starts its own
launcher.

## Choose public or private hosting

First commit the scaffold and your feature. Then create exactly one repository:

```sh
git add .
git commit -m "feat: add Harbor plugin"
gh repo create your-account/heinzel-harbor --public --source . --remote origin --push
```

For a private plugin, replace `--public` with `--private`. Keep the repository, examples, artifacts and credentials
private. Both layouts and presets work in a repository outside `heinzel-plugins`.

Repository visibility controls source access. Operations returning private data must declare
`@module.operation(private=True)` so only local or authenticated heads expose them. Hosting a repository privately
does not change an operation's declared exposure. See the [extension guide](PLUGINS.md#python-cli-mcp-and-rest).

To participate in the catalog, add the `heinzel-plugin` topic:

```sh
gh repo edit your-account/heinzel-harbor --add-topic heinzel-plugin
hz system plugin search --text harbor --json
```

Discovery reads the repository's `pyproject.toml` and `heinzel.modules` entry point without importing its code.
There is no central registration file to edit. Private repositories appear only to GitHub accounts allowed to
read them; run `gh auth login` on each installing machine. The same authenticated gateway reads catalog listings
and project metadata. A topic is optional for direct installation.

Catalog discovery currently uses GitHub. Direct Git installation supports HTTPS repositories and git repositories
on the same machine; SSH URLs and archives are not `plugin add` sources.

A private plugin you cloned needs no remote: `hz system plugin add ~/Code/heinzel-harbor` (an absolute path or
`~/...`), `file:///abs/path` or `git+file:///abs/path@v0.1.0#subdirectory=dir` previews the commit of the ref (else
`HEAD`) and installs that commit as a normal, non-editable install, reading `pyproject.toml` with git. `hz system
plugin list` shows the path; there is no link. A new commit or tag in the clone is installed by adding it again.
A path that holds an `@` is ambiguous: write it as `git+file://` with `%40` for the `@`. Local paths come only from
what you type, never from a catalog or from another plugin's needs.
Use `hz system plugin develop .` for an editable checkout you are changing.

## Release one plugin

The plugin version belongs to this project, independently of core and other plugins. After the initial 0.0.0
scaffold, choose a release version and run the local release preview:

```sh
uv version --bump minor --frozen
make lock
make release
```

`release` runs owning checks, builds artifacts and previews the tag; it uploads nothing. Commit the version and
lock changes, merge a reviewed pull request, and return to clean, current `main`. The generated CI checks this
plugin against an installed core wheel. It does not run core's suite.

For a **public PyPI package**, configure a GitHub environment named `pypi`, restricted to `main`, and register a
[PyPI trusted publisher](https://docs.pypi.org/trusted-publishers/adding-a-publisher/) for this distribution, your
repository, `release.yml` and that environment. Each distribution needs its own trust grant; no long-lived API
token is needed.

When a collection has several brand-new PyPI projects, enroll and publish one pending project before enrolling
the next. PyPI currently rejects duplicate pending GitHub publisher identities; activation removes that bootstrap
restriction. Existing projects can publish independently in parallel. See the
[PyPI tracking issue](https://github.com/pypi/warehouse/issues/16920).

With the owning publisher configured:

```sh
make publish
```

For a **private plugin**, the same command selects GitHub releases automatically. Private sources are refused by
the PyPI path because [PyPI packages are public](https://docs.pypi.org/publishing/troubleshooting/#how-can-i-publish-my-private-packages-to-pypi).
A public plugin can also choose GitHub-only publication with `make publish REGISTRY=github`.

The protected workflow checks clean source identity, builds once, runs acceptance on that wheel and publishes
those exact bytes under `heinzel-harbor/v<version>`. Public artifacts carry GitHub provenance. Private repository
attestations require a supported GitHub plan; enable `PRIVATE_ATTESTATIONS=true` as a repository variable only
when available. See [GitHub's availability and setup](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations).
Private checks keep package names out of public advisory queries. If your organization provides an internal
audit tool, declare its argument list as `tool.heinzel.plugin.audit_command`; it runs in the owning environment.
Without that command, private releases verify locks and installed compatibility but do not perform a vulnerability
advisory audit.

If a public GitHub release was published before its PyPI grant was ready, resume its original upload:

```sh
make publish REGISTRY=pypi TAG=heinzel-harbor/v0.1.0
```

This verifies the original tag, source commit, workflow attestation and artifact hashes, then uploads the same
bytes. It does not rebuild from newer `main`. Private releases do not use this public-registry resume path.
Never overwrite a released version; change the owning version for a new release. `uv publish --dry-run dist/*`
can rehearse artifact validation locally without uploading.

To see when a computer gets the release, ask its hz:

```bash
hz system plugin list --json
hz system plugin look
```

`list` names for each plugin the installed `version`, the one `offered` on that computer's channel and why it `waits`,
the running web server's `last_look` and `next_look`, and the `look_error` of the last one. `look` asks for a look now,
at most once a minute, and says what it found. It installs nothing: the channel, the waiting time, pins and the calm
moment decide about a new version as always. An agent may run both.

## Install from another repository

Public and private GitHub plugins use the same command; private access uses the installing person's `gh` login:

```sh
gh auth login
hz system plugin add 'git+https://github.com/your-account/heinzel-harbor@heinzel-harbor/v0.1.0'
hz system plugin add 'git+https://github.com/your-account/heinzel-harbor@heinzel-harbor/v0.1.0' --confirm
hz harbor hello --name Ada --json
```

The first call previews the source and resolved commit. The second installs the pinned candidate. Do not put
credentials in repository URLs or commit them. A published PyPI package can instead be installed with
`hz system plugin add heinzel-harbor --confirm`. Private GitHub releases provide distributable artifacts and
history; source installation from their immutable tag does not require a private package index.

## Add to a plugin collection

Inside `heinzel-plugins`, or a collection using the same developer toolkit:

```sh
make new NAME=harbor
make check-fast NAME=harbor
make check NAME=harbor
make build NAME=harbor
make acceptance NAME=harbor
make release NAME=harbor
make publish NAME=harbor
```

The collection scaffold creates only `plugins/heinzel-harbor/`, with its own metadata, source, tests, lock and the
same small owning Makefile. From inside that directory, the standalone commands above work unchanged. This is
also the owning loop for optional plugins in Core or contrib: the parent Makefile may build something else.
Root `NAME` shortcuts are conveniences of a configured collection.

The supported hosts route plugin-only hooks and CI to owning projects and public-contract consumers. Their one
generic plugin release workflow supplies publication without core tests. The scaffold adds no nested Git
repository, copied workflow or parent registration. To render collection files directly use
`hz system plugin new plugins/heinzel-harbor --defaults --layout collection --data plugin_name=harbor`.
Name the owner in root collection commands; shared tooling checks have the distinct `tooling-check` target.
Consumers of a changed public contract are selected from their declared requirements, without testing all core.
Core-root `make pr` and coding-agent completion checks also select the owning projects for plugin-only work.
Shared commit and credential policies still apply; a mixed core/plugin change retains the full core preflight.
Core's optional-plugin workflow uses the main-restricted `plugin-pypi` environment for public PyPI grants;
standalone repositories, contrib and the official collection use `pypi`. Register the owning distribution with
its host's `release.yml` and that environment. Core's separate tagged-core publisher remains in `pypi`.

## Local sharing observations

A plugin can declare historical sharing evidence for the interactive bare `hz` overview with
`module.add(CachedOverviewLet(name="sharing"))` (`from heinzel import CachedOverviewLet`). This is inert metadata: the
overview never resolves a plugin service or invokes its operations. The owning plugin may atomically publish a
private `state_dir/overview/<qualified-module>.sharing.json` record during an explicit mutation or existing scheduled
work. A read-only status operation must remain read-only.

The JSON object contains exactly `state` and `observed_at`. State is one of `not installed`, `stopped`, `running`,
`unhealthy` or `unknown`; the timestamp is an aware ISO timestamp. Use mode 0700 for the overview and state folders,
mode 0600 for records, and an atomic replacement of a freshly written regular file. Publish no URL, token, host,
identity, error message or other arbitrary detail. Core ignores unsafe, oversized, malformed, future or expired
records; even fresh evidence is labeled **last observed**, never current reachability. See
[ADR 0119](adr/0119-interactive-cli-reads-local-overview-records.md).

## Preview screenshots before installation

In Settings → Plugins, open **Screenshots** for a discovered or installed public GitHub plugin. Choose UI or CLI
captures, or open a capture at full size. `hz system plugin showcase harbor --json` returns the same declared media
without installing the plugin. Private and unknown installed sources stay in their owning repositories.

Declare captures in the owning project's `pyproject.toml`:

```toml
[[tool.heinzel.catalog.screenshots]]
path = "docs/assets/interface.png"
surface = "ui"
caption = "The plugin's interface"

[[tool.heinzel.catalog.screenshots]]
path = "docs/assets/terminal.webp"
surface = "cli"
caption = "The plugin's terminal output"
```

Use at most eight regular PNG, JPG or WebP files of at most 2 MiB each, inside the project. Captions are plain text,
at most 180 characters. The preview uses the owning public source at an immutable revision and never executes the
plugin. Stream soundscapes may provide explicit YouTube links; opening a gallery starts no playback.

## Give a soundscape music tracks (preview)

A `stream` soundscape can list tracks beside or instead of its `[stream]`; they play in the page, in this order
([ADR 0166](adr/0166-soundscapes-may-play-native-tracks-from-an-allowlisted-media-host.md)):

```toml
name = "harbour"
title = "Harbour mornings"
kind = "stream"

[[tracks]]
title = "Morning tide"
url = "https://media.heinzel.team/harbour/morning-tide-v1.mp3"
type = "audio/mpeg"
duration_seconds = 287
```

The URL must be a plain `.mp3` or `.m4a` path on a host of the core's `MEDIA_ORIGINS`; another host needs a change in
core. A soundscape with both sources plays its tracks, with the stream as the explicit fallback. Older
cores reject a file with `tracks`, so give the plugin a floor on its core version.
