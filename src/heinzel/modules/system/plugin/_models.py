"""Models of the plugin module."""

from datetime import datetime
from typing import Annotated, ClassVar, Literal

from pydantic import AliasChoices, ConfigDict, Field, SecretStr, StringConstraints
from pydantic_settings import SettingsConfigDict

from heinzel import ModuleSettings
from heinzel.kernel import HeadRefresh
from heinzel.spec._model import BaseModel

Source = Literal["pypi", "git", "path", "unknown"]
"""Where a plugin's code comes from: a package index (PyPI), a git repository, a directory on this machine, or
nothing recorded."""
Action = Literal["add", "develop", "remove", "enable", "disable"]
PluginKind = Literal["connector", "theme", "capability", "playbook"]
"""What a plugin is (`PluginInfo.kinds`); a plugin can be several."""


def plugin_kinds(*, capabilities: bool, themes: bool, features: bool, playbooks: bool) -> list[PluginKind]:
    """What a plugin is, in the order `PluginInfo.kinds` documents: connector, theme, capability, playbook."""
    flags: dict[PluginKind, bool] = {
        "connector": capabilities,
        "theme": themes,
        "capability": features,
        "playbook": playbooks,
    }
    return [kind for kind, has in flags.items() if has]


class PluginSettings(ModuleSettings):
    """Settings of the plugin module: the `[system.plugin]` table or `HZ_SYSTEM_PLUGIN__*` variables."""

    # The aliases are environment variable names; the field name still works in the TOML table and in code.
    model_config = SettingsConfigDict(populate_by_name=True)
    section_title: ClassVar[str | None] = "Plugins"  # the heading in Settings

    ignored_in_project: ClassVar[frozenset[str]] = frozenset(
        {"catalog_feed", "catalog_sources", "change_stall_minutes", "github_token"}
    )
    catalog_sources: list[Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")]] = Field(
        default=[
            "helmut-hoffer-von-ankershoffen/heinzel-plugins",
            "helmut-hoffer-von-ankershoffen/heinzel",
        ],
        title="Plugin catalogs",
        description="GitHub repositories scanned for plugin projects, in addition to topic discovery.",
        max_length=16,
    )

    catalog_feed: str = Field(
        default="https://heinzel.team/catalog.json",
        pattern=r"^(https://[^\s]+)?$",
        title="Published plugin catalog",
        description="The static catalog of first-party plugins, read before GitHub so that Discover and "
        "screenshot previews need no GitHub API request. HTTPS on heinzel.team or raw.githubusercontent.com only; "
        "no credentials or redirects. Empty turns it off.",
        json_schema_extra={"x-expert": True},
    )

    change_stall_minutes: int = Field(
        default=30,
        ge=5,
        le=24 * 60,
        title="Stalled plugin change limit",
        description="How long a plugin add, update, repair or restore may stall before it is stopped and rolled back, "
        "so a hung one never holds later changes and automatic updates off. In the web server and the daemon it is "
        "the change's total time.",
        json_schema_extra={"x-unit": "minutes", "x-expert": True},
    )

    github_token: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("HZ_SYSTEM_PLUGIN__GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"),
        title="GitHub token",
        description="A GitHub token for searching plugins and reading a repository before adding "
        "a plugin from it, when the GitHub CLI isn't installed; both work without one "
        "at a lower rate limit. Also read from GH_TOKEN or GITHUB_TOKEN, and used with "
        "GitHub only.",
        json_schema_extra={"x-expert": True},
    )


class PluginLayer(BaseModel):
    """A layer a plugin's module declares."""

    module: str = Field(description="The layer's module name, e.g. `acme-payments`.")
    parent: str | None = Field(description="The layer above it; none for the root (the company).")
    site: str | None = Field(description="The site layer it names, if any.")
    label: Literal["company", "org", "site", "team"] | None = Field(
        default=None,
        description="Where it sits in its tree, derived from its position; none while the layer is left out of the "
        "tree (a missing parent, a cycle).",
    )


class PluginInfo(BaseModel):
    """An installed plugin, where it came from, and what it brings."""

    distribution: str = Field(description="Distribution name, e.g. heinzel-clock.")
    version: str = Field(
        description="Installed version, from the distribution's metadata as installed now; `0.0.0` only when the "
        "plugin says so itself (one not released yet)."
    )
    modules: list[str] = Field(description="Qualified names of the modules the plugin provides, enabled or not.")
    name: str = Field(description="The name without `heinzel-`: its command group (`hz <name>`).")
    summary: str = Field(default="", description="What the plugin does, in its authors' words (its metadata).")
    source_kind: Literal["pypi", "git", "path"] | None = Field(
        default=None, description="Where it was installed from: PyPI, a git repository, a directory; none if unknown."
    )
    source_url: str | None = Field(
        default=None,
        description="Where a browser shows its source, from its `direct_url.json` (PEP 610): the git repository, on "
        "GitHub at `/tree/<commit>` (and `/<subdirectory>` for a plugin in one; an ssh remote becomes its https "
        "page), or for PyPI its repository or PyPI page; https only, never with credentials; none for a directory "
        "or when unknown.",
    )
    source_path: str | None = Field(
        default=None,
        description="The repository directory on this machine, for a plugin installed from a local git repository "
        "(`hz system plugin add /path/to/repository`); none otherwise. It is no link: a browser can't open it.",
    )
    revision: str | None = Field(default=None, description="The git commit installed, for a git source.")
    installed_from: str | None = Field(
        default=None,
        description="What it was installed from, unless from an index: a local path or a repository URL, with "
        "`#subdirectory=` and the short git commit.",
    )
    homepage: str | None = Field(default=None, description="Its source repository, from its metadata.")
    first_party: bool = Field(
        default=False, description="Whether its recorded origin is an official maintainer repository."
    )
    private_repository: bool | None = Field(
        default=None,
        description="Whether the GitHub repository is private, when its visibility was checked before installation.",
    )
    enabled: bool = Field(
        default=True, description="Whether its modules are loaded; `hz system plugin disable` switches it off."
    )
    error: str | None = Field(default=None, description="Why it failed to load, if it did.")
    layers: list[PluginLayer] = Field(default_factory=list[PluginLayer], description="Layers its modules declare.")
    capabilities: list[str] = Field(
        default_factory=list, description="Adapters it brings, as `<adapter>:<capability>`, e.g. `github:tracker`."
    )
    playbooks: list[str] = Field(
        default_factory=list, description="Modules that bring a playbook; empty while it is disabled."
    )
    themes: list[str] = Field(
        default_factory=list,
        description="Names of the themes its modules offer for the web app (`module.theme`), sorted; "
        "`hz system theme use <name>` picks one.",
    )
    kinds: list[PluginKind] = Field(
        default_factory=list[PluginKind],
        description="What the plugin is, any of four, always in this order: `connector` when it brings adapters "
        "(`capabilities` isn't empty); `theme` when it offers themes; `capability` when it has an operation of its "
        "own besides the `info` every plugin from the template gets (e.g. `hz clock`); `playbook` when it ships one. "
        "In the web app `Capability` means such a feature of its own, while `capabilities` above names "
        "the integration interfaces (tracker, calendar, ...) a connector implements.",
    )
    offered: str | None = Field(
        default=None,
        description="The newest version the updater found for it on this channel (`hz system channel`), when that is "
        "newer than `version`; none when it found nothing newer.",
    )
    waits: str | None = Field(
        default=None,
        description="Why the offered version is not installed yet, or why hz does not look for one; none when it "
        "installs in a moment.",
    )
    last_look: datetime | None = Field(
        default=None, description="When the running web server last looked for plugin releases; none before the first."
    )
    next_look: datetime | None = Field(
        default=None, description="When it looks next; `hz system plugin look` asks for a look now."
    )
    look_error: str | None = Field(
        default=None, description="Why its last look for plugin releases failed; none when it went well."
    )
    no_look: str | None = Field(
        default=None,
        description="Why no next look is known: automatic updates are off, or no running web server answered.",
    )


class AvailablePlugin(BaseModel):
    """A plugin one can install with `hz system plugin add`."""

    name: str = Field(description="Distribution name, `heinzel-<name>` by convention.")
    short_name: str = Field(
        description="The name without `heinzel-`: its command group (`hz <short_name>`); for first-party plugins "
        "also what `hz system plugin add` takes."
    )
    description: str = Field(description="What the plugin does, in its authors' words.")
    source: Literal["first-party", "contrib", "github"] = Field(
        description="Its catalog route: `first-party` (core and named reference plugins), `contrib` (a configured "
        "community catalog) or `github` (a repository with the topic heinzel-plugin)."
    )
    community: bool = Field(description="Whether it is a community plugin, not maintained with Heinzelmännchen.")
    install_spec: str = Field(description="What to pass to `hz system plugin add` to install it.")
    url: str = Field(description="Where to read about it.")
    repository_url: str | None = Field(
        description="The repository `install_spec` installs from, as a browser opens it (`/tree/<ref>/<dir>` for a "
        "subdirectory); none when it names no https repository."
    )
    private_repository: bool | None = Field(
        default=None, description="Whether the catalog repository is private; none when visibility was not reported."
    )
    stars: int | None = Field(description="GitHub stars; none for first-party plugins.")
    installed: bool = Field(description="Whether a plugin of this name is installed.")


class PluginScreenshot(BaseModel):
    """An owning public project's immutable raster screenshot."""

    url: str = Field(description="A checked immutable public GitHub raster asset URL.")
    surface: Literal["ui", "cli"] = Field(description="Whether the image shows the interface or command line.")
    caption: str = Field(max_length=180, description="The owner's description of the actual capture.")


class PluginSoundscape(BaseModel):
    """A public plugin's declared YouTube soundscape."""

    title: str = Field(max_length=100, description="The soundscape's declared title.")
    url: str = Field(description="A YouTube watch link constructed from a checked video identity.")


class PluginShowcase(BaseModel):
    """Media preview of one public source, read without installing its implementation."""

    title: str = Field(description="The owning project's display title.")
    revision: str | None = Field(default=None, description="The immutable public source revision, when available.")
    screenshots: list[PluginScreenshot] = Field(
        default_factory=list[PluginScreenshot], description="UI and CLI previews before installation."
    )
    soundscapes: list[PluginSoundscape] = Field(
        default_factory=list[PluginSoundscape], description="Explicit links; nothing plays automatically."
    )
    notice: str = Field(default="", description="Why previews are unavailable or how to interpret declared media.")


class PluginSearch(BaseModel):
    """Plugins one can install, and what kept the search from being complete."""

    plugins: list[AvailablePlugin] = Field(description="First-party plugins first, then community plugins by stars.")
    warnings: list[str] = Field(description="Sources that could not be searched, e.g. GitHub while offline.")


NeedState = Literal["install", "update", "present", "offered", "installed", "updated", "failed", "not-reached"]
"""How a plugin another needs stands: before the add (install, update, present; offered for a recommendation), and
after it (installed, updated, present, failed, or not reached because an earlier one failed)."""


class PluginNeed(BaseModel):
    """A plugin another plugin requires or recommends (`[tool.heinzel.plugin]`), and what the add does about it."""

    distribution: str = Field(description="The plugin needed, e.g. `heinzel-github`.")
    requirement: str = Field(description="What is needed, as declared: the plugin and an optional version range.")
    required: bool = Field(
        description="Whether it is required (installed first) or only recommended: installed too unless the add is "
        "asked not to (`with_recommended`), then offered."
    )
    needed_by: str = Field(description="The plugin that requires or recommends it.")
    state: NeedState = Field(description="What the add does or did about it.")
    installed_version: str | None = Field(default=None, description="The version installed before the add, if any.")
    version: str | None = Field(default=None, description="The version the add installs or installed, when known.")
    install: str = Field(description="What `hz system plugin add` takes for it, e.g. `github`.")
    candidate: "PluginCandidate | None" = Field(
        default=None, description="For a plugin the add installs or updates: exactly what, read from the same catalog."
    )
    detail: str = Field(default="", description="What went wrong, or what the person still does (e.g. sign in).")
    with_it: bool = Field(
        default=False,
        description="A plugin of the same repository it depends on, installed in the same run and pinned to the "
        "same commit; `requirement` is that pinned source.",
    )


BindingState = Literal["written", "kept", "skipped", "conflict"]


class PluginBinding(BaseModel):
    """A connector binding an installed playbook recommends, and what the add did about it (ADR 0145)."""

    capability: str = Field(description="The capability, e.g. `tracker`.")
    adapter: str | None = Field(description="The connector recommended; none for a conflict between layers.")
    state: BindingState = Field(
        description="written now; kept as you set it; skipped (connector not installed, or `--no-bind`); conflict."
    )
    reason: str = Field(default="", description="Why, in a few words, e.g. `yours: github`.")
    by: str = Field(description="The module whose playbook recommends it, e.g. `acme`.")


class PluginCandidate(BaseModel):
    """What `hz system plugin add` would install: the code, where it comes from and who publishes it."""

    model_config = ConfigDict(defer_build=False)
    """Built later, the REST document would lose what `PluginOperation.candidate` says about it."""

    spec: str = Field(description="What was asked for, as given.")
    requirement: str = Field(
        description="What is installed: pinned to the version or git commit read here wherever it could be. Pass "
        "it back as `spec` with `confirm` to install exactly what was shown."
    )
    distribution: str | None = Field(description="Distribution name, when it could be read before installing.")
    version: str | None = Field(description="The version that would be installed, when known.")
    summary: str = Field(description="What it does, in its authors' words; empty when unknown.")
    source: Source = Field(description="`pypi` or `git`; `path` only for a first-party plugin in a checkout.")
    url: str = Field(description="Where to read about it: its repository or PyPI page.")
    publisher: str | None = Field(description="Who publishes it: the repository owner or the package's author.")
    first_party: bool = Field(
        description="Whether confirmation uses a named core/reference install route; repository provenance "
        "is determined separately from url and private."
    )
    private: bool | None = Field(
        description="Whether the repository is private (read with your gh login); none when unknown."
    )
    revision: str | None = Field(description="The git commit that would be installed, for a git source.")
    installed_version: str | None = Field(description="The version installed now, when this replaces it.")
    warnings: list[str] = Field(description="What could not be checked, e.g. metadata of a host other than GitHub.")
    needs: list[PluginNeed] = Field(
        default_factory=list["PluginNeed"],
        description="Plugins it requires (dependencies first, each once) and recommends, and what the add does.",
    )
    also: str = Field(
        default="", description="Said before it starts: which plugins it installs with this one, and which it offers."
    )


PluginNeed.model_rebuild()


class PluginPendingChange(BaseModel):
    """One plugin whose installed state differs from what the running server loaded."""

    distribution: str = Field(description="The plugin's distribution name.")
    change: Literal["installed", "removed", "updated", "enabled", "disabled"] = Field(
        description="How the installed environment differs from what this server loaded."
    )
    version: str | None = Field(default=None, description="The installed version, when it is still installed.")
    themes: list[str] = Field(
        default_factory=list[str], description="Themes it brings, to choose in Settings > Appearance after a restart."
    )


class PluginPending(BaseModel):
    """What changed in the installed plugins since this server started, however it changed."""

    changes: list[PluginPendingChange] = Field(
        description="Plugins installed, removed, updated, enabled or disabled since this server started."
    )
    restart_required: bool = Field(description="Whether this server must restart to load them.")


class PluginChange(BaseModel):
    """What a plugin change would do or did, and whether running servers must restart to see it."""

    action: Action = Field(description="`add`, `develop`, `remove`, `enable` or `disable`.")
    done: bool = Field(description="Whether it was carried out; false for `add` without `confirm`, which only shows.")
    distribution: str | None = Field(description="The plugin changed, when known.")
    candidate: PluginCandidate | None = Field(description="For `add`: what is installed, to show before confirming.")
    plugins: list[PluginInfo] = Field(description="The plugins installed afterwards (now, if not done).")
    restart_required: bool = Field(
        description="Whether a running `hz ui serve` or MCP server must restart to load the change; "
        "the web app restarts "
        "its server with `POST /api/restart`. Every new `hz` command sees it at once."
    )
    next: list[str] = Field(description="Commands to run next, e.g. the one that confirms.")
    previewed: bool = Field(
        default=False, description="Whether a terminal already showed the preview and asked; the CLI says no more."
    )
    operation_id: str | None = Field(
        default=None, description="Opaque server receipt for confirming or checking this add."
    )
    message: str | None = Field(
        default=None,
        description="For a `remove` of a recorded plugin that was not installed: that it was only forgotten.",
    )
    needs: list[PluginNeed] = Field(
        default_factory=list[PluginNeed],
        description="For a confirmed add or a repair: each plugin it required or recommended, with its result.",
    )
    bindings: list[PluginBinding] = Field(
        default_factory=list[PluginBinding],
        description="For a confirmed add: the connector bindings its playbooks recommend, with what the add did; "
        "`hz system plugin unbind <module>` undoes those it wrote.",
    )
    restart: HeadRefresh | None = Field(
        default=None,
        description="The CLI only (`--restart`, or yes at the terminal's question): how restarting hz ui went; "
        "none when it was not restarted.",
    )


class PluginRepair(BaseModel):
    """What a repair of the installed plugins' requirements found and did, one entry per missing plugin."""

    needs: list[PluginNeed] = Field(description="Each required plugin that was missing or too old, with its result.")
    restart_required: bool = Field(description="Whether a running server must restart to load what was installed.")
    bindings: list[PluginBinding] = Field(
        default_factory=list[PluginBinding],
        description="The connector bindings installed playbooks recommend that the repair wrote, once per version.",
    )
    message: str = Field(description="One line: what was repaired, or that nothing needed it.")


class RecordedPlugin(BaseModel):
    """A plugin the history records as added and not removed since, with the requirement a restore adds it with."""

    distribution: str = Field(description="Distribution name, e.g. heinzel-clock.")
    requirement: str = Field(
        description="What a restore installs: the recorded requirement, an exact index pin as a floor (`>=`) so it "
        "follows releases again, a git spec at its recorded commit."
    )


class PluginRestore(BaseModel):
    """The recorded plugins missing from the environment and, once confirmed, that they were added back."""

    missing: list[RecordedPlugin] = Field(
        description="Each recorded plugin that is not installed and can be added, in history order."
    )
    unavailable: list[RecordedPlugin] = Field(
        default_factory=list[RecordedPlugin],
        description="Each recorded plugin left out because its local path no longer exists.",
    )
    done: bool = Field(description="Whether they were added back; false for a preview, which only shows them.")
    restart_required: bool = Field(description="Whether a running server must restart to load what was added.")
    next: list[str] = Field(default_factory=list[str], description="The command that confirms, for a preview.")
    message: str = Field(description="One line: what is missing, what was added back, or that nothing is missing.")


CoreExtra = Literal["openai", "anthropic"]
"""Optional clients of hz itself (`heinzel[openai]`), for the Model API and the ChatGPT plan: extras, not plugins."""


class ExtraChange(BaseModel):
    """The outcome of adding an optional client of hz itself."""

    extra: CoreExtra = Field(description="The client added, e.g. `openai`.")
    done: bool = Field(description="Whether it was installed now; false when it was there already.")
    restart_required: bool = Field(description="Whether running servers load it only after a restart.")


class PluginUnpin(BaseModel):
    """The exact installed plugin whose update policy would change or changed."""

    distribution: str = Field(description="The installed distribution whose index pin is selected.")
    version: str = Field(description="The installed version, which the unpin leaves in place.")
    done: bool = Field(description="Whether the exact confirmed pin was removed.")
    confirmation: str | None = Field(description="Digest binding this preview to the observed installed generation.")
    message: str = Field(description="What happens to the current plugin and its future updates.")
    next: list[str] = Field(description="Command that confirms this exact preview, if still applicable.")


class PluginOperation(BaseModel):
    """Durable state of one plugin-add preview and its confirmation."""

    operation_id: str = Field(description="Opaque id returned by the preview; it contains no candidate details.")
    status: Literal["previewed", "running", "completed", "unknown"] = Field(
        description="Whether confirmation is available, running, finished, or uncertain and must not be replayed."
    )
    candidate: PluginCandidate = Field(description="The exact candidate shown before confirmation.")
    result: PluginChange | None = Field(default=None, description="The authoritative result after a completed add.")
    lifecycle_busy: bool = Field(
        default=False, description="Whether a previewed install is waiting for a daemon job or another change."
    )


class PluginEvent(BaseModel):
    """A plugin change as recorded in the history, one line of `plugins.jsonl` in the data directory."""

    at: datetime = Field(description="When it was carried out.")
    action: Action | Literal["unpin"] = Field(description="The plugin or update-policy change that was carried out.")
    distribution: str | None = Field(description="The plugin changed, when known.")
    requirement: str | None = Field(description="The selected requirement after `add`, `develop`, or `unpin`.")
    source: Source | None = Field(description="Where it came from, for `add` and `develop`.")
    version: str | None = Field(description="The version installed or removed, when known.")
    publisher: str | None = Field(description="Who publishes it, as shown before confirming.")
    private_repository: bool | None = Field(
        default=None, description="Whether the GitHub repository was private when it was installed."
    )
    recorded_by: Literal["updater"] | None = Field(
        default=None,
        description="`updater` when hz noted what it found installed, at an update or a start; null for a change a "
        "person or agent asked for.",
    )
