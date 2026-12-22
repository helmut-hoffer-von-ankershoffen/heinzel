"""Every function that looks like a gate has a case in the tables next to this file, or a reason here.

The rule is a list of words, not a decorator: a decorator marks only what its author already took for a gate, and the
findings were the others. A function counts when its name begins with one of FIRST, ends with one of LAST, or is
`require_something`; not when it can only raise (`-> Never`), or has no body (a port).
"""

import ast
import importlib
import inspect
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from heinzel.heads import (
    _desktop_closing,
    _desktop_installation,
    _desktop_kept,
    _desktop_messages,
    _desktop_release,
    _desktop_seal,
    _desktop_update,
    _tool_install,
    api,
    bootstrap,
    install,
)
from heinzel.heads.cli import _playful, _setup, factory_playful_allowed
from heinzel.heads.web import _device_action, _resume
from heinzel.kernel import Module
from heinzel.kernel._source_loading import SealedRuntime
from heinzel.modules import org, telemetry
from heinzel.modules.ai.access import _chatgpt, _configured
from heinzel.modules.heinzel import (
    _claude_subscription_model,
    _connected_read_set_inputs,
    _contract_review,
    _draft_workflow_effects,
    _draft_workflow_publication,
    _history_fts,
    _host_tools,
    _input_receipts,
    _item_evidence,
    _render,
    _session_crud,
    _session_repository,
    _user_chat,
)
from heinzel.modules.heinzel import _models as _playbook_models
from heinzel.modules.heinzel import _service as _playbook_service
from heinzel.modules.heinzel._autonomous_schedule import AutonomousSchedules
from heinzel.modules.heinzel._connected_grants import ConnectedReadGrants
from heinzel.modules.heinzel._connected_read_set_approvals import ConnectedReadSetApprovals
from heinzel.modules.heinzel._model_grants import ModelGrants
from heinzel.modules.org import _attention_effects, _attention_service, _reminder_maintenance
from heinzel.modules.system import _service, _startup_adoption, daemon, plugin, write
from heinzel.modules.system.bookmark import _service as _bookmarks
from heinzel.modules.system.claude import _service as _claude
from heinzel.modules.system.daemon import _handover_files, _mutation_scope, _scheduler
from heinzel.modules.system.daemon import _service as _daemon
from heinzel.modules.system.doctor import _activity
from heinzel.modules.system.lifecycle import _launcher_transition, _store
from heinzel.modules.system.lifecycle import _service as _web
from heinzel.modules.system.notify import _action_port, _push
from heinzel.modules.system.notify._device_action import DeviceActionCheck
from heinzel.modules.system.plugin import _service as _plugins
from heinzel.modules.system.runner import chat
from heinzel.modules.system.runner.chat._service import ChatService
from heinzel.modules.system.skill import _service as _skills
from heinzel.modules.system.ui._click import SaveOnClickChoices
from heinzel.modules.system.updater import _schedule_policy, _schedule_retry, _unreadable
from heinzel.modules.system.updater._update_core import UpdateCore
from heinzel.modules.system.write import _service as _writes
from heinzel.modules.team import _service as _team
from heinzel.services.core import _attention_choices, _claude_code
from heinzel.services.core._config import Config
from heinzel.services.core._host_runtime_origin import HostRuntimeOrigins
from heinzel.services.core._notifications import Notifications
from heinzel.services.core._prompter import Prompter
from heinzel.services.core._source_snapshot import SourceSnapshot
from heinzel.services.install import (
    _host_maintenance,
    _installation_continuity,
    _offline_remover,
    _removal_journal,
    _tool_python,
    _trusted_profile,
    _uninstall_recovery,
    _uv_locate,
)
from heinzel.services.install import _startup_adoption as _adoption
from heinzel.services.install._installation import Installation
from heinzel.services.install._release import ReleaseSource
from heinzel.services.look import _themes
from heinzel.services.session._session_store import SessionWriter
from heinzel.spec import _json
from heinzel.spec._lets import OperationLet
from heinzel.spec._playbook_declarations import PlaybookLet
from tests._fail_closed import ROOT, Gate, holes, script
from tests.unit.gates import consent_test, install_test, release_test

pytestmark = pytest.mark.unit

TABLES = (release_test, install_test, consent_test)
FIRST = frozenset(
    [
        "accept",
        "accepted",
        "accepts",
        "admit",
        "admits",
        "admitted",
        "allow",
        "allowed",
        "allows",
        "approve",
        "approved",
        "authorize",
        "authorized",
        "eligible",
        "genuine",
        "may",
        "permitted",
        "ready",
        "refusal",
        "refuse",
        "releasable",
        "trust",
        "trusted",
        "verdict",
        "verified",
        "verify",
    ]
)
LAST = frozenset(
    ["accepted", "admitted", "allowed", "approved", "consent", "gate", "genuine", "ready", "refusal", "verdict"]
)
NOT_HZ = ("scripts/acceptance/", "src/heinzel/heads/web/static/", "src/heinzel/_testing_fakes.py")
"""The acceptance harness judges a finished release by running it; the fakes stand in for the real ports."""

_keychain, _cookies = (
    importlib.import_module(f"heinzel.modules.ui.browser.cookie.{name}") for name in ("_keychain", "_service")
)
chain, cut, focused, planned, pypi = map(
    script, ("release_chain", "release_cut", "focused_gate", "focused_plan", "pypi_release")
)

SAYS: dict[str, tuple[Callable[..., Any], ...]] = {
    "words, a path or a record; whoever asks has decided": (
        _desktop_messages.not_genuine,
        _desktop_seal.gatekeeper_verdict,
        _desktop_update._refuse,
        _device_action._refuse,
        _render._ready,
        _playbook_service._approve,
        _activity.verdict_for,
        _unreadable.refusal,
        _schedule_policy.AgeGate.accepted_at,
        _daemon.DaemonService._lifecycle_refusal,
        _scheduler.Scheduler._refuse,
        _keychain._refusal,
        _cookies.CookieImport._refusal,
        _json._refuse,
        _host_maintenance.host_maintenance_gate,
        _web.WebService.compatibility_gate,
        _trusted_profile.trusted_release,
        _reminder_maintenance.CalendarMaintenance._refuse,
        telemetry.approved,
        _attention_effects.approved,
        _service._not_accepted,
        script("release_rerun").refuse,
        script("web_build").allowed_licenses,
    ),
    "hands the same question to a gate in a table": (
        api.authorization_allowed,
        UpdateCore._verify_automatic_generation,
        DeviceActionCheck._verify,
        SaveOnClickChoices.consent,
        _uv_locate._trusted_directory,
        chain.cmd_newest_accepted,
        chain.cmd_verdict,
        chat.authorize_for_mcp,
        ChatService.authorize_for_mcp,
        write.allow,
        cut.verify,
        AutonomousSchedules._require_not_retired,
        install._refuse_older_than_kept,
        script("sonar_gate").verdict_of,
    ),
    "the base class of a release source, which always answers no": (
        ReleaseSource.accepted,
        ReleaseSource.accepted_wheel,
    ),
    "writes down what was decided": (
        _desktop_kept.accept,
        _action_port.DeviceActionPort.trust_paired,
        Notifications.trust_paired,
        _push.Pusher.allow,
        _writes.WriteLog._ready,
        _uninstall_recovery.publish_gate,
        _removal_journal.RemovalJournal._gate,
    ),
}

OTHER: dict[str, tuple[Callable[..., Any], ...]] = {
    "checks a document, a picture, a tool or a limit": (
        script("changelog_combines")._refuse_combine_lines,
        script("check_docs").allowed,
        script("notifier")._svg_ready,
        script("prepare_release_ui").verify_foreground,
        script("release_notes").refuse_combines,
        script("site_catalog").require_capacity,
        script("tools").verify,
        _themes.require_static_avatar,
        _bookmarks.BookmarkService._require_room,
        _claude_code._allowed_executable_stat,
        _setup.Runner._require_tools,
        _tool_install.verify_fresh_python_policy,
        _tool_python._allows,
    ),
    "how small documentation changes and focused test runs are sorted; CI judges both again": (
        script("ci_focus").verify,
        script("ship").gate,
        script("ship").refuse_if_stopped,
        script("ship").require_changes,
        script("release_channel").releasable,
    ),
    "a declaration, checked when a plugin is written": (
        Module._refuse_click_with_module_requires,
        OperationLet._check_consent,
        PlaybookLet._may_recommend,
        _playbook_models._Strict._refuse_deferred,
    ),
    "what the app shows, offers or says": (
        factory_playful_allowed,
        _playful.allowed,
        _skills.SkillService.chat_allowed,
        _attention_choices.permitted,
        org._accepts,
        Prompter.refuse,
        Prompter._refuse,
        _action_port.DeviceActionPort.countdown_push_ready,
        Notifications.countdown_push_ready,
        _cookies.CookieImport._desktop_ready,
        _team.TeamService._refuse_second_team,
        _team._refuse_existing,
        _team._refuse_duplicate,
        _schedule_retry._network_ready,
        plugin._refuse_restart,
        daemon.allow_background,
        _claude.ClaudeService._require_store,
    ),
    "a lock or a state this process holds itself": (
        _mutation_scope.MutationScope._require_active,
        _launcher_transition.LauncherTransition._require_locks,
        _store.LifecycleStore._require_lock,
        SessionWriter._require_active,
    ),
}

WHOLE: dict[str, tuple[Callable[..., Any], ...]] = {
    "unit/focused_gate_test.py": (
        focused.verify,
        focused.verify_main,
        focused._verify_workload,
        focused._verify_config,
    ),
    "unit/focused_gate_capacity_test.py": (focused.verify_full_pr_capacity, focused._verified_archive),
    "unit/focused_plan_test.py": (planned.require_pr_base_ancestor,),
    "integration/pypi_release_test.py": (pypi.verify_source_rule,),
    "unit/pypi_release_test.py": (pypi.verify_checkout, pypi.verify_artifacts),
    "unit/release_testflight_test.py": (script("release_testflight").group_refusal,),
    "unit/sonar_ratings_test.py": (script("sonar_ratings").verdict_of,),
    "unit/release_chain_test.py": (chain.verify_scope, chain.verify_candidate),
    "unit/heads/desktop_requests_test.py": (_desktop_closing.verified_archive, _desktop_release._refuse_withdrawn),
    "unit/heads/desktop_installation_test.py": (_desktop_installation._verify_bundle,),
    "unit/heads/desktop_widget_lifecycle_test.py": (_desktop_installation._native_cleanup_ready,),
    "unit/heads/offline_python_preflight_test.py": (_tool_install.verify_offline_managed_python,),
    "unit/heads/standard_install_lifecycle_test.py": (
        _tool_install._verify_existing_versions,
        _tool_install._verify_and_normalize,
        install._verified_overrides,
    ),
    "unit/heads/bootstrap_test.py": (bootstrap._require_profile, bootstrap._verify_setup),
    "unit/source_loading_cost_test.py": (SealedRuntime.verify, SourceSnapshot.verify),
    "unit/services/core/host_runtime_origin_test.py": (HostRuntimeOrigins.trusted,),
    "unit/kernel/config_test.py": (Config._trusted,),
    "unit/modules/configured_api_binding_test.py": (_configured._ConfiguredApiLease.build_approved,),
    "unit/modules/autonomous_schedule_test.py": (AutonomousSchedules.approve,),
    "unit/modules/connected_read_set_review_test.py": (ConnectedReadGrants.verify_proposed_terms,),
    "unit/modules/connected_read_set_preview_test.py": (
        ConnectedReadSetApprovals.approve,
        ConnectedReadSetApprovals.verify_approved,
        _host_tools.HostToolCatalog.approved_preview,
    ),
    "unit/modules/connected_read_set_input_test.py": (
        _connected_read_set_inputs.verified_set_inputs,
        _connected_read_set_inputs.verify_set_call,
        _input_receipts.ApprovedInputSnapshots.verified_history,
    ),
    "unit/modules/contract_review_test.py": (_contract_review.ContractReview.accept,),
    "unit/modules/item_evidence_test.py": (_item_evidence.verify_item_event,),
    "unit/modules/session_crud_test.py": (
        _session_crud.SessionCrud.accept,
        _session_crud.SessionCrud.accept_answer,
        _session_crud.SessionCrud._accept_locked,
    ),
    "unit/modules/user_chat_test.py": (_user_chat._ClaudeVerifier.verify,),
    "unit/modules/agent_writes_log_test.py": (_writes.WriteLog.allow,),
    "unit/modules/plugin_service_test.py": (_plugins.PluginService._verify_added,),
    "integration/draft_workflow_test.py": (
        _draft_workflow_effects.verified,
        _draft_workflow_publication.DraftWorkflowPublication.verify_ports,
    ),
    "integration/chat_history_fts_test.py": (_history_fts._verified,),
    "integration/lifecycle_store_test.py": (
        _store.LifecycleStore.verify,
        _store._verified_cleanup_targets,
        _store._verified_environments,
        _store._verify_remaining_tree,
    ),
    "integration/ui_service_test.py": (
        _launcher_transition.LauncherTransition.require_gates,
        _web.WebService.recovery_ready,
        _web.WebService._verified_status,
        _web.WebService._verify_stopped,
        _offline_remover.verified_installed_path,
    ),
    "unit/runtime/updater/system_update_test.py": (Installation.verify_installed_requirements,),
    "unit/modules/daemon_service_test.py": (_mutation_scope.MutationScope.verified_complete,),
    "unit/services/install/host_maintenance_identity_test.py": (
        _host_maintenance.HostIntegrationRemoval._verify_files,
    ),
    "unit/offline_uninstall_recovery_test.py": (
        _removal_journal.RemovalJournal.require_gate,
        _uninstall_recovery.require_gates,
        _uninstall_recovery.verify_discovery_scopes,
        _uninstall_recovery._verify_definition_scope,
        _uninstall_recovery._verify_owned,
    ),
}
"""Gates over a whole store, repository or tool folder: the test file that hands them damaged ones."""

OPEN: tuple[Callable[..., Any], ...] = (
    _chatgpt._verify_web_identity,
    _claude_subscription_model._admit,
    ConnectedReadGrants.approve,
    ConnectedReadGrants._verify_after_read,
    ModelGrants.approve,
    _session_repository._verified,
    _session_repository.PersonalSessionRepository.verify_reserved_session_stores,
    _session_repository.PersonalSessionRepository._verify_reserved_namespace,
    _attention_service._approved,
    _attention_service._allowed,
    script("review_history")._verify_attempt,
    _startup_adoption.trust,
    _handover_files.verified_handover_file,
    _resume.accept,
    _installation_continuity._verify_marker,
    _adoption._Walk.allowed_link,
)
"""Gates without a case that names them. This list only gets shorter: a new gate needs its case."""


def where(function: Callable[..., Any]) -> tuple[str, str]:
    """The file and the name of a function, behind its decorators."""
    code = inspect.unwrap(getattr(function, "__func__", function)).__code__
    return str(Path(code.co_filename).resolve().relative_to(ROOT)), code.co_qualname


def looks_like_a_gate(function: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """The rule above, for one definition."""
    words = function.name.strip("_").split("_")
    if function.returns is not None and ast.unparse(function.returns).rsplit(".", 1)[-1] in {"Never", "NoReturn"}:
        return False
    body = [one for one in function.body if not (isinstance(one, ast.Expr) and isinstance(one.value, ast.Constant))]
    if not body or (len(body) == 1 and ast.unparse(body[0]).startswith("raise NotImplementedError")):
        return False
    return words[0] in FIRST or words[-1] in LAST or (words[0] == "require" and len(words) > 1)


def gates_by_name() -> set[tuple[str, str]]:
    """Every such function of hz and its release scripts, by file and name."""
    found: set[tuple[str, str]] = set()

    def walk(node: ast.AST, inside: str, file: str) -> None:
        for one in ast.iter_child_nodes(node):
            if isinstance(one, ast.ClassDef):
                walk(one, f"{inside}{one.name}.", file)
            elif isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef)) and looks_like_a_gate(one):
                found.add((file, inside + one.name))

    for path in sorted([*(ROOT / "scripts").rglob("*.py"), *(ROOT / "src/heinzel").rglob("*.py")]):
        file = str(path.relative_to(ROOT))
        if not file.startswith(NOT_HZ):
            walk(ast.parse(path.read_text(encoding="utf-8")), "", file)
    return found


def in_tables() -> set[tuple[str, str]]:
    return {where(gate.function) for table in TABLES for gate in table.GATES}


def outside() -> list[tuple[str, str]]:
    groups = (*SAYS.values(), *OTHER.values(), *WHOLE.values(), OPEN)
    return [where(function) for group in groups for function in group]


def test_every_function_that_looks_like_a_gate_has_a_case_or_a_reason():
    without = gates_by_name() - in_tables() - set(outside())
    assert not without, (
        "these look like gates and have no case: add one to a table in tests/unit/gates (what must it refuse when the "
        f"answer is missing, odd, cancelled or can't be read?), or a reason in names_test.py: {sorted(without)}"
    )


def test_no_reason_is_stale_or_beside_a_case():
    listed = outside()
    assert len(listed) == len(set(listed)), "a function is listed twice"
    assert not set(listed) & in_tables(), "it has a case now: take it out here"
    assert not set(listed) - gates_by_name(), "its name no longer looks like a gate, or it has no body: take it out"


@pytest.mark.parametrize("name", sorted(WHOLE))
def test_the_file_that_covers_a_whole_gate_is_there(name):
    assert (ROOT / "tests" / name).is_file()


# ------------------------------------------------------------------------------------------------ the helper itself


def _judge(run):
    return run.get("conclusion") != "failure"


def test_the_helper_finds_a_gate_that_only_looks_for_failure():
    """The commonest hole: whatever is not a failure passes, a cancelled run and no answer included."""
    gate = Gate(
        function=_judge, ask=lambda run, _: _judge(run), good=lambda: {"id": 7, "conclusion": "success"}, runs=[()]
    )
    found = "\n".join(holes(gate))
    assert "a run that ended cancelled: passes" in found
    assert "a run still queued: passes" in found
    assert "a run that ended failure" not in found


def test_the_helper_finds_a_crash_and_a_case_that_proves_nothing():
    crashing = Gate(function=_judge, ask=lambda run, _: _judge(run), good=lambda: {"conclusion": "x"}, parts=[()])
    assert any("crashes with AttributeError" in line for line in holes(crashing))
    always_no = Gate(function=_judge, ask=lambda *_: False, good=dict)
    assert "refuses the good evidence" in holes(always_no)[0]
    broad = Gate(function=_judge, ask=lambda *_: True, good=dict, refusal=Exception)
    assert "is a crash, not a refusal" in holes(broad)[0]
