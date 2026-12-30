"""A read that fails must never turn into "empty" in a file that is written back later.

The pattern: a `try` that reads a file (or parses its text), an `except` of `OSError`, `ValueError`, a JSON or
validation error, and an empty list, dict, set or default object as the answer. When the list is saved after that, one
failed read (no free file handles, a half file) wipes it. Lists that are written back read through
`heinzel.services.core._durable_state`. Every place below keeps the old pattern on purpose: it is a read that is never
written back, a cache that is fetched again, or a record that is replaced whole. A new place fails this test until it
uses the shared helper or is listed here with its reason.
"""

import ast
import re
from functools import cache

import pytest

from tests._source_files import PARTS, part_of, python_files, text_of, tree_of

pytestmark = pytest.mark.unit

SOURCE = "src/heinzel"
DAMAGE = {
    "OSError", "ValueError", "JSONDecodeError", "ValidationError", "UnicodeDecodeError", "UnicodeError",
    "IOError", "TOMLDecodeError", "Exception", "EnvironmentError",
}  # fmt: skip
WRITES = {
    "write_text", "write_bytes", "dump", "dumps_to", "replace", "rename", "_write", "write", "_write_private",
    "atomic_write", "save", "_save",
}  # fmt: skip
READS = {
    "read_text", "read_bytes", "open", "read", "readlines", "safe_load", "read_file", "loads", "validate_json",
    "model_validate_json",
}  # fmt: skip

PURE_READ = "the pure-read side: every change reads through `_durable_state` and refuses when it can't"
CACHE = "a cache or a note made again: lost, it is fetched or made again"
WHOLE = "a record its writer replaces whole, never read, changed and written back"
RUNTIME = "not a saved list: a process, the network, a pipe, the system's time zone or an app's own file"
SETTINGS = "a switch read from the user's settings file, which this code never writes; unreadable means off"
OPEN_PLAN = (
    "OPEN: a failed read keeps this process's own plan, which it saved last; another server's newer change may go"
)
GATE = "a gate: unreadable means refused or nothing allowed, never more"
INSTALLER = (
    "the installer stops when this can't be read or is cut: a removed plugin is not installed again, a record is kept"
)
USAGE = "reading only; the cut (`_prune`) keeps every line this build can't parse, as it is (`_foreign`)"
PARSE_ONLY = "parses a file hz does not write (a service file, an installed plugin's data); nothing is written back"
SHOWN = "hz's own log, only shown; nothing is written back"
UNUSED_ENTRY = (
    "an entry of `push.json` that does not parse stays in the file and gets no pushes; it is never written over"
)
TOLD = "a note of what was told: a failure leaves the memory of the process and the notice key"
FOUND = "since when a finding stands; lost, it counts as found now, so its notice comes later and never not at all"
NAMED = "the chat is skipped and named; refused if nothing else is found"
LINES = "a journal of lines: a line that does not parse is skipped, a failed read is the caller's or not swallowed"
READ_PARSE = "content that was read completely and does not fit is not a record; a failed read refuses (`read_text`)"
KEPT = "a copy of the file is kept first (`keep_damaged`), then the entries are judged one by one"

NEWS = "only what windows should read anew; lost, the file says that it began afresh, and every window reads all of it"
ONLY_READ = "reading only: nothing is written back, and what can't be read is not shown or not offered"
TOLD_ANEW = "told anew from the journal each night, which keeps every record"
IN_MEMORY = "kept in memory only and read again; what is missing is logged"

ALLOWED: dict[tuple[str, str], str] = {
    ("modules/heinzel/_about_itself.py", "about_itself"): ONLY_READ,
    ("modules/heinzel/_claude_tasks.py", "_json"): PARSE_ONLY,
    ("modules/heinzel/_claude_tasks.py", "last_answer"): PARSE_ONLY,
    ("modules/heinzel/_command_beside.py", "noted"): "no list: unreadable means that hz looks once more",
    ("modules/heinzel/_command_kept.py", "old"): ONLY_READ,
    ("modules/heinzel/_crew_undo.py", "Lasts._read"): ONLY_READ,
    ("modules/heinzel/_crew_undo.py", "Lasts._through"): ONLY_READ,
    ("modules/heinzel/_done_copies.py", "copy_in"): ONLY_READ,
    ("modules/heinzel/_dream_day.py", "_refusals"): ONLY_READ,
    ("modules/heinzel/_dream_life.py", "_points"): TOLD_ANEW,
    ("modules/heinzel/_dream_life.py", "days_told"): TOLD_ANEW,
    ("modules/heinzel/_dream_life.py", "life_told"): ONLY_READ,
    ("modules/heinzel/_dream_life.py", "made_by"): ONLY_READ,
    ("modules/heinzel/_hands_journal.py", "HandsJournal.of"): ONLY_READ,
    ("modules/heinzel/_made_files.py", "MadeThings.made"): "no list: the line says that no copy is kept",
    ("modules/heinzel/_rules.py", "forget_gone"): "nothing is written back: the next look tries that Heinzel again",
    ("modules/heinzel/_skill_states.py", "read_lines"): "a damaged list counts every skill as new: both texts stay",
    ("modules/heinzel/_model_versions.py", "claude_watched.watched"): (
        "what a program printed, not a file: a line that is no JSON says nothing about a model"
    ),
    ("modules/heinzel/_model_names.py", "seen"): "the next answer of a family writes it again",
    ("modules/heinzel/_artifact_memory.py", "recall"): (
        "what a tool said, read again at the next look; lost with it: which numbers the person was told of already"
    ),
    ("modules/heinzel/_artifact_refresh.py", "Refresher._words_for"): (
        "no words of the person: the rule stays as it is, and nothing of the chat is written back"
    ),
    ("modules/heinzel/_artifact_refresh.py", "_had_a_sound"): (
        "a right that can't be read says nothing of a sound: an alert set up again is never louder; nothing is written"
    ),
    ("modules/heinzel/_artifact_refresh.py", "_was_taken_back"): (
        "a page from before that can't be read counts as taken back, so no alert is set up again; nothing is written"
    ),
    ("modules/heinzel/_own_looks.py", "Looks._read"): (
        "whether something was so at the last look; the next one notes it anew, and as a first look it wakes nobody"
    ),
    ("modules/heinzel/_page_fetch.py", "_more_roots"): "macOS's own list, never written; empty: fewer are believed",
    ("modules/heinzel/_runs_on.py", "last_answer"): ONLY_READ,
    ("modules/heinzel/_senses.py", "heard"): "reads lines it was handed, no file; one that does not parse is skipped",
    ("modules/heinzel/_senses.py", "look_around.read"): IN_MEMORY,
    ("modules/heinzel/_senses.py", "on_waking"): ONLY_READ,
    ("modules/heinzel/_senses.py", "read_sheet"): IN_MEMORY,
    ("modules/heinzel/_shared_list.py", "SharedList._read"): (
        "one file, no list: it is noted as unread, keeps what the list knew of it, and is read again at the next look"
    ),
    ("modules/heinzel/_skill_learn.py", "switched_on"): (
        "a setting, no list, and only read: unreadable counts as off, so nothing is written by itself"
    ),
    ("modules/heinzel/_skill_learn.py", "typed"): (
        "a message that can't be read is no source for a skill; the talk itself is never written here"
    ),
    ("modules/heinzel/_skill_shelf.py", "SkillShelf._look_again"): (
        "it stays as it was until it can be read again, and `problems` names it"
    ),
    ("modules/heinzel/_skill_shelf.py", "SkillShelf._version"): (
        "a version is written once and never over; None counts as unread, and as marked"
    ),
    ("modules/heinzel/_skill_laid.py", "laid_out"): CACHE,
    ("modules/heinzel/_skill_text.py", "_fields"): (
        "no file: the text was read completely, and a head that makes no sense raises"
    ),
    ("modules/heinzel/_native_memory.py", "remembered"): (
        "a widget's own counter, no list of the person's: a damaged one begins anew at its start"
    ),
    ("heads/web/_widget_cards.py", "_enabled"): "no list: a feature whose setting can't be read is off",
    ("modules/heinzel/_space_record.py", "SpaceRecord._copied"): "no list: Undo says that no copy is kept",
    ("modules/heinzel/_space_record.py", "SpaceRecord._kept"): ONLY_READ,
    ("modules/heinzel/_space_record.py", "SpaceRecord._same"): "unreadable counts as different: one more is kept",
    ("modules/heinzel/_space_record.py", "SpaceRecord._came"): "what hz can't read no command reads; it is asked again",
    ("modules/heinzel/_turn_done.py", "subject_of"): "parses an answer it was handed, no file",
    ("heads/cli/_completion.py", "end_old"): "a shell's script, no list: the person reads which file failed and why",
    ("heads/install.py", "excluded_plugins"): INSTALLER,
    ("modules/system/notify/_store.py", "Store._found_before"): FOUND,
    ("modules/heinzel/_next_in_line.py", "hand_on"): "no list: nothing begins, and the message still waits in its chat",
    ("modules/system/notify/_told.py", "remember"): TOLD,
    ("modules/system/notify/_told.py", "told_names"): TOLD,
    ("modules/system/runner/chat/_find.py", "naming"): NAMED,
    ("modules/ai/_usage.py", "UsageLedger._foreign"): USAGE,
    ("heads/_desktop_release.py", "_accepted"): RUNTIME,
    ("heads/web/_terminal.py", "_owner"): RUNTIME,
    ("heads/web/_terminal.py", "_control"): RUNTIME,
    ("modules/ai/_usage.py", "UsageLedger._parsed"): USAGE,
    ("services/ai/_usage_gone.py", "ends_in_half_a_line"): "a look at the last byte; the line is added all the same",
    ("services/ai/_usage_gone.py", "_row"): "one line: it stays in the file as it is, and the file was read before",
    ("modules/ai/access/_chatgpt.py", "_stored_fields"): RUNTIME,
    ("modules/ai/access/_mcp_stdio.py", "StdioMcp._take"): RUNTIME,
    ("modules/org/_attention_store.py", "_facts_of"): KEPT,
    ("modules/org/_reminder_service.py", "_recorded_executable"): PARSE_ONLY,
    ("modules/system/_tagged_notes.py", "_kept"): CACHE,
    ("modules/system/bookmark/_service.py", "BookmarkService._favicon"): CACHE,
    ("modules/system/place/_asked.py", "AskedFile._change"): "nothing is written; the next question finds its try",
    ("modules/system/place/_asked.py", "AskedFile._read"): CACHE,
    ("modules/system/place/_asked.py", "AskedFile.read"): "only read; what writes it back uses `_read`",
    ("modules/system/place/_asked.py", "AskedFile.turn"): "None is no turn, so nothing is asked",
    ("modules/system/place/_kept.py", "PlaceFiles.known"): CACHE,
    ("modules/system/place/_kept.py", "PlaceFiles._read_switches"): "all off when damaged, after a copy is kept",
    ("modules/system/claude/_account.py", "_told"): RUNTIME,
    ("modules/system/claude/_client.py", "message_of"): RUNTIME,
    ("modules/system/claude/_diary.py", "Diary._read"): CACHE,
    ("modules/system/claude/_known_lists.py", "KnownLists._stamp"): CACHE,
    ("modules/system/claude/_oauth.py", "_claims"): RUNTIME,
    ("modules/system/claude/_oauth.py", "_said"): RUNTIME,
    ("modules/system/daemon/_runtime.py", "tail"): SHOWN,
    ("modules/system/notify/_push.py", "Pusher.devices_in"): UNUSED_ENTRY,
    ("modules/system/plugin/_service.py", "PluginService.history"): LINES,
    ("modules/system/runner/_claude.py", "_auth_status"): RUNTIME,
    ("modules/system/runner/_claude.py", "_events"): RUNTIME,
    ("modules/system/runner/chat/_store.py", "ChatStore.proposals"): LINES,
    ("modules/system/state/_streams.py", "_lines"): LINES,
    ("modules/system/state/_streams.py", "problems"): LINES,
    ("modules/system/updater/_announced.py", "plugin_commit"): PARSE_ONLY,
    ("modules/system/write/_service.py", "WriteLog._entries"): LINES,
    ("modules/telemetry/_service.py", "_parse"): LINES,
    ("modules/telemetry/_service.py", "_parsed"): LINES,
    ("services/install/_trusted_profile.py", "profile_artifacts"): RUNTIME,
    ("services/core/_claude_wire.py", "_parts"): RUNTIME,
    ("services/core/_claude_wire.py", "results"): RUNTIME,
    ("services/session/_spine_tail.py", "_scanned"): "None: ask `SessionStore.read`; that says what is wrong",
    ("services/session/_tool_presentation.py", "pre_parsed"): RUNTIME,
    ("_testing_fakes.py", "install_fake_release.now"): RUNTIME,
    ("heads/_desktop_previous.py", "_read"): "no app to put back then: the new one stays, and no list is written back",
    ("heads/_desktop_release.py", "_refuse_withdrawn"): RUNTIME,
    ("heads/_harness_install.py", "_receipts"): PURE_READ,
    ("heads/_tool_install.py", "_wheel_python_requirement"): RUNTIME,
    ("heads/bootstrap.py", "_app_declined"): WHOLE,
    ("heads/web/_resume.py", "_drain"): RUNTIME,
    ("heads/web/_terminal.py", "_Terminal._readable"): RUNTIME,
    ("modules/ai/_usage.py", "UsageLedger.entries"): PURE_READ,
    ("modules/heinzel/_cut_off.py", "_messages"): "what a program printed, no file: its last line may be half a line",
    ("modules/heinzel/_job_place_tools.py", "_checked"): "what a model wrote, told to it as wrong and never kept",
    ("modules/heinzel/_job_left.py", "left_runs"): "a note of a run that goes on; unreadable, it names nothing to end",
    ("modules/heinzel/_job_left.py", "at_work"): "the same notes, only counted; each run writes and removes its own",
    ("modules/heinzel/_job_left.py", "going"): "the same notes, only read; a run whose Heinzel is gone ends by itself",
    ("modules/heinzel/_folder_space.py", "servers"): "git's settings, never written: unreadable, git signs in nowhere",
    ("modules/heinzel/_note_book.py", "NoteBook._by_the_way"): "only the lock: whoever holds it does the same instead",
    ("modules/heinzel/_note_head.py", "_as_hz_writes_it"): "no head as hz writes it: it is then read as any YAML",
    ("modules/heinzel/_note_head.py", "_fields"): (
        "the file was read completely; a head that makes no sense is `broken`, and hz never writes over that file"
    ),
    ("modules/heinzel/_thing_folder.py", "_content"): "a file of the person's folder that hz only reads: told as gone",
    ("modules/heinzel/_thing_tools.py", "words_of_the_person"): "a message that is gone counts as no word of theirs",
    ("modules/heinzel/_turn_history.py", "kept_summary"): (
        "the summary before it is taken, the messages since then are read again; a new one is added, none is replaced"
    ),
    ("modules/heinzel/_turn_history.py", "lines_added"): (
        "only read: the line is missing in this one answer and stays in the chat's journal, which only grows"
    ),
    ("modules/heinzel/_yes_order.py", "said_right_before"): (
        "only read: without the answer before it hz presses for nothing, and the yes is answered as any message"
    ),
    ("modules/ai/_usage.py", "UsageLedger.record"): "recording never fails the run; the entry is then not written",
    ("modules/ai/access/_chatgpt.py", "host_id"): WHOLE,
    ("modules/ai/access/_discovery.py", "ModelCache.keep"): CACHE,
    ("modules/ai/access/_discovery.py", "ModelCache.load"): CACHE,
    ("modules/ai/access/_engine_history.py", "SessionHistory.load"): CACHE,
    ("modules/ai/access/_service.py", "ResultStore.load"): CACHE,
    ("modules/graph/_schedule.py", "local_zone"): RUNTIME,
    ("modules/heinzel/_calendar_heinzel.py", "ChosenCalendarHeinzel._chosen"): WHOLE,
    ("modules/org/_attention_store.py", "forget"): "removes the newer facts; nothing is read back from what is removed",
    ("modules/org/_reminder_service.py", "_written_for"): RUNTIME,
    ("modules/org/_selection.py", "CalendarChoice.excluded"): PURE_READ,
    ("modules/org/_steady.py", "LastGood._all"): CACHE,
    ("modules/org/_steady.py", "LastGood._write"): CACHE,
    ("modules/system/_channel_file.py", "ChannelFile.app"): RUNTIME,
    ("modules/system/_channel_file.py", "ChannelFile.plugins"): RUNTIME,
    ("modules/system/_channel_file.py", "ChannelFile.stable"): RUNTIME,
    ("modules/system/_channel_list.py", "ChannelList._kept"): CACHE,
    ("modules/system/_release_index.py", "_read"): CACHE,
    ("modules/system/_service.py", "release_time"): RUNTIME,
    ("modules/system/_startup_adoption.py", "_history"): CACHE,
    ("modules/system/_startup_adoption.py", "_note"): CACHE,
    ("modules/system/_startup_adoption.py", "_old_record"): CACHE,
    ("modules/system/claude/_scan.py", "_frontmatter"): RUNTIME,
    ("modules/system/claude/_switch.py", "SwitchStore.read"): GATE,
    ("modules/system/client/_devices.py", "Devices.nobody"): GATE,
    ("modules/system/client/_devices.py", "Devices.paired"): PURE_READ,
    ("modules/system/client/_mcp_tokens.py", "McpTokens.tokens"): PURE_READ,
    ("modules/system/daemon/_lifecycle_repair.py", "LifecycleRepair._units_match_record"): RUNTIME,
    ("modules/system/daemon/_runtime.py", "held"): RUNTIME,
    ("modules/system/daemon/_schedule.py", "local_zone"): RUNTIME,
    ("modules/system/daemon/_service.py", "DaemonService._handover_marker_valid"): RUNTIME,
    ("modules/system/daemon/_service.py", "DaemonService._read_state"): WHOLE,
    ("modules/system/daemon/_service.py", "DaemonService._rearm_handover_locked"): RUNTIME,
    ("modules/system/daemon/_service.py", "_platform_boot_identity"): RUNTIME,
    ("modules/system/lifecycle/_service.py", "WebService._record"): WHOLE,
    ("modules/system/lifecycle/_supervision.py", "redirect_supervised_log"): RUNTIME,
    ("modules/system/notify/_macos.py", "bundle_version"): RUNTIME,
    ("modules/system/notify/_push.py", "Pusher._can_seal"): RUNTIME,
    ("modules/system/notify/_push.py", "Pusher.install_key"): "a damaged key is made and enrolled again, by design",
    ("modules/system/notify/_removal.py", "_receipt"): READ_PARSE,
    ("modules/system/notify/_removal.py", "forget_in_archives"): (
        "an archive that was read completely and makes no sense goes whole when a Heinzel is deleted (ADR 0148)"
    ),
    ("modules/system/notify/_store.py", "Store.looked_at"): CACHE,
    ("modules/system/notify/_store.py", "Store.native_problem"): CACHE,
    ("modules/system/notify/_store.py", "Store.native_refused_at"): CACHE,
    ("modules/system/notify/_store.py", "Store.watched_at"): CACHE,
    ("modules/system/notify/_upkeep.py", "forget_strays"): CACHE,
    ("modules/system/plugin/_feed.py", "load_feed"): CACHE,
    ("modules/system/plugin/_needs.py", "NeedsMemory.__init__"): CACHE,
    ("modules/system/plugin/_service.py", "PluginService._restore_catalog"): WHOLE,
    ("modules/system/plugin/_setup.py", "SetupService._state"): PURE_READ,
    ("modules/system/plugin/_stall_guard.py", "StallGuard._record"): CACHE,
    ("modules/system/runner/chat/_answered.py", "_ended"): "a list that can't be read is left as it is, and logged",
    ("modules/system/runner/chat/_removal.py", "_whose"): (
        "nothing is written back: a chat that can't be read stays, and its person is asked about it"
    ),
    ("modules/system/runner/chat/_words.py", "_write_over"): "a line that can't be read is left as it is",
    ("modules/system/runner/chat/_second_look.py", "look_again"): "read only to look once more; the change is done",
    ("modules/system/runner/chat/_store.py", "ChatStore.take_mcp_approval"): RUNTIME,
    ("modules/system/skill/_export.py", "Exporter._table"): PURE_READ,
    ("modules/system/ui/_service.py", "UiService._selected"): SETTINGS,
    ("modules/system/ui/_service.py", "UiService.chosen"): SETTINGS,
    ("modules/system/updater/_adapter_state.py", "FileInstallationState.home_file"): WHOLE,
    ("modules/system/updater/_adapter_state.py", "FileInstallationState.update_owner"): WHOLE,
    ("modules/system/updater/_announced.py", "ToolSnapshot.expected"): RUNTIME,
    ("modules/system/updater/_announced.py", "_read_change"): RUNTIME,
    ("modules/system/updater/_announced.py", "installed_commit"): RUNTIME,
    ("modules/system/write/_service.py", "WriteLog._allowances"): PURE_READ,
    ("modules/telemetry/_service.py", "TelemetryService._entries"): WHOLE,
    ("services/ai/_local_mind_program.py", "MindProgram._listen"): (
        "a pipe, no file: a line the small program said; one that is broken ends it, and whoever waits is told"
    ),
    ("services/ai/_models.py", "_kept"): CACHE,
    ("services/ai/_models.py", "_unanswered"): PURE_READ,
    ("services/core/_desktop_update_failure.py", "_write"): WHOLE,
    ("services/core/_done_notes.py", "DoneNotes.settle"): LINES,
    ("services/core/_heinzel_news.py", "_read"): NEWS,
    ("services/core/_heinzel_news.py", "tell"): NEWS,
    ("services/core/_desktop_update_failure.py", "desktop_update_failure"): WHOLE,
    ("services/core/_desktop_update_promise.py", "promise_update_on_quit"): WHOLE,
    ("services/core/_github_limit.py", "waits_until"): CACHE,
    ("services/install/_chosen_wheel.py", "_followed_dev"): RUNTIME,
    ("services/install/_installation_continuity.py", "_metadata"): RUNTIME,
    ("services/install/_installation_continuity.py", "matches"): RUNTIME,
    ("services/install/_release.py", "ReleaseCache._read"): CACHE,
    ("services/install/_tool_python.py", "PythonNeed.read"): WHOLE,
    ("services/install/_trusted_profile.py", "core_release"): RUNTIME,
    ("services/install/_trusted_profile.py", "local_profile"): RUNTIME,
    ("services/install/_trusted_profile.py", "local_wheel"): RUNTIME,
    ("modules/system/daemon/_scheduler.py", "Scheduler._stored"): KEPT,
    ("modules/system/doctor/_self_heal.py", "_load"): CACHE + " (the counters of repair tries)",
    ("modules/system/lifecycle/_service.py", "WebService.restart_job"): RUNTIME,
    ("services/core/_durable_state.py", "read_text"): "the helper itself: its handler refuses through `_refuse`",
    ("services/core/_durable_state.py", "keep_damaged"): "the helper itself: a copy that can't be made refuses",
    ("modules/system/_channel_file.py", "ChannelFile._last"): GATE,
    ("modules/system/updater/_update_channels.py", "UpdateChannels._by_hand"): GATE,
    ("modules/system/updater/_schedule.py", "Schedule._read"): OPEN_PLAN,
}  # fmt: skip


def _names(node: ast.expr | None) -> set[str]:
    if node is None:
        return {"Exception"}
    return {
        n.id if isinstance(n, ast.Name) else n.attr for n in ast.walk(node) if isinstance(n, (ast.Name, ast.Attribute))
    }


def _called(nodes: list[ast.stmt]) -> set[str]:
    found: set[str] = set()
    for statement in nodes:
        for node in ast.walk(statement):
            if isinstance(node, ast.Call):
                function = node.func
                found.add(function.attr if isinstance(function, ast.Attribute) else getattr(function, "id", ""))
    return found


def _reads(nodes: list[ast.stmt]) -> bool:
    """Whether the statements read something: a known read, or any call named like one (a helper)."""
    return any(
        name in READS or bool({"read", "load", "slurp"} & set(name.lower().split("_"))) for name in _called(nodes)
    )


def _raises(nodes: list[ast.stmt]) -> bool:
    """Whether the handler refuses: it raises, or hands the error on."""
    return any(isinstance(node, ast.Raise) for statement in nodes for node in ast.walk(statement))


def _nothing(value: ast.expr | None) -> bool:
    """A value that stands for "no list": None, an empty collection, a `{}` text, or an object made from the path."""
    if value is None or isinstance(value, ast.Constant):
        return value is None or value.value in {None, "", "{}", "[]", "null", b"", 0}
    if isinstance(value, ast.Tuple):
        return all(_nothing(item) for item in value.elts)
    if isinstance(value, (ast.List, ast.Dict, ast.Set)):
        return not (getattr(value, "elts", None) or getattr(value, "keys", None))
    if isinstance(value, ast.Call):  # `set()`, `dict()`, `cls(path)`, `State(path)`
        return len(value.args) + len(value.keywords) <= 1
    return False


def _swallows(handler: ast.ExceptHandler) -> bool:
    """Whether the handler turns the error into "nothing": it passes or answers empty, None or a default object."""
    for statement in handler.body:
        if isinstance(statement, ast.Pass | ast.Continue) or (
            isinstance(statement, ast.Expr) and not _raises([statement])
        ):
            continue
        if isinstance(statement, ast.Return) and _nothing(statement.value):
            continue
        if isinstance(statement, (ast.Assign, ast.AnnAssign)) and _nothing(statement.value):
            continue
        return False
    return True


def _damage(names: set[str]) -> bool:
    """A read error other than "the file is missing" (which is rightly empty)."""
    return bool(names & DAMAGE) or ("FileNotFoundError" in names and bool(names & {"PermissionError", "OSError"}))


def _writes(tree: ast.AST) -> bool:
    return any(
        isinstance(node, ast.Call) and (getattr(node.func, "attr", getattr(node.func, "id", "")) in WRITES)
        for node in ast.walk(tree)
    )


class _Places(ast.NodeVisitor):
    def __init__(self, relative: str) -> None:
        self.relative = relative
        self.scope: list[str] = []
        self.functions = 0
        self.classes: list[bool] = []
        self.places: set[tuple[str, str]] = set()

    def _place(self) -> None:
        if self.classes and not self.classes[-1]:
            return  # a class that never writes keeps nothing to lose
        self.places.add((self.relative, ".".join(self.scope)))

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.scope.append(node.name)
        self.classes.append(_writes(node))
        self.generic_visit(node)
        self.classes.pop()
        self.scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.scope.append(node.name)
        self.functions += 1
        self.generic_visit(node)
        self.functions -= 1
        self.scope.pop()

    visit_AsyncFunctionDef = visit_FunctionDef  # type: ignore[assignment]  # noqa: N815

    def visit_Try(self, node: ast.Try) -> None:
        if self.functions and _reads(node.body):
            for handler in node.handlers:
                if _damage(_names(handler.type)) and not _raises(handler.body) and _swallows(handler):
                    self._place()
        self.generic_visit(node)

    def visit_With(self, node: ast.With) -> None:
        if self.functions and _reads(node.body):
            for item in node.items:
                call = item.context_expr
                suppressed = isinstance(call, ast.Call) and "suppress" in _called([ast.Expr(call)])
                if suppressed and _damage({n for arg in call.args for n in _names(arg)}):  # type: ignore[attr-defined]
                    self._place()  # `suppress` turns the error into nothing by itself
        self.generic_visit(node)


WRITE = re.compile(rf"\b(?:{'|'.join(sorted(WRITES))})\b")
CATCH = re.compile(
    rf"\bexcept\b(?:\s*:|[^:]*\b(?:{(names := '|'.join(sorted({*DAMAGE, 'FileNotFoundError'})))})\b)"
    rf"|\bsuppress\b[^:]*\b(?:{names})\b"
)
"""A handler or a `suppress` of a read error, also over several lines; a file without one holds no such place."""


def may_hold_one(text: str) -> bool:
    """Whether a file is worth parsing: it names a write, and catches a read error."""
    return bool(WRITE.search(text) and CATCH.search(text))


@cache
def found_places(part: int) -> set[tuple[str, str]]:
    """Every (file, function) in a part of hz whose failed read becomes an empty answer."""
    places: set[tuple[str, str]] = set()
    for file in python_files(SOURCE):
        if part_of(file) == part and may_hold_one(text_of(file)):
            places |= places_in(tree_of(file), file.removeprefix(f"{SOURCE}/"))
    return places


def places_in(tree: ast.Module, relative: str) -> set[tuple[str, str]]:
    """The places in one file: a swallowed read error, in a file that also writes."""
    if not _writes(tree):
        return set()
    visitor = _Places(relative)
    visitor.visit(tree)
    return visitor.places


@pytest.mark.parametrize("part", PARTS)
def test_a_failed_read_is_not_an_empty_list_unless_it_is_listed_with_its_reason(part):
    places = found_places(part)
    assert sorted(places - ALLOWED.keys()) == [], (
        "a failed read answers 'empty' here; if the list is written back later, read it with "
        "heinzel.services.core._durable_state.load, else list the place in ALLOWED with the reason"
    )


@pytest.mark.parametrize("part", PARTS)
def test_every_listed_place_still_exists(part):
    listed = {place for place in ALLOWED if part_of(f"{SOURCE}/{place[0]}") == part}
    assert sorted(listed - found_places(part)) == [], "remove the places that no longer hold the pattern"


def test_every_reason_is_given():
    assert all(len(reason) > 10 for reason in ALLOWED.values())


WRITES_BACK = """
def save(path, data):
    path.write_text(json.dumps(data))
"""
BAD = {
    "continue in a loop": """
def find(paths):
    for p in paths:
        try:
            data = json.loads(p.read_text())
        except OSError:
            continue
        if data:
            return data
""",
    "pass in a loop": """
def find(paths):
    out = []
    for p in paths:
        try:
            out.append(json.loads(p.read_text()))
        except OSError:
            pass
    return out
""",
    "model_validate_json of text read outside": """
def load(p):
    text = p.read_text()
    try:
        return State.model_validate_json(text)
    except ValueError:
        return State()
""",
    "empty list": """
def tokens(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return []
""",
    "preset, then pass": """
def add(p, x):
    data = {}
    try:
        data = json.loads(p.read_text())
    except (OSError, ValueError):
        pass
    data[x] = 1
""",
    "contextlib.suppress": """
def add(p, x):
    data = {}
    with contextlib.suppress(OSError, ValueError):
        data = json.loads(p.read_text())
    data[x] = 1
""",
    "empty object with an argument": """
def load(p):
    try:
        return State(p, json.loads(p.read_text()))
    except (OSError, ValueError):
        return State(p)
""",
    "None, then `or {}`": """
def load(p):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None
""",
    "annotated assignment": """
def add(p, x):
    try:
        data = json.loads(p.read_text())
    except (OSError, ValueError):
        data: dict[str, int] = {}
""",
    "read through a helper": """
def load(p):
    try:
        return private_read(p)
    except (OSError, ValueError):
        return {}
""",
    "a preset text": """
def load(p):
    try:
        text = p.read_text()
    except OSError:
        text = '{}'
    return json.loads(text)
""",
    "missing or no permission": """
def load(p):
    try:
        return json.loads(p.read_text())
    except (FileNotFoundError, PermissionError):
        return {}
""",
}
GOOD = {
    "only a missing file is empty": """
def tokens(path):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return []
""",
    "the error is raised on": """
def tokens(path):
    try:
        return json.loads(path.read_text())
    except OSError as error:
        raise Refused() from error
""",
}
TWO_CLASSES = """
class A:
    def load(self):
        try:
            return json.loads(self.p.read_text())
        except (OSError, ValueError):
            return {}
    def save(self):
        self.p.write_text('x')
class B:
    def load(self):
        try:
            return json.loads(self.q.read_text())
        except (OSError, ValueError):
            return {}
    def save(self):
        self.q.write_text('x')
"""


@pytest.mark.parametrize("name", BAD)
def test_the_guard_sees_each_form_of_the_mistake(name):
    text = BAD[name] + WRITES_BACK
    assert may_hold_one(text), "the look at the text would leave the file out"
    assert places_in(ast.parse(text), "x.py"), name


@pytest.mark.parametrize("name", GOOD)
def test_the_guard_lets_the_right_forms_pass(name):
    assert places_in(ast.parse(GOOD[name] + WRITES_BACK), "x.py") == set(), name


def test_a_file_that_never_writes_has_nothing_to_lose():
    assert not may_hold_one(BAD["empty list"])
    assert places_in(ast.parse(BAD["empty list"]), "x.py") == set()


def test_two_classes_with_the_same_function_name_are_two_places():
    assert places_in(ast.parse(TWO_CLASSES), "x.py") == {("x.py", "A.load"), ("x.py", "B.load")}


@pytest.mark.parametrize("handler", ["except:", "except (\n    OSError\n) as error:", "except* ValueError:"])
def test_the_look_at_the_text_sees_every_way_to_write_a_handler(handler):
    assert may_hold_one(f"path.write_text(x)\ntry:\n    pass\n{handler}\n    pass\n")
    assert not may_hold_one(handler), "nothing is written"
