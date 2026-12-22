"""Chat sessions on disk: one private directory per session in `<state_dir>/chat`, bounded and pruned.

`session.json` holds the conversation and the person's decisions; only the process answering or confirming writes
it, under the session's lock. `proposals.jsonl` holds what the agent proposed; the chat's MCP server, a separate
process, appends to it under its own lock while a message is being answered (ADR 0045).
"""

__lazy_modules__ = [
    "heinzel.modules.system.runner._models",
    "heinzel.modules.system.runner.chat._models",
    "heinzel.modules.system.runner.chat._policy",
]

import contextlib
import fcntl
import json
import os
import re
import secrets
import shlex
import shutil
import stat
import time
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import JsonValue, ValidationError

from heinzel import ActionGate, CurrentUser, HeinzelError, Kernel, OperationLet, ProposedCall, Settings
from heinzel.kernel import McpChatSessions, command_words, operation_path, public_parameters
from heinzel.kernel._browser import BROWSER_MODULE, QUOTED_NOTICE
from heinzel.modules.system.runner._models import RunnerSettings
from heinzel.modules.system.runner.chat._models import (
    ChatAction,
    ChatContext,
    ChatCosts,
    ChatMessage,
    ChatSession,
    ChatSettings,
    ChatSummary,
)
from heinzel.modules.system.runner.chat._policy import guarded_settings, refusal
from heinzel.services.core._durable_state import StateUnreadableError, read_text
from heinzel.services.session._tool_presentation import whole_command

PRIVATE_DIR = 0o700
PRIVATE_FILE = 0o600
MAX_PROPOSALS = 100
"""Actions an agent may propose in one session; more is refused, so a looping agent can't fill the disk."""
MAX_MESSAGES = 200
"""Messages a session may hold; then it is full and the person opens a new one."""
SESSION = "session.json"
BROWSER_COMMITS = frozenset({"click", "type", "key"})
"""The browser inputs that can be commits; nothing else of the browser is ever proposed."""
BOUND_KINDS = frozenset({"check-in", "heinzel"})
"""Contexts bound to one owner's durable session: the check-in chat, and a Heinzel's actions chat (ADR 0162)."""
PERSONAL_OPERATIONS = frozenset(
    {
        "schedule-control",
        "propose-check-in",
        "publish-draft-workflow",
        "share-draft-link",
        "approve-model-grant",
        "accept-agent-contract",
        "execute-captured-write",
        "deliver-channel-item",
        "approve-connected-read",
        "approve-connected-read-set",
        "approve-agent-schedule",
        "queue-agent-notification",
    }
)
"""The `heinzel` reviews a personal chat may hold; a Heinzel's actions chat may hold none of them.

`deliver-channel-item` and `execute-captured-write` have no operation any more (the connected_channels and
captured_writes previews were deleted): the names stay so a personal chat that still holds such an action loads, and
the action stays behind the approval path, where it fails."""
PROPOSALS = "proposals.jsonl"
LOCK = "session.lock"
LOCK_TRIES = 5
LOCK_PAUSE_SECONDS = 0.05
"""A session held for an instant by a probe is asked for again; one held by a turn is busy after a quarter second."""


def now() -> datetime:
    """The current time, in UTC."""
    return datetime.now(UTC)


def _private_dir(path: Path) -> Path:
    path.mkdir(mode=PRIVATE_DIR, parents=True, exist_ok=True)
    if not stat.S_ISDIR(path.lstat().st_mode):
        msg = "The private chat store is unavailable"
        raise HeinzelError(msg)
    path.chmod(PRIVATE_DIR)
    return path


def _write_private(path: Path, text: str) -> None:
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(12)}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(temporary, flags, PRIVATE_FILE)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.chmod(PRIVATE_FILE)
        temporary.replace(path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            temporary.unlink()


EMPTY_GRACE = timedelta(days=1)
"""How long a chat without a message is a chat still to be used, not yet one to clear first."""


class ChatStore(McpChatSessions):
    """Reads, writes and prunes chat sessions."""

    def __init__(
        self,
        settings: Settings,
        chat: ChatSettings,
        runner: RunnerSettings,
        current: CurrentUser | None = None,
        kernel: Kernel | None = None,
    ) -> None:
        """Keep sessions under the state directory, within the chat settings' bounds.

        `kernel` knows the command behind an action; without one an action shows its name and its arguments.
        """
        self.root = settings.state_dir / "chat"
        self._chat = chat
        self._runner = runner
        self._current = current
        self._kernel = kernel

    def personal_owner(self) -> str:
        """Return the authenticated principal for a personal chat, failing closed if unavailable.

        Raises:
            HeinzelError: If no authenticated owner is available.
        """
        if self._current is None:
            msg = "The personal chat owner is unavailable"
            raise HeinzelError(msg)
        return self._current.principal().id

    def directory(self, session: str) -> Path:
        """The directory of `session`.

        Raises:
            HeinzelError: If `session` is not a session id, or no such session exists.
        """
        if len(session) != 16 or any(c not in "0123456789abcdef" for c in session):  # noqa: PLR2004 - token_hex(8)
            msg = f"{session!r} is not a chat session id; `hz chat list` shows them."
            raise HeinzelError(msg)
        path = self.root / session
        try:
            root_is_directory = stat.S_ISDIR(self.root.lstat().st_mode)
            session_is_directory = stat.S_ISDIR(path.lstat().st_mode)
            session_file_is_regular = stat.S_ISREG((path / SESSION).lstat().st_mode)
        except OSError:
            root_is_directory = session_is_directory = session_file_is_regular = False
        if not root_is_directory or not session_is_directory or not session_file_is_regular:
            msg = f"There is no chat session {session}; `hz chat list` shows them."
            raise HeinzelError(msg)
        return path

    def create(self, context: ChatContext | None, *, personal_session_id: str | None = None) -> ChatSession:
        """A new, empty session, saved; then sessions beyond the retention are removed."""
        owner_id = self.personal_owner() if personal_session_id is not None else None
        session = secrets.token_hex(8)
        _private_dir(self.root)
        _private_dir(self.root / session)
        created = now()
        title = f"{context.kind} {context.ref}".strip() if context else "New chat"
        chat = ChatSession(
            id=session,
            title=title,
            created=created,
            updated=created,
            context=context,
            costs=self.costs([]),
            personal_session_id=personal_session_id,
            personal_owner_id=owner_id,
        )
        self.save(chat)
        self.prune(protect=session)
        return chat

    def load(self, session: str) -> ChatSession:
        """A session with every action its agent proposed so far.

        Raises:
            HeinzelError: If there is no such session, or its file is unreadable.
        """
        path = self.directory(session)
        try:
            chat = ChatSession.model_validate_json((path / SESSION).read_text(encoding="utf-8"))
        except (OSError, ValidationError) as exc:
            msg = (
                f"Chat session {session} can't be read ({exc.__class__.__name__}); "
                f"`hz chat remove {session} --set-aside` moves it away."
            )
            raise HeinzelError(msg) from None
        if chat.id != session:
            msg = f"Chat session {session} holds another session's file; `hz chat remove {session} --set-aside`."
            raise HeinzelError(msg)
        personal = chat.personal_session_id is not None or chat.personal_owner_id is not None
        if personal or (chat.context is not None and chat.context.kind in BOUND_KINDS):
            if self._current is None or chat.personal_session_id is None or chat.personal_owner_id is None:
                msg = "This personal chat has no verified owner binding"
                raise HeinzelError(msg)
            if chat.personal_owner_id != self._current.principal().id:
                msg = "This personal chat is not available to this owner"
                raise HeinzelError(msg)
            if (
                chat.context is not None
                and chat.context.kind in BOUND_KINDS
                and (chat.context.owner_id != chat.personal_owner_id or chat.context.ref != chat.personal_session_id)
            ):
                msg = "This personal chat has an inconsistent session binding"
                raise HeinzelError(msg)
        known = {action.id for action in chat.actions}
        chat.actions += [action for action in self.proposals(session) if action.id not in known]
        for action in chat.actions:  # what the person reads is derived from what runs, never stored text
            self._check_personal_action(chat, action.module, action.operation, action.arguments)
            if action.module == "heinzel" and action.operation in {
                "publish-draft-workflow",
                "share-draft-link",
                "approve-model-grant",
                "accept-agent-contract",
                "execute-captured-write",
                "deliver-channel-item",
                "approve-connected-read",
                "approve-connected-read-set",
                "approve-agent-schedule",
                "queue-agent-notification",
            }:
                # The review remains visible in the action, not in model-visible transcript text.
                action.command = (
                    "Review the bounded standing draft grant and initial release baseline"
                    if action.operation == "publish-draft-workflow"
                    else "Review the complete edited draft, exact revision and link destination"
                    if action.operation == "share-draft-link"
                    else "Review exact channel posting account, destination, scope and full message"
                    if action.operation == "deliver-channel-item"
                    else "Review notification"
                    if action.operation == "queue-agent-notification"
                    else "Review connected read"
                    if action.operation in {"approve-connected-read", "approve-connected-read-set"}
                    else "Review Heinzel schedule"
                    if action.operation == "approve-agent-schedule"
                    else "Review inserting or appending this text, or creating a new slide with it. "
                    "Check the exact target, section/tab and base revision. Current content is not shown."
                    if action.operation == "execute-captured-write"
                    else "Review Heinzel terms"
                    if action.operation == "accept-agent-contract"
                    else "Review model policy"
                )
            elif action.module == BROWSER_MODULE and action.command.endswith(QUOTED_NOTICE):
                # A browser commit runs on a ref and a fingerprint, which tell a person nothing. Its card keeps the
                # sentence hz's own gate wrote when it described the target ("Click button "Send" on ..."), which
                # ends by saying whose words the quoted name is.
                pass
            else:
                action.command = describe(self._kernel, action.module, action.operation, action.arguments)
        chat.costs = self.costs(chat.messages)
        return chat

    def _check_personal_action(
        self, chat: ChatSession, module: str, operation: str, arguments: dict[str, JsonValue]
    ) -> None:
        if chat.context is not None and chat.context.kind == "heinzel":
            # A Heinzel's actions chat holds what `StoreGate.propose` lets its turn propose (ADR 0162), never one
            # of the reviewed approval flows, which have their own surfaces.
            if module == "heinzel" and operation in PERSONAL_OPERATIONS:
                msg = "A Heinzel's actions chat cannot hold that review; it has its own"
                raise HeinzelError(msg)
        elif chat.personal_session_id is not None and (module != "heinzel" or operation not in PERSONAL_OPERATIONS):
            msg = "This personal chat cannot authorize that action"
            raise HeinzelError(msg)
        if module != "heinzel" or ("session_id" not in arguments and operation != "schedule-control"):
            return
        if chat.personal_session_id is None or chat.personal_owner_id is None:
            msg = "This personal action has no verified owner binding"
            raise HeinzelError(msg)
        if arguments.get("session_id") != chat.personal_session_id:
            msg = "This personal action does not match its bound session"
            raise HeinzelError(msg)

    def require(self, session_id: str) -> None:
        """Validate existence without exposing this head's private chat model."""
        self.load(session_id)

    def is_check_in(self, session_id: str) -> bool:
        """Whether a local chat is bound to a durable personal check-in."""
        context = self.load(session_id).context
        return context is not None and context.kind == "check-in" and context.timezone is not None

    def save(self, chat: ChatSession) -> None:
        """Write `chat` atomically, readable by this user only.

        Raises:
            HeinzelError: If the session was removed meanwhile; it is never recreated half.
        """
        folder = self.root / chat.id
        if not folder.is_dir():
            msg = f"Chat session {chat.id} was removed meanwhile; open a new one."
            raise HeinzelError(msg)
        chat.updated = now()
        chat.costs = self.costs(chat.messages)
        _write_private(folder / SESSION, chat.model_dump_json(indent=1) + "\n")

    def save_mcp_approval(self, session: str, action: str, proof: str, expires_at: datetime) -> None:
        """Keep a one-use approval proof private for the MCP consumer; never return it to a head or model."""
        folder = self._mcp_approval_directory(session)
        _write_private(folder / f"{action}.proof", f"{proof}\n{expires_at.isoformat()}")

    def prepare_mcp_approval(self, session: str) -> None:
        """Validate the private handoff location before asking the issuer to create a proof."""
        self._mcp_approval_directory(session)

    def take_mcp_approval(self, session: str, action: str) -> tuple[str, datetime] | None:
        """Atomically consume the private proof for one action while its session lock is held."""
        path = self._mcp_approval_directory(session) / f"{action}.proof"
        try:
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            descriptor = os.open(path, flags)
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                os.close(descriptor)
                return None
            with os.fdopen(descriptor, "r", encoding="ascii") as handle:
                proof, expiry = handle.read(512).splitlines()
            expires_at = datetime.fromisoformat(expiry)
        except FileNotFoundError:
            return None
        except OSError:
            return None
        except ValueError:
            with contextlib.suppress(FileNotFoundError):
                path.unlink()
            return None
        path.unlink()
        if expires_at.tzinfo is None or expires_at.utcoffset() is None:
            return None
        return proof, expires_at

    def remove_mcp_approval(self, session: str, action: str) -> None:
        """Discard any unconsumed handoff proof when an action is declined or resolved."""
        with contextlib.suppress(FileNotFoundError):
            (self._mcp_approval_directory(session) / f"{action}.proof").unlink()

    def _mcp_approval_directory(self, session: str) -> Path:
        """The private handoff directory; reject symlinks so a model cannot redirect bearer storage.

        Raises:
            HeinzelError: If the handoff directory is a symlink or cannot be resolved safely.
        """
        folder = self.directory(session) / "mcp-approvals"
        folder.mkdir(mode=PRIVATE_DIR, exist_ok=True)
        if not stat.S_ISDIR(folder.lstat().st_mode):
            msg = "The private MCP approval store is unavailable"
            raise HeinzelError(msg)
        folder.chmod(PRIVATE_DIR)
        return folder

    def costs(self, messages: list[ChatMessage]) -> ChatCosts:
        """What `messages` cost, the session's cap, and the most the next message may cost."""
        # An answer whose cost wasn't reported (stopped at its timeout, or a runner that doesn't say) counts at its cap.
        spent = round(sum(m.cost_usd if m.cost_usd is not None else (m.budget_usd or 0.0) for m in messages), 6)
        cap = self._chat.session_max_usd
        return ChatCosts(
            spent_usd=spent,
            session_max_usd=cap,
            message_max_usd=round(max(0.0, min(self._runner.ask_max_usd, cap - spent)), 6),
        )

    @contextlib.contextmanager
    def held(self, folder: Path) -> Generator[bool]:
        """Hold a session's lock while the block runs.

        Yields:
            True while holding it; False, without waiting, when another process holds it.
        """
        descriptor = os.open(folder / LOCK, os.O_WRONLY | os.O_CREAT, PRIVATE_FILE)
        with os.fdopen(descriptor, "w") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
                return
            try:
                yield True
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def turn_running(self, session_id: str) -> bool:
        """Whether another holder has the session right now; asked without waiting, and nothing is kept."""
        with self.held(self.directory(session_id)) as free:
            return not free

    def heinzel_actions(self, durable_session: str) -> str:
        """The owner-bound chat a Heinzel's turn proposes into; the newest with room, or a new one (ADR 0162).

        Raises:
            HeinzelError: If the id is not a Heinzel's, or no owner is signed in.
        """
        if re.fullmatch(r"hz-[0-9A-HJKMNP-TV-Z]{26}", durable_session) is None:
            msg = "That is not a Heinzel's chat"
            raise HeinzelError(msg)
        owner = self.personal_owner()
        with self.proposal_request_lock():  # two turns of one Heinzel never make two chats at once
            newest: tuple[datetime, ChatSession] | None = None
            for chat in self._actions_chats(durable_session, owner):
                if len(chat.actions) < MAX_PROPOSALS and (newest is None or chat.created > newest[0]):
                    newest = (chat.created, chat)
            if newest is not None:
                return newest[1].id
            context = ChatContext(kind="heinzel", ref=durable_session, owner_id=owner)
            return self.create(context, personal_session_id=durable_session).id

    def heinzel_actions_chats(self, durable_session: str) -> list[ChatSession]:
        """Every actions chat of one of the owner's Heinzels, oldest first; none before its first proposal."""
        chats = self._actions_chats(durable_session, self.personal_owner())
        return sorted(chats, key=lambda chat: chat.created)

    def _naming(self, session_id: str) -> tuple[list[tuple[Path, ChatSession]], list[tuple[str, str]]]:
        """The chats whose file names `session_id`, and the ones that name it but can't be used.

        A chat that does not name it is no concern of the search, whatever its file holds or whether it can be read.

        Returns:
            The chats found with their folders, and (folder name, why) for each that names the session but can't be
            read now, or does not fit this version (a word of a newer hz).
        """
        found: list[tuple[Path, ChatSession]] = []
        unread: list[tuple[str, str]] = []
        paths = sorted(self.root.glob(f"[!.]*/{SESSION}")) if self.root.is_dir() else []
        for path in paths:
            try:
                text = read_text(path, "A chat") or ""
                if session_id not in text:
                    continue
                found.append((path, ChatSession.model_validate_json(text)))
            except StateUnreadableError as refused:
                unread.append((path.parent.name, str(refused)))
            except ValidationError:
                unread.append((path.parent.name, "it is damaged or from a newer hz"))
        return found, unread

    @staticmethod
    def _unread_chat(unread: list[tuple[str, str]]) -> HeinzelError:
        """The refusal that names the chat that can't be used, and what to do about it."""
        name, why = unread[0]
        msg = f"Chat {name} can't be used now ({why}). `hz chat remove {name} --set-aside` moves it away."
        return HeinzelError(msg)

    def _actions_chats(self, durable_session: str, owner: str) -> list[ChatSession]:
        """The Heinzel's actions chats; a chat that can't be read refuses only when it may be the one asked for.

        Raises:
            HeinzelError: If no chat was found and one that names the session can't be used.
        """
        found: list[ChatSession] = []
        named, _unread = self._naming(durable_session)
        for path, raw in named:
            context = raw.context
            if context is None or context.kind != "heinzel" or context.ref != durable_session:
                continue
            if raw.personal_session_id != durable_session or raw.personal_owner_id != owner:
                continue
            found.append(self.load(path.parent.name))  # a refusal here is about this chat alone
        return found  # a Heinzel may have several: one that can't be read costs at most a new, empty one

    def heinzel_of(self, session_id: str) -> str | None:
        """The Heinzel's chat an actions chat belongs to, from its verified binding; None for any other chat."""
        chat = self.load(session_id)
        if chat.context is None or chat.context.kind != "heinzel":
            return None
        return chat.personal_session_id

    @contextlib.contextmanager
    def answering(self, session_id: str) -> Generator[None]:
        """Hold the session while a Heinzel's turn runs, so the browser relay sees a running turn (ADR 0162).

        Yields:
            Nothing; the session is released afterwards.

        Raises:
            HeinzelError: If another process holds it.
        """
        # The lock only, not the chat: the turn runs as whoever started it, and its chat was checked when it was
        # found for this owner (`heinzel_actions`). A probe (`turn_running`) holds it for an instant: ask again.
        folder = self.directory(session_id)
        for _ in range(LOCK_TRIES - 1):
            with self.held(folder) as holding:
                if holding:
                    yield
                    return
            time.sleep(LOCK_PAUSE_SECONDS)
        with self.held(folder) as holding:
            if not holding:
                msg = f"Chat session {session_id} is busy right now; try again when the current operation is done."
                raise HeinzelError(msg)
            yield

    @contextlib.contextmanager
    def locked(self, session: str) -> Generator[ChatSession]:
        """The session, held exclusively while the block runs, so one process at a time answers or confirms.

        Yields:
            The session, as it is on disk now.

        Raises:
            HeinzelError: If there is no such session, or another process holds it.
        """
        folder = self.directory(session)
        for _ in range(LOCK_TRIES - 1):
            # Another process may hold it for an instant only to ask whether a turn is running (`turn_running`):
            # that must never cost the person their message, so ask again a few times before saying busy.
            with self.held(folder) as holding:
                if holding:
                    yield self.load(session)
                    return
            time.sleep(LOCK_PAUSE_SECONDS)
        with self.held(folder) as holding:
            if not holding:
                msg = f"Chat session {session} is busy right now; try again when the current operation is done."
                raise HeinzelError(msg)
            yield self.load(session)

    def proposals(self, session: str) -> list[ChatAction]:
        """What the agent proposed in `session`, oldest first; unreadable lines are skipped."""
        path = self.root / session / PROPOSALS
        if not path.is_file():
            return []
        actions: list[ChatAction] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            with contextlib.suppress(ValidationError):
                actions.append(ChatAction.model_validate_json(line))
        return actions

    def propose(self, call: ProposedCall) -> str:
        """Append `call` to the session's proposals, as pending, and return its id.

        Raises:
            HeinzelError: If there is no such session, or it has too many proposals.
        """
        chat = self.load(call.session)  # Verify a personal chat owner before opening its proposal file.
        self._check_personal_action(chat, call.module, call.operation, call.arguments)
        path = self.directory(call.session) / PROPOSALS
        descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND, PRIVATE_FILE)
        with os.fdopen(descriptor, "r+", encoding="utf-8") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)  # the agent may call tools in parallel: one id each
            try:
                chat = self.load(call.session)
                if (
                    chat.context is not None
                    and chat.context.kind == "check-in"
                    and any(
                        action.module == "heinzel"
                        and action.operation == "propose-check-in"
                        and action.status in {"pending", "running"}
                        for action in chat.actions
                    )
                ):
                    msg = "This check-in already has an action awaiting a decision or recovery"
                    raise HeinzelError(msg)
                handle.seek(0)
                count = sum(1 for line in handle if line.strip())
                if count >= MAX_PROPOSALS:
                    msg = f"This chat has {count} proposed actions, the most it takes; open a new chat."
                    raise HeinzelError(msg)
                action = ChatAction(
                    id=f"a{count + 1}",
                    tool=call.tool,
                    module=call.module,
                    operation=call.operation,
                    command=call.command,
                    arguments=call.arguments,
                    proposed=now(),
                )
                handle.write(action.model_dump_json() + "\n")
                handle.flush()
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)
        return action.id

    @contextlib.contextmanager
    def proposal_request_lock(self) -> Generator[None]:
        """Serialize idempotent schedule proposal lookup and creation across processes."""
        _private_dir(self.root)
        descriptor = os.open(self.root / ".proposal-requests.lock", os.O_WRONLY | os.O_CREAT, PRIVATE_FILE)
        with os.fdopen(descriptor, "w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def find_proposal(
        self, module: str, operation: str, session_id: str, request_id: str
    ) -> tuple[ChatSession, ChatAction] | None:
        """Find an existing proposal by its operation request id, if any."""
        paths = sorted(self.root.glob(f"[!.]*/{SESSION}")) if self.root.is_dir() else []
        for path in paths:
            with contextlib.suppress(HeinzelError):
                chat = self.load(path.parent.name)
                found = next(
                    (
                        action
                        for action in chat.actions
                        if action.module == module
                        and action.operation == operation
                        and action.arguments.get("session_id") == session_id
                        and action.arguments.get("request_id") == request_id
                    ),
                    None,
                )
                if found is not None:
                    return chat, found
        return None

    def find_personal_chat(self, session_id: str) -> ChatSession | None:
        """Find the single owner-bound chat, refusing ambiguous or unbound legacy associations.

        Raises:
            HeinzelError: If multiple or unbound chats claim this personal session, or a chat can't be read now.
        """
        found: ChatSession | None = None
        named, unread = self._naming(session_id)
        for path, raw in named:
            if (
                raw.context is not None
                and raw.context.kind == "check-in"
                and raw.context.ref == session_id
                and raw.personal_session_id is None
            ):
                msg = "This personal session has an unbound legacy chat; inspect it before continuing"
                raise HeinzelError(msg)
            if raw.personal_session_id != session_id or raw.personal_owner_id != self.personal_owner():
                continue
            if raw.context is not None and raw.context.kind == "heinzel":
                continue  # the Heinzel's actions chat (ADR 0162), not its conversation
            chat = self.load(path.parent.name)
            if found is not None:
                msg = "This personal session has multiple bound chats; inspect them before continuing"
                raise HeinzelError(msg)
            found = chat
        if found is None and unread:
            raise self._unread_chat(unread)
        return found

    def find_context(self, kind: str, ref: str, request_id: str) -> ChatSession | None:
        """Find a scoped chat opened by one idempotency key, if any.

        Raises:
            HeinzelError: If duplicate contexts already exist for this key.
        """
        found: ChatSession | None = None
        for summary in self.sessions():
            context = summary.context
            if context is None or (context.kind, context.ref, context.request_id) != (kind, ref, request_id):
                continue
            if found is not None:
                msg = "More than one chat has this durable-session request id; inspect the chat list before continuing"
                raise HeinzelError(msg)
            found = self.load(summary.id)
        return found

    def sessions(self) -> list[ChatSummary]:
        """Every session, most recently changed first; unreadable ones are left out."""
        summaries: list[ChatSummary] = []
        found: list[Path] = sorted(self.root.glob(f"[!.]*/{SESSION}")) if self.root.is_dir() else []
        for path in found:
            with contextlib.suppress(HeinzelError):
                chat = self.load(path.parent.name)
                summaries.append(
                    ChatSummary(
                        id=chat.id,
                        title=chat.title,
                        updated=chat.updated,
                        messages=len(chat.messages),
                        pending=len(chat.pending),
                        spent_usd=chat.costs.spent_usd,
                        context=chat.context,
                    )
                )
        return sorted(summaries, key=lambda summary: summary.updated, reverse=True)

    def remove(self, session: str, *, set_aside: bool = False) -> None:
        """Delete a session and everything it holds; with `set_aside`, move it to `.ID.damaged-DATE` instead.

        A chat that can't be read is never deleted: `set_aside` moves its folder away without reading it, so the
        searches for a person's chats go on without it, and what it holds stays for the person to look at.

        Raises:
            HeinzelError: If there is no such session, or it can't be moved.
        """
        if set_aside:
            self._set_aside(session)
            return
        with self.locked(session) as chat:
            if chat.personal_session_id is not None:
                msg = "A personal agent's continuous chat cannot be removed separately"
                raise HeinzelError(msg)
            shutil.rmtree(self.directory(session))

    def _set_aside(self, session: str) -> None:
        """Rename the folder of `session` to `.ID.damaged-DATE[-n]` without reading it.

        Raises:
            HeinzelError: If there is no such folder or it can't be renamed.
        """
        self.directory_name(session)
        try:
            self.load(session)
        except HeinzelError:
            pass  # it can't be used: that is what this is for
        else:
            msg = (
                f"Chat session {session} can be read: `hz chat remove {session}` deletes it; --set-aside is for others."
            )
            raise HeinzelError(msg)
        folder = self.root / session
        day = datetime.now(UTC).strftime("%Y%m%d")
        for number in range(1, 10):
            target = self.root / f".{session}.damaged-{day}{'' if number == 1 else f'-{number}'}"
            if not os.path.lexists(target):
                try:
                    folder.rename(target)
                except OSError as exc:
                    msg = f"Chat session {session} could not be moved away: {exc.strerror or type(exc).__name__}."
                    raise HeinzelError(msg) from None
                return
        msg = f"Chat session {session} could not be moved away: too many copies of it exist."
        raise HeinzelError(msg)

    def directory_name(self, session: str) -> None:
        """Check that `session` is a session id of a folder that exists, without reading its file.

        Raises:
            HeinzelError: If `session` is not an id, or no such folder exists.
        """
        if len(session) != 16 or any(c not in "0123456789abcdef" for c in session):  # noqa: PLR2004 - token_hex(8)
            msg = f"{session!r} is not a chat session id; `hz chat list` shows them."
            raise HeinzelError(msg)
        if not (self.root / session).is_dir():
            msg = f"There is no chat session {session}."
            raise HeinzelError(msg)

    def prune(self, *, protect: str | None = None) -> list[str]:  # noqa: C901 - retention and owner isolation
        """Remove sessions unchanged for longer than `keep_days`, and beyond `keep_sessions` the empty ones first.

        A session with an action that still waits for an answer is never removed here, and neither is `protect`
        (the one just made). Over the count, empty sessions go first, the oldest of them, then the oldest of the rest.
        A session is empty for this only when it has been empty for a day: one opened a moment ago in another window
        is a chat still to be used.

        Returns:
            The ids removed.
        """
        if not self.root.is_dir():
            return []
        cutoff = now() - timedelta(days=self._chat.keep_days)
        found: list[tuple[float, Path, str]] = []  # (modified, folder, "waiting" | "empty" | "used")
        for path in self.root.iterdir():
            marker = path / SESSION
            if path.is_dir() and marker.is_file():
                try:
                    chat = self.load(path.name)
                except HeinzelError:
                    continue
                if chat.personal_session_id is not None:
                    continue  # A personal agent's continuous chat is not subject to generic chat retention.
                modified = marker.stat().st_mtime
                abandoned = not chat.messages and datetime.fromtimestamp(modified, UTC) < now() - EMPTY_GRACE
                kind = "waiting" if chat.pending else "empty" if abandoned else "used"
                found.append((modified, path, kind))
            elif path.is_dir() and not path.name.startswith("."):
                with contextlib.suppress(OSError):
                    if any(child.name == SESSION for child in path.iterdir()):  # it has its file: it stays
                        continue
                    if datetime.fromtimestamp(path.stat().st_mtime, UTC) < cutoff:
                        shutil.rmtree(path)  # a session that never got its file
        found.sort(reverse=True)
        excess = len(found) - self._chat.keep_sessions
        beyond = [  # empty ones first, each kind oldest first
            item
            for kind in ("empty", "used")
            for item in reversed(found)
            if item[2] == kind and item[1].name != protect
        ]
        doomed = {path for _, path, _ in beyond[: max(excess, 0)]}
        removed: list[str] = []
        for modified, path, kind in found:
            old = datetime.fromtimestamp(modified, UTC) < cutoff
            if kind == "waiting" or path.name == protect or not (path in doomed or old):
                continue
            with contextlib.suppress(OSError), self.held(path) as holding:
                if holding:  # one that is answering or confirming right now stays, until the next prune
                    shutil.rmtree(path)
                    removed.append(path.name)
        return removed


class StoreGate(ActionGate):
    """The kernel's `ActionGate`: proposals go into the session's store, nothing runs (ADR 0045)."""

    def __init__(self, store: ChatStore, kernel: Kernel) -> None:
        """Record proposals in `store`; `kernel` names the settings a chat may not change."""
        self._store = store
        self._kernel = kernel

    def propose(self, call: ProposedCall) -> str:
        """Record `call` as pending in its session and return its id.

        Raises:
            HeinzelError: If a chat may never run it, there is no such session, or it has too many proposals.
        """
        chat = self._store.load(call.session)
        if call.module == BROWSER_MODULE and (
            call.operation not in BROWSER_COMMITS or not isinstance(call.arguments.get("expected"), str)
        ):
            # Only the browser's own commit path proposes: an input pinned to the target it described (ADR 0162).
            msg = "A browser proposal must be a commit pinned to its described target"
            raise HeinzelError(msg)
        if call.module == "heinzel" and call.operation in {
            "publish-draft-workflow",
            "share-draft-link",
            "approve-model-grant",
            "accept-agent-contract",
            "execute-captured-write",
            "deliver-channel-item",
            "approve-connected-read",
            "approve-connected-read-set",
            "approve-agent-schedule",
            "queue-agent-notification",
        }:
            msg = "Only the human review surface can stage a model policy approval"
            raise HeinzelError(msg)
        if chat.context is not None and chat.context.kind == "check-in":
            arguments = dict(call.arguments)
            arguments.setdefault("timezone", chat.context.timezone)
            if (
                call.module != "heinzel"
                or call.operation != "propose-check-in"
                or chat.context.timezone is None
                or arguments.get("session_id") != chat.context.ref
                or arguments.get("timezone") != chat.context.timezone
            ):
                msg = "This check-in conversation may only propose its bound five-minute schedule"
                raise HeinzelError(msg)
            if any(
                action.module == "heinzel"
                and action.operation == "propose-check-in"
                and action.status in {"pending", "running"}
                for action in chat.actions
            ):
                msg = "This check-in already has an action awaiting a decision or recovery"
                raise HeinzelError(msg)
            call = ProposedCall(
                session=call.session,
                module=call.module,
                operation=call.operation,
                tool=call.tool,
                arguments=arguments,
                command=describe(self._kernel, call.module, call.operation, arguments),
            )
        if reason := refusal(call.module, call.operation, call.arguments, guarded_settings(self._kernel)):
            raise HeinzelError(reason)
        return self._store.propose(call)


def describe(kernel: Kernel | None, module: str, operation: str, arguments: dict[str, JsonValue]) -> str:
    """An action as the command that does the same, built from what runs: `hz system config set org.role lead`.

    What the command line does not have, or not with these arguments, shows its name and each argument.
    """
    found = [] if kernel is None else [(kernel, *one) for one in kernel.lets(OperationLet)]
    for known, record, let in found:
        if record.qualname != module or let.name != operation or not (let.heads is None or "cli" in let.heads):
            continue
        parameters = public_parameters(known, let)
        if set(arguments) <= {parameter.name for parameter in parameters}:
            return whole_command(command_words(operation_path(known, record, let)), parameters, arguments)
    words = [f"{module}.{operation}"]
    for name, value in arguments.items():
        if value is not None:
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            words.append(f"{name}={shlex.quote(text)}")
    return " ".join(words)


def dumps(value: object) -> str:
    """`value` as compact JSON, for results shown in a chat."""
    return json.dumps(value, ensure_ascii=False, default=str)
