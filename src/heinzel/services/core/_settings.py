"""Kernel settings: the `[hz]` table of the configuration files and `HZ_*` environment variables.

`heinzel.kernel._settings` stays the published path: `Settings` keeps it as its `__module__`, and the default folders
read `platformdirs` there at call time when it is loaded, so setting it there (a test's `monkeypatch`) still applies.
Only the fields in `Settings.allowed_in_project` can come from a project `hz.toml`, which someone else may control; the
others come from the user's own files and the environment (`Config.settings`).
"""

import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, ClassVar, Literal, cast

import platformdirs
from pydantic import BeforeValidator, Field, field_validator
from pydantic_settings import NoDecode, SettingsConfigDict

from heinzel.services.core import _earlier_channel
from heinzel.services.core._config import Config
from heinzel.services.core._origins import https_origins as _https_origin_values
from heinzel.services.core._origins import split_origins as _split_origin_values
from heinzel.spec._config import APP_NAME, KERNEL_SECTION, ModuleSettings
from heinzel.spec._feature_flags import SWITCHES

_PUBLISHED_MODULE = "heinzel.kernel._settings"


def _dirs() -> object:
    """`platformdirs` as the published path has it when loaded: read each time a default folder is built."""
    published = sys.modules.get(_PUBLISHED_MODULE)
    return platformdirs if published is None else vars(published).get("platformdirs", platformdirs)


def _user_path(kind: str) -> Path:
    """The platform's user folder of `kind` (`data`, `cache`, `state`, `log`) for hz."""
    return cast("Path", getattr(_dirs(), f"user_{kind}_path")(APP_NAME))


CHANNEL_NAMES = {"stable": "stable", "beta": "beta", "dev": "dev", "main": "main", "release": "stable"}
"""Each update channel a configuration may name, with the one it means and is stored as: `release` is Stable's earlier
name. Dev's earlier name is read, never written (`_earlier_channel`)."""


def _update_channel(value: object) -> str:
    """The channel `value` names. One this version doesn't know reads as stable, so settings always load.

    A newer hz can store a channel an older one has never heard of; after a rollback the older one must still start.
    `Settings.known_on_write` keeps such a value from being written, and doctor says that one is stored.
    """
    named = _earlier_channel.channel(value)
    return CHANNEL_NAMES.get(named, "stable") if isinstance(named, str) else "stable"


def unknown_update_channel(config: Config) -> str | None:
    """What sets an update channel this version doesn't know, so it follows stable; None when the channel is known.

    `HZ_UPDATE_CHANNEL`, which wins over the files, or `hz.update_channel`: never the value.
    """
    names = [name for name in os.environ if name.upper() == "HZ_UPDATE_CHANNEL"]  # as pydantic-settings reads it
    if names:
        return names[0] if _earlier_channel.channel(os.environ[names[0]]) not in CHANNEL_NAMES else None
    table = config.trusted_section(Settings, KERNEL_SECTION)
    if "update_channel" not in table:
        return None
    value = _earlier_channel.channel(table["update_channel"])
    return None if isinstance(value, str) and value in CHANNEL_NAMES else "hz.update_channel"


class Settings(ModuleSettings):
    """Kernel settings. See `hz system config show` for the effective values and where they come from."""

    __module__ = _PUBLISHED_MODULE

    model_config = SettingsConfigDict(env_prefix="HZ_")
    section_title: ClassVar[str | None] = "General"  # the heading in Settings

    # Titles and descriptions are what Settings in the web app shows: plain words, no markup (docs/dev/SETTINGS_UX.md).
    # The `x-` keys of the JSON Schema pick the control: `x-expert` lists a setting only in expert mode, `x-hidden`
    # never (another control edits it), `x-labels` names the choices, `x-unit` says what a number counts.
    data_dir: Path = Field(
        default_factory=lambda: _user_path("data"),
        title="Data folder",
        description="Where Heinzelmännchen keeps its data on this computer.",
        json_schema_extra={"x-expert": True},
    )
    cache_dir: Path = Field(
        default_factory=lambda: _user_path("cache"),
        title="Cache folder",
        description="Where Heinzelmännchen keeps caches; anything in it can be deleted at any time.",
        json_schema_extra={"x-expert": True},
    )
    state_dir: Path = Field(
        default_factory=lambda: _user_path("state"),
        title="State folder",
        description="Where Heinzelmännchen keeps runtime state, such as locks and whether the daemon is paused.",
        json_schema_extra={"x-expert": True},
    )
    log_dir: Path = Field(
        default_factory=lambda: _user_path("log"),
        title="Log folder",
        description="Where background work, such as the daemon, writes its logs.",
    )
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="WARNING",
        title="Log detail",
        description="How much Heinzelmännchen and its modules write to the log.",
        json_schema_extra={
            "x-expert": True,
            "x-labels": {
                "DEBUG": "Everything, for debugging",
                "INFO": "Information",
                "WARNING": "Warnings and errors",
                "ERROR": "Errors only",
                "CRITICAL": "Critical errors only",
            },
        },
    )
    output_format: Literal["text", "json"] = Field(
        default="text",
        title="Output format",
        description="What every command prints unless it is asked for another format: text for people, or JSON for "
        "scripts and agents.",
        json_schema_extra={
            "x-expert": True,
            "x-live": True,  # each command reads it as it starts; the web app's server never uses it
            "x-labels": {"text": "Text", "json": "JSON"},
        },
    )
    expert: bool = Field(
        default=False,
        title="Expert mode",
        description="List every command in help, shell completion and the web app, not only the everyday ones. "
        "Hidden commands still work, and MCP and REST always list everything. Turn it on or off with hz system "
        "expert; a project's settings can't.",
        json_schema_extra={"x-hidden": True},  # its own switch in General says what it does now
    )
    playful: bool = Field(
        default=True,
        title="Playful terminal",
        description="A small Heinzelmännchen in the terminal: in the start screen, the setup, the spinner of long work "
        "and the done and error lines. Only on a colour terminal, never in JSON, a pipe or CI.",
        json_schema_extra={"x-live": True},  # each command reads it as it starts; the web app's server never uses it
    )
    plugins_enabled: bool = Field(
        default=True,
        title="Load plugins",
        description="Load the modules that installed plugins bring. Turn it off only to find a broken plugin.",
        json_schema_extra={"x-expert": True},
    )
    update_check: bool = Field(
        default=True,
        title="Check for updates",
        description="Look for a newer release at most once an hour and mention it after a command's output. The "
        "check uses no personal data, and never runs in CI or in JSON, MCP or REST output.",
        json_schema_extra={"x-live": True},  # the web app's server reads it again with every update status
    )
    auto_update: bool = Field(
        default=True,
        title="Automatic updates",
        description="Installs new versions of hz and its plugins by itself, after a 30-second warning you can "
        "postpone; never during a chat answer or a running job.",
        json_schema_extra={"x-live": True},  # the web app's server reads it again by itself: no restart
    )
    auto_update_min_age_hours: int = Field(
        default=6,
        ge=0,
        le=24 * 30,
        title="Wait before installing a new hz",
        description="How old a release of hz must be before automatic updates install it, so a broken release can "
        "be withdrawn first. On Dev and Beta it is 0 unless you set it: a new release installs at once.",
        json_schema_extra={"x-unit": "hours", "x-expert": True, "x-live": True},
    )
    auto_update_plugin_min_age_hours: int = Field(
        default=24,
        ge=0,
        le=24 * 30,
        title="Wait before installing a new plugin",
        description="How old a plugin's release must be before automatic updates install it, so a broken or "
        "hijacked release can be withdrawn first. On Dev a plugin from Heinzel's own "
        "repositories installs at once.",
        json_schema_extra={"x-unit": "hours", "x-expert": True, "x-live": True},
    )
    update_channel: Annotated[Literal["stable", "beta", "dev", "main"], BeforeValidator(_update_channel)] = Field(
        default="stable",
        title="Update channel",
        description="What updating moves to. Stable has passed every test. Beta gets the next release about a day "
        "earlier, Dev every new build as soon as it passed a few tests; both take Stable when that is newer. Choosing "
        "installs nothing until you update. Going back never downgrades: what is installed stays until the channel is "
        "as new.",
        json_schema_extra={
            "x-live": True,  # the web app's server reads it again with every update status and release list
            "x-labels": {
                "stable": "Stable (recommended)",
                "beta": "Beta (the next release, a day earlier)",
                "dev": "Dev (every new build)",
                "main": "The main branch (newest commit)",
            },
        },
    )
    features: Annotated[frozenset[str], NoDecode] = Field(
        default=frozenset(),
        title="Preview features",
        description="Unfinished work to switch on by name; it may change or break. In the environment, separate them "
        "with commas.",
    )
    # What hz and its Heinzels do unless their person switches it off (`heinzel.spec._feature_flags.SWITCHES`); read
    # afresh from the person's own files each time it is asked for, so none needs a restart.
    attention_countdown: bool = Field(
        default=True,
        title="Meeting countdown",
        description="Counts down to your next meeting and to the end of the one you are in, with Join, On my way and "
        "Running late at hand. The Mac and iPhone apps show it by themselves, once a calendar is connected. Off, "
        "nothing counts down and the meeting cards have no such buttons. Calendar reminders have their own setting.",
        json_schema_extra={"x-live": True},
    )
    heinzel_voice: bool = Field(
        default=True,
        title="Speak instead of typing",
        description="A microphone beside Send in the chat with a Heinzel. This Mac turns what you say into words; no "
        "recording is kept or goes to a company. Off, there is no microphone. Needs a Mac with macOS 26.",
        json_schema_extra={"x-live": True},
    )
    heinzel_steps: bool = Field(
        default=True,
        title="Steps while a Heinzel works",
        description="An answer shows what the Heinzel says and does on the way: the searches, pages, commands and "
        "files, each to open for what went in and what came back. Off, a chat shows one line of what it does now, and "
        "the Heinzel is not asked to say what it is about to do.",
        json_schema_extra={"x-live": True},
    )
    heinzel_things: bool = Field(
        default=True,
        title="Files and photos in a chat",
        description="Add files, photos, folders and screenshots to a message with the plus, and point at files with @; "
        "a Heinzel reads them, works on pictures and makes files. Off, a chat takes no files, and a Heinzel opens and "
        "makes none; commands have a switch of their own. Photos and PDFs need a Mac.",
        json_schema_extra={"x-live": True},
    )
    heinzel_hands: bool = Field(
        default=True,
        title="Commands on this Mac",
        description="A Heinzel runs commands, several at once and in the background. Each runs behind a fence that "
        "opens only the shared folder and the folders you gave that Heinzel. Off, no command starts, and what runs "
        "is ended. Needs a Mac.",
        json_schema_extra={"x-live": True},
    )
    heinzel_hands_network: bool = Field(
        default=True,
        title="Web access for commands",
        description="A command may reach web servers when the Heinzel asks for that; it then sees no notes and no "
        "folder you gave. It also reaches the devices in your home network, and can send away what lies in the shared "
        "folder Files. Off, no command has a network. It counts only while commands are on.",
        json_schema_extra={"x-live": True},
    )
    heinzel_profile: bool = Field(
        default=True,
        title="Heinzels go by my profile",
        description="What you wrote in your profile about your preferences, your taste and the style and tone you like "
        "goes to every Heinzel, and so to its AI, with everything it does for you. Off, no Heinzel hears it, and your "
        "text stays as it is.",
        json_schema_extra={"x-live": True},
    )
    native_widgets: bool = Field(
        default=True,
        title="Widgets from your Heinzels",
        description="A Heinzel makes a widget for the iPhone, the iPad and the Mac's desktop, and you see it before "
        "you add it. Off, no Heinzel makes one, and those you added get no new values until you switch this on again.",
        json_schema_extra={"x-live": True},
    )
    point_at_it: bool = Field(
        default=True,
        title="Suggest a change",
        description="Point at anything in the app, say what should be different, and it becomes an issue with a "
        "picture in the tracker you choose for it when you first use it. Nothing is sent before you press Send. Off, "
        "the button and its key are gone.",
        json_schema_extra={"x-live": True},
    )
    wake_rules: bool = Field(
        default=True,
        title="Tasks that run on a trigger",
        description="A Heinzel's task can run when something is so, like freezing at home or a build that broke, "
        "instead of at times. hz looks by itself, on this Mac and without any AI. Off, no such task runs; they stay as "
        "they are until you switch this on again.",
        json_schema_extra={"x-live": True},
    )
    home_and_work: bool = Field(
        default=True,
        title="Places you name",
        description='Tell a Heinzel "I\'m at home now", or name any other place, and a task can run when you come or '
        "leave. Your exact places stay on your own device; hz keeps a rounded point and whether you are there. A "
        "Heinzel that moves to another Mac of yours takes the points its tasks need along. Off, your devices tell "
        "nothing of it.",
        json_schema_extra={"x-live": True},
    )
    work_sessions: bool = Field(
        default=True,
        title="Work sessions",
        description="The groundwork for a Heinzel that works on code in a folder you give it. So far it is one check "
        "in a terminal, hz work check, which tries whether the boundary around such work holds on this Mac.",
        json_schema_extra={"x-live": True},
    )
    disabled_modules: Annotated[frozenset[str], NoDecode] = Field(
        default=frozenset(),
        title="Switched-off modules",
        description="Modules Heinzelmännchen doesn't load, with their submodules. In the environment, separate them "
        "with commas.",
        json_schema_extra={"x-expert": True, "x-options": {"source": "modules"}},
    )

    activity_sampling: bool = Field(
        default=True,
        title="Measure where time goes",
        description="Keep a running count of what Heinzelmännchen spends its processor time on, by connector, job and "
        "request, for Doctor and Today. It slows down or pauses by itself if counting costs more than one percent. "
        "Turn it off only if you suspect the count itself. Takes effect when hz starts again.",
        json_schema_extra={"x-expert": True},
    )

    ui_port: int = Field(
        default=8737,
        ge=1024,
        le=65535,
        title="Web app port",
        description="The port the web app is served on, reachable from this computer only. It stays the same so an "
        "installed app keeps its address.",
        json_schema_extra={"x-expert": True},
    )
    ui_allowed_origins: Annotated[frozenset[str], NoDecode] = Field(
        default=frozenset(),
        max_length=16,
        title="Shared web app origins",
        description="Exact HTTPS origins allowed by the authenticated web app behind a private reverse proxy. The "
        "listener stays on this computer. Restart Heinzel after changing this user-only setting. In the "
        "environment, separate origins with commas.",
        examples=["https://workstation.example.ts.net"],
        json_schema_extra={"x-expert": True, "x-private": True},
    )
    mcp_http: bool = Field(
        default=False,
        title="MCP for other agents",
        description="Serve Heinzel's tools to outside agents (Claude Code, Codex, Cursor) at /mcp on the web app's "
        "address, with a token for each agent. Off by default; the web app follows it at once, and nothing else has "
        "to run. Heinzels in hz never need it.",
        json_schema_extra={"x-live": True},  # the web app's server reads it again with every /mcp request
    )
    api_allowed_hosts: Annotated[frozenset[str], NoDecode] = Field(
        default=frozenset(),
        title="Other host names for the API",
        description="Host names the REST API answers besides this computer's own, for when it listens on another "
        "network interface. Requests naming any other host are refused. In the environment, separate them with "
        "commas.",
        json_schema_extra={"x-expert": True},
    )

    known_on_write: ClassVar[dict[str, Mapping[str, str]]] = {"update_channel": CHANNEL_NAMES}

    allowed_in_project: ClassVar[frozenset[str]] = frozenset({"log_level", "output_format", "playful"})
    ignored_in_project: ClassVar[frozenset[str]] = frozenset(
        {
            "activity_sampling",
            "api_allowed_hosts",
            "auto_update",
            "auto_update_min_age_hours",
            "auto_update_plugin_min_age_hours",
            "cache_dir",
            "data_dir",
            "disabled_modules",
            "expert",
            "features",
            "log_dir",
            "mcp_http",
            "plugins_enabled",
            "state_dir",
            "ui_allowed_origins",
            "ui_port",
            "update_channel",
            "update_check",
        }
        | SWITCHES
    )

    @field_validator("features", "disabled_modules", "api_allowed_hosts", mode="before")
    @classmethod
    def _split_names(cls, value: object) -> object:
        if isinstance(value, str):
            return frozenset(name.strip() for name in value.split(",") if name.strip())
        return value

    _split_origins = field_validator("ui_allowed_origins", mode="before")(_split_origin_values)
    _https_origins = field_validator("ui_allowed_origins")(_https_origin_values)
