"""The launchd LaunchAgent and the systemd user units that run `hz system daemon tick` (ADR 0020).

Both fire on wall-clock slots, not after an interval, because launchd's `StartCalendarInterval` and systemd's
`OnCalendar=` with `Persistent=true` catch up missed slots, coalesced, after sleep; `StartInterval` does not.
"""

import json
import plistlib
import shlex
from collections.abc import Mapping
from pathlib import Path

LABEL = "io.github.helmut-hoffer-von-ankershoffen.heinzel.daemon"
"""launchd label, reverse-DNS from the repository's home."""
SYSTEMD_NAME = "hz-daemon"
PLATFORMS = ("darwin", "linux")
"""launchd and systemd read unit files; they hold no secrets."""
INTERVALS = (1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30, 60)
"""Minutes that divide an hour, so slots fall at the same minutes every hour on both platforms."""
TICK = ("system", "daemon", "tick")
SERVE = ("system", "daemon", "serve")
"""What the resident unit runs (ADR 0169)."""
MODES = ("resident", "tick")
STOP_SECONDS = 90
"""How long the manager waits for a draining supervisor (a minute for its children, plus margin) before SIGKILL."""
THROTTLE_SECONDS = 10
MEMORY_MAX = "768M"
NICE = 10
TICK_TIMEOUT = "30min"
"""systemd stops a tick that runs longer; every job has its own, shorter timeout."""
RANDOMIZED_DELAY = "60"
"""Seconds systemd spreads ticks over, so many machines don't hit the same services at once."""
PATH = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
"""What launchd jobs find on PATH besides the shim's directory; launchd starts them with an almost empty one."""
REPOSITORY = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel"


def check_interval(minutes: int) -> None:
    """Accept only intervals that divide an hour.

    Raises:
        ValueError: Naming the intervals that work.
    """
    if minutes not in INTERVALS:
        allowed = ", ".join(map(str, INTERVALS))
        msg = f"The interval must divide an hour evenly; use one of {allowed} minutes, not {minutes}."
        raise ValueError(msg)


def plist_path(unit_dir: Path) -> Path:
    """Where the LaunchAgent lives."""
    return unit_dir / f"{LABEL}.plist"


def systemd_paths(unit_dir: Path) -> tuple[Path, Path]:
    """Where the service and the timer live."""
    return unit_dir / f"{SYSTEMD_NAME}.service", unit_dir / f"{SYSTEMD_NAME}.timer"


NOTIFIER_BUNDLE_ID = "dev.heinzel.notifier"
"""Bundle id of Heinzel Notifier.app (notify/macos/Info.plist), whose icon and name Login Items shows."""

NOTIFIER_APP = "Heinzel Notifier.app"
"""Where the app is installed, under ~/Applications."""

LOGIN_ITEM_HINT = "Install the notifier to show Heinzelmännchen with its icon in Login Items: hz system notify install"
"""Said by `install` while the app is missing; the plist already names it, so installing it later is enough."""


def launchd_plist(
    executable: Path, minutes: int, log_dir: Path, profile: Mapping[str, str] | None = None, *, resident: bool = False
) -> str:
    """The LaunchAgent: a tick at every `minutes`-minute slot, or the resident supervisor; background, low priority."""
    agent = _launchd_resident(executable, log_dir) if resident else _launchd_agent(executable, minutes, log_dir)
    if profile is not None:
        agent["EnvironmentVariables"] = {"PATH": f"{executable.parent}:{PATH}", **profile}
        agent["WorkingDirectory"] = profile["HOME"]
    return plistlib.dumps(agent, sort_keys=True).decode()


def released_launchd_minutes(content: bytes, executable: Path, log_dir: Path) -> int | None:
    """The interval of a plist byte-identical to what a release wrote for this executable, else None.

    Nothing is parsed: every format ever released is rendered and compared, so only these exact bytes are recognized.
    Releases up to 0.4.0 had no `AssociatedBundleIdentifiers`; 0.5.0 onwards write the current format.
    """
    for minutes in INTERVALS:
        agent = _launchd_agent(executable, minutes, log_dir)
        without_notifier = {key: value for key, value in agent.items() if key != "AssociatedBundleIdentifiers"}
        if content in {plistlib.dumps(item, sort_keys=True) for item in (agent, without_notifier)}:
            return minutes
    return None


def _launchd_agent(executable: Path, minutes: int, log_dir: Path) -> dict[str, object]:
    check_interval(minutes)
    return {
        "Label": LABEL,
        # macOS 13+ attributes the Login Items entry to this app, so it shows its icon and name, not a bare "hz".
        "AssociatedBundleIdentifiers": [NOTIFIER_BUNDLE_ID],
        "ProgramArguments": [str(executable), *TICK],
        "StartCalendarInterval": [{"Minute": minute} for minute in range(0, 60, minutes)],
        "ProcessType": "Background",
        "LowPriorityIO": True,
        "Nice": NICE,
        "RunAtLoad": False,
        # The tick logs to its own rotated JSON-lines file. Its report on stdout goes nowhere and stderr catches only
        # crashes, because launchd never rotates these files.
        "StandardOutPath": "/dev/null",
        "StandardErrorPath": str(log_dir / "launchd.err.log"),
        "EnvironmentVariables": {"PATH": f"{executable.parent}:{PATH}"},
    }


def _launchd_resident(executable: Path, log_dir: Path) -> dict[str, object]:
    """The resident supervisor: started at login, started again when it exits, drained on stop (ADR 0169)."""
    return {
        "Label": LABEL,
        "AssociatedBundleIdentifiers": [NOTIFIER_BUNDLE_ID],
        "ProgramArguments": [str(executable), *SERVE],
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": THROTTLE_SECONDS,
        "ExitTimeOut": STOP_SECONDS,
        "ProcessType": "Background",
        "LowPriorityIO": True,
        "Nice": NICE,
        "StandardOutPath": "/dev/null",
        "StandardErrorPath": str(log_dir / "launchd.err.log"),
        "EnvironmentVariables": {"PATH": f"{executable.parent}:{PATH}"},
    }


def on_calendar(minutes: int) -> str:
    """Systemd's calendar expression for every `minutes`-minute slot."""
    check_interval(minutes)
    return "*:00" if minutes == 60 else f"*:0/{minutes}"  # noqa: PLR2004 - an hour


def systemd_service(executable: Path, profile: Mapping[str, str] | None = None, *, resident: bool = False) -> str:
    """The oneshot service that runs one tick, or the resident supervisor's service."""
    return _systemd_service(executable, profile, resident=resident, kill_mode=True)


def released_systemd_services(
    executable: Path, profile: Mapping[str, str] | None = None, *, resident: bool = False
) -> set[str]:
    """Service texts an older release wrote for this executable and profile, still recognized as this profile's own.

    Up to 0.9.58 the tick service had no `KillMode=process`, so systemd killed the self-chat helper with the tick's
    cgroup (re7g). Only that exact text is accepted; the resident service has had one text since it shipped.
    """
    return set() if resident else {_systemd_service(executable, profile, resident=False, kill_mode=False)}


def _systemd_service(executable: Path, profile: Mapping[str, str] | None, *, resident: bool, kill_mode: bool) -> str:
    arguments = SERVE if resident else TICK
    command = shlex.join([str(executable), *arguments]).replace("%", "%%")  # systemd expands % specifiers
    routing = ""
    if profile is not None:
        environment = {"PATH": f"{executable.parent}:{PATH}", **profile}
        routing = "".join(
            f"Environment={json.dumps(f'{key}={value}', ensure_ascii=False).replace('%', '%%')}\n"
            for key, value in sorted(environment.items())
        )
        directory = profile["HOME"].replace("%", "%%")
        # systemd reads this as a path. The /. preserves a trailing space or backslash before path normalization.
        routing += f"WorkingDirectory={directory}/.\n"
    if resident:
        return (
            "[Unit]\n"
            "Description=Heinzelmännchen background service\n"
            f"Documentation={REPOSITORY}/blob/main/docs/adr/0169-the-background-service-is-a-resident-scheduler.md\n"
            "\n"
            "[Service]\n"
            "Type=simple\n"
            f"ExecStart={command}\n"
            f"{routing}"
            "StandardOutput=null\n"
            f"Nice={NICE}\n"
            "IOSchedulingClass=idle\n"
            "Restart=always\n"
            f"RestartSec={THROTTLE_SECONDS}\n"
            "KillMode=mixed\n"
            f"TimeoutStopSec={STOP_SECONDS}\n"
            f"MemoryMax={MEMORY_MAX}\n"
        )
    return (
        "[Unit]\n"
        "Description=Heinzelmännchen daemon tick\n"
        f"Documentation={REPOSITORY}/blob/main/docs/adr/0020-daemon-head.md\n"
        "\n"
        "[Service]\n"
        "Type=oneshot\n"
        f"ExecStart={command}\n"
        f"{routing}"
        "StandardOutput=null\n"
        f"Nice={NICE}\n"
        "IOSchedulingClass=idle\n"
        f"TimeoutStartSec={TICK_TIMEOUT}\n" + ("KillMode=process\n" if kill_mode else "")
        # A detached helper (the self-chat question) leaves the session, not the cgroup: let it outlive the tick.
    )


def systemd_timer(minutes: int) -> str:
    """The timer that starts the service at every slot and catches up after sleep or downtime."""
    return (
        "[Unit]\n"
        f"Description=Run the Heinzelmännchen daemon tick every {minutes} minutes\n"
        "\n"
        "[Timer]\n"
        f"OnCalendar={on_calendar(minutes)}\n"
        "Persistent=true\n"
        f"RandomizedDelaySec={RANDOMIZED_DELAY}\n"
        f"Unit={SYSTEMD_NAME}.service\n"
        "\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )


def systemd_resident_timer() -> str:
    """The resident service's watchdog: starts a stopped supervisor at login and every five minutes (ADR 0169)."""
    return (
        "[Unit]\n"
        "Description=Keep the Heinzelmännchen background service running\n"
        "\n"
        "[Timer]\n"
        "OnStartupSec=10\n"
        "OnActiveSec=5\n"
        f"OnCalendar={on_calendar(5)}\n"
        "Persistent=true\n"
        f"Unit={SYSTEMD_NAME}.service\n"
        "\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )
