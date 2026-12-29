# Which settings need a restart

Settings saves a live setting at once; every other setting waits, marked "Applies after restart", in one bar at the
bottom of Settings that collects them across pages. Its "Restart now" writes them all in one validated save
(`hz system config set-many`) and restarts once. The marker is `x-live` on the
setting (docs/dev/SETTINGS_UX.md). A setting is live only when everything that uses it reads it again by itself.
`tests/unit/settings_restart_test.py` keeps this table and the markers the same, and fails for a setting
missing here.

Most of the rest are not fundamental: their service is built once at start and keeps the settings it was given. They
are marked as a follow-up and become live as their service reads them again. Only a socket, a folder, a log or the
set of modules truly needs a restart.

| Setting | Restart | Why |
| --- | --- | --- |
| `hz.activity_sampling` | yes | The sampler starts once when the process starts and stops when it ends. |
| `hz.data_dir` | yes | Folders are opened and created once when the server starts. |
| `hz.cache_dir` | yes | Folders are opened and created once when the server starts. |
| `hz.state_dir` | yes | Folders are opened and created once when the server starts. |
| `hz.log_dir` | yes | Logs are opened once when the server starts. |
| `hz.log_level` | yes | Logging is set up once when the process starts. |
| `hz.output_format` | no | Only commands use it, and each reads it as it starts; the web server never does. |
| `hz.expert` | no | Read again by the web app and by every command as it starts. Own switch in General, so it is not listed. |
| `hz.playful` | no | Only commands in a terminal use it, and each reads it as it starts; the web server never does. |
| `hz.plugins_enabled` | yes | Which modules exist is decided once, when the server starts. |
| `hz.update_check` | no | The update status and the hourly check read it again; the command line reads it as each command starts. |
| `hz.auto_update` | no | The web server reads it again before every update decision. |
| `hz.auto_update_min_age_hours` | no | Read again when an update is announced. |
| `hz.auto_update_plugin_min_age_hours` | no | Read again when an update is announced. |
| `hz.update_channel` | no | The update status and release list read it again; the command line reads it as each command starts. |
| `hz.heinzel_voice` | no | Read again from the person's own files each time the page asks about speech or sends a recording; open chats ask again when it is saved. |
| `hz.features` | yes | Which modules exist is decided once, when the server starts. |
| `hz.attention_countdown` | no | Read again from the person's own files with every look at the countdown. |
| `hz.heinzel_steps` | no | Read again from the person's own files each time an answer begins or a chat is read. |
| `hz.heinzel_things` | no | Read again from the person's own files each time a file is added, listed or read. |
| `hz.heinzel_hands` | no | Read again before every answer and every command; within a minute of going off, what still runs is ended. |
| `hz.heinzel_hands_network` | no | Read again before every command; within a minute of going off, what runs with the network is ended. |
| `hz.heinzel_profile` | no | Read again from the person's own files before every answer. |
| `hz.native_widgets` | no | Read afresh when a widget is asked for and at each turn. |
| `hz.point_at_it` | no | Read again from the person's own files each time the app asks whether to offer it, and before each suggestion. |
| `hz.wake_rules` | no | Read again from the person's own files at each look at the rules and before each run. |
| `hz.home_and_work` | no | Read again from the person's own files each time a device tells of a place, and at each look. |
| `hz.work_sessions` | no | Only a command uses it, and it reads it as it starts. |
| `hz.disabled_modules` | yes | Which modules exist is decided once, when the server starts. |
| `hz.ui_port` | yes | The server's socket is opened once. |
| `hz.ui_allowed_origins` | yes | The origin check is built once, when the server starts. |
| `hz.mcp_http` | no | The web server reads it again with every `/mcp` request (at most once a second) and ends the open MCP sessions when it goes off. |
| `hz.api_allowed_hosts` | yes | The host check is built once, when the server starts. |
| `capabilities.agent_runner` | yes | The choice is bound to its adapter once, when the server starts. Rereading it is a follow-up. |
| `capabilities.ai_access` | yes | The choice is bound to its adapter once, when the server starts. Rereading it is a follow-up. |
| `capabilities.calendar` | yes | The choice is bound to its adapter once, when the server starts. Rereading it is a follow-up. |
| `capabilities.chat` | yes | The choice is bound to its adapter once, when the server starts. Rereading it is a follow-up. |
| `capabilities.code_host` | yes | The choice is bound to its adapter once, when the server starts. Rereading it is a follow-up. |
| `capabilities.directory` | yes | The choice is bound to its adapter once, when the server starts. Rereading it is a follow-up. |
| `capabilities.documents` | yes | The choice is bound to its adapter once, when the server starts. Rereading it is a follow-up. |
| `capabilities.files` | yes | The choice is bound to its adapter once, when the server starts. Rereading it is a follow-up. |
| `capabilities.local_model` | yes | The choice is bound to its adapter once, when the server starts. Rereading it is a follow-up. |
| `capabilities.mail` | yes | The choice is bound to its adapter once, when the server starts. Rereading it is a follow-up. |
| `capabilities.meetings` | yes | The choice is bound to its adapter once, when the server starts. Rereading it is a follow-up. |
| `capabilities.tracker` | yes | The choice is bound to its adapter once, when the server starts. Rereading it is a follow-up. |
| `capabilities.team_graph` | yes | The choice is bound to its adapter once, when the server starts. Rereading it is a follow-up. |
| `capabilities.web_search` | yes | The choice is bound to its adapter once, when the server starts. Rereading it is a follow-up. |
| `ai.daily_budget_usd` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `ai.on_this_mac` | no | Read again before each piece of work a small model does. |
| `ai.model_on_this_mac` | no | Read again before each piece of work a small model does. |
| `ai.access.gateway_title` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `ai.access.gateway_summary` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `ai.access.gateway_status_command` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `ai.access.gateway_test_command` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `ai.access.gateway_sign_in` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `ai.access.gateway_runner` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `ai.access.gateway_hosts` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `ai.access.gateway_models` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `ai.access.gateway_env` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `ai.access.api` | yes | The Model API option is built with its endpoint's API once, when the server starts; a restart rebuilds its client. |
| `ai.access.plugin_model` | no | Read again from the configuration files before every turn, listing and test on a plugin's models (ADR 0159). |
| `ai.access.plugin_effort` | no | Read again from the configuration files before every turn and test on a plugin's models (ADR 0159). |
| `ai.access.chatgpt_model` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `ai.access.model` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `ai.access.base_url` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `graph.time_zone` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `graph.offline_after` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `graph.weeks` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `heinzel.user_dir` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `heinzel.schedule_team` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `heinzel.max_usd` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `heinzel.all_month_max_usd` | no | Read again before every request. |
| `heinzel.session_max_usd` | no | The chat limits are read again with every turn. |
| `heinzel.message_max_usd` | no | The chat limits are read again with every turn. |
| `heinzel.jobs_day_max_usd` | no | Read again before every run of a job. |
| `heinzel.dreaming` | no | Read again each time a night is due, and before each of its steps. |
| `heinzel.learn_skills` | no | Read again before every answer, and each time a Heinzel writes a skill. |
| `heinzel.subscription_budget_mode` | no | Read again with every chat turn. |
| `heinzel.chat_requests` | no | Read again with every chat turn. |
| `heinzel.chat_minutes` | no | Read again with every chat turn. |
| `heinzel.chat_history_kb` | no | Read again with every chat turn. |
| `heinzel.retention_days` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `heinzel.shared_folder` | no | Read again whenever a Heinzel or the page opens the shared folder. |
| `heinzel.note_lists` | no | Read again whenever a note was changed. |
| `heinzel.outside_agents` | no | Read again at every call of an agent; the switch is on the MCP page. |
| `heinzel.outside_agents_over_http` | yes | The tools of the server for agents with a token are listed as it starts. Switched off, it holds at the next call. |
| `heinzel.searches_month_max` | no | Read again before every search. |
| `heinzel.searches_ask_first` | no | Read again before every search. |
| `heinzel.pictures_max_mb` | no | Read again with every chat turn. |
| `org.handle` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `org.role` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `org.timezone` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `org.working_hours` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `org.travel_minutes` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `org.github` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `org.coding_agent` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `org.name` | no | The profile reads the file again each time it is shown. |
| `org.email` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `org.countdown.extend_notify_slack` | no | Read again with every extend. |
| `org.countdown.extend_updates_calendar` | no | Read again with every extend. |
| `org.countdown.hide_titles` | no | Read again with every look at the countdown. |
| `org.countdown.invitations` | no | Read again with every look at the countdown. |
| `org.countdown.week_line` | no | Read again with every look at the countdown. |
| `report.user` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `suggest.tracker` | no | The kernel reads it again before every call and hands out that tracker (ADR 0141). |
| `suggest.project` | no | The kernel reads it again before every call, so the next suggestion goes there. |
| `system.agent.skill_dirs` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.changelog.github_token` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.credential.backend` | yes | The credential store is opened once, when the server starts. |
| `system.daemon.unit_dir` | yes | Where the background jobs are installed is fixed once the daemon is. |
| `system.daemon.mode` | yes | The installed background service is resident or a timer; `hz system daemon install` applies a change. |
| `system.daemon.max_children` | yes | The resident background service reads it once, when it starts. |
| `system.daemon.load_all_plugins` | yes | The resident background service reads it once, when it starts. |
| `system.daemon.load_all_plugins_for` | yes | The resident background service reads it once, when it starts. |
| `system.directory.lookback_days` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.directory.min_occurrences` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.notify.enabled` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.notify.draft` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.notify.heinzel` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.notify.failed` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.notify.chat_notifications` | no | Its own switch in Settings, Notifications writes it and the service reads its settings again before sending (ADR 0160). |
| `system.notify.chat_questions` | no | Read again before each question is asked, so a change applies to the next one (ADR 0160). |
| `system.notify.chat_wait_minutes` | no | Read again before each question is asked in chat, so a change applies to the next one (ADR 0160). |
| `system.notify.doctor` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.notify.release` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.notify.plugin` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.notify.calendar` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.notify.sound` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.notify.quiet` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.notify.working_hours` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.notify.per_hour` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.notify.repeat_hours` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.notify.native` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.notify.push` | no | Read again before each push, so a change applies to the next notice (ADR 0176). Its own switch in Notifications. |
| `system.notify.push_heinzel` | no | Read again before each push, so a change applies to the next notice (ADR 0176). Its own switch in Notifications. |
| `system.notify.push_draft` | no | Read again before each push, so a change applies to the next notice (ADR 0176). Its own switch in Notifications. |
| `system.notify.push_failed` | no | Read again before each push, so a change applies to the next notice (ADR 0176). Its own switch in Notifications. |
| `system.notify.push_doctor` | no | Read again before each push, so a change applies to the next notice (ADR 0176). Its own switch in Notifications. |
| `system.notify.push_release` | no | Read again before each push, so a change applies to the next notice (ADR 0176). Its own switch in Notifications. |
| `system.notify.push_plugin` | no | Read again before each push, so a change applies to the next notice (ADR 0176). Its own switch in Notifications. |
| `system.notify.push_calendar` | no | Read again before each push, so a change applies to the next notice (ADR 0176). Its own switch in Notifications. |
| `system.place.workspace` | no | Read again with each look at the two places. |
| `system.place.ask_online` | no | Read again before each question to the map online, and once more right before it goes out. |
| `system.place.town_service` | no | Read again before each question to the map online. |
| `system.plugin.catalog_sources` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.plugin.catalog_feed` | yes | The plugin service retains its settings until restart. |
| `system.plugin.change_stall_minutes` | yes | Read once into the service when the server starts; a command reads it as it starts. Rereading it is a follow-up. |
| `system.plugin.github_token` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.runner.model` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.runner.claude_executable` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.runner.codex_executable` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.runner.codex_model` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.runner.codex_effort` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.runner.read_only_tools` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.runner.command` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.runner.command_output` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.runner.command_format` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.runner.command_draft_key` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.runner.command_enforces_read_only` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.runner.command_read_only_tools` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.runner.command_env` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.runner.ask_max_usd` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.runner.chat.session_max_usd` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.runner.chat.keep_days` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.runner.chat.keep_sessions` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.runner.chat.tools` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.skill.chat` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.skill.personal_dir` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.skill.export_dirs` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.sound.name` | no | Read again with every sound request. Own controls, so it is not listed. |
| `system.sound.volume` | no | Read again with every sound request. Own controls, so it is not listed. |
| `system.sound.follow_theme` | no | Read again with every sound request. Own controls, so it is not listed. |
| `system.sound.mute_in_meetings` | no | Read again with every sound request. Own controls, so it is not listed. |
| `system.sound.duck_while_typing` | no | Read again with every sound request. Own controls, so it is not listed. |
| `system.state.personal` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.theme.name` | no | Read again with every theme request. Own picker, so it is not listed. |
| `system.theme.show_team_name` | no | Read again with every theme request to decide whether the sidebar uses the configured team name. |
| `system.ui.contributions` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `system.ui.views` | no | Read again with every request for the cards. The card itself changes it, so it is not listed. |
| `system.ui.save_on_click` | no | Read again from the user file each time the views are listed. The plugin's page in Settings changes it. |
| `system.ui.audio_visualizer` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `team.name` | no | The web app reads it with its settings, and `team show` reads the file again. |
| `team.short_name` | no | Read through the current configuration report when displaying the team label. |
| `team.repository` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `team.checkout` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `team.layer` | yes | Read once into the service when the server starts. Rereading it is a follow-up. |
| `tracker.projects` | yes | Read once when the server starts, like every setting of a module without a reread. |
