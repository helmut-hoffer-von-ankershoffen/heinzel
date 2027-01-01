"""Every module that writes to the disk where hz handles chats says what it keeps of one (ADR 0148).

It looks in the folders of `WHERE` and nowhere else: a store of another part of hz has to be thought of by hand.

Whoever adds a store meets this test: either the store gets a line in `_chat_parts.PARTS`, so that it goes with a chat
that is deleted for good, or it says here why nothing of a chat is in it.
"""

import re
from pathlib import Path
from typing import Final

import pytest

import heinzel
from heinzel.modules.heinzel._chat_parts import MEMORY, PARTS

pytestmark = pytest.mark.unit

SOURCE: Final = Path(heinzel.__file__).parent
WHERE: Final = ("modules/heinzel", "modules/ai", "modules/system/runner", "modules/system/notify", "services/session")
"""Where hz handles what is said in a chat."""
WRITES: Final = re.compile(
    r"\b_?(?:private_write|private_directory|write_private|SelfChatLedger|save_state)\("
    r"|sqlite3\.connect\((?!\":memory:\")|\.write_text\(|\.write_bytes\(|\bos\.O_CREAT\b|\bO_CREAT\b"
    r"|\b(?:mkstemp|mkdtemp|NamedTemporaryFile|TemporaryDirectory)\(|\bopen\([^)\n]*[\"'][wax]b?\+?[\"']"
    r"|\bcopy(?:file|2|tree)\(|\bowner_store\("
)

GOES: Final = {
    "modules/heinzel/_thing_journal.py": "its files and photos",
    "modules/heinzel/_history_fts.py": "what the search knows of it",
    "modules/system/runner/chat/_store.py": "what the AI remembered of it",
    "modules/ai/access/_engine_history.py": "what the AI remembered of it",
    "modules/system/notify/_store.py": "its notices",
    "modules/system/notify/_removal.py": "its notices",
    "modules/heinzel/_commands.py": "its commands and what they printed",
    "modules/heinzel/_command_ending.py": "its commands and what they printed",
    "modules/heinzel/_command_forget.py": "its commands and what they printed",
    "modules/heinzel/_command_keeper.py": "its commands and what they printed",
    "modules/heinzel/_command_kept.py": "its commands and what they printed",
    "modules/heinzel/_command_start.py": "its commands and what they printed",
    "modules/heinzel/_command_store.py": "its commands and what they printed",
    "modules/heinzel/_folder_commands.py": "its commands and what they printed",
    "modules/heinzel/_folder_rehearsal.py": "its commands and what they printed",
    "modules/heinzel/_folder_space.py": "its commands and what they printed",
    "modules/heinzel/_repository_copy.py": "its commands and what they printed",
    "modules/heinzel/_space_record.py": "its commands and what they printed",
    "modules/heinzel/_helper_record.py": "its sub-Heinzels",
    "modules/heinzel/_alert_board.py": "its alerts",
    "modules/heinzel/_own_looks.py": "what it was waiting for",
    "modules/heinzel/_rule_memory.py": "what it was waiting for",
    "modules/heinzel/_artifact_memory.py": "what its widgets show",
    "modules/heinzel/_native_memory.py": "what its widgets show",
    "modules/heinzel/_native_repeat.py": "what its widgets show",
    "modules/heinzel/_note_book.py": "its page and its diary",
    "modules/heinzel/_note_erase.py": "its page and its diary",
    "modules/heinzel/_note_folder.py": "its page and its diary",
    "modules/heinzel/_note_index.py": "its page and its diary",
    "modules/heinzel/_note_versions.py": "its page and its diary",
    "modules/heinzel/_move_home.py": "what its moves left",
    "modules/heinzel/_move_luggage.py": "what its moves left",
    "modules/heinzel/_move_places.py": "what its moves left",
    "modules/heinzel/_move_record.py": "what its moves left",
    "modules/heinzel/_move_store.py": "what its moves left",
    "modules/ai/_usage.py": "its name beside what it used",
}
"""The store and the line in the list that empties it."""
RECORD: Final = {
    "services/session/_session_store.py",
    "services/session/_session_io.py",
    "modules/heinzel/_session_protocol.py",
    "modules/heinzel/_session_repository.py",
}
"""The record itself, which goes last."""
NOTHING: Final = {
    "modules/ai/access/_chatgpt.py": "the name this computer has for the ChatGPT plan",
    "modules/ai/access/_configured.py": "a key of the owner",
    "modules/ai/access/_discovery.py": "which models an AI company has",
    "modules/ai/access/_engine_runner.py": "a temporary folder that goes with the run",
    "modules/ai/access/_file_tools.py": "the pipe to the process that asked",
    "modules/ai/access/_gateway.py": "a temporary folder that goes with the run",
    "modules/ai/access/_service.py": "tests of the AI access",
    "modules/heinzel/_at_work.py": "a lock without content in the folder of the record, with which it goes",
    "modules/heinzel/_between_erased.py": "a lock without content",
    "modules/heinzel/_between_keys.py": "the keys of the connections to the other workspaces",
    "modules/heinzel/_between_notes.py": "copies of the notes of other workspaces, which go with the originals there",
    "modules/heinzel/_between_rounds.py": "locks without content",
    "modules/heinzel/_between_skills.py": "a lock without content",
    "modules/heinzel/_between_store.py": "the connections, who lives there, and of our own notes and Heinzels the ids",
    "modules/heinzel/_calendar_heinzel.py": "the id of the one that speaks for the calendar; passed over once deleted",
    "modules/heinzel/_chat_headings.py": "the headings of its sections, in the folder of its record, which goes",
    "modules/heinzel/_claude_subscription_model.py": "a temporary folder that goes with the run",
    "modules/heinzel/_code_send.py": "a temporary folder with commits of the other place, which goes with the press",
    "modules/heinzel/_dream_lock.py": "a lock with the id in its name, without content",
    "modules/heinzel/_folder_launch.py": "a log of faults by their kind, without words of a chat",
    "modules/heinzel/_folder_runs.py": "a lock without content",
    "modules/heinzel/_input_cursor.py": "how far a team contract has read a tracker",
    "modules/heinzel/_input_receipts.py": "a key of the owner; the receipts are in the record",
    "modules/heinzel/_job_left.py": "ids and process numbers, while a run goes on and until a minute after",
    "modules/heinzel/_key_total.py": "what the owner's own key has cost, by ids and amounts",
    "modules/heinzel/_making/start.py": "the pipe to the process that asked",
    "modules/heinzel/_message_journal.py": "what Heinzels wrote each other; the question says that it stays",
    "modules/heinzel/_model_names.py": "the names of models",
    "modules/heinzel/_note_lock.py": "a lock without content",
    "modules/heinzel/_model_versions.py": "the names of models that are gone or that answered, and when",
    "modules/heinzel/_note_tags.py": "which tags mean the same; the tags are everybody's",
    "modules/heinzel/_one_answer.py": "a lock without content",
    "modules/heinzel/_outside_agents.py": "names of outside agents and when they were here last",
    "modules/heinzel/_outside_journal.py": "what outside agents and Heinzels wrote each other, which stays as well",
    "modules/heinzel/_page_pictures.py": "the pipe to the process that asked",
    "modules/heinzel/_page_text.py": "the pipe to the process that asked",
    "modules/heinzel/_search_claude_code.py": "a temporary folder that goes with the search",
    "modules/heinzel/_search_count.py": "how many searches the owner made, by ids and counts",
    "modules/heinzel/_self_chat_questions.py": "ids of threads in the owner's messenger; the next question drops them",
    "modules/heinzel/_service.py": "drafts of team contracts, which belong to no chat",
    "modules/heinzel/_shared_list.py": "which shared files changed when; the files are everybody's and stay",
    "modules/heinzel/_skill_folder.py": "the skills, which are everybody's and stay",
    "modules/heinzel/_skill_laid.py": "the skills as programs read them, which are everybody's and stay",
    "modules/heinzel/_skill_list.py": "the list of the skills, which are everybody's and stay",
    "modules/heinzel/_skill_lock.py": "a lock without content",
    "modules/heinzel/_skill_shelf.py": "the skills with their versions, which are everybody's and stay",
    "modules/heinzel/_takeovers.py": "the scheduled tasks of Claude, and the id of who does one",
    "modules/heinzel/_skill_states.py": "stamps of the skills, which are everybody's and stay",
    "modules/heinzel/_thing_reader.py": "the pipe to the process that asked",
    "modules/heinzel/_this_workspace.py": "what this workspace is called",
    "modules/heinzel/_workflow.py": "an existing file journal is opened in SQLite read-only mode; nothing is stored",
    "modules/heinzel/_topic_alert.py": "ids of those that alert to topics; one that is gone is passed over",
    "modules/heinzel/_topics.py": "the topics the person follows",
    "modules/heinzel/_transcript.py": "only in memory, which is emptied; it reads the store of the messages",
    "modules/heinzel/_web_save.py": "files the person has in the shared folder, which stay",
    "modules/system/notify/_chat.py": "ids of notices and threads; dropped when the chats are listed",
    "modules/system/notify/_device_action.py": "numbers that were used once",
    "modules/system/notify/_macos.py": "the app that shows notices",
    "modules/system/notify/_notice_actions.py": "hashes and ids, for as long as a notice can be answered",
    "modules/system/notify/_push.py": "ids of notices and devices; the notice itself is sealed and not kept",
    "modules/system/notify/_push_widgets.py": "tokens of devices, and digests that say whether a card changed",
    "modules/system/notify/_told.py": "names of damaged files",
    "modules/system/notify/_upkeep.py": "the moment of the last look",
    "modules/system/runner/__init__.py": "a temporary folder that goes with the run",
    "modules/system/runner/_claude.py": "a temporary folder that goes with the run",
    "modules/system/runner/_codex.py": "temporary folders that go with the run",
    "modules/system/runner/_command.py": "a temporary folder that goes with the run",
    "modules/system/runner/chat/_answered.py": "signs of mails that were answered, without words",
    "modules/system/runner/chat/_service.py": "a temporary folder that goes with the run",
    "services/session/_outside_crew.py": "the way here for the small server of an outside agent, while hz runs",
    "services/session/_self_chat_ledger.py": "the file the three ledgers above are kept in",
}
"""Why nothing of a chat is in it, or how it goes by itself."""


def _writers() -> set[str]:
    return {
        path.relative_to(SOURCE).as_posix()
        for where in WHERE
        for path in (SOURCE / where).rglob("*.py")
        if WRITES.search(path.read_text(encoding="utf-8"))
    }


def test_every_store_is_in_the_list_or_says_why_not():
    unknown = _writers() - set(GOES) - RECORD - set(NOTHING)
    assert not unknown, (
        f"These write to the disk: {sorted(unknown)}. If something of a chat is in it, add a line to PARTS in "
        "src/heinzel/modules/heinzel/_chat_parts.py and name it in GOES here; if not, say why in NOTHING."
    )


def test_nothing_here_is_out_of_date():
    assert set(NOTHING) | set(GOES) | RECORD <= _writers() | {
        "modules/heinzel/_history_fts.py"
    }  # that one is only in memory
    assert set(GOES.values()) <= {part.what for part in (*PARTS, *MEMORY)}


def test_every_part_is_named_once():
    assert len({part.what for part in (*PARTS, *MEMORY)}) == len(PARTS) + len(MEMORY)
