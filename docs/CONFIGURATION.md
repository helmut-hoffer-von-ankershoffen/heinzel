# Configuration reference

Generated from the code by `make docs`; CI fails when it is out of date. Settings come from TOML files — site, user
(`hz system config init` writes one), the nearest `hz.toml`, `$HZ_CONFIG` — and environment variables, which win.
`hz system config show` prints the values in effect; `hz system config set KEY VALUE` changes them.

The user file is `~/Library/Application Support/hz/config.toml` on macOS and `~/.config/hz/config.toml` on Linux;
`HZ_CONFIG_HOME` moves it. `hz.toml` is taken from the working directory or above; share it in a team repository.

```toml
[hz]
log_level = "INFO"
disabled_modules = []
```

`config set` edits your user file, or the project's `hz.toml` with `--scope project`. `hz system config reveal user`
shows the file in your file manager (`site` and `project` show the others). Environment variables are
`HZ_<SETTING>` for the kernel and `HZ_<MODULE>__<SETTING>` for modules.

Presence and adoption stay local by default. To opt in to a personal state repository, run
`hz system config set system.state.personal <repository>`, then check `hz system state status`
([state repository design](adr/0081-state-repositories-one-writer-per-branch-the-daemon-pushes.md)).

Plugins add their own tables. A project's `hz.toml` sets only the settings that don't say it is never read; hz ignores
anything else in it, and a value there that isn't valid, and names both. To keep a project's data or state in the
project, set `HZ_DATA_DIR` and `HZ_STATE_DIR`, for example in the project's shell environment.

One environment variable is not a setting, so no file can set it: `HZ_CLAUDE_SWITCH_DIR` names the folder that
remembers which found MCP servers are switched off (`claude/servers.json` inside it). Without it the folder is the
platform's state folder of your home directory, whatever `state_dir` says, so the CLI, the web app and the daemon
share one file (ADR 0146). Set it for a test or an isolated instance that keeps your real home directory; a daemon
does not inherit it.

## `[hz]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `data_dir` | `HZ_DATA_DIR` | platform-specific | Where Heinzelmännchen keeps its data on this computer. Never read from a project's hz.toml. |
| `cache_dir` | `HZ_CACHE_DIR` | platform-specific | Where Heinzelmännchen keeps caches; anything in it can be deleted at any time. Never read from a project's hz.toml. |
| `state_dir` | `HZ_STATE_DIR` | platform-specific | Where Heinzelmännchen keeps runtime state, such as locks and whether the daemon is paused. Never read from a project's hz.toml. |
| `log_dir` | `HZ_LOG_DIR` | platform-specific | Where background work, such as the daemon, writes its logs. Never read from a project's hz.toml. |
| `log_level` | `HZ_LOG_LEVEL` | `'WARNING'` | How much Heinzelmännchen and its modules write to the log. Choices: DEBUG, INFO, WARNING, ERROR, CRITICAL. |
| `output_format` | `HZ_OUTPUT_FORMAT` | `'text'` | What every command prints unless it is asked for another format: text for people, or JSON for scripts and agents. Choices: text, json. |
| `expert` | `HZ_EXPERT` | `False` | List every command in help, shell completion and the web app, not only the everyday ones. Hidden commands still work, and MCP and REST always list everything. Turn it on or off with hz system expert; a project's settings can't. |
| `playful` | `HZ_PLAYFUL` | `True` | A small Heinzelmännchen in the terminal: in the start screen, the setup, the spinner of long work and the done and error lines. Only on a colour terminal, never in JSON, a pipe or CI. |
| `plugins_enabled` | `HZ_PLUGINS_ENABLED` | `True` | Load the modules that installed plugins bring. Turn it off only to find a broken plugin. Never read from a project's hz.toml. |
| `update_check` | `HZ_UPDATE_CHECK` | `True` | Look for a newer release at most once an hour and mention it after a command's output. The check uses no personal data, and never runs in CI or in JSON, MCP or REST output. Never read from a project's hz.toml. |
| `auto_update` | `HZ_AUTO_UPDATE` | `True` | Installs new versions of hz and its plugins by itself, after a 30-second warning you can postpone; never during a chat answer or a running job. Never read from a project's hz.toml. |
| `auto_update_min_age_hours` | `HZ_AUTO_UPDATE_MIN_AGE_HOURS` | `6` | How old a release of hz must be before automatic updates install it, so a broken release can be withdrawn first. On Dev and Beta it is 0 unless you set it: a new release installs at once. Never read from a project's hz.toml. |
| `auto_update_plugin_min_age_hours` | `HZ_AUTO_UPDATE_PLUGIN_MIN_AGE_HOURS` | `24` | How old a plugin's release must be before automatic updates install it, so a broken or hijacked release can be withdrawn first. On Dev a plugin from Heinzel's own repositories installs at once. Never read from a project's hz.toml. |
| `update_channel` | `HZ_UPDATE_CHANNEL` | `'stable'` | What updating moves to. Stable has passed every test. Beta gets the next release about a day earlier, Dev every new build as soon as it passed a few tests; both take Stable when that is newer. Choosing installs nothing until you update. Going back never downgrades: what is installed stays until the channel is as new. Choices: stable, beta, dev, main. Never read from a project's hz.toml. |
| `features` | `HZ_FEATURES` | `frozenset()` | Unfinished work to switch on by name; it may change or break. In the environment, separate them with commas. Never read from a project's hz.toml. |
| `attention_countdown` | `HZ_ATTENTION_COUNTDOWN` | `True` | Counts down to your next meeting and to the end of the one you are in, with Join, On my way and Running late at hand. The Mac and iPhone apps show it by themselves, once a calendar is connected. Off, nothing counts down and the meeting cards have no such buttons. Calendar reminders have their own setting. Never read from a project's hz.toml. |
| `heinzel_voice` | `HZ_HEINZEL_VOICE` | `True` | A microphone beside Send in the chat with a Heinzel. This Mac turns what you say into words; no recording is kept or goes to a company. Off, there is no microphone. Needs a Mac with macOS 26. Never read from a project's hz.toml. |
| `heinzel_steps` | `HZ_HEINZEL_STEPS` | `True` | An answer shows what the Heinzel says and does on the way: the searches, pages, commands and files, each to open for what went in and what came back. Off, a chat shows one line of what it does now, and the Heinzel is not asked to say what it is about to do. Never read from a project's hz.toml. |
| `heinzel_things` | `HZ_HEINZEL_THINGS` | `True` | Add files, photos, folders and screenshots to a message with the plus, and point at files with @; a Heinzel reads them, works on pictures and makes files. Off, a chat takes no files, and a Heinzel opens and makes none; commands have a switch of their own. Photos and PDFs need a Mac. Never read from a project's hz.toml. |
| `heinzel_hands` | `HZ_HEINZEL_HANDS` | `True` | A Heinzel runs commands, several at once and in the background. Each runs behind a fence that opens only the shared folder and the folders you gave that Heinzel. Off, no command starts, and what runs is ended. Needs a Mac. Never read from a project's hz.toml. |
| `heinzel_hands_network` | `HZ_HEINZEL_HANDS_NETWORK` | `True` | A command may reach web servers when the Heinzel asks for that; it then sees no notes and no folder you gave. It also reaches the devices in your home network, and can send away what lies in the shared folder Files. Off, no command has a network. It counts only while commands are on. Never read from a project's hz.toml. |
| `heinzel_profile` | `HZ_HEINZEL_PROFILE` | `True` | What you wrote in your profile about your preferences, your taste and the style and tone you like goes to every Heinzel, and so to its AI, with everything it does for you. Off, no Heinzel hears it, and your text stays as it is. Never read from a project's hz.toml. |
| `native_widgets` | `HZ_NATIVE_WIDGETS` | `True` | A Heinzel makes a widget for the iPhone, the iPad and the Mac's desktop, and you see it before you add it. Off, no Heinzel makes one, and those you added get no new values until you switch this on again. Never read from a project's hz.toml. |
| `point_at_it` | `HZ_POINT_AT_IT` | `True` | Point at anything in the app, say what should be different, and it becomes an issue with a picture in the tracker you choose for it when you first use it. Nothing is sent before you press Send. Off, the button and its key are gone. Never read from a project's hz.toml. |
| `wake_rules` | `HZ_WAKE_RULES` | `True` | A Heinzel's task can run when something is so, like freezing at home or a build that broke, instead of at times. hz looks by itself, on this Mac and without any AI. Off, no such task runs; they stay as they are until you switch this on again. Never read from a project's hz.toml. |
| `home_and_work` | `HZ_HOME_AND_WORK` | `True` | Tell a Heinzel "I'm at home now", or name any other place, and a task can run when you come or leave. Your exact places stay on your own device; hz keeps a rounded point and whether you are there. A Heinzel that moves to another Mac of yours takes the points its tasks need along. Off, your devices tell nothing of it. Never read from a project's hz.toml. |
| `work_sessions` | `HZ_WORK_SESSIONS` | `True` | The groundwork for a Heinzel that works on code in a folder you give it. So far it is one check in a terminal, hz work check, which tries whether the boundary around such work holds on this Mac. Never read from a project's hz.toml. |
| `disabled_modules` | `HZ_DISABLED_MODULES` | `frozenset()` | Modules Heinzelmännchen doesn't load, with their submodules. In the environment, separate them with commas. Never read from a project's hz.toml. |
| `activity_sampling` | `HZ_ACTIVITY_SAMPLING` | `True` | Keep a running count of what Heinzelmännchen spends its processor time on, by connector, job and request, for Doctor and Today. It slows down or pauses by itself if counting costs more than one percent. Turn it off only if you suspect the count itself. Takes effect when hz starts again. Never read from a project's hz.toml. |
| `ui_port` | `HZ_UI_PORT` | `8737` | The port the web app is served on, reachable from this computer only. It stays the same so an installed app keeps its address. Never read from a project's hz.toml. |
| `ui_allowed_origins` | `HZ_UI_ALLOWED_ORIGINS` | `frozenset()` | Exact HTTPS origins allowed by the authenticated web app behind a private reverse proxy. The listener stays on this computer. Restart Heinzel after changing this user-only setting. In the environment, separate origins with commas. Example: "https://workstation.example.ts.net". Never read from a project's hz.toml. |
| `mcp_http` | `HZ_MCP_HTTP` | `False` | Serve Heinzel's tools to outside agents (Claude Code, Codex, Cursor) at /mcp on the web app's address, with a token for each agent. Off by default; the web app follows it at once, and nothing else has to run. Heinzels in hz never need it. Never read from a project's hz.toml. |
| `api_allowed_hosts` | `HZ_API_ALLOWED_HOSTS` | `frozenset()` | Host names the REST API answers besides this computer's own, for when it listens on another network interface. Requests naming any other host are refused. In the environment, separate them with commas. Never read from a project's hz.toml. |

## `[capabilities]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `agent_runner` | `HZ_CAPABILITIES__AGENT_RUNNER` | `'claude-code'` | What runs drafts and chats: Claude Code (the default), your own command, or a runner a plugin brings. Never read from a project's hz.toml. |
| `ai_access` | `HZ_CAPABILITIES__AI_ACCESS` | `'claude-code'` | How Heinzelmännchen reaches AI: Claude Code (the default), your company's AI gateway, Pydantic AI, or a way a plugin brings. Never read from a project's hz.toml. |
| `calendar` | `HZ_CAPABILITIES__CALENDAR` | `None` | The connector that reads your calendar, such as Google. Never read from a project's hz.toml. |
| `chat` | `HZ_CAPABILITIES__CHAT` | `None` | The connector for team chat, such as Slack. Never read from a project's hz.toml. |
| `code_host` | `HZ_CAPABILITIES__CODE_HOST` | `None` | The connector for pull requests and code, such as GitHub. Never read from a project's hz.toml. |
| `directory` | `HZ_CAPABILITIES__DIRECTORY` | `'one-on-ones'` | Who reports to whom: guessed from recurring one-on-ones in your calendar (the default, each guess for you to confirm), or read from a directory a plugin connects. Never read from a project's hz.toml. |
| `documents` | `HZ_CAPABILITIES__DOCUMENTS` | `None` | The connectors for documents and pages, such as Google Docs and Confluence; switch on several. Never read from a project's hz.toml. |
| `mail` | `HZ_CAPABILITIES__MAIL` | `None` | The connectors that read your mail, such as Google and a mailbox elsewhere; switch on several. Never read from a project's hz.toml. |
| `meetings` | `HZ_CAPABILITIES__MEETINGS` | `None` | The connector for meeting summaries, such as Zoom. Never read from a project's hz.toml. |
| `tracker` | `HZ_CAPABILITIES__TRACKER` | `None` | The connector for issues, such as GitHub or Jira. Never read from a project's hz.toml. |
| `team_graph` | `HZ_CAPABILITIES__TEAM_GRAPH` | `'hz-graph'` | What draws your team's graph: the built-in graph of your team's contracts and telemetry (the default), or one a plugin brings. Never read from a project's hz.toml. |
| `files` | `HZ_CAPABILITIES__FILES` | `None` | Where a Heinzel finds, makes and changes your files, such as Google Drive. Never read from a project's hz.toml. |
| `web_search` | `HZ_CAPABILITIES__WEB_SEARCH` | `None` | Who searches the web for your Heinzels, such as Brave Search. Without a service, or without its key, the search of their own AI does it. Never read from a project's hz.toml. |
| `local_model` | `HZ_CAPABILITIES__LOCAL_MODEL` | `None` | The open model that runs on this computer, such as the one of the plugin On this Mac. Without one, or until it is downloaded, Apple's model or simple rules do its work. Never read from a project's hz.toml. |

## `[ai]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `daily_budget_usd` | `HZ_AI__DAILY_BUDGET_USD` | `5.0` | What you mean to spend on AI a day, in US dollars: the footer's meter fills against it and turns amber at 75% and red at 100%. What a subscription covers doesn't count. Nothing is stopped by it; each run keeps its own cap. Never read from a project's hz.toml. |
| `on_this_mac` | `HZ_AI__ON_THIS_MAC` | `True` | Headings, topics and moods are worked out on this computer, by a small model. It costs nothing, and with Apple's model or hz's own plugin no text leaves this Mac. Switched off, simple rules do it. Never read from a project's hz.toml. |
| `model_on_this_mac` | `HZ_AI__MODEL_ON_THIS_MAC` | `'auto'` | The better one is the small open model once it is downloaded, until then Apple's. Fix one, and simple rules do the work while it isn't there. Choices: auto, apple, open. Never read from a project's hz.toml. |

## `[ai.access]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `gateway_title` | `HZ_AI_ACCESS__GATEWAY_TITLE` | `'Company AI gateway'` | What people pick your company's AI gateway by. Example: "Example AI". Never read from a project's hz.toml. |
| `gateway_summary` | `HZ_AI_ACCESS__GATEWAY_SUMMARY` | `"Your company's AI gateway CLI, set up in AI access settings."` | One sentence on how the gateway reaches AI. Never read from a project's hz.toml. |
| `gateway_status_command` | `HZ_AI_ACCESS__GATEWAY_STATUS_COMMAND` | platform-specific | The command, one argument per item, that says whether you are signed in without calling a model: exit code 0 when signed in, optionally with a JSON object on its output naming signed_in, models and detail. The gateway isn't set up until this is. Example: ["example", "ai", "status", "--json"]. Never read from a project's hz.toml. |
| `gateway_test_command` | `HZ_AI_ACCESS__GATEWAY_TEST_COMMAND` | platform-specific | One cheap live call, one argument per item, run only when you test the gateway: exit code 0 when it answered, optionally with a JSON object naming ok, detail, model and cost_usd. Example: ["example", "ai", "ping"]. Never read from a project's hz.toml. |
| `gateway_sign_in` | `HZ_AI_ACCESS__GATEWAY_SIGN_IN` | `''` | The command that signs you in, shown as the fix when you aren't. Example: "example login". Never read from a project's hz.toml. |
| `gateway_runner` | `HZ_AI_ACCESS__GATEWAY_RUNNER` | `None` | The agent runner that serves the gateway's chat and coding, such as your own command runner set to the gateway's agent CLI. Choosing the gateway as your AI access binds it. Never read from a project's hz.toml. |
| `gateway_hosts` | `HZ_AI_ACCESS__GATEWAY_HOSTS` | platform-specific | The hosts the gateway passes prompts to, as host names or addresses; shown wherever AI access is listed. Example: "ai.example.com". Never read from a project's hz.toml. |
| `gateway_models` | `HZ_AI_ACCESS__GATEWAY_MODELS` | platform-specific | The models the gateway offers, when its status command doesn't say. Never read from a project's hz.toml. |
| `gateway_env` | `HZ_AI_ACCESS__GATEWAY_ENV` | platform-specific | Environment variables the gateway's commands get besides PATH, HOME, LANG, LC_* and TMPDIR. Heinzelmännchen's credential variables are never passed. Never read from a project's hz.toml. |
| `chatgpt_model` | `HZ_AI_ACCESS__CHATGPT_MODEL` | `None` | The model used with your ChatGPT plan, one it offers through Sign in with ChatGPT; sign in first. Never read from a project's hz.toml. |
| `api` | `HZ_AI_ACCESS__API` | `None` | Which API the Pydantic AI endpoint at the base address speaks: OpenAI's (the default) or Anthropic's Messages API, as a company proxy may. Headers from ANTHROPIC_CUSTOM_HEADERS in hz's environment are never sent there; the Claude Code runner and the engine runner's MCP servers still get the variable. Choices: openai, anthropic. Never read from a project's hz.toml. |
| `plugin_model` | `HZ_AI_ACCESS__PLUGIN_MODEL` | `None` | The model hz runs chat, drafts and schedules on when your AI access is a plugin's models, one it lists; its first available one when not set. Never read from a project's hz.toml. |
| `plugin_effort` | `HZ_AI_ACCESS__PLUGIN_EFFORT` | `None` | How hard a plugin's model thinks, low to max, for a model that takes an effort; the model's own default when not set. Choices: low, medium, high, xhigh, max. Never read from a project's hz.toml. |
| `model` | `HZ_AI_ACCESS__MODEL` | `None` | The model Pydantic AI uses: vendor:model for a vendor's API, or the name your endpoint knows when a base address is set. Its key is the credential ai.access/api-key or the vendor's own variable. Example: "anthropic:claude-sonnet-4-5". Never read from a project's hz.toml. |
| `base_url` | `HZ_AI_ACCESS__BASE_URL` | `None` | The address of an OpenAI-compatible endpoint, such as Ollama, LM Studio, vLLM or OpenRouter. A key is optional and goes only over https, or over http to this computer. Example: "http://localhost:11434/v1". Never read from a project's hz.toml. |

## `[graph]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `time_zone` | `HZ_GRAPH__TIME_ZONE` | `None` | The time zone your team's contract schedules are read in; your computer's when not set. |
| `offline_after` | `HZ_GRAPH__OFFLINE_AFTER` | `'2d'` | How long a Heinzelmännchen may stay silent, without even a heartbeat, before it shows as offline: a number with m, h or d, such as 36h. Example: "36h". |
| `weeks` | `HZ_GRAPH__WEEKS` | `4` | How many weeks of kept promises the team graph counts. |

## `[heinzel]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `user_dir` | `HZ_HEINZEL__USER_DIR` | platform-specific | The folder of your own contracts; those with a schedule run on your daemon. Never read from a project's hz.toml. |
| `schedule_team` | `HZ_HEINZEL__SCHEDULE_TEAM` | platform-specific | Team contracts your daemon runs on their schedule, by name; add @sha256: and a hash to run only the version you approved. The others run only when started by hand, so a team's contracts don't run on everyone's daemon. Example: ["weekly-report"]. Never read from a project's hz.toml. |
| `max_usd` | `HZ_HEINZEL__MAX_USD` | `1.0` | The most one run of a contract may cost in US dollars, scheduled or by hand, whatever the contract asks for. A scheduled run's retries share it. Never read from a project's hz.toml. |
| `all_month_max_usd` | `HZ_HEINZEL__ALL_MONTH_MAX_USD` | `20.0` | The most all your Heinzels together may cost in US dollars in a calendar month when a key pays for each answer, on this computer. Then each of them says so and asks the AI nothing more until next month, or until you raise this. No other AI takes over. Never read from a project's hz.toml. |
| `session_max_usd` | `HZ_HEINZEL__SESSION_MAX_USD` | `10.0` | The most one Heinzel may cost in US dollars in a calendar month when a key pays for each answer: its chat and its jobs together. Then it says so and asks the AI nothing more until next month, or until you raise this. What a plan covers doesn't count. Never read from a project's hz.toml. |
| `message_max_usd` | `HZ_HEINZEL__MESSAGE_MAX_USD` | `1.0` | The most one answer of a Heinzel may cost in US dollars when a key pays for it, also in a run of a job. Then it stops and says so; it may pass this by its last step. Never read from a project's hz.toml. |
| `jobs_day_max_usd` | `HZ_HEINZEL__JOBS_DAY_MAX_USD` | `1.0` | The most the jobs of one Heinzel may use in a day in US dollars at list prices, on a plan too, unless you choose another amount inside it, under Customize. Then none of them starts by itself until tomorrow, or until you raise this. One that has begun is finished, so a day may pass this a little; Try it now still works. Never read from a project's hz.toml. |
| `dreaming` | `HZ_HEINZEL__DREAMING` | `True` | Once a night each Heinzel you talked with thinks back on its day: it keeps what matters in its notes, tidies them and goes on with the story of its life. It uses the small model of your AI, where it names one, and never starts on battery or while you work. Off, no Heinzel does; for a single one, pause it on its page. Never read from a project's hz.toml. |
| `learn_skills` | `HZ_HEINZEL__LEARN_SKILLS` | `True` | When you correct a Heinzel or show it how something is done, it writes that down as a skill, or changes the one that is there. Its answer says so, with Undo. Off, it does so only when you ask. Never read from a project's hz.toml. |
| `searches_month_max` | `HZ_HEINZEL__SEARCHES_MONTH_MAX` | `1000` | How often all your Heinzels together may ask your search service, such as Brave Search, in a calendar month on this computer. After that the search of their own AI does it until next month, or until you raise this. Never read from a project's hz.toml. |
| `searches_ask_first` | `HZ_HEINZEL__SEARCHES_ASK_FIRST` | `False` | The words of a search go to your search service, such as Brave Search, or to the company of the Heinzel's AI. Switched off, a topic from your mail or calendar can be among them; a number, an address or a key that you did not type still waits for your yes. A job and a helper always ask. Never read from a project's hz.toml. |
| `pictures_max_mb` | `HZ_HEINZEL__PICTURES_MAX_MB` | `200` | A Heinzel shows pictures from the web in its answers, and hz keeps them with the chat. This is how much they may take in one chat, in megabytes: 200 are about 1,000 pictures. After that it answers with links. 0 switches pictures from the web off. Never read from a project's hz.toml. |
| `subscription_budget_mode` | `HZ_HEINZEL__SUBSCRIPTION_BUDGET_MODE` | `'plan-unknown'` | Subscription plans use provider limits and report unknown dollar cost; USD caps govern APIs. With a dollar cap, every turn must stay under the dollar limit, so subscription turns are blocked for now. Choices: usd-cap, plan-unknown. Never read from a project's hz.toml. |
| `chat_requests` | `HZ_HEINZEL__CHAT_REQUESTS` | `40` | How often a Heinzel may ask its AI while it works on one message of yours. The last step is kept for its answer: what is done and what is left. Never read from a project's hz.toml. |
| `chat_minutes` | `HZ_HEINZEL__CHAT_MINUTES` | `10` | How long a Heinzel may work on one message of yours. The last minute is kept for its answer. Never read from a project's hz.toml. |
| `chat_history_kb` | `HZ_HEINZEL__CHAT_HISTORY_KB` | `48` | How much of the conversation so far goes to the AI word for word with each message, in kilobytes. The saved conversation always stays complete. Never read from a project's hz.toml. |
| `retention_days` | `HZ_HEINZEL__RETENTION_DAYS` | `90` | How long drafts and the inputs they were made from are kept, counted from when they were made; 0 keeps them forever. Receipts are always kept, with a hash of the draft instead of its text. Never read from a project's hz.toml. |
| `shared_folder` | `HZ_HEINZEL__SHARED_FOLDER` | `None` | The folder all your Heinzels share with you: their notes, a page about each of them, and the files they make. Empty: Heinzel in your home folder. What is there already is not moved. Never read from a project's hz.toml. |
| `note_lists` | `HZ_HEINZEL__NOTE_LISTS` | `True` | A list of your notes and a log of what changed on which day, as files beside the notes, so that other programs find their way in the folder. What you write in them yourself stays. Switched off, hz takes its part out again when a note changes next. Never read from a project's hz.toml. |
| `outside_agents` | `HZ_HEINZEL__OUTSIDE_AGENTS` | `True` | A program of yours, such as Claude Code, can find your Heinzels, give them tasks and ask how far they are. What a Heinzel would change or send still waits for your own press. Never read from a project's hz.toml. |
| `outside_agents_over_http` | `HZ_HEINZEL__OUTSIDE_AGENTS_OVER_HTTP` | `False` | The same for agents that reach hz over the network with a token you made. Never read from a project's hz.toml. |

## `[org]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `handle` | `HZ_ORG__HANDLE` | `None` | Your short name in teams, pull requests and contracts: lowercase letters, digits and dashes. Your GitHub login is a good choice. Example: "mira". Never read from a project's hz.toml. |
| `role` | `HZ_ORG__ROLE` | `None` | What you do on your team, shown in your profile. Choices: engineer, engineering-manager, product-manager, program-manager. Never read from a project's hz.toml. |
| `timezone` | `HZ_ORG__TIMEZONE` | `None` | Your time zone. The agenda and your default working hours use it. Example: "Europe/Berlin". Never read from a project's hz.toml. |
| `working_hours` | `HZ_ORG__WORKING_HOURS` | `(9, 18)` | When your working day starts and ends. In the environment, write them as 09-18. Example: "09-18". Never read from a project's hz.toml. |
| `travel_minutes` | `HZ_ORG__TRAVEL_MINUTES` | `30` | How many minutes hz keeps free before and after an entry with a place when it looks for a free time. A call has no way. 0 keeps none. Never read from a project's hz.toml. |
| `github` | `HZ_ORG__GITHUB` | `None` | Your GitHub login, needed to approve and own contracts in a team. Example: "mira". Never read from a project's hz.toml. |
| `coding_agent` | `HZ_ORG__CODING_AGENT` | `None` | The coding agent you write drafts with. Choices: claude-code, command, none. Never read from a project's hz.toml. |
| `name` | `HZ_ORG__NAME` | `None` | Your name, from your Google or GitHub sign-in. hz keeps it on this computer, never in a repository. The jobs of your Heinzels tell it to your AI, so that it knows you in what it reads. Never read from a project's hz.toml. |
| `email` | `HZ_ORG__EMAIL` | `None` | Your work email, from your Google sign-in. It stays on this computer, never in a repository. Example: "mira@example.com". Never read from a project's hz.toml. |

## `[org.countdown]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `extend_notify_slack` | `HZ_ORG_COUNTDOWN__EXTEND_NOTIFY_SLACK` | `False` | If extending makes you late, Slack-message your next meeting's organizer (yours: its first accepted guest); needs the Slack app reinstalled from its current manifest, which reads people's email. Never read from a project's hz.toml. |
| `extend_updates_calendar` | `HZ_ORG_COUNTDOWN__EXTEND_UPDATES_CALENDAR` | `False` | Move the end of a meeting you organize, and the start of your next one if you organize it, to the new end; only that occurrence, and its guests get the calendar's usual update. Never read from a project's hz.toml. |
| `hide_titles` | `HZ_ORG_COUNTDOWN__HIDE_TITLES` | `False` | For when you share your screen or show it on a second display: hz can't know about either. On a mirrored display they are hidden anyway. Never read from a project's hz.toml. |
| `invitations` | `HZ_ORG_COUNTDOWN__INVITATIONS` | `'pop-up'` | Where new invitations show, with Accept, Maybe and Decline: as a small silent card on your Mac when you are free, only in the calendar and its menu, or not at all. Choices: pop-up, menu, off. Never read from a project's hz.toml. |
| `week_line` | `HZ_ORG_COUNTDOWN__WEEK_LINE` | `True` | One quiet line in your calendar, for you alone: how many meetings ended in time, as far as your clicks tell. Kept on this computer for a week, without titles or people; off deletes it. Never read from a project's hz.toml. |

## `[report]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `user` | `HZ_REPORT__USER` | `None` | Your handle in your team's roster; every entry you report carries it. Example: "mira". Never read from a project's hz.toml. |

## `[suggest]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `tracker` | `HZ_SUGGEST__TRACKER` | `None` | The connector that takes what you suggest about Heinzel. Your work tracker is used only if you choose it; while none is chosen, Suggest a change asks for one first. Never read from a project's hz.toml. |
| `project` | `HZ_SUGGEST__PROJECT` | `'heinzel'` | The project in that tracker that gets what you suggest about Heinzel, by the tracker's own name. |

## `[system.agent]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `skill_dirs` | `HZ_SYSTEM_AGENT__SKILL_DIRS` | platform-specific | Folders Heinzelmännchen's skills are copied into when you install them for your coding agents, one per agent. Never read from a project's hz.toml. |

## `[system.changelog]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `github_token` | `HZ_SYSTEM_CHANGELOG__GITHUB_TOKEN` | `None` | A GitHub token for reading what newer releases bring, which works without one at a lower rate limit. Also read from GH_TOKEN or GITHUB_TOKEN, used with GitHub only, and never by the hourly update check. Never read from a project's hz.toml. |

## `[system.credential]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `backend` | `HZ_SYSTEM_CREDENTIAL__BACKEND` | `'auto'` | Where Heinzelmännchen keeps passwords and tokens: the system keychain when there is one, any configured keyring, or read-only environment variables named HZ_CREDENTIAL_<SERVICE>_<NAME>. Choices: auto, keyring, environment. Never read from a project's hz.toml. |

## `[system.daemon]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `unit_dir` | `HZ_SYSTEM_DAEMON__UNIT_DIR` | platform-specific | Where installing the daemon writes its LaunchAgent on macOS, or its systemd user units on Linux. Never read from a project's hz.toml. |
| `mode` | `HZ_SYSTEM_DAEMON__MODE` | `'resident'` | resident: one background process runs every task when it is due; tick: a timer starts a short run every few minutes. Applies when the service is installed, restarted or updated. Choices: resident, tick. Never read from a project's hz.toml. |
| `max_children` | `HZ_SYSTEM_DAEMON__MAX_CHILDREN` | `None` | Leave unset for automatic capacity. Up to four tasks run at once, rising with active listeners to six listeners and two scheduled tasks. Set a number for a fixed total. Start now can exceed either limit. Restart the background service to apply changes. Example: 8. Never read from a project's hz.toml. |
| `load_all_plugins` | `HZ_SYSTEM_DAEMON__LOAD_ALL_PLUGINS` | `False` | A scheduled task starts with only its own plugin and loads the others when it asks for them, which halves its cost. Turn this on if a task fails that way. Never read from a project's hz.toml. |
| `load_all_plugins_for` | `HZ_SYSTEM_DAEMON__LOAD_ALL_PLUGINS_FOR` | `frozenset()` | Only the tasks of these modules start with every plugin loaded. In the environment, separate them with commas. Never read from a project's hz.toml. |

## `[system.directory]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `lookback_days` | `HZ_SYSTEM_DIRECTORY__LOOKBACK_DAYS` | `56` | How many days of your calendar, up to today, to search for recurring one-on-ones; at least 42, so a meeting every two weeks shows up three times. |
| `min_occurrences` | `HZ_SYSTEM_DIRECTORY__MIN_OCCURRENCES` | `3` | How often two people must have met alone, weekly or every two weeks, before a reporting line between them is guessed. |

## `[system.notify]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `enabled` | `HZ_SYSTEM_NOTIFY__ENABLED` | `True` | Keep a list of notices at all; off turns every kind off. Never read from a project's hz.toml. |
| `draft` | `HZ_SYSTEM_NOTIFY__DRAFT` | `True` | Notify when a draft is ready to read and approve. Never read from a project's hz.toml. |
| `heinzel` | `HZ_SYSTEM_NOTIFY__HEINZEL` | `True` | Notify when a personal Heinzel checks in. Never read from a project's hz.toml. |
| `failed` | `HZ_SYSTEM_NOTIFY__FAILED` | `True` | Notify when a contract run on your daemon failed. Never read from a project's hz.toml. |
| `doctor` | `HZ_SYSTEM_NOTIFY__DOCTOR` | `True` | Notify when a health check finds something degraded or down. Never read from a project's hz.toml. |
| `release` | `HZ_SYSTEM_NOTIFY__RELEASE` | `False` | Notify when a newer release of Heinzelmännchen is out. Never read from a project's hz.toml. |
| `plugin` | `HZ_SYSTEM_NOTIFY__PLUGIN` | `True` | Notify when an installed plugin reports something that needs attention. Never read from a project's hz.toml. |
| `calendar` | `HZ_SYSTEM_NOTIFY__CALENDAR` | `False` | Remind you before meetings start and end. The background service reads your calendar about every 30 seconds, also while the app is closed. Never read from a project's hz.toml. |
| `sound` | `HZ_SYSTEM_NOTIFY__SOUND` | `False` | Play the system notification sound with Heinzel Notifier on macOS, for every notice. A job or an alert you asked for with a sound makes one also while this is off. Never read from a project's hz.toml. |
| `quiet` | `HZ_SYSTEM_NOTIFY__QUIET` | `False` | Keep notices in the list but never pop one up, not even an urgent one. Never read from a project's hz.toml. |
| `working_hours` | `HZ_SYSTEM_NOTIFY__WORKING_HOURS` | `True` | Hold notices that aren't urgent until your working hours start, Monday to Friday, in your time zone (both under Your profile). Never read from a project's hz.toml. |
| `per_hour` | `HZ_SYSTEM_NOTIFY__PER_HOUR` | `6` | At most this many pop-ups an hour; the rest go to the list only. Never read from a project's hz.toml. |
| `repeat_hours` | `HZ_SYSTEM_NOTIFY__REPEAT_HOURS` | `24` | The same notice again within this many hours is dropped. Never read from a project's hz.toml. |
| `native` | `HZ_SYSTEM_NOTIFY__NATIVE` | `True` | Let the daemon show system notifications (Heinzel Notifier on macOS, notify-send on Linux) when no web app is open. Never read from a project's hz.toml. |
| `chat_notifications` | `HZ_SYSTEM_NOTIFY__CHAT_NOTIFICATIONS` | `False` | Also send every notice that pops up to your own direct messages, through your chat connector, if it can. The app keeps showing them. Never read from a project's hz.toml. |
| `chat_questions` | `HZ_SYSTEM_NOTIFY__CHAT_QUESTIONS` | `False` | Also ask a Heinzel's questions in your own direct messages, through your chat connector, if it can: its whole message, which may quote what it read. The first answer counts, in the app or in chat. Never read from a project's hz.toml. |
| `chat_wait_minutes` | `HZ_SYSTEM_NOTIFY__CHAT_WAIT_MINUTES` | `5` | How long a question waits for your answer in chat; then it stays open in the app. Never read from a project's hz.toml. |
| `push` | `HZ_SYSTEM_NOTIFY__PUSH` | `False` | Also push every notice that pops up to the iPhone, iPad and Mac apps you registered, end-to-end encrypted through the Heinzel push relay. Off, nothing is sent to the relay. Needs the preview feature push_notices. Never read from a project's hz.toml. |
| `push_draft` | `HZ_SYSTEM_NOTIFY__PUSH_DRAFT` | `True` | Push drafts to approve to your devices too, when push is on. Never read from a project's hz.toml. |
| `push_heinzel` | `HZ_SYSTEM_NOTIFY__PUSH_HEINZEL` | `True` | Push Heinzel notifications to your devices too, when push is on. Never read from a project's hz.toml. |
| `push_failed` | `HZ_SYSTEM_NOTIFY__PUSH_FAILED` | `True` | Push failed runs to your devices too, when push is on. Never read from a project's hz.toml. |
| `push_doctor` | `HZ_SYSTEM_NOTIFY__PUSH_DOCTOR` | `True` | Push health problems to your devices too, when push is on. Never read from a project's hz.toml. |
| `push_release` | `HZ_SYSTEM_NOTIFY__PUSH_RELEASE` | `True` | Push new releases to your devices too, when push is on. Never read from a project's hz.toml. |
| `push_plugin` | `HZ_SYSTEM_NOTIFY__PUSH_PLUGIN` | `True` | Push plugin notices to your devices too, when push is on. Never read from a project's hz.toml. |
| `push_calendar` | `HZ_SYSTEM_NOTIFY__PUSH_CALENDAR` | `True` | Push calendar reminders to your devices too, when push is on. Never read from a project's hz.toml. |

## `[system.place]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `workspace` | `HZ_SYSTEM_PLACE__WORKSPACE` | `''` | The town of the Mac this workspace runs on, such as “Lisbon, Portugal”, or a point such as “38.72,-9.14”. The Heinzel app on that Mac finds it by itself; set it for a Mac without the app. Never read from a project's hz.toml. |
| `ask_online` | `HZ_SYSTEM_PLACE__ASK_ONLINE` | `True` | Photon, a free service of komoot with the map of OpenStreetMap, is asked for a town that isn't in hz's own list. It gets the name you typed, or the place to about a kilometre, and sees your internet address. Off, nobody is asked. Never read from a project's hz.toml. |
| `town_service` | `HZ_SYSTEM_PLACE__TOWN_SERVICE` | `'https://photon.komoot.io'` | The address of a Photon service. Change it when you run your own. Never read from a project's hz.toml. |

## `[system.plugin]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `catalog_sources` | `HZ_SYSTEM_PLUGIN__CATALOG_SOURCES` | `['helmut-hoffer-von-ankershoffen/heinzel-plugins', 'helmut-hoffer-von-ankershoffen/heinzel']` | GitHub repositories scanned for plugin projects, in addition to topic discovery. |
| `catalog_feed` | `HZ_SYSTEM_PLUGIN__CATALOG_FEED` | `'https://heinzel.team/catalog.json'` | The static catalog of first-party plugins, read before GitHub so that Discover and screenshot previews need no GitHub API request. HTTPS on heinzel.team or raw.githubusercontent.com only; no credentials or redirects. Empty turns it off. Never read from a project's hz.toml. |
| `change_stall_minutes` | `HZ_SYSTEM_PLUGIN__CHANGE_STALL_MINUTES` | `30` | How long a plugin add, update, repair or restore may stall before it is stopped and rolled back, so a hung one never holds later changes and automatic updates off. In the web server and the daemon it is the change's total time. Never read from a project's hz.toml. |
| `github_token` | `HZ_SYSTEM_PLUGIN__GITHUB_TOKEN` | `None` | A GitHub token for searching plugins and reading a repository before adding a plugin from it, when the GitHub CLI isn't installed; both work without one at a lower rate limit. Also read from GH_TOKEN or GITHUB_TOKEN, and used with GitHub only. Never read from a project's hz.toml. |

## `[system.runner]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `model` | `HZ_SYSTEM_RUNNER__MODEL` | `None` | Leave empty for Claude subscription chat. Example: "sonnet". Never read from a project's hz.toml. |
| `claude_executable` | `HZ_SYSTEM_RUNNER__CLAUDE_EXECUTABLE` | `'claude'` | The Claude Code CLI to run: a name found on your PATH, or the full path to it. Never read from a project's hz.toml. |
| `codex_executable` | `HZ_SYSTEM_RUNNER__CODEX_EXECUTABLE` | `'codex'` | The Codex CLI to run: a name found on your PATH, or the full path to it. Never read from a project's hz.toml. |
| `codex_model` | `HZ_SYSTEM_RUNNER__CODEX_MODEL` | `None` | The model every Codex run uses; Codex's own default when not set. Example: "gpt-5-codex". Never read from a project's hz.toml. |
| `codex_effort` | `HZ_SYSTEM_RUNNER__CODEX_EFFORT` | `None` | How hard every Codex run thinks; Codex's own default when not set. Choices: minimal, low, medium, high, xhigh. Never read from a project's hz.toml. |
| `read_only_tools` | `HZ_SYSTEM_RUNNER__READ_ONLY_TOOLS` | `['Read', 'Grep', 'Glob']` | Claude Code tools a run may use; a profile asking for any other is refused. Add only tools that can't change anything. Never read from a project's hz.toml. |
| `command` | `HZ_SYSTEM_RUNNER__COMMAND` | platform-specific | Your own runner's command line, one argument per item, never run through a shell. Placeholders: {prompt_file}, {contract_file}, {output_file}, {working_dir}, {tools}, {model}, {timeout_seconds}, {max_usd} and {mcp_config}, a JSON file of MCP servers for a chat's tools. Double braces are literal braces. Example: ["mytool", "ai", "run", "--prompt", "{prompt_file}"]. Never read from a project's hz.toml. |
| `command_output` | `HZ_SYSTEM_RUNNER__COMMAND_OUTPUT` | `'stdout'` | Where your own runner's result is read from: what the command prints, or the output file. Choices: stdout, file. Never read from a project's hz.toml. |
| `command_format` | `HZ_SYSTEM_RUNNER__COMMAND_FORMAT` | `'text'` | How your own runner's result is read: as the draft itself, or as JSON with the draft under the draft key and, optionally, usage and total_cost_usd. Choices: text, json. Never read from a project's hz.toml. |
| `command_draft_key` | `HZ_SYSTEM_RUNNER__COMMAND_DRAFT_KEY` | `'result'` | The key of the draft in your own runner's JSON result. Never read from a project's hz.toml. |
| `command_enforces_read_only` | `HZ_SYSTEM_RUNNER__COMMAND_ENFORCES_READ_ONLY` | `False` | Your own runner refuses to run until this is on. Turn it on once your command limits its agent to tools that can't change anything. Never read from a project's hz.toml. |
| `command_read_only_tools` | `HZ_SYSTEM_RUNNER__COMMAND_READ_ONLY_TOOLS` | platform-specific | Tools, as your command names them, that a profile may ask your own runner for; any other is refused. Never read from a project's hz.toml. |
| `command_env` | `HZ_SYSTEM_RUNNER__COMMAND_ENV` | platform-specific | Environment variables your command gets besides PATH, HOME, LANG, LC_* and TMPDIR, such as the one holding its own sign-in. Heinzelmännchen's credential variables are never passed. Never read from a project's hz.toml. |
| `ask_max_usd` | `HZ_SYSTEM_RUNNER__ASK_MAX_USD` | `0.25` | Requested cap; enforcement depends on the runner. Never read from a project's hz.toml. |

## `[system.runner.chat]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `session_max_usd` | `HZ_SYSTEM_RUNNER_CHAT__SESSION_MAX_USD` | `2.0` | Stops new messages at the recorded spending limit. Never read from a project's hz.toml. |
| `keep_days` | `HZ_SYSTEM_RUNNER_CHAT__KEEP_DAYS` | `30` | Runner chats only; personal conversations are excluded. Never read from a project's hz.toml. |
| `keep_sessions` | `HZ_SYSTEM_RUNNER_CHAT__KEEP_SESSIONS` | `50` | Beyond this, chats empty for a day go first, then the oldest; a waiting approval stays. Never read from a project's hz.toml. |
| `tools` | `HZ_SYSTEM_RUNNER_CHAT__TOOLS` | `'everyday'` | Which operations the chat's Heinzel can use: the everyday ones, or all of them. Every tool is included with every message, so fewer make each message cheaper. Choices: everyday, all. Never read from a project's hz.toml. |

## `[system.skill]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `chat` | `HZ_SYSTEM_SKILL__CHAT` | `None` | The skills the chat may load, by name; when not set, the core's own skills. Never read from a project's hz.toml. |
| `personal_dir` | `HZ_SYSTEM_SKILL__PERSONAL_DIR` | `None` | A folder of your own skills, each a folder with a SKILL.md; they win over every plugin's. Defaults to a skills folder in your configuration folder. Never read from a project's hz.toml. |
| `export_dirs` | `HZ_SYSTEM_SKILL__EXPORT_DIRS` | platform-specific | The folders chosen skills are exported into, one per coding agent, each named after the skill with heinzel- before it. Never read from a project's hz.toml. |

## `[system.sound]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `name` | `HZ_SYSTEM_SOUND__NAME` | `'singularity'` | The soundscape of the web app; off is no sound, and plugins can bring others. Singularity until you choose. Never read from a project's hz.toml. |
| `volume` | `HZ_SYSTEM_SOUND__VOLUME` | `50` | How loud, from 0 to 100. Never read from a project's hz.toml. |
| `follow_theme` | `HZ_SYSTEM_SOUND__FOLLOW_THEME` | `False` | Play the soundscape that goes with your theme, when it has one, instead of the one you chose. Never read from a project's hz.toml. |
| `mute_in_meetings` | `HZ_SYSTEM_SOUND__MUTE_IN_MEETINGS` | `True` | Mute while your calendar says you are in a meeting; needs a connected calendar. Never read from a project's hz.toml. |
| `duck_while_typing` | `HZ_SYSTEM_SOUND__DUCK_WHILE_TYPING` | `True` | Play softer while you type in the chat. Never read from a project's hz.toml. |

## `[system.state]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `personal` | `HZ_SYSTEM_STATE__PERSONAL` | `None` | Your own private state repository, which hz pushes this machine's presence and adoption to, on the branch hz/<your handle>/<machine>. Unset, nothing leaves this machine. Example: "https://github.com/mira-example/heinzel-state-mira". Never read from a project's hz.toml. |

## `[system.theme]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `name` | `HZ_SYSTEM_THEME__NAME` | `'default'` | The selected theme; when unset a plugin may recommend one. Explicit default uses the built-in fallback. Never read from a project's hz.toml. |
| `show_team_name` | `HZ_SYSTEM_THEME__SHOW_TEAM_NAME` | `True` | Use your team name in the sidebar when one is set. Otherwise use the selected theme's branding. Never read from a project's hz.toml. |

## `[system.ui]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `contributions` | `HZ_SYSTEM_UI__CONTRIBUTIONS` | platform-specific | Which status items, actions and widgets show in which place of the app; anything you leave out keeps the place its module chose. Never read from a project's hz.toml. |
| `views` | `HZ_SYSTEM_UI__VIEWS` | platform-specific | Which view each Today card with several views shows, as you last left it. Never read from a project's hz.toml. |
| `save_on_click` | `HZ_SYSTEM_UI__SAVE_ON_CLICK` | platform-specific | Per plugin, whether the actions it marks as small private writes save when you click them, and which ones you allowed; set it on the plugin's page in Settings. Never read from a project's hz.toml. |
| `audio_visualizer` | `HZ_SYSTEM_UI__AUDIO_VISUALIZER` | `True` | Show the audio visualizer at the right edge of the app. On by default; the sounds Heinzel plays itself need no permission, and nothing is captured from other audio until you share a tab or use the microphone. Styles are chosen in Appearance. Never read from a project's hz.toml. |

## `[team]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `name` | `HZ_TEAM__NAME` | `None` | What your team is called here, e.g. Payments. Shown in the team graph and on your profile. Example: "Payments". Never read from a project's hz.toml. |
| `short_name` | `HZ_TEAM__SHORT_NAME` | `None` | A compact team label, up to 16 characters. Leave it empty to use a suggestion from the team name. Example: "DS". Never read from a project's hz.toml. |
| `repository` | `HZ_TEAM__REPOSITORY` | `None` | Your team repository's address, the invite others join with; empty for a team repository that exists only on this computer. Example: "https://github.com/example/team.git". Never read from a project's hz.toml. |
| `checkout` | `HZ_TEAM__CHECKOUT` | `None` | The folder your team repository is checked out in; its workflows folder holds the team's contracts. Never read from a project's hz.toml. |
| `layer` | `HZ_TEAM__LAYER` | `None` | The layer plugin your team uses, by module name, when your team repository names none or you want another. Example: "acme-payments". Never read from a project's hz.toml. |

## `[tracker]`

| Key | Environment variable | Default | Description |
| --- | --- | --- | --- |
| `projects` | `HZ_TRACKER__PROJECTS` | `['heinzel']` | The projects in your tracker that are read and filed into, by the tracker's own names; the first one gets a new work item that names none. |
