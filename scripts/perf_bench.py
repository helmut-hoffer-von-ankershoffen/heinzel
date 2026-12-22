# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Measure one or more installed `hz` in private sandboxes, interleaved, and print the metrics as JSON.

    python scripts/perf_bench.py --hz base=/path/a/bin/hz --hz cand=/path/b/bin/hz --rounds 10 --idle 300

Every variant gets its own empty HOME and HZ_* folders and its own port, without updates, native notifications, the
keychain or the desktop app, and an environment without any token or socket of yours. On macOS each one also runs
under `sandbox-exec`: it can start only its own Python and the system's basic tools, sees nothing below Homebrew,
/usr/local, /Applications and ~/.local/bin, writes nothing to your home but its own installation, and reaches no other
computer. It can still read your home and reach every server on this machine, a running hz too. hz looks for tools in
those folders on its own, so a short PATH alone would not keep them out. `--with-real-tools` drops that wall: plugins
then run the real command line tools installed here, which may act as you. Compare only variants with the same
plugins. A loaded machine makes wall times noisy: the runs interleave and the report gives medians, but judge a change
by `*_instructions` (macOS counts them per process) and CPU time first.
"""

import argparse
import contextlib
import ctypes
import json
import os
import re
import signal
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

FOLDERS = (
    "HZ_CONFIG_HOME",
    "HZ_DATA_DIR",
    "HZ_CACHE_DIR",
    "HZ_STATE_DIR",
    "HZ_LOG_DIR",
    "HZ_SYSTEM_DAEMON__UNIT_DIR",
    "HZ_CLAUDE_SWITCH_DIR",
    "HZ_CLAUDE_HOME",
    "GOOGLE_WORKSPACE_CLI_CONFIG_DIR",
)
KEPT = frozenset({"LANG", "LOGNAME", "SHELL", "TERM", "TMPDIR", "TZ", "USER"})
"""The only variables of the caller a variant sees, with LC_*; nothing else is needed, and it may be a secret."""
SYSTEM_FOLDERS = ("/usr/bin", "/bin", "/usr/sbin", "/sbin", "/usr/libexec")
TOOL_FOLDERS = ("/opt/homebrew", "/opt/local", "/usr/local", "/Applications")
ACTING = ("/usr/bin/open", "/usr/bin/osascript", "/usr/bin/security", "/usr/bin/ssh", "/bin/launchctl")
"""System tools that act on the desktop, the keychain, other computers or the person's services."""
STOP_SECONDS = 90
VERSION = ("--version",)
OPERATION = ("system", "bookmark", "list", "--json")
ENDPOINTS = (  # what the web app asks when it opens (recorded with a browser, streams and the pairing call left out)
    "auto-update",
    "frontend",
    "heinzel/list",
    "heinzel/playbooks",
    "heinzel/sessions",
    "org/agenda",
    "org/meetings",
    "org/show",
    "system/bookmark/list",
    "system/config/show",
    "system/daemon/jobs",
    "system/doctor",
    "system/expert",
    "system/info",
    "system/notify/list?limit=200",
    "system/plugin/pending",
    "system/sound/list",
    "system/theme/list",
    "system/theme/signals",
    "system/ui/actions",
    "system/ui/list",
    "system/ui/navigation",
    "system/ui/status",
    "system/ui/status?item=resource%3Amachine",
    "system/ui/views",
    "system/ui/widgets",
    "update-status",
)


def sandbox(home: Path) -> dict[str, str]:
    """An environment with nothing of the caller's but the language and account names, and folders of its own."""
    kept = {name: value for name, value in os.environ.items() if name in KEPT or name.startswith("LC_")}
    for name in FOLDERS:
        (home / name.lower()).mkdir(mode=0o700, parents=True, exist_ok=True)
        kept[name] = str(home / name.lower())
    return kept | {
        "HOME": str(home),
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",  # hz adds Homebrew's folders itself; `wall` keeps those out
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
        "XDG_STATE_HOME": str(home / ".local" / "state"),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "HZ_DESKTOP_ISOLATED": "1",
        "HZ_UPDATE_CHECK": "false",
        "HZ_AUTO_UPDATE": "false",
        "HZ_SYSTEM_NOTIFY__NATIVE": "false",
        "HZ_SYSTEM_NOTIFY__DOCTOR": "false",
        "HZ_SYSTEM_CREDENTIAL__BACKEND": "environment",
    }


def hidden() -> tuple[Path, ...]:
    """The folders of other command line tools, which no variant may see, by name and by where they really are."""
    named = (*map(Path, TOOL_FOLDERS), Path.home() / ".local" / "bin")
    return tuple(dict.fromkeys((*named, *(folder.resolve() for folder in named))))


def own_folders(hz: Path) -> tuple[Path, ...]:
    """The environment `hz` is installed in and the Python that environment was made from.

    Raises:
        SystemExit: If opening one of them would open a folder with other tools too, as Homebrew's Python would.
    """
    environment = hz.resolve().parent.parent
    config = (environment / "pyvenv.cfg").read_text(encoding="utf-8")
    home = next(
        line.partition("=")[2].strip() for line in config.splitlines() if line.partition("=")[0].strip() == "home"
    )
    own = (environment, Path(home).resolve().parent)
    for folder in own:
        for tools in hidden():
            if folder.is_relative_to(tools) or tools.is_relative_to(folder):
                msg = f"{hz} runs from {folder}, which holds or is in {tools}: install it with a Python of uv's own."
                raise SystemExit(msg)
    return own


def wall(own: tuple[Path, ...]) -> str:
    """The `sandbox-exec` profile of one variant: only its own programs and the system's, and only the loopback.

    It writes nothing below the real home but its own installation; its sandbox lies in the temporary folder.
    """

    def below(folders: tuple[str, ...]) -> str:
        return " ".join(f"(subpath {json.dumps(folder)})" for folder in folders)

    mine = tuple(str(folder) for folder in own)
    return "\n".join(
        (
            "(version 1)",
            "(allow default)",
            f"(deny file-read* {below(tuple(str(folder) for folder in hidden()))})",
            f"(allow file-read* {below(mine)})",
            f"(deny file-write* {below((str(Path.home().resolve()),))})",
            f"(allow file-write* {below(mine)})",
            "(deny process-exec*)",
            f"(allow process-exec* {below((*SYSTEM_FOLDERS, *mine))})",
            f"(deny process-exec* {' '.join(f'(literal {json.dumps(tool)})' for tool in ACTING)})",
            "(deny network-outbound)",
            '(allow network-outbound (remote ip "localhost:*"))',
        )
    )


def command(hz: str, *, real_tools: bool) -> tuple[str, ...]:
    """What starts a variant: `hz` behind the wall, or bare when the caller asked for the real tools.

    Raises:
        SystemExit: If there is no wall on this system.
    """
    if real_tools:
        return (hz,)
    if sys.platform != "darwin":
        msg = "Only macOS can keep the real command line tools out; pass --with-real-tools on a disposable machine."
        raise SystemExit(msg)
    script = Path(hz).resolve()
    return ("/usr/bin/sandbox-exec", "-p", wall(own_folders(script)), str(script))


class Usage:
    """CPU time, instructions and memory of a running process, from the operating system."""

    def __init__(self, pid: int) -> None:
        """Read the counters of `pid` now.

        Raises:
            ProcessLookupError: If there is no such process of this user.
        """
        self.cpu, self.instructions, self.rss, self.footprint = 0.0, 0, 0.0, 0.0
        if sys.platform == "darwin":
            # rusage_info_v4 as 64-bit words after the 16-byte uuid; times are in Mach ticks.
            words = (ctypes.c_uint64 * 64)()
            library = ctypes.CDLL("/usr/lib/libproc.dylib")
            if library.proc_pid_rusage(pid, 4, ctypes.byref(words)) != 0:
                msg = f"Process {pid} cannot be measured"
                raise ProcessLookupError(msg)
            numbers = words[2:]
            base = (ctypes.c_uint32 * 2)()
            ctypes.CDLL(None).mach_timebase_info(ctypes.byref(base))
            self.cpu = (numbers[0] + numbers[1]) * base[0] / base[1] / 1e9
            self.rss, self.footprint = numbers[6] / 1e6, numbers[7] / 1e6
            self.instructions = numbers[29]
        else:
            fields = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rpartition(")")[2].split()
            self.cpu = (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
            self.rss = self.footprint = int(fields[21]) * os.sysconf("SC_PAGE_SIZE") / 1e6


def run_cli(hz: tuple[str, ...], arguments: tuple[str, ...], environment: dict[str, str]) -> dict[str, float]:
    """One `hz` process from start to exit.

    Raises:
        RuntimeError: If it fails.
    """
    started = time.perf_counter()
    process = subprocess.Popen(  # noqa: S603 - the hz named on the command line
        [*hz, *arguments],
        env=environment,
        cwd=environment["HOME"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOWAIT)
    wall = time.perf_counter() - started
    instructions = 0
    with contextlib.suppress(OSError):
        instructions = Usage(process.pid).instructions
    _, status, usage = os.wait4(process.pid, 0)
    process.returncode = os.waitstatus_to_exitcode(status)
    if process.returncode:
        msg = f"{hz[-1]} {' '.join(arguments)} failed with {process.returncode}"
        raise RuntimeError(msg)
    return {
        "ms": wall * 1000,
        "cpu_ms": (usage.ru_utime + usage.ru_stime) * 1000,
        "instructions": instructions,
        "rss_mb": usage.ru_maxrss / (1e6 if sys.platform == "darwin" else 1e3),
    }


class Server:
    """A running `hz ui serve` or `hz system daemon serve` of one variant."""

    def __init__(self, hz: tuple[str, ...], arguments: tuple[str, ...], environment: dict[str, str], log: Path) -> None:
        """Start it; its output goes to `log`."""
        self.log = log
        with log.open("wb") as output:
            self.process = subprocess.Popen(  # noqa: S603 - the hz named on the command line
                [*hz, *arguments], env=environment, cwd=environment["HOME"], stdout=output, stderr=subprocess.STDOUT
            )

    def address(self) -> tuple[str, str]:
        """The base URL and the session token it printed.

        Raises:
            RuntimeError: If it prints none within a minute.
        """
        for _ in range(600):
            if found := re.search(r"(http://127\.0\.0\.1:\d+)/#token=(\S+)", self.log.read_text(encoding="utf-8")):
                return found[1], found[2]
            time.sleep(0.1)
        msg = f"No address: {self.log.read_text(encoding='utf-8')[-500:]}"
        raise RuntimeError(msg)

    def stop(self) -> float:
        """Stop it, by force if it does not end itself; return the CPU seconds of it and every child it waited for."""
        os.kill(self.process.pid, signal.SIGTERM)  # its zombie, unreaped, takes the signal too
        deadline = time.monotonic() + STOP_SECONDS
        while True:
            ended, status, usage = os.wait4(self.process.pid, os.WNOHANG)
            if ended:
                self.process.returncode = os.waitstatus_to_exitcode(status)
                return usage.ru_utime + usage.ru_stime
            if time.monotonic() > deadline:
                os.kill(self.process.pid, signal.SIGKILL)
            time.sleep(0.1)


def percentile(values: list[float], share: float) -> float:
    """The value below which `share` of the values lie, e.g. 0.95."""
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(share * (len(ordered) - 1)))]


def fetch(base: str, token: str, endpoint: str) -> float:
    """Milliseconds until one endpoint's whole answer is here; an error answer counts, a refused token does not.

    Raises:
        HTTPError: If the session is refused.
    """
    request = urllib.request.Request(f"{base}/api/{endpoint}", headers={"Authorization": f"Bearer {token}"})  # noqa: S310
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=60) as answer:  # noqa: S310 - the sandbox's own loopback server
            answer.read()
    except urllib.error.HTTPError as error:
        if error.code in {401, 403, 404}:
            raise
        error.read()
    return (time.perf_counter() - started) * 1000


def measure_cli(
    variants: dict[str, tuple[str, ...]], homes: dict[str, dict[str, str]], rounds: int
) -> dict[str, dict[str, float]]:
    """The cli_* metrics: `hz --version` and one cheap read-only operation."""
    samples: dict[str, dict[str, list[dict[str, float]]]] = {name: {"start": [], "op": []} for name in variants}
    for turn in range(rounds + 1):  # the first round compiles bytecode and is dropped
        for name in sorted(variants, reverse=bool(turn % 2)):
            for key, arguments in (("start", VERSION), ("op", OPERATION)):
                sample = run_cli(variants[name], arguments, homes[name])
                if turn:
                    samples[name][key].append(sample)
    return {
        name: {
            f"cli_{key}_{unit}": statistics.median(sample[unit] for sample in values)
            for key, values in kinds.items()
            for unit in ("ms", "cpu_ms", "instructions", "rss_mb")
        }
        for name, kinds in samples.items()
    }


def start(
    running: dict[str, Server],
    variants: dict[str, tuple[str, ...]],
    homes: dict[str, dict[str, str]],
    *arguments: str,
) -> None:
    """Start one server per variant; each is in `running` at once, so a later failure still stops it."""
    for name, hz in variants.items():
        running[name] = Server(hz, arguments, homes[name], Path(homes[name]["HOME"], f"{arguments[0]}.log"))


def measure_api(web: dict[str, Server], rounds: int) -> dict[str, dict[str, float]]:
    """The api_* metrics and each endpoint's median, with the server's own CPU time for one page load."""
    addresses = {name: server.address() for name, server in web.items()}
    time.sleep(5)
    for endpoint in ENDPOINTS:  # fills lazy imports, uncounted
        for address in addresses.values():
            fetch(*address, endpoint)
    before = {name: Usage(server.process.pid) for name, server in web.items()}
    taken: dict[str, dict[str, list[float]]] = {name: {endpoint: [] for endpoint in ENDPOINTS} for name in web}
    for turn in range(rounds):
        for endpoint in ENDPOINTS:
            for name in sorted(web, reverse=bool(turn % 2)):
                taken[name][endpoint].append(fetch(*addresses[name], endpoint))
    report: dict[str, dict[str, float]] = {}
    for name, server in web.items():
        used = Usage(server.process.pid)
        times = [value for values in taken[name].values() for value in values]
        report[name] = {
            "api_p50_ms": percentile(times, 0.5),
            "api_p95_ms": percentile(times, 0.95),
            "api_load_cpu_ms": (used.cpu - before[name].cpu) * 1000 / rounds,
            "api_load_instructions": (used.instructions - before[name].instructions) / rounds,
        } | {f"endpoint {endpoint}": statistics.median(values) for endpoint, values in taken[name].items()}
    return report


def measure_idle(groups: dict[str, dict[str, Server]], idle: float) -> dict[str, dict[str, float]]:
    """The web_* and daemon_* metrics over a window in which nobody asks for anything.

    Raises:
        RuntimeError: If a server ended early.
    """
    time.sleep(30)
    before = {(group, name): Usage(s.process.pid) for group, servers in groups.items() for name, s in servers.items()}
    started = time.perf_counter()
    time.sleep(idle)
    passed = time.perf_counter() - started
    report: dict[str, dict[str, float]] = {name: {} for _, name in before}
    for (group, name), old in before.items():
        now = Usage(groups[group][name].process.pid)
        if now.rss == 0:
            msg = f"The {group} of {name} ended early: {groups[group][name].log.read_text(encoding='utf-8')[-500:]}"
            raise RuntimeError(msg)
        report[name] |= {
            f"{group}_rss_mb": now.rss,
            f"{group}_footprint_mb": now.footprint,
            f"{group}_cpu_pct": (now.cpu - old.cpu) / passed * 100,
            f"{group}_idle_instructions_per_s": (now.instructions - old.instructions) / passed,
        }
    return report


def measure_servers(
    variants: dict[str, tuple[str, ...]], homes: dict[str, dict[str, str]], rounds: int, idle: float
) -> dict[str, dict[str, float]]:
    """Every metric that needs a running web server or background service."""
    groups: dict[str, dict[str, Server]] = {"web": {}, "daemon": {}}
    try:
        start(groups["web"], variants, homes, "ui", "serve", "--port", "0", "--no-browser")
        report = measure_api(groups["web"], rounds)
        start(groups["daemon"], variants, homes, "system", "daemon", "serve", "--foreground")
        for name, values in measure_idle(groups, idle).items():
            report[name] |= values
    finally:
        spent = {group: {name: server.stop() for name, server in servers.items()} for group, servers in groups.items()}
    for name, seconds in spent["daemon"].items():
        report[name]["daemon_with_jobs_cpu_s"] = seconds  # the jobs due in this window started too
    return report


def main() -> None:
    """Measure the variants named on the command line and print one JSON report."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--hz", action="append", required=True, metavar="NAME=PATH")
    parser.add_argument("--rounds", type=int, default=10)
    parser.add_argument("--idle", type=float, default=300, help="Seconds of the idle window; 0 skips the servers.")
    parser.add_argument(
        "--with-real-tools",
        action="store_true",
        help="Let plugins run the real command line tools installed here and use the network; they may act as you.",
    )
    options = parser.parse_args()
    named = dict(value.split("=", 1) for value in options.hz)
    variants = {name: command(hz, real_tools=options.with_real_tools) for name, hz in named.items()}
    with tempfile.TemporaryDirectory(prefix="heinzel-bench-") as folder:
        homes = {name: sandbox(Path(folder).resolve() / name) for name in variants}
        report: dict[str, dict[str, float]] = measure_cli(variants, homes, options.rounds)
        if options.idle:
            for name, values in measure_servers(variants, homes, options.rounds, options.idle).items():
                report[name] |= values
    rounded = {name: {key: round(value, 2) for key, value in values.items()} for name, values in report.items()}
    print(
        json.dumps(
            {
                "load": os.getloadavg()[0],
                "rounds": options.rounds,
                "real_tools": options.with_real_tools,
                "variants": rounded,
            },
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
