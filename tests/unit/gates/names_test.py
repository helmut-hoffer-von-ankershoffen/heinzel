"""Every function that looks like a gate has a case in the tables next to this file, or a reason here.

The rule is a list of words, not a decorator: a decorator marks only what its author already took for a gate, and the
findings were the others. A function counts when its name begins with one of FIRST, ends with one of LAST, or is
`require_something`; not when it can only raise (`-> Never`), or has no body (a port).
"""

import ast
import importlib
import inspect
import re
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Any, NamedTuple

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
    install,
)
from heinzel.heads.cli import _playful, _setup, factory_playful_allowed
from heinzel.heads.web import _device_action, _factory, _removed, _resume, _sign_ins, _widget_renew
from heinzel.kernel import Module
from heinzel.kernel._source_loading import SealedRuntime
from heinzel.modules import org, suggest, telemetry
from heinzel.modules.ai.access import _configured
from heinzel.modules.heinzel import (
    _about_a_card,
    _between_chats,
    _between_reach,
    _between_store,
    _claude_subscription_model,
    _claude_verifier,
    _connected_read_set_inputs,
    _contract_review,
    _draft_workflow_publication,
    _history_fts,
    _item_evidence,
    _job_look_again,
    _job_sources,
    _local_model,
    _model_policy_operations,
    _model_ready,
    _never_answered,
    _one_day,
    _outside_agents,
    _outside_operations,
    _outside_runs,
    _own_files,
    _render,
    _rule_values,
    _session_crud,
    _session_operations,
    _skill_wish,
    _unanswered,
)
from heinzel.modules.heinzel import _connected_read_operations as _read_operations
from heinzel.modules.heinzel import _models as _playbook_models
from heinzel.modules.heinzel import _service as _playbook_service
from heinzel.modules.heinzel._autonomous_schedule import AutonomousSchedules
from heinzel.modules.heinzel._connected_grants import ConnectedReadGrants
from heinzel.modules.heinzel._connected_read_set_approvals import ConnectedReadSetApprovals
from heinzel.modules.heinzel._crew import Crew
from heinzel.modules.heinzel._done_calls import Calls
from heinzel.modules.heinzel._dream_ask import Asking
from heinzel.modules.heinzel._skill_shared import SharedSkills
from heinzel.modules.org import _attention_effects, _reminder_maintenance
from heinzel.modules.system import _listed_releases, _startup_adoption, daemon, plugin, write
from heinzel.modules.system.bookmark import _service as _bookmarks
from heinzel.modules.system.claude import _service as _claude
from heinzel.modules.system.daemon import _handover_files, _mutation_scope, _resident, _scheduler
from heinzel.modules.system.daemon import _service as _daemon
from heinzel.modules.system.doctor import _activity
from heinzel.modules.system.lifecycle import _launcher_transition, _store
from heinzel.modules.system.lifecycle import _service as _web
from heinzel.modules.system.notify import _action_port, _push
from heinzel.modules.system.notify import _removal as _notice_removal
from heinzel.modules.system.notify._device_action import DeviceActionCheck
from heinzel.modules.system.place import _answer as _town_answer
from heinzel.modules.system.plugin import _service as _plugins
from heinzel.modules.system.runner import chat
from heinzel.modules.system.runner.chat import _policy as _chat_rules
from heinzel.modules.system.runner.chat import _task_cards
from heinzel.modules.system.runner.chat._service import ChatService
from heinzel.modules.system.skill import _service as _skills
from heinzel.modules.system.ui._click import SaveOnClickChoices
from heinzel.modules.system.updater import (
    _schedule_early,
    _schedule_plan,
    _schedule_policy,
    _schedule_retry,
    _there,
    _trial,
    _unreadable,
)
from heinzel.modules.system.updater._plugin_choice import PluginChoice
from heinzel.modules.system.updater._update_core import UpdateCore
from heinzel.modules.system.write import _service as _writes
from heinzel.modules.team import _service as _team
from heinzel.modules.work._adapter_mark import may_be_ended
from heinzel.services.ai._local_mind import LocalMind
from heinzel.services.core import _attention_choices, _claude_code
from heinzel.services.core._config import Config
from heinzel.services.core._notifications import Notifications
from heinzel.services.core._prompter import Prompter
from heinzel.services.core._source_snapshot import SourceSnapshot
from heinzel.services.install import (
    _host_maintenance,
    _removal_journal,
    _tool_python,
    _trusted_profile,
    _uninstall_recovery,
    _uv_locate,
)
from heinzel.services.install._release import ReleaseSource
from heinzel.services.look import _themes
from heinzel.services.session._session_store import SessionWriter
from heinzel.spec import _json
from heinzel.spec._lets import OperationLet
from heinzel.spec._playbook_declarations import PlaybookLet
from tests._fail_closed import ROOT, Gate, holes, inner, script
from tests._source_files import PARTS, part_of, python_files, text_of, tree_of
from tests.unit.gates import (
    alert_test,
    always_yes,
    between_test,
    command_test,
    consent_test,
    crew_test,
    data_test,
    dream_test,
    hands_test,
    hearing_test,
    install_test,
    job_folder_test,
    job_places_test,
    job_test,
    live_page_test,
    look_test,
    make_test,
    own_test,
    place_test,
    profile_test,
    promote_test,
    release_test,
    rule_test,
    rule_values_test,
    search_test,
    skill_test,
    stores_test,
)

pytestmark = pytest.mark.unit

TABLES = (
    alert_test,
    live_page_test,
    look_test,
    release_test,
    promote_test,
    install_test,
    between_test,
    command_test,
    consent_test,
    crew_test,
    data_test,
    dream_test,
    hands_test,
    hearing_test,
    job_test,
    job_folder_test,
    job_places_test,
    make_test,
    own_test,
    place_test,
    rule_test,
    rule_values_test,
    profile_test,
    search_test,
    skill_test,
    stores_test,
)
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

DEFINED = re.compile(r"\bdef\s+(\w+)")
"""The name of every function a file defines, and maybe a word of its texts: enough to know what is worth parsing."""

_cookies = importlib.import_module("heinzel.modules.ui.browser.cookie._service")
chain, cut, focused, planned, pypi = map(
    script, ("release_chain", "release_cut", "focused_gate", "focused_plan", "pypi_release")
)

SAYS: dict[str, tuple[Callable[..., Any], ...]] = {
    "words, a path or a record; whoever asks has decided": (
        _desktop_messages.not_genuine,
        _desktop_seal.gatekeeper_verdict,
        _desktop_update._refuse,
        _device_action._refuse,
        _widget_renew._refusal,
        _render._ready,
        SharedSkills.ready,
        _playbook_service._approve,
        _activity.verdict_for,
        _unreadable.refusal,
        _schedule_policy.AgeGate.accepted_at,
        _daemon.DaemonService._lifecycle_refusal,
        _scheduler.Scheduler._refuse,
        _cookies.CookieImport._refusal,
        _json._refuse,
        _host_maintenance.host_maintenance_gate,
        _web.WebService.compatibility_gate,
        _trusted_profile.trusted_release,
        _reminder_maintenance.CalendarMaintenance._refuse,
        telemetry.approved,
        _attention_effects.approved,
        _listed_releases.not_accepted,
        script("release_rerun").refuse,
        script("web_build").allowed_licenses,
    ),
    "hands the same question to a gate in a table": (
        _about_a_card.accept,
        _session_crud.SessionCrud.accept,
        api.authorization_allowed,
        UpdateCore._verify_automatic_generation,
        UpdateCore._verified,
        PluginChoice._ready,
        _trial.ready_trial,
        DeviceActionCheck._verify,
        SaveOnClickChoices.consent,
        _uv_locate._trusted_directory,
        chain.cmd_newest_accepted,
        chain.cmd_verdict,
        chat.authorize_for_mcp,
        ChatService.authorize_for_mcp,
        write.allow,
        cut.verify,
        _removal_journal.RemovalJournal.require_gate,
        AutonomousSchedules._require_not_retired,
        install._refuse_older_than_kept,
        script("sonar_gate").verdict_of,
        inner(_read_operations.register_connected_read_operations, "approve_connected_read"),
        inner(_read_operations.register_connected_read_set_operations, "approve_connected_read_set"),
        inner(_model_policy_operations.register_model_policy_operations, "approve_model_grant"),
        inner(_session_operations._register_autonomous_schedule_operations, "approve_agent_schedule"),
        inner(_schedule_early.check_early_core, "accepted"),
        inner(vars(_factory)["build"], "accept"),  # only looked at: this file builds no head
    ),
    "the base class of a release source, which always answers no": (
        ReleaseSource.accepted,
        ReleaseSource.accepted_wheel,
    ),
    "always answers no: the look after a press reads nothing private": (_job_look_again.NothingPrivate.refusal,),
    "a look before the change: uv itself and the check of what it installed decide after it": (_there.require_there,),
    "writes down what was decided": (
        _schedule_plan.refuse,
        _schedule_plan.forget_refusal,
        _desktop_kept.accept,
        _action_port.DeviceActionPort.trust_paired,
        Notifications.trust_paired,
        _push.Pusher.allow,
        _between_store.Store.allow,
        _writes.WriteLog._ready,
        _uninstall_recovery.publish_gate,
        _removal_journal.RemovalJournal._gate,
    ),
}

OTHER: dict[str, tuple[Callable[..., Any], ...]] = {
    "checks a document, a picture, a tool or a limit": (
        _never_answered.refuse_too_long,
        Asking._may_write,  # how long an answer may be; whether the question is asked at all is said by `_room`
        _rule_values.refuse_a_clock,  # whether a rule compares like with like; the look itself opens nothing
        _rule_values.refuse_unlike,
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
        _notice_removal._may_name,
        _setup.Runner._require_tools,
        _tool_install.verify_fresh_python_policy,
        _tool_python._allows,
    ),
    "how small documentation changes and focused test runs are sorted; CI judges both again": (
        script("ci_focus").verify,
        script("ship").gate,
        script("ship").refuse_if_stopped,
        script("ship").require_changes,
        script("dev_build").releasable,
    ),
    "a declaration, checked when a plugin is written": (
        Module._refuse_click_with_module_requires,
        Module._refuse_data_beside_module_requires,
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
        _team.TeamService._refuse_second_team,
        _team._refuse_existing,
        _team._refuse_duplicate,
        Crew.refuse_taken,
        _job_sources._may,  # which accounts a card names, and what it says is wrong; reading asks the connector
        _one_day.refuse_a_pause_for_one_day,  # points the model to one day; no words, nothing to point out
        _schedule_retry._network_ready,
        plugin._refuse_restart,
        daemon.allow_background,
        inner(_resident.ResidentService._wait, "ready"),
        _claude.ClaudeService._require_store,
        LocalMind.ready,  # whether a model or a rule answers; an answer is a guess either way
        _skill_wish._may_ask,  # what only may ask for a skill is a card, never one that counts at once
        _local_model.ready,  # why a helper can't have it; asked there, it says so again
        suggest.ready,  # whether the entry is shown: `suggest.send` asks the feature and the tracker itself
        Calls._may_come,  # whether a step still waits for its copy; what stands in it is asked in `_may_be_foreign`
    ),
    "a lock or a state this process holds itself": (
        _scheduler.Scheduler.admit_again,
        _mutation_scope.MutationScope._require_active,
        _launcher_transition.LauncherTransition._require_locks,
        _store.LifecycleStore._require_lock,
        SessionWriter._require_active,
    ),
    "what gets something ready and decides nothing: whether a turn may use the model was asked before": (
        _model_ready.ready_model,
    ),
}


class Shown(NamedTuple):
    """A gate over a whole store, repository or tool folder, and the very test that hands it a damaged one."""

    function: Callable[..., Any]
    test: str
    yes: str = ""
    """The body of a gate that always says yes; without one its refusals are taken out."""


WHOLE = (
    Shown(
        _sign_ins.SignIns.accept,
        "unit/heads/web_sign_ins_test.py::test_a_session_stands_until_one_of_the_devices_that_hold_it_is_removed",
        yes="return SessionKey(key_of(presented))",
    ),
    Shown(
        _removed.while_allowed,
        "integration/web_removed_device_test.py::test_a_removed_devices_event_stream_ends_at_once",
        yes="await app(scope, receive, send)",
    ),
    Shown(
        _chat_rules.setting_refusal,
        "unit/modules/runner_chat_limits_test.py"
        "::test_a_batch_with_one_guarded_setting_is_refused_as_a_single_change_is",
        yes="return None",
    ),
    Shown(focused.verify, "unit/focused_gate_test.py::test_protected_reader_only_excludes_authentic_neutral_advisory"),
    Shown(
        focused.verify_main,
        "unit/focused_gate_test.py::test_protected_main_reader_uses_slots_without_weakening_evidence",
    ),
    Shown(
        focused._verify_workload,
        "unit/focused_gate_test.py::test_protected_reader_only_excludes_authentic_neutral_advisory",
    ),
    Shown(
        focused.verify_full_pr_capacity,
        "unit/focused_gate_capacity_test.py::test_capacity_proof_refuses_unproven_recovery",
    ),
    Shown(
        planned.require_pr_base_ancestor,
        "unit/focused_plan_test.py::test_actions_checkout_supplies_exact_base_despite_cached_event_metadata",
    ),
    Shown(
        pypi.verify_source_rule,
        "integration/pypi_release_test.py::test_a_stamp_on_a_base_older_than_the_floor_is_refused",
    ),
    Shown(
        pypi.verify_artifacts,
        "unit/pypi_release_test.py::test_unpublished_plugin_or_extra_file_cannot_enter_the_upload",
    ),
    Shown(
        script("release_testflight").group_refusal,
        "unit/release_testflight_test.py::test_any_other_assignment_error_fails_at_once",
        yes="return True",
    ),
    Shown(may_be_ended, "unit/gates/mark_test.py::test_of_all_answers_only_one_row_is_a_proof", yes="return True"),
    Shown(chain.verify_scope, "unit/release_chain_test.py::test_scope_refuses_anything_else"),
    Shown(
        _desktop_closing.verified_archive,
        "unit/heads/desktop_requests_test.py::test_an_app_refused_for_its_signature_is_not_kept_and_never_counts_as_ready",
    ),
    Shown(
        _desktop_release._refuse_withdrawn,
        "unit/heads/desktop_requests_test.py::test_a_release_withdrawn_since_is_never_installed_from_the_kept_download",
    ),
    Shown(
        _desktop_installation._native_cleanup_ready,
        "unit/heads/desktop_widget_lifecycle_test.py::test_retired_inode_substitution_is_never_cleaned",
    ),
    Shown(
        _tool_install.verify_offline_managed_python,
        "unit/heads/offline_python_preflight_test.py::test_selected_wheel_bounds_and_nonexecuting_managed_inventory",
    ),
    Shown(
        _tool_install._verify_existing_versions,
        "unit/heads/standard_install_lifecycle_test.py::test_changed_generation_during_version_observation_refuses_uv",
    ),
    Shown(
        _tool_install._verify_and_normalize,
        "unit/heads/standard_install_lifecycle_test.py::test_metadata_and_startup_paths_precede_runtime_and_exact_override_removal",
    ),
    Shown(
        SealedRuntime.verify,
        "unit/source_loading_cost_test.py::test_a_host_module_replaced_after_the_seal_is_refused_before_the_plugin_runs",
    ),
    Shown(
        SourceSnapshot.verify,
        "unit/source_loading_cost_test.py::test_every_change_of_a_settled_package_is_refused_on_every_check",
        yes="return None",
    ),
    Shown(
        Config.trusted_section,
        "unit/kernel/config_test.py::test_a_project_file_cant_set_a_trusted_key_through_the_old_section",
        yes="return self.section(section)",
    ),
    Shown(
        _configured._ConfiguredApiLease.build_approved,
        "unit/modules/configured_api_binding_test.py::test_lease_builds_once_with_exact_captured_credential_even_if_store_changes",
    ),
    Shown(
        AutonomousSchedules.approve,
        "unit/modules/autonomous_schedule_test.py::test_separate_consent_daemon_occurrence_dedup_and_pause",
    ),
    Shown(
        ConnectedReadGrants.verify_proposed_terms,
        "unit/modules/connected_read_set_review_test.py::test_account_switch_mid_review_rejects_entire_set",
    ),
    Shown(
        ConnectedReadSetApprovals.verify_approved,
        "unit/modules/connected_read_set_preview_test.py::test_read_set_continuity_rechecks_each_source_without_reading_or_broadening",
    ),
    Shown(
        _connected_read_set_inputs.verify_set_call,
        "unit/modules/connected_read_set_input_test.py::test_approved_entry_returns_only_after_authenticated_current_turn_receipt",
    ),
    Shown(
        _contract_review.ContractReview.accept,
        "unit/modules/contract_review_test.py::test_acceptance_is_exact_idempotent_owner_scoped_and_never_activates",
    ),
    Shown(
        _item_evidence.verify_item_event,
        "unit/modules/item_evidence_test.py::test_item_event_rejects_tampered_metadata",
    ),
    Shown(
        _session_crud.SessionCrud.accept_within,
        "unit/modules/session_crud_test.py::test_interrupted_initial_prompt_blocks_other_messages_until_exact_recovery",
    ),
    Shown(
        _own_files.require_own_files,
        "unit/modules/heinzel_replaced_files_test.py::"
        "test_a_question_waits_for_the_restart_and_is_answered_by_the_hz_that_starts",
    ),
    Shown(
        _unanswered.require_somebody_answers,
        "unit/modules/heinzel_unanswered_test.py::test_a_message_from_an_outside_agent_is_refused_and_nothing_is_kept",
    ),
    Shown(
        _between_chats.Chats._may,
        "unit/modules/heinzel_between_chats_test.py::"
        "test_switched_off_there_the_next_request_is_refused_and_an_open_one_no_longer_stands",
    ),
    Shown(
        _between_chats._may_say,
        "unit/modules/heinzel_between_chats_test.py::"
        "test_a_word_about_signing_in_or_another_place_is_none_that_birch_can_say",
        yes="return True",
    ),
    Shown(
        _between_reach.refusal,
        "unit/modules/heinzel_between_chats_test.py::test_nothing_slips_through_beside_an_allowed_name",
        yes="return None",
    ),
    Shown(
        _outside_agents.OutsideAgents.require_let_in,
        "unit/modules/heinzel_outside_ask_test.py::test_an_agent_that_was_sent_away_does_nothing_until_it_is_let_in_again",
    ),
    Shown(
        _outside_operations.Crew._require_on,
        "unit/modules/heinzel_outside_rights_test.py::test_once_switched_off_no_call_counts_and_nothing_begins",
    ),
    Shown(
        _outside_runs.OutsideTasks._require_still,
        "unit/modules/heinzel_outside_test.py::test_a_task_goes_on_only_while_it_is_wanted_and_nothing_is_taken_back",
    ),
    Shown(
        _task_cards.require_known_task,
        "unit/modules/heinzel_outside_again_test.py::"
        "test_nothing_is_pressed_while_nobody_can_say_whether_its_task_was_stopped",
    ),
    Shown(
        _task_cards.require_room,
        "unit/modules/heinzel_outside_places_test.py::test_only_so_many_cards_of_tasks_wait_at_once",
    ),
    Shown(
        _claude_verifier.ClaudeVerifier.verify,
        "unit/modules/user_chat_test.py::test_the_turn_verifier_binds_the_observed_release",
        yes="return True",
    ),
    Shown(
        _town_answer.may_be_asked,
        "unit/modules/system_place_online_test.py::test_an_address_or_what_is_no_name_never_goes_out",
        yes="return True",
    ),
    Shown(_writes.WriteLog.allow, "unit/modules/agent_writes_log_test.py::test_allowing_names_a_plugin_that_asks"),
    Shown(
        _plugins.PluginService._verify_added,
        "unit/modules/plugin_service_test.py::test_a_same_version_foreign_source_cannot_satisfy_a_pypi_add",
        yes="return next(iter(self._host_list()), None)",
    ),
    Shown(
        _draft_workflow_publication.DraftWorkflowPublication.verify_ports,
        "integration/draft_workflow_test.py::test_publication_denies_source_account_and_destination_drift_without_effects",
    ),
    Shown(
        _history_fts._verified,
        "integration/chat_history_fts_test.py::test_missing_docs_and_postings_are_refused_then_rebuilt",
    ),
    Shown(
        _store._verified_environments,
        "integration/lifecycle_store_test.py::test_cleanup_refuses_unowned_or_changed_inventory_before_erasing_any_tree",
    ),
    Shown(
        _store._verify_remaining_tree,
        "integration/lifecycle_store_test.py::test_cleanup_refuses_unowned_or_changed_inventory_before_erasing_any_tree",
        yes="return None",
    ),
    Shown(
        _launcher_transition.LauncherTransition.require_gates,
        "integration/ui_service_test.py::test_interrupted_historical_transition_refuses_changed_authority_before_new_effects",
    ),
    Shown(
        _web.WebService.verified_answer,
        "integration/ui_service_test.py::test_next_update_check_never_asks_an_unverified_manager",
        yes="return self._control(self._record(), 1, command)",
    ),
    Shown(
        _web.WebService._verify_stopped,
        "integration/ui_service_test.py::test_stop_wait_retains_integration_on_timeout_or_lost_ownership",
        yes="return None",
    ),
    Shown(
        _mutation_scope.MutationScope.verified_complete,
        "unit/modules/daemon_service_test.py::test_mutation_scope_refuses_checkpoint_creation_for_plain_sdk",
    ),
    Shown(
        _uninstall_recovery.require_gates,
        "unit/offline_uninstall_recovery_test.py::test_copied_recovery_rejects_lost_gate_authority_before_any_effect",
    ),
    Shown(
        _uninstall_recovery._verify_owned,
        "unit/offline_uninstall_recovery_test.py::test_recovery_refuses_changed_target_or_authority_before_execution",
    ),
)
"""That the test fails once the gate always says yes is tried by always_yes.py, which keeps what it saw."""

OPEN: dict[str, tuple[Callable[..., Any], ...]] = {
    "refuses nothing itself: it passes on what a pipe holds": (_resume.accept,),
    "the tests of its own area were seen to fail with the decision taken out; none of them is named here yet": (
        _claude_subscription_model._admit,
        _startup_adoption.trust,
        _handover_files.verified_handover_file,
    ),
}
"""Gates without a case that names them. This list only gets shorter: a new gate needs its case."""


def where(function: Callable[..., Any]) -> tuple[str, str]:
    """The file and the name of a function, behind its decorators."""
    code = inspect.unwrap(getattr(function, "__func__", function)).__code__
    return str(Path(code.co_filename).resolve().relative_to(ROOT)), code.co_qualname


def named_like_a_gate(name: str) -> bool:
    """The rule above, as far as the name goes."""
    words = name.strip("_").split("_")
    return words[0] in FIRST or words[-1] in LAST or (words[0] == "require" and len(words) > 1)


def looks_like_a_gate(function: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """The rule above, for one definition."""
    if not named_like_a_gate(function.name):
        return False
    if function.returns is not None and ast.unparse(function.returns).rsplit(".", 1)[-1] in {"Never", "NoReturn"}:
        return False
    body = [one for one in function.body if not (isinstance(one, ast.Expr) and isinstance(one.value, ast.Constant))]
    return bool(body) and not (len(body) == 1 and ast.unparse(body[0]).startswith("raise NotImplementedError"))


def names_in(tree: ast.Module) -> set[str]:
    """The names of a file's gates as Python writes them: inside classes, other functions and any block."""
    found: set[str] = set()

    def walk(node: ast.AST, inside: str) -> None:
        for one in ast.iter_child_nodes(node):
            if isinstance(one, ast.ClassDef):
                walk(one, f"{inside}{one.name}.")
            elif isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if looks_like_a_gate(one):
                    found.add(inside + one.name)
                walk(one, f"{inside}{one.name}.<locals>.")
            else:
                walk(one, inside)

    walk(tree, "")
    return found


@cache
def gates_by_name(part: int) -> set[tuple[str, str]]:
    """Every such function in a part of hz and its release scripts, by file and name."""
    return {
        (file, name)
        for file in (*python_files("scripts"), *python_files("src/heinzel"))
        if part_of(file) == part and not file.startswith(NOT_HZ)
        if any(map(named_like_a_gate, set(DEFINED.findall(text_of(file)))))  # most files define none: not parsed
        for name in names_in(tree_of(file))
    }


def in_tables() -> set[tuple[str, str]]:
    return {where(gate.function) for table in TABLES for gate in table.GATES}


def outside() -> list[tuple[str, str]]:
    groups = (*SAYS.values(), *OTHER.values(), [one.function for one in WHOLE], *OPEN.values())
    return [where(function) for group in groups for function in group]


@pytest.mark.parametrize("part", PARTS)
def test_every_function_that_looks_like_a_gate_has_a_case_or_a_reason(part):
    without = gates_by_name(part) - in_tables() - set(outside())
    assert not without, (
        "these look like gates and have no case: add one to a table in tests/unit/gates (what must it refuse when the "
        f"answer is missing, odd, cancelled or can't be read?), or a reason in names_test.py: {sorted(without)}"
    )


def test_the_rule_looks_into_classes_functions_and_blocks():
    source = """
def outer():
    def verify_inside():
        return 1
    async def later():
        with x:
            def ready():
                return 1
if x:
    def verify_conditional():
        return 1
else:
    class Store:
        try:
            def accepted(self):
                return 1
        finally:
            pass
"""
    assert set(map(named_like_a_gate, DEFINED.findall(source))) == {True, False}
    assert names_in(ast.parse(source)) == {
        "outer.<locals>.verify_inside",
        "outer.<locals>.later.<locals>.ready",
        "verify_conditional",
        "Store.accepted",
    }


def test_no_gate_is_listed_twice_or_beside_a_case():
    listed = outside()
    assert len(listed) == len(set(listed)), "a function is listed twice"
    assert not set(listed) & in_tables(), "it has a case now: take it out here"


@pytest.mark.parametrize("part", PARTS)
def test_no_reason_is_stale(part):
    listed = {one for one in outside() if part_of(one[0]) == part}
    assert not listed - gates_by_name(part), "its name no longer looks like a gate, or it has no body: take it out"


def without_proof(entries, results):
    """The entries whose test was not seen to fail once the gate always said yes."""
    proven = {gate: result["test"] for gate, result in results.items() if result["fails"]}
    return [one for one in entries if proven.get(":".join(where(one.function))) != one.test]


def test_each_named_test_was_seen_to_fail_once_its_gate_always_says_yes():
    results = always_yes.results()
    missing = [":".join(where(one.function)) for one in without_proof(WHOLE, results)]
    assert not missing, f"run `uv run python tests/unit/gates/always_yes.py` and commit what it keeps: {missing}"
    assert set(results) == {":".join(where(one.function)) for one in WHOLE}, "always_yes.py drops what left the table"


def test_an_entry_without_a_result_or_with_another_test_has_no_proof():
    gate, test = ":".join(where(chain.verify_scope)), "unit/x_test.py::test_x"
    entry = Shown(chain.verify_scope, test)
    seen = {gate: {"test": test, "fails": "Failed: DID NOT RAISE"}}
    assert without_proof([entry], seen) == []
    for results in ({}, {gate: seen[gate] | {"test": "unit/x_test.py::test_y"}}, {gate: seen[gate] | {"fails": ""}}):
        assert without_proof([entry], results) == [entry]


@pytest.mark.parametrize("name", sorted({one.test for one in WHOLE}))
def test_the_test_that_covers_a_whole_gate_is_there(name):
    file, function = name.split("::")
    assert f"\ndef {function}(" in (ROOT / "tests" / file).read_text(encoding="utf-8")


def test_a_gate_can_be_made_to_say_yes():
    source = '''
class Store:
    def verify(self, one):
        """Whether it is ours."""
        if one != 1:
            raise ValueError(one)
        self._check_owner()
        return one
def other():
    raise KeyError
'''
    changed = always_yes.changed(source, "Store.verify", "")
    space: dict[str, Any] = {}
    exec(changed, space)  # noqa: S102 - the three lines above
    assert space["Store"]().verify(2) == 2
    with pytest.raises(KeyError):
        space["other"]()
    exec(always_yes.changed(source, "other", "return True"), space)  # noqa: S102
    assert space["other"]() is True
    with pytest.raises(LookupError):
        always_yes.changed("def quiet():\n    return 1\n", "quiet", "")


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
