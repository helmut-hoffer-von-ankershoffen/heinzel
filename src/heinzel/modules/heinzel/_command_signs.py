"""Signs in for git in the fence of a folder; no key and no Keychain comes within its reach (ADR 0224).

A command in the fence has let go of launchd, so it reaches neither the Keychain nor the ssh agent, and it reads no key
in the person's home. But a job in a folder shall push with the sign-in this Mac has. So git asks a small program of hz
(`ASKS`), that asks the keeper of the command over a socket in the command's own home, and the keeper, outside the
fence, does one of two things and nothing else:

- `credential get`: ask the person's own git for the sign-in to a web server. git in the fence hears it, as it would
  anywhere else.
- `ssh`: run ssh for git itself, with the command's own pipes. No key and no agent comes near the fence.

Both only for the servers of the folder's own remotes, as hz read them before the command began. A rehearsal has no such
socket, and no network: nothing in it can sign in or send.

The keeper loads this file by its place, without hz: only the standard library is here.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import array
import contextlib
import json
import os
import re
import signal
import socket
import subprocess
import threading

TYPE_CHECKING = False
if TYPE_CHECKING:  # `typing` alone takes longer to load than all the rest
    from collections.abc import Iterable

PLACE = "sign-in"
"""The socket, in the home of the command."""
PROGRAM = "hz-sign-in"
"""What git calls, in the `bin` of that home."""
SSH = "/usr/bin/ssh"
SECONDS = 60.0
"""How long the person's git may take to find a sign-in, and a question to arrive."""
MOST = 16 * 1024
_SERVES = re.compile(r"git-(?:upload-pack|receive-pack|upload-archive) '[^'\n]*'")
"""What git runs at the other end, and nothing else is."""
_PLAIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@:-]{0,250}")
"""A server, with a name to sign in as and a port if it has them; never an option of ssh."""

ASKS = """\
import array, json, os, socket, sys
words = sys.argv[1:]
ask = {"words": words, "protocol": os.environ.get("GIT_PROTOCOL", "")}
if words[:1] == ["credential"]:
    ask["said"] = sys.stdin.read(4096)
os.chdir(os.environ["HOME"])
line = socket.socket(socket.AF_UNIX)
try:
    line.connect("sign-in")
except OSError:
    sys.exit("hz: there is no sign-in here")
line.sendmsg([json.dumps(ask).encode()], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [0, 1, 2]))])
line.shutdown(socket.SHUT_WR)
heard = b""
while part := line.recv(65536):
    heard += part
answer = json.loads(heard or b"{}")
sys.stdout.write(answer.get("said", ""))
sys.stdout.flush()
sys.exit(answer.get("code", 1))
"""


def _environment() -> "dict[str, str]":
    """Hz's own without what only hz needs, and with a no to every window."""
    kept = {name: value for name, value in os.environ.items() if not name.startswith(("HZ_", "HEINZEL_", "GIT_"))}
    quiet = {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GIT_ASKPASS": "/usr/bin/false"}
    return kept | quiet | {"SSH_ASKPASS": "/usr/bin/false", "SSH_ASKPASS_REQUIRE": "never"}


def _fields(said: str) -> "dict[str, str]":
    return dict(line.split("=", 1) for line in said.splitlines() if "=" in line)


def ssh_words(words: "list[str]", servers: "Iterable[str]") -> "list[str] | None":
    """What ssh is started with for these words of git; None if it is asked for anything else."""
    port, protocol, left = "", False, list(words)
    while len(left) > 2:  # noqa: PLR2004 - the server and what runs there
        if left[:2] == ["-o", "SendEnv=GIT_PROTOCOL"]:
            protocol = True
        elif left[0] == "-p" and left[1].isdigit():
            port = left[1]
        else:
            return None
        left = left[2:]
    if len(left) != 2 or not _PLAIN.fullmatch(left[0]) or not _SERVES.fullmatch(left[1]):  # noqa: PLR2004 - as above
        return None
    if (f"{left[0]}:{port}" if port else left[0]) not in servers:
        return None
    # No forwarding and no command of the person's settings: a fence must not get a way out by them.
    held = ("BatchMode=yes", "ClearAllForwardings=yes", "ForwardAgent=no", "PermitLocalCommand=no", "ControlPath=none")
    options = [part for each in held for part in ("-o", each)]
    options += ["-o", "SendEnv=GIT_PROTOCOL"] if protocol else []
    return [SSH, "-T", *options, *(["-p", port] if port else []), "--", *left]


class SignIn:
    """Answers the programs of one command, on threads of the keeper."""

    def __init__(self, home: str, servers: "dict[str, list[str]]", git: str) -> None:
        """Open the socket; nobody is answered before `begin`. `servers`: those of `https` and of `ssh`."""
        self._servers, self._git, self._running = servers, git, set[subprocess.Popen[bytes]]()
        self._lock, self._over = threading.Lock(), False
        self._line = socket.socket(socket.AF_UNIX)
        before = os.getcwd()  # noqa: PTH109 - pathlib is not loaded here
        os.chdir(home)  # the whole path is longer than a socket's name may be
        try:
            self._line.bind(PLACE)
        finally:
            os.chdir(before)
        self._line.listen(8)

    def begin(self) -> None:
        """Answer from now on; after the command was started, for a thread does not survive a fork."""
        threading.Thread(target=self._serve, name="sign-in", daemon=True).start()

    def end(self) -> None:
        """Answer nobody any more, and end what still runs."""
        with self._lock:
            self._over = True
            running = list(self._running)
        self._line.close()
        for each in running:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                each.send_signal(signal.SIGKILL)

    def _serve(self) -> None:
        while not self._over:
            try:
                line, _ = self._line.accept()
            except OSError:
                return
            threading.Thread(target=self._answer, args=(line,), daemon=True).start()

    def _answer(self, line: socket.socket) -> None:
        with line, contextlib.suppress(OSError, ValueError, TypeError, AttributeError):
            line.settimeout(SECONDS)
            files = array.array("i")
            asked, beside, _, _ = line.recvmsg(MOST, socket.CMSG_SPACE(3 * files.itemsize))
            for level, kind, data in beside:
                if (level, kind) == (socket.SOL_SOCKET, socket.SCM_RIGHTS):
                    files.frombytes(data[: len(data) - len(data) % files.itemsize])
            try:
                said = json.loads(asked)
                words = [str(word) for word in said["words"]]
                answer = (
                    {"code": 0, "said": self.credential(words[1:], str(said.get("said", "")))}
                    if words[:1] == ["credential"]
                    else {"code": self._ssh(words[1:], list(files), str(said.get("protocol", "")))}
                )
            finally:
                for each in files:
                    os.close(each)
            line.sendall(json.dumps(answer).encode())

    def credential(self, words: "list[str]", said: str) -> str:
        """The sign-in to a web server among the folder's remotes, as git asks for it; empty for every other one.

        git also says which sign-in worked and which did not. hz keeps neither: a command must not take one away.
        """
        asked = _fields(said)
        host = asked.get("host", "")
        if words != ["get"] or asked.get("protocol") != "https" or host not in self._servers.get("https", ()):
            return ""
        wanted = {name: asked[name] for name in ("protocol", "host", "path", "username") if name in asked}
        question = "".join(f"{name}={value}\n" for name, value in wanted.items()) + "\n"
        code, answer = self._run([self._git, "credential", "fill"], question.encode())
        found = _fields(answer.decode("utf-8", "replace")) if code == 0 else {}
        return "".join(f"{name}={found[name]}\n" for name in ("username", "password") if name in found)

    def _ssh(self, words: "list[str]", files: "list[int]", protocol: str) -> int:
        argv = ssh_words(words, self._servers.get("ssh", ()))
        if argv is None or len(files) != 3:  # noqa: PLR2004 - its input and both outputs
            return 255
        more = {"GIT_PROTOCOL": protocol} if re.fullmatch(r"version=\d", protocol) else {}
        return self._run(argv, None, files, more)[0]

    def _run(
        self,
        argv: "list[str]",
        question: "bytes | None",
        files: "list[int] | None" = None,
        more: "dict[str, str] | None" = None,
    ) -> "tuple[int, bytes]":
        """Run one program outside the fence, from a folder no command can write in."""
        streams = (
            {"stdin": files[0], "stdout": files[1], "stderr": files[2]}
            if files
            else {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": subprocess.DEVNULL}
        )
        with self._lock:
            if self._over:
                return 1, b""
            process = subprocess.Popen(  # noqa: S603 - git or ssh, with words that were checked
                argv,
                cwd="/",
                env=_environment() | (more or {}),
                start_new_session=True,
                **streams,  # type: ignore[call-overload]
            )
            self._running.add(process)
        try:
            answer, _ = process.communicate(question, timeout=None if files else SECONDS)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            return 1, b""
        finally:
            with self._lock:
                self._running.discard(process)
        return process.returncode, answer or b""
