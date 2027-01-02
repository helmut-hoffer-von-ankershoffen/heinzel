# CLI reference

Discover every command and its schemas with hz --command-tree (JSON). Every operation accepts --json. Commands marked (expert) run like any other but are listed in help and completion only in expert mode: hz system expert on.

**Usage**:

```console
$ hz [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--command-tree`: Print every command, argument, option and operation schema as JSON, including expert commands.
* `-V, --version`: Show the version and repository, Python, platform, installation and plugins, then exit.
* `--install-completion`: Install completion for the current shell.
* `--show-completion`: Show completion for the current shell, to copy it or customize the installation.
* `--help`: Show this message and exit.

**Commands**:

* `ai`: How hz reaches AI, and what it spends:...
* `app`: Manage the native Heinzel desktop app.
* `chat`: Chat with the agent runner in this...
* `document`: (expert) Open and search your documents in...
* `graph`: Show your team&#x27;s contracts: who keeps...
* `heinzel`: Your Heinzelmännchen: durable Heinzels...
* `join`: Join a team from its invite line: finds...
* `mail`: (expert) Your new mail as one list: who...
* `org`: Your profile, and the team, org and...
* `report`: Telemetry: log what a Heinzelmännchen did,...
* `setup`: Set up what is still missing, wizard...
* `shot`: (expert) Take a picture of one of hz&#x27;s own...
* `suggest`: (expert) Suggest a change to Heinzel: it...
* `system`: Inspect, configure, diagnose and update...
* `team`: Your team&#x27;s repository: create one (`hz...
* `tracker`: (expert) The work items in your own...
* `ui`: Open the web workspace or manage its...
* `work`: (expert) Let a Heinzel work in a folder...

## `hz ai`

How hz reaches AI, and what it spends: tokens and cost per run.

**Usage**:

```console
$ hz ai [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `access`: (expert) Pick how hz reaches AI: Claude...
* `get-model`: Download the small open model to this Mac,...
* `models`: (expert) List the models and efforts of...
* `on-this-mac`: Say which model on this Mac makes headings...
* `remove-model`: Remove the small open model from this Mac...
* `usage`: (expert) Show what AI runs used and cost...

### `hz ai access`

(expert) Pick how hz reaches AI: Claude Code, your company&#x27;s gateway, or an option a plugin adds.

**Usage**:

```console
$ hz ai access [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `key`: (expert) Whether a Model API key is stored...
* `key-place`: (expert) Where the key of a plugin&#x27;s...
* `list`: (expert) List the AI access options, the...
* `login`: (expert) Sign in to ChatGPT in your...
* `test`: (expert) Run one cheap live check of an AI...
* `use`: (expert) Use an AI access option: sets...

#### `hz ai access key`

(expert) Whether a Model API key is stored in your keychain; never shows it.

**Usage**:

```console
$ hz ai access key [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz ai access key-place`

(expert) Where the key of a plugin&#x27;s option is kept, for the Mac app that hands it to your other Macs.

**Usage**:

```console
$ hz ai access key-place [OPTIONS] {option}
```

**Arguments**:

* `option <str>`: The plugin&#x27;s option the key is for.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz ai access list`

(expert) List the AI access options, the one in use, whether each is signed in, and what runs each use.

**Usage**:

```console
$ hz ai access list [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz ai access login`

(expert) Sign in to ChatGPT in your browser, so the `chatgpt` option uses your plan instead of an API key.

**Usage**:

```console
$ hz ai access login [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz ai access test`

(expert) Run one cheap live check of an AI access option and keep the result; this may cost a little.

**Usage**:

```console
$ hz ai access test [OPTIONS]
```

**Options**:

* `--name <str>`: The option to test, e.g. `gateway`; the one in use when not given.
* `--all / --no-all`: Ask every model of a plugin&#x27;s models one tiny request each, at most 24, and mark the ones that don&#x27;t answer unavailable in the model picker; a few tokens per model.  [default: no-all]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz ai access use`

(expert) Use an AI access option: sets capabilities.ai_access, and agent_runner if the option names one.

**Usage**:

```console
$ hz ai access use [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: The AI access to use, one `hz ai access list` shows, e.g. `claude-code`.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz ai get-model`

Download the small open model to this Mac, or go on where it stopped, and wait until it is ready.

**Usage**:

```console
$ hz ai get-model [OPTIONS]
```

**Options**:

* `--metered / --no-metered`: Download on a phone&#x27;s connection too, which may cost you.  [default: no-metered]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz ai models`

(expert) List the models and efforts of the AI access in use, to pick from with `hz chat send --model`.

**Usage**:

```console
$ hz ai models [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz ai on-this-mac`

Say which model on this Mac makes headings and topics, or why rules do, and how far a download is.

**Usage**:

```console
$ hz ai on-this-mac [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz ai remove-model`

Remove the small open model from this Mac and give its space back; a download that runs is stopped.

**Usage**:

```console
$ hz ai remove-model [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz ai usage`

(expert) Show what AI runs used and cost today, this week and this month, by model, Heinzel, job or cause.

**Usage**:

```console
$ hz ai usage [OPTIONS]
```

**Options**:

* `--period <today|week|month>`: `today` (since local midnight), `week` (the last seven days) or `month` (since the 1st).  [default: today]
* `--by <access|model|heinzel|cause|job>`: Break down by `access`, `model`, `heinzel`, `cause` or `job`.  [default: model]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

## `hz app`

Manage the native Heinzel desktop app.

**Usage**:

```console
$ hz app [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `doctor`: Check whether macOS will open the...
* `install`: Install the desktop app for this version...
* `open`: Open the desktop app, installing it first...
* `refresh`: Refresh the managed app after an orderly...
* `uninstall`: Remove the managed desktop app and keep...
* `update`: Update the managed desktop to this hz...

### `hz app doctor`

Check whether macOS will open the installed desktop app, without launching it.

**Usage**:

```console
$ hz app doctor [OPTIONS]
```

**Options**:

* `--fix`: Install a changed app again and remove the quarantine mark Heinzel added.
* `--json`: Print the state as JSON on stdout.
* `--help`: Show this message and exit.

### `hz app install`

Install the desktop app for this version of Heinzel.

Install or refresh the desktop app to match this hz version. Use `hz system update` to update Heinzel core
and plugins. On a Mac this is the native app; an Electron app from an earlier version is replaced by it.

Heinzel installs only an app that this project signed with its Apple Developer ID and that Apple
notarized. It checks the download&#x27;s origin and sha256 too, and by default does not quarantine the app.

**Usage**:

```console
$ hz app install [OPTIONS]
```

**Options**:

* `--keep-quarantine`: Mark the app as downloaded so macOS asks once before the first open (Open Anyway in System Settings, Privacy &amp; Security).
* `--replace`: Also replace a Heinzelmaennchen.app that hz app install did not install. It goes to the Trash once the verified copy is here; nothing is deleted.
* `-y, --yes`: Forget an earlier install whose app is gone, without asking.
* `--details`: Also print the installer&#x27;s full diagnosis (paths and internal state) when something fails.
* `--flavor <native|electron>`: Which desktop app: native (the only one on macOS) or electron (the only one on Linux). On a Mac that still has the Electron app, native also quits it and opens the new app; without this option it follows with its update.
* `--restart`: If the app is open and needs the update, quit it, install, and open it again. It waits up to 20 seconds for the quit and never forces it: an app still open then is left open and the command ends with exit code 75. --flavor native always does this to an Electron app.
* `--help`: Show this message and exit.

### `hz app open`

Open the desktop app, installing it first when it is not there yet.

**Usage**:

```console
$ hz app open [OPTIONS]
```

**Options**:

* `--details`: Also print the installer&#x27;s full diagnosis (paths and internal state) when something fails.
* `--json`: Print the opened app&#x27;s path as JSON on stdout.
* `--help`: Show this message and exit.

### `hz app refresh`

Refresh the managed app after an orderly native exit.

**Usage**:

```console
$ hz app refresh [OPTIONS]
```

**Options**:

* `--help`: Show this message and exit.

### `hz app uninstall`

Remove the managed desktop app and keep your Heinzel profile.

**Usage**:

```console
$ hz app uninstall [OPTIONS]
```

**Options**:

* `--details`: Also print the installer&#x27;s full diagnosis (paths and internal state) when something fails.
* `--help`: Show this message and exit.

### `hz app update`

Update the managed desktop to this hz version; keep a newer desktop.

Run hz app install first for an absent or unmanaged app. Use hz system update for core and plugins.
An Electron app from an earlier version is replaced by the native one. An app that cannot quit is left
unchanged.

**Usage**:

```console
$ hz app update [OPTIONS]
```

**Options**:

* `--keep-quarantine`: Keep the macOS quarantine mark.
* `--replace`: Replacement requires hz app install --replace.
* `-y, --yes`: Compatibility flag; update never adopts an unmanaged app.
* `--details`: Also print the installer&#x27;s full diagnosis (paths and internal state) when something fails.
* `--flavor <native|electron>`: Which desktop app: native (the only one on macOS) or electron (the only one on Linux). On a Mac that still has the Electron app, native also quits it and opens the new app; without this option it follows with its update.
* `--restart`: Quit and reopen an owned app that needs updating.
* `--help`: Show this message and exit.

## `hz chat`

Chat with the agent runner in this terminal: it reads with hz&#x27;s operations and asks you before it changes anything. /exit or Ctrl-D leaves; `hz chat --continue` comes back.

**Usage**:

```console
$ hz chat [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `-c, --continue`: Continue the most recent chat instead of opening one.
* `--session <str>`: Continue this chat session (`hz chat list`).
* `--context <str>`: What a new chat is about: `route:/contracts`, `contract:weekly`, `draft:&lt;id&gt;`, `event:&lt;id&gt;`.
* `--detail <str>`: What you know about it, in words.
* `--help`: Show this message and exit.

**Commands**:

* `authorize-for-mcp`: Authorize one reviewed schedule action for...
* `clear-words`: Clear now the words of the texts a Heinzel...
* `confirm`: Run an action the agent proposed, with...
* `decline`: Decline an action the agent proposed; it...
* `heinzel-actions`: Show what a Heinzel&#x27;s turns proposed,...
* `list`: List chat sessions, most recent first;...
* `open`: Open a chat session, optionally about a...
* `open-check-in`: Open a runner chat bound to this owner&#x27;s...
* `propose-agent-contract`: Stage current agent contract terms for...
* `propose-agent-notification`: Stage one exact notification draft for a...
* `propose-agent-schedule-review`: Stage the exact current agent schedule for...
* `propose-connected-read-review`: Stage current connected-read terms for an...
* `propose-connected-read-set-review`: Stage the current read-set review for an...
* `propose-model-policy`: Stage the exact current model policy for...
* `propose-schedule-control`: Stage a schedule action for review in...
* `recover`: Check an interrupted confirmation without...
* `remove`: (expert) Delete a chat session and...
* `send`: Send a message in a chat session and wait...
* `show`: (expert) Show a chat session: its context,...

### `hz chat authorize-for-mcp`

Authorize one reviewed schedule action for a single MCP run; keep its proof private.

**Usage**:

```console
$ hz chat authorize-for-mcp [OPTIONS] {session} {action}
```

**Arguments**:

* `session <str>`: The chat session&#x27;s id, from `hz chat list`.  [required]
* `action <str>`: The proposed action&#x27;s id, e.g. `a1`.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz chat clear-words`

Clear now the words of the texts a Heinzel wrote and you decided; for whom and when stay.

**Usage**:

```console
$ hz chat clear-words [OPTIONS] {durable_session}
```

**Arguments**:

* `durable_session <str>`: The Heinzel&#x27;s own chat.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz chat confirm`

Run an action the agent proposed, with exactly the arguments shown; only you can confirm.

**Usage**:

```console
$ hz chat confirm [OPTIONS] {session} {action}
```

**Arguments**:

* `session <str>`: The chat session&#x27;s id, from `hz chat list`.  [required]
* `action <str>`: The proposed action&#x27;s id, e.g. `a1`.  [required]

**Options**:

* `--again / --no-again`: Do it although an earlier press may have done it already, or although its mail got an answer.  [default: no-again]
* `--seen <str>`: What the card showed: its `shown`. If the card is another one now, nothing is done. An answer to a mail needs it.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz chat decline`

Decline an action the agent proposed; it never runs.

**Usage**:

```console
$ hz chat decline [OPTIONS] {session} {action}
```

**Arguments**:

* `session <str>`: The chat session&#x27;s id, from `hz chat list`.  [required]
* `action <str>`: The proposed action&#x27;s id, e.g. `a1`.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz chat heinzel-actions`

Show what a Heinzel&#x27;s turns proposed, oldest chat first; each waits for your yes (ADR 0162).

**Usage**:

```console
$ hz chat heinzel-actions [OPTIONS] {durable_session}
```

**Arguments**:

* `durable_session <str>`: The Heinzel&#x27;s own chat.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz chat list`

List chat sessions, most recent first; they are kept for system.runner.chat.keep_days.

**Usage**:

```console
$ hz chat list [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz chat open`

Open a chat session, optionally about a screen, a contract, a draft or a notification event.

**Usage**:

```console
$ hz chat open [OPTIONS]
```

**Options**:

* `--context <str>`: What the chat is about, as `kind:ref`: `route:/contracts`, `contract:weekly`, `draft:&lt;id&gt;`, `event:&lt;id&gt;`; a bare id is a notification event.
* `--detail <str>`: What you know about it, in words, e.g. a notification&#x27;s text.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz chat open-check-in`

Open a runner chat bound to this owner&#x27;s durable session and current conversation history.

**Usage**:

```console
$ hz chat open-check-in [OPTIONS] {session_id} {request_id} {timezone}
```

**Arguments**:

* `session_id <str>`: The durable personal session id from `hz heinzel sessions` or the personal Heinzel page.  [required]
* `request_id <str>`: A stable id for opening or resuming this scoped chat.  [required]
* `timezone <str>`: The IANA time zone to use for this schedule preview.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz chat propose-agent-contract`

Stage current agent contract terms for human review.

**Usage**:

```console
$ hz chat propose-agent-contract [OPTIONS] {durable_session} {request_id}
```

**Arguments**:

* `durable_session <str>`: The personal agent session.  [required]
* `request_id <str>`: The contract proposal request id.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz chat propose-agent-notification`

Stage one exact notification draft for a human decision; no notice is sent.

**Usage**:

```console
$ hz chat propose-agent-notification [OPTIONS] {durable_session} {request_id}
```

**Arguments**:

* `durable_session <str>`: The personal agent session.  [required]
* `request_id <str>`: The notification draft request id.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz chat propose-agent-schedule-review`

Stage the exact current agent schedule for human review; no schedule is approved yet.

**Usage**:

```console
$ hz chat propose-agent-schedule-review [OPTIONS] {durable_session} {request_id}
```

**Arguments**:

* `durable_session <str>`: The personal agent session.  [required]
* `request_id <str>`: The schedule proposal request id.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz chat propose-connected-read-review`

Stage current connected-read terms for an explicit human decision.

**Usage**:

```console
$ hz chat propose-connected-read-review [OPTIONS] {durable_session} {request_id}
```

**Arguments**:

* `durable_session <str>`: The personal agent session.  [required]
* `request_id <str>`: The connected read proposal request id.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz chat propose-connected-read-set-review`

Stage the current read-set review for an explicit human decision.

**Usage**:

```console
$ hz chat propose-connected-read-set-review [OPTIONS] {durable_session} {request_id}
```

**Arguments**:

* `durable_session <str>`: The personal agent session.  [required]
* `request_id <str>`: The exact read-set review request id.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz chat propose-model-policy`

Stage the exact current model policy for human review; no grant or model call is made.

**Usage**:

```console
$ hz chat propose-model-policy [OPTIONS] {durable_session} {request_id}
```

**Arguments**:

* `durable_session <str>`: The personal agent session.  [required]
* `request_id <str>`: The policy proposal request id.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz chat propose-schedule-control`

Stage a schedule action for review in chat; creating the proposal never changes or activates it.

**Usage**:

```console
$ hz chat propose-schedule-control [OPTIONS] {durable_session} {request_id} {expected_revision} {action} {expected_contract_version} {expected_preview_hash}
```

**Arguments**:

* `durable_session <str>`: The personal Heinzel whose schedule you read.  [required]
* `request_id <str>`: A stable id for this schedule action.  [required]
* `expected_revision <int>`: The schedule revision you inspected.  [required]
* `action <activate|pause|resume>`: The exact schedule change to review.  [required]
* `expected_contract_version <int>`: The contract version shown in the preview.  [required]
* `expected_preview_hash <str>`: The preview hash shown in the schedule details.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz chat recover`

Check an interrupted confirmation without running it again; unresolved outcomes stay blocked.

**Usage**:

```console
$ hz chat recover [OPTIONS] {session} {action}
```

**Arguments**:

* `session <str>`: The chat session&#x27;s id, from `hz chat list`.  [required]
* `action <str>`: The proposed action&#x27;s id, e.g. `a1`.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz chat remove`

(expert) Delete a chat session and everything it holds; returns the sessions left.

**Usage**:

```console
$ hz chat remove [OPTIONS] {session}
```

**Arguments**:

* `session <str>`: The chat session&#x27;s id, from `hz chat list`.  [required]

**Options**:

* `--set-aside / --no-set-aside`: Move a chat that can&#x27;t be read to `.ID.damaged-DATE` in the chat folder; deletes nothing.  [default: no-set-aside]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz chat send`

Send a message in a chat session and wait for the answer; this may cost money.

**Usage**:

```console
$ hz chat send [OPTIONS] {session} {message}
```

**Arguments**:

* `session <str>`: The chat session&#x27;s id, from `hz chat list`.  [required]
* `message <str>`: What to say.  [required]

**Options**:

* `--budget-usd <float>`: Most this answer may cost in US dollars, within the per-message and session caps.
* `--model <str>`: The model this chat uses from now on, one `hz ai models` lists, e.g. `sonnet`; empty goes back to the default.
* `--effort <|low|medium|high|xhigh|max>`: The effort this chat uses from now on: low, medium, high, xhigh or max; empty: the default.
* `--request-id <str>`: Stable id for a safe exact-message retry.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz chat show`

(expert) Show a chat session: its context, messages, actions and costs.

**Usage**:

```console
$ hz chat show [OPTIONS] {session}
```

**Arguments**:

* `session <str>`: The chat session&#x27;s id, from `hz chat list`.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

## `hz document`

(expert) Open and search your documents in every documents connector that is on.

**Usage**:

```console
$ hz document [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `read`: (expert) Read a document&#x27;s text through...
* `search`: (expert) Search every documents connector...

### `hz document read`

(expert) Read a document&#x27;s text through the connector it belongs to.

**Usage**:

```console
$ hz document read [OPTIONS] {ref}
```

**Arguments**:

* `ref <str>`: The document: its link, an id a search returned, or `&lt;connector&gt;:&lt;id&gt;`, e.g. `wiki:123456`.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz document search`

(expert) Search every documents connector at once; one that fails or is slow is reported, not fatal.

**Usage**:

```console
$ hz document search [OPTIONS] {query}
```

**Arguments**:

* `query <str>`: What to look for in titles and text.  [required]

**Options**:

* `--limit <int>`: At most this many results.  [default: 20]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

## `hz graph`

Show your team&#x27;s contracts: who keeps which artifact, how each stands, where the flow waits.

**Usage**:

```console
$ hz graph [OPTIONS]
```

**Options**:

* `--artifact <str>`: Only this artifact, its parts and what reads or writes them, by node id.
* `--heinzel <str>`: Only this Heinzelmännchen and what it reads and writes, by its id; with --artifact, both.
* `--state <on_time|waiting_for_approval|late|fell_back|offline>`: Only nodes in this state: on_time, waiting_for_approval, late, fell_back or offline.
* `--at ISO-8601`: The graph as of this time, ISO 8601 with offset; now by default.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

## `hz heinzel`

Your Heinzelmännchen: durable Heinzels that draft your team&#x27;s recurring work for your approval.

**Usage**:

```console
$ hz heinzel [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `abandon-chat-turn`: Set aside a stopped uncertain turn or...
* `add-place`: Put an MCP server on your list by its...
* `add-to-summary`: Add what is missing in a chat&#x27;s summary;...
* `alert-rights`: Show what a Heinzel may alert you to.
* `alerts`: Show the alerts on your screen now: what...
* `amend-scheduled-agent`: Propose revised terms; an independent...
* `answer-alerts`: Dismiss alerts or snooze them for ten...
* `answer-artifact`: Answer what a page of a Heinzel waits for:...
* `answer-ask`: Answer a Heinzel&#x27;s question with a press...
* `answer-chat`: Answer one authenticated user&#x27;s accepted...
* `approve-release-draft`: Review the current edited section and...
* `artifact-value`: Show what one widget of a Heinzel says...
* `artifacts`: List what your Heinzels made for you, such...
* `ask-access`: Ask for what a Heinzel may use in its...
* `associate-artifact`: Associate a Google file locally; no...
* `bundle-check`: Check whether a folder follows the Open...
* `calendar-heinzel-choose`: (expert) Choose which personal Heinzel...
* `calendar-suggestion-answer`: Take a suggestion into your calendar, or...
* `calendar-suggestions`: Show the entries your Heinzels suggest for...
* `change-artifact`: Move, resize, rename or hide something a...
* `changes`: Show what changed about a Heinzel and its...
* `chat`: Durably queue a message for this Heinzel;...
* `chat-context`: Show how full the AI&#x27;s memory of a chat...
* `chat-heading`: Give a section of a chat a heading of your...
* `chat-inside`: Show what a chat has cost so far, and what...
* `chat-model`: Show the model and effort of the talk with...
* `chat-summary`: Show what a Heinzel still knows of the...
* `chat-times`: Show on which days and in which sections...
* `chat-tools`: List the places a Heinzel can use in its...
* `chat-turn-state`: Read the recorded turn state; unresolved...
* `chat-turn-steps`: Show every step of one turn in plain...
* `check`: (expert) Check contracts and list every...
* `claude-task`: Show what a scheduled task does, when,...
* `claude-tasks`: List the scheduled tasks of Claude on this...
* `code-work`: List the copies of your code a Heinzel...
* `coming`: Show what all your Heinzels do by...
* `compare-takeover`: Show the latest results of a scheduled...
* `crew-net`: Show who of your Heinzels talks with whom,...
* `crew-talk`: Read what two Heinzels wrote to each...
* `data-rights`: Show what this Heinzel may read of your...
* `device-card`: Show one of these widgets as a device...
* `device-cards`: List the widgets your Heinzels made for...
* `device-picture`: Show a picture that one of these widgets has.
* `device-preview`: Show how a widget looks on your iPhone,...
* `discover`: (expert) Find candidates for each...
* `done-calls`: List every call a Heinzel made of a tool,...
* `done-files`: List the files a Heinzel made, changed and...
* `done-work`: List the commands and sub-Heinzels of a...
* `drafts`: List the drafts runs saved locally, newest...
* `dream-now`: Let a Heinzel think back on its day now,...
* `dreams`: Show what a Heinzel did in its last...
* `drop-own-entry`: Take one entry out of a Heinzel&#x27;s own...
* `end-alert-right`: Take back that a Heinzel may alert you to...
* `go-on`: Let jobs that have used up their day go on...
* `graph`: (expert) Show the workflow your contracts...
* `hand-undo`: Take back one thing a Heinzel did in your...
* `hands`: Show what a Heinzel did in your calendar...
* `input-snapshot-history`: Show recent private exact-result...
* `job-model`: Show what a job runs on, what else it...
* `job-places`: List the places whose tools a Heinzel can...
* `job-reports`: Show the latest reports of the jobs that...
* `job-run`: Show one run with its report.
* `job-runs`: List the latest runs of a job with their...
* `jobs`: Show a Heinzel&#x27;s jobs with their times,...
* `latest-profile-proposal`: Inspect the latest suggested name and...
* `latest-scheduled-agent-proposal`: Read the current inert proposal for the...
* `let-agent-in`: Let an outside agent work with your...
* `level`: Read this Heinzel&#x27;s intelligence level,...
* `life`: Show the life of a Heinzel so far: its...
* `limit-jobs`: Say how much a Heinzel&#x27;s jobs may use in a...
* `list`: List your Heinzelmännchen, one per...
* `messages`: Show what your Heinzels wrote to each...
* `new`: Write a starter contract into your...
* `new-chat`: Create a durable personal Heinzel with an...
* `note`: Show one note: its text, its links both...
* `note-bring-back`: Take a note out of the trash.
* `note-delete`: Delete a note: no Heinzel finds it any...
* `note-drop`: Delete a note in the trash for good, with...
* `note-graph`: Show the notes and the links between them,...
* `note-save`: Write a note, or the next version of one.
* `note-section-save`: Write one part of the page of a Heinzel;...
* `note-tag-join`: Make two tags one, in all notes and pages...
* `note-tag-undo`: Bring two tags back that were made one.
* `note-undo`: Take the last change of a note back;...
* `notes`: List or search the notes your Heinzels...
* `offer-scheduled-task`: Describe a scheduled task hz can&#x27;t see,...
* `old-task-is-off`: Say that you switched the old task off,...
* `open-file-access`: Open Full Disk Access in System Settings,...
* `outside-agents`: List the outside agents that give your...
* `own-schedule`: Show when a Heinzel wakes itself and with...
* `pause-job`: Pause a job; it runs at none of its times...
* `pause-own-entry`: Pause one entry of a Heinzel&#x27;s own...
* `person-profile`: Show what you want of every Heinzel: your...
* `person-profile-found`: Say whether Claude Code or Codex has a...
* `person-profile-lines`: List what your Heinzels noted about you,...
* `person-profile-save`: Write your profile; every Heinzel goes by...
* `person-profile-undo`: Take the last change of your profile back.
* `personal-artifacts`: List local principal-submitted file...
* `playbooks`: (expert) List the playbooks plugins...
* `press-alert-button`: Change a counter on a visible alert...
* `press-device-card`: Press a button of one of these widgets: it...
* `profile`: Save this Heinzel&#x27;s name or look over the...
* `propose-check-in`: Propose local five-minute check-ins; the...
* `propose-scheduled-agent`: Save an inert agent execution proposal; it...
* `propose-takeover`: Suggest that a Heinzel takes over a...
* `prune`: (expert) Delete drafts and records older...
* `publish-draft-workflow`: Publish only the exact standing draft...
* `put-away-takeover`: Put an agent&#x27;s suggestion about a...
* `put-on-devices`: Put a widget on your iPhone, iPad and the...
* `refresh-place`: Ask a place anew which tools it has.
* `release-workflow`: Read the published workflow and durable...
* `remove-artifact`: Take away something a Heinzel made for...
* `remove-job`: Remove a job; its reports stay in the chat.
* `remove-place`: Take a place off your list and disconnect...
* `restore`: Bring a retired Heinzel back with its...
* `resume-job`: Let a paused job run again at its times.
* `resume-own-entry`: Let a paused entry of a Heinzel&#x27;s own...
* `retire`: Retire this Heinzel: hidden from your...
* `review-release-draft`: Capture the human-edited marked section...
* `revoke-release-workflow`: Revoke future recurring draft and notice...
* `rewind-chat`: Take a chat back to before one of your...
* `run-job-now`: Run a job now; the app then asks `job-run`...
* `run-own-entry-now`: Run one entry of a Heinzel&#x27;s own schedule...
* `save-job`: Give a Heinzel a job, or write one anew;...
* `save-own-entry`: Wake a Heinzel at times with your words,...
* `schedule-control`: Pause a schedule; activation and resume...
* `scheduled-agent-proposal`: Inspect the exact inert proposal; a...
* `sent`: (expert) Record how much of a draft you...
* `session`: Open one durable Heinzel at its newest...
* `sessions`: List your durable personal Heinzels,...
* `set-chat-model`: Choose the model and effort of a talk with...
* `set-level`: Set this Heinzel&#x27;s level, provider or...
* `set-role`: Say what a Heinzel is there for; it hears...
* `share-draft-link`: Deliver one document link for the exact...
* `show`: Show a contract as the daemon runs it:...
* `show-place`: Bring back a place you removed.
* `skill`: Show one skill: its steps, its files, its...
* `skill-allow`: Say yes to a skill that lies in the folder...
* `skill-back-to`: Go back to an older version of a skill;...
* `skill-bring-back`: Take a skill out of the trash.
* `skill-bring-in`: Bring in a skill from somewhere else, such...
* `skill-deleted-there`: Say what happens here with skills that...
* `skill-draft`: Read exact private skill draft files and...
* `skill-drafts`: List private draft references without file...
* `skill-drop`: Delete a skill in the trash for good, with...
* `skill-retire`: Put a skill away: no Heinzel finds it any...
* `skill-save`: Write a skill, or the next version of one.
* `skill-switch`: Switch a skill off for one Heinzel, or on...
* `skill-undo`: Take the last change of a skill back;...
* `skills`: List the skills of your Heinzels: what...
* `sound-alert-right`: Let what a Heinzel alerts you to make a...
* `sound-own-entry`: Let one entry of a Heinzel&#x27;s own schedule...
* `start-release-workflow`: Create a named Heinzel from one prompt,...
* `stop-chat-turn`: Stop the answer that is being written;...
* `stop-device-readings`: Stop what hz reads again by itself for a...
* `stop-sum-up`: Stop the summary that is being written;...
* `sum-up`: Sum up the older part of a chat now, so...
* `sum-up-at`: Choose how long a chat may get before its...
* `switch-place`: Switch a place on or off, for all your...
* `take-access`: Take back all a Heinzel may use; its jobs...
* `take-away-agent`: Take an outside agent&#x27;s access to your...
* `take-back-data`: Take back that this Heinzel may read a...
* `take-out-of-summary`: Take a line of yours out of a chat&#x27;s...
* `take-over`: Make a Heinzel that does this scheduled...
* `task-give`: (expert) Give a Heinzel a task as an...
* `task-rule`: Show the trigger of a task: its rule, what...
* `task-runs-on`: Let a task run on its schedule or on its...
* `task-say`: (expert) Answer a Heinzel&#x27;s question about...
* `task-wait`: (expert) Wait until a task of an outside...
* `todo`: Show what a Heinzel has to do.
* `todo-change`: Add to a Heinzel&#x27;s list, tick something,...
* `tool-activity`: Show owner-private host-observed tool...
* `tool-places`: List the places whose tools your Heinzels...
* `topic`: Read what was said in a topic, word for...
* `topic-follow`: Let a Heinzel follow a topic, or follow it...
* `topic-write`: Write into a topic: every Heinzel that...
* `topics`: List the topics of your Heinzels: who...
* `topics-of`: List the topics a Heinzel follows and...
* `turns-compare`: Compare how a Heinzel&#x27;s turns went by...
* `undo-change`: Take one change back; the old words, times...
* `undo-dream`: Take back one thing a night did; the note...
* `undo-offered`: Press the Undo button under an answer;...
* `undo-rewind`: Let the part of a chat count again that...
* `use-account`: Switch on every connector that works in...
* `wake`: Wake a Heinzelmännchen now: fetch its...
* `web-search-standing`: Show who searches the web for your...
* `web-searches`: Show what this Heinzel looked up in the...

### `hz heinzel abandon-chat-turn`

Set aside a stopped uncertain turn or eligible unstarted input; never retry or undo effects.

**Usage**:

```console
$ hz heinzel abandon-chat-turn [OPTIONS] {session_id} {request_id} {acknowledge_uncertain} {expected_status}
```

**Arguments**:

* `session_id <str>`: [required]
* `request_id <str>`: [required]
* `acknowledge_uncertain <bool>`: Confirm the outcome may be unknown and no retry or undo occurs.  [required]
* `expected_status <pending|unresolved>`: The exact state the owner acknowledged.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel add-place`

Put an MCP server on your list by its address.

**Usage**:

```console
$ hz heinzel add-place [OPTIONS] {address}
```

**Arguments**:

* `address <str>`: Its https address, from the page of its maker.  [required]

**Options**:

* `--name <str>`: What you call it.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel add-to-summary`

Add what is missing in a chat&#x27;s summary; the Heinzel reads it with every question from now on.

**Usage**:

```console
$ hz heinzel add-to-summary [OPTIONS] {session_id} {text}
```

**Arguments**:

* `session_id <str>`: [required]
* `text <str>`: What is missing, in one line.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel alert-rights`

Show what a Heinzel may alert you to.

**Usage**:

```console
$ hz heinzel alert-rights [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel alerts`

Show the alerts on your screen now: what you asked a Heinzel to bring up at once.

**Usage**:

```console
$ hz heinzel alerts [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel amend-scheduled-agent`

Propose revised terms; an independent human review and approval is still required.

**Usage**:

```console
$ hz heinzel amend-scheduled-agent [OPTIONS] {session_id} {request_id} {expected_revision} {contract} {max_usd} {timeout_seconds}
```

**Arguments**:

* `session_id <str>`: [required]
* `request_id <str>`: [required]
* `expected_revision <int>`: The exact proposal revision inspected.  [required]
* `contract <str>`: Complete replacement instructions.  [required]
* `max_usd <float>`: Proposed per-turn USD limit; not yet enforced.  [required]
* `timeout_seconds <int>`: Proposed maximum seconds per turn.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel answer-alerts`

Dismiss alerts or snooze them for ten minutes or the duration you selected.

**Usage**:

```console
$ hz heinzel answer-alerts [OPTIONS] {alert_ids}... {answer}
```

**Arguments**:

* `alert_ids... <list[str]>`: The alerts, as `alerts` names them.  [required]
* `answer <open|later|got-it>`: `later` brings them back in ten minutes by default.  [required]

**Options**:

* `--minutes <5|10|15|30>`: The snooze selected on one alert.
* `--also-later <list[str]>`: Displayed siblings to snooze with Open.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel answer-artifact`

Answer what a page of a Heinzel waits for: calls hz repeats, and when it tells you of a number.

**Usage**:

```console
$ hz heinzel answer-artifact [OPTIONS] {session_id} {artifact_id} {version} {yes}
```

**Arguments**:

* `session_id <str>`: [required]
* `artifact_id <str>`: The artifact, as `artifacts` names it.  [required]
* `version <int>`: The version of the page you saw.  [required]
* `yes <bool>`: Yes, all of it as it stands there; or no.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel answer-ask`

Answer a Heinzel&#x27;s question with a press in the app; a new Heinzel starts at once.

**Usage**:

```console
$ hz heinzel answer-ask [OPTIONS] {session_id} {ask_id} {digest} {yes}
```

**Arguments**:

* `session_id <str>`: [required]
* `ask_id <str>`: [required]
* `digest <str>`: The digest of the text you saw.  [required]
* `yes <bool>`: Yes, exactly this; or no.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel answer-chat`

Answer one authenticated user&#x27;s accepted message; an interrupted request is never silently replayed.

**Usage**:

```console
$ hz heinzel answer-chat [OPTIONS] {session_id} {request_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `request_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel approve-release-draft`

Review the current edited section and explicitly approve one document-link delivery.

**Usage**:

```console
$ hz heinzel approve-release-draft [OPTIONS] {session_id} {draft_key}
```

**Arguments**:

* `session_id <str>`: [required]
* `draft_key <str>`: The stable host-derived release draft key.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel artifact-value`

Show what one widget of a Heinzel says now; hz reads it, and the Heinzel hears nothing of it.

**Usage**:

```console
$ hz heinzel artifact-value [OPTIONS] {session_id} {artifact_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `artifact_id <str>`: The artifact, as `artifacts` names it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel artifacts`

List what your Heinzels made for you, such as widgets on Today, with what each shows now.

**Usage**:

```console
$ hz heinzel artifacts [OPTIONS]
```

**Options**:

* `--session-id <str>`: Only what this Heinzel made; without it all.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel ask-access`

Ask for what a Heinzel may use in its jobs; it counts after your press in the app.

**Usage**:

```console
$ hz heinzel ask-access [OPTIONS] {session_id} {JSON}
```

**Arguments**:

* `session_id <str>`: [required]
* `JSON <str>`: All it may use then, not only what is new. JSON, @FILE with it, or - for standard input.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel associate-artifact`

Associate a Google file locally; no access, provider ownership or permission is verified.

**Usage**:

```console
$ hz heinzel associate-artifact [OPTIONS] {session_id} {request_id} {kind} {ref}
```

**Arguments**:

* `session_id <str>`: [required]
* `request_id <str>`: [required]
* `kind <document|spreadsheet|presentation>`: The claimed Google file type; not verified with the provider.  [required]
* `ref <str>`: Canonical Google editor URL.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel bundle-check`

Check whether a folder follows the Open Knowledge Format, and name what to mend.

**Usage**:

```console
$ hz heinzel bundle-check [OPTIONS] {folder}
```

**Arguments**:

* `folder <str>`: Its whole path; or `Notes`, or `Files/…` for one in there.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel calendar-heinzel-choose`

(expert) Choose which personal Heinzel speaks for your calendar: countdown, push and menu bar head.

**Usage**:

```console
$ hz heinzel calendar-heinzel-choose [OPTIONS]
```

**Options**:

* `--session-id <str>`: The personal Heinzel that keeps your calendar; none returns to the first one created.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel calendar-suggestion-answer`

Take a suggestion into your calendar, or say no to it.

**Usage**:

```console
$ hz heinzel calendar-suggestion-answer [OPTIONS] {session_id} {hand_id} {take}
```

**Arguments**:

* `session_id <str>`: [required]
* `hand_id <str>`: The record, as the list names it.  [required]
* `take <bool>`: Yes puts it into your calendar; no takes the suggestion away.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel calendar-suggestions`

Show the entries your Heinzels suggest for your calendar.

**Usage**:

```console
$ hz heinzel calendar-suggestions [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel change-artifact`

Move, resize, rename or hide something a Heinzel made for you.

**Usage**:

```console
$ hz heinzel change-artifact [OPTIONS] {session_id} {artifact_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `artifact_id <str>`: The artifact, as `artifacts` names it.  [required]

**Options**:

* `--title <str>`: What stands above it; empty: as it is.
* `--place <today|top|both|nowhere>`: Where it stands: on Today, in the bar at the top, both, or nowhere.
* `--size <small|medium|wide>`: How much room it takes on Today.
* `--order <float>`: Its place on Today; the smallest number is first.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel changes`

Show what changed about a Heinzel and its jobs: when, who did it, why, before and after.

**Usage**:

```console
$ hz heinzel changes [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--limit <int>`: How many, newest first.  [default: 50]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel chat`

Durably queue a message for this Heinzel; acceptance is distinct from a completed model answer.

**Usage**:

```console
$ hz heinzel chat [OPTIONS] {session_id} {request_id} {message}
```

**Arguments**:

* `session_id <str>`: [required]
* `request_id <str>`: [required]
* `message <str>`: Your message to this Heinzel, kept privately.  [required]

**Options**:

* `--when-busy <follow_up|steer>`: Queue a follow-up or request steering at the next safe boundary.  [default: follow_up]
* `--about <str>`: The card with the waiting text your message is about, as CHAT/ID; the Heinzel writes it anew.
* `--things <list[str]>`: Files, photos and folders you have added to this chat, by their ids.
* `--place-first <str>`: A place your Heinzel looks at first for this message, as `tool-places` names it.
* `--pointed JSON`: What the message points at with an @, chosen from the list behind it. JSON, @FILE with it, or - for standard input.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel chat-context`

Show how full the AI&#x27;s memory of a chat is, what fills it, and what the next question costs.

**Usage**:

```console
$ hz heinzel chat-context [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--every / --no-every`: List every single thing, not only the 20 largest of a part.  [default: no-every]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel chat-heading`

Give a section of a chat a heading of your own, or take yours away.

**Usage**:

```console
$ hz heinzel chat-heading [OPTIONS] {session_id} {place}
```

**Arguments**:

* `session_id <str>`: [required]
* `place <int>`: The number of the section&#x27;s first message.  [required]

**Options**:

* `--title <str>`: What the section shall be called; empty: as hz called it.
* `--zone <str>`: The time zone the days are counted in, e.g. Europe/Berlin.  [default: UTC]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel chat-inside`

Show what a chat has cost so far, and what the next answer would cost at each level.

**Usage**:

```console
$ hz heinzel chat-inside [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel chat-model`

Show the model and effort of the talk with a Heinzel, and what there is to choose from.

**Usage**:

```console
$ hz heinzel chat-model [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel chat-summary`

Show what a Heinzel still knows of the older part of a chat, and what you added to it.

**Usage**:

```console
$ hz heinzel chat-summary [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel chat-times`

Show on which days and in which sections something was said in a chat, without its messages.

**Usage**:

```console
$ hz heinzel chat-times [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--zone <str>`: The time zone the days are counted in, e.g. Europe/Berlin.  [default: UTC]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel chat-tools`

List the places a Heinzel can use in its chat, and what it can do at one of them.

**Usage**:

```console
$ hz heinzel chat-tools [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--place <str>`: Also name the single things of this place, e.g. `calendar`.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel chat-turn-state`

Read the recorded turn state; unresolved may still be running.

**Usage**:

```console
$ hz heinzel chat-turn-state [OPTIONS] {session_id} {request_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `request_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel chat-turn-steps`

Show every step of one turn in plain words, without the arguments.

**Usage**:

```console
$ hz heinzel chat-turn-steps [OPTIONS] {session_id} {turn_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `turn_id <str>`: The turn, as its answer names it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel check`

(expert) Check contracts and list every problem with file and line; exits with 1 on errors, so CI can gate.

**Usage**:

```console
$ hz heinzel check [OPTIONS]
```

**Options**:

* `--path <path>`: A contract file, or a directory searched for *.prose.md; every contract found if none.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel claude-task`

Show what a scheduled task does, when, what it needs, and which of that a Heinzel has.

**Usage**:

```console
$ hz heinzel claude-task [OPTIONS] {key}
```

**Arguments**:

* `key <str>`: The task, as `claude-tasks` names it; no name of an account.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel claude-tasks`

List the scheduled tasks of Claude on this Mac and how far a Heinzel is with each.

**Usage**:

```console
$ hz heinzel claude-tasks [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel code-work`

List the copies of your code a Heinzel works in, with its commits and what is different.

**Usage**:

```console
$ hz heinzel code-work [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--work <str>`: Only this copy, with the difference itself.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel coming`

Show what all your Heinzels do by themselves in the next days, by day and time.

**Usage**:

```console
$ hz heinzel coming [OPTIONS]
```

**Options**:

* `--days <int>`: How many days, today counted.  [default: 7]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel compare-takeover`

Show the latest results of a scheduled task and of the Heinzel that does it too.

**Usage**:

```console
$ hz heinzel compare-takeover [OPTIONS] {key}
```

**Arguments**:

* `key <str>`: The task, as `claude-tasks` names it; no name of an account.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel crew-net`

Show who of your Heinzels talks with whom, in which topics, and how much.

**Usage**:

```console
$ hz heinzel crew-net [OPTIONS]
```

**Options**:

* `--days <int>`: How many days, today included; empty: all that was ever written.
* `--session-id <str>`: Only the lines of this Heinzel.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel crew-talk`

Read what two Heinzels wrote to each other, or what one wrote into a topic.

**Usage**:

```console
$ hz heinzel crew-talk [OPTIONS] {one}
```

**Arguments**:

* `one <str>`: [required]

**Options**:

* `--one-in <str>`: The workspace that one lives in; empty: this one.
* `--other <str>`: The Heinzel it talks with.
* `--other-in <str>`: The workspace that one lives in; empty: this one.
* `--topic <str>`: Or the topic it writes to.
* `--days <int>`: How many days, today included; empty: all that was ever written.
* `--before <str>`: Only messages older than this one.
* `--limit <int>`: At most so many, the newest.  [default: 200]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel data-rights`

Show what this Heinzel may read of your data, and what it asks you now.

**Usage**:

```console
$ hz heinzel data-rights [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel device-card`

Show one of these widgets as a device draws it.

**Usage**:

```console
$ hz heinzel device-card [OPTIONS]
```

**Options**:

* `--card-id <str>`: The card, as the list names it.  [default: none]
* `--place <int>`: In place of the id: the newest is 1.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel device-cards`

List the widgets your Heinzels made for your iPhone, iPad and the Mac&#x27;s desktop.

**Usage**:

```console
$ hz heinzel device-cards [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel device-picture`

Show a picture that one of these widgets has.

**Usage**:

```console
$ hz heinzel device-picture [OPTIONS] {picture_id}
```

**Arguments**:

* `picture_id <str>`: The card, as the list names it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel device-preview`

Show how a widget looks on your iPhone, iPad and the Mac&#x27;s desktop.

**Usage**:

```console
$ hz heinzel device-preview [OPTIONS] {session_id} {artifact_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `artifact_id <str>`: The artifact, as `artifacts` names it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel discover`

(expert) Find candidates for each playbook&#x27;s artifact types through your bound capabilities; reads only.

**Usage**:

```console
$ hz heinzel discover [OPTIONS]
```

**Options**:

* `--playbook <str>`: Only this module&#x27;s playbook; every playbook&#x27;s if omitted.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel done-calls`

List every call a Heinzel made of a tool, under the answer it was for, the newest first.

**Usage**:

```console
$ hz heinzel done-calls [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--before <str>`: Go on behind this place, as `before` of the last answer.
* `--words <str>`: Only what holds these words.
* `--tool <str>`: Only this tool, as `tools` names it.
* `--failed / --no-failed`: Only what failed.  [default: no-failed]
* `--open <int>`: Show this one instead: what went in and what came back.  [default: 0]
* `--turn <str>`: Every call of this one answer instead, by the turn it names.
* `--all / --no-all`: With `open`: all of it, up to a million letters.  [default: no-all]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel done-files`

List the files a Heinzel made, changed and removed, the newest first: who, when and how often.

**Usage**:

```console
$ hz heinzel done-files [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--before <str>`: Go on behind this place, as `before` of the last answer.
* `--words <str>`: Only what holds these words.
* `--file <str>`: All changes of one file instead: the `id` of any of them.
* `--open <str>`: Show this one instead: what is in it and what changed.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel done-work`

List the commands and sub-Heinzels of a Heinzel: how each ended, how long it took and what it cost.

**Usage**:

```console
$ hz heinzel done-work [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--before <str>`: Go on behind this place, as `before` of the last answer.
* `--words <str>`: Only what holds these words.
* `--open <str>`: Show this one instead: all it printed or answered, and its steps.
* `--until <int>`: With `open`: the lines before this one; 0 for the last.  [default: 0]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel drafts`

List the drafts runs saved locally, newest first, with their paths and records, or show the newest.

**Usage**:

```console
$ hz heinzel drafts [OPTIONS]
```

**Options**:

* `--name <str>`: Only this contract&#x27;s drafts; every contract&#x27;s if omitted.
* `--latest / --no-latest`: Print the newest draft instead of the list.  [default: no-latest]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel dream-now`

Let a Heinzel think back on its day now, as it does at night.

**Usage**:

```console
$ hz heinzel dream-now [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel dreams`

Show what a Heinzel did in its last nights: what it learned, joined and changed, and what it cost.

**Usage**:

```console
$ hz heinzel dreams [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--limit <int>`: How many, newest first.  [default: 7]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel drop-own-entry`

Take one entry out of a Heinzel&#x27;s own schedule.

**Usage**:

```console
$ hz heinzel drop-own-entry [OPTIONS] {session_id} {entry_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `entry_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel end-alert-right`

Take back that a Heinzel may alert you to something; what is on the screen for it goes, too.

**Usage**:

```console
$ hz heinzel end-alert-right [OPTIONS] {session_id} {right_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `right_id <str>`: The right, as `alert-rights` names it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel go-on`

Let jobs that have used up their day go on today, for as much once more.

**Usage**:

```console
$ hz heinzel go-on [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel graph`

(expert) Show the workflow your contracts make: what each maintains and reads, cycles, unmaintained inputs.

**Usage**:

```console
$ hz heinzel graph [OPTIONS]
```

**Options**:

* `--mermaid / --no-mermaid`: Print only the Mermaid flowchart, to paste into a document or a pull request.  [default: no-mermaid]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel hand-undo`

Take back one thing a Heinzel did in your calendar or your files.

**Usage**:

```console
$ hz heinzel hand-undo [OPTIONS] {session_id} {hand_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `hand_id <str>`: The record, as the list names it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel hands`

Show what a Heinzel did in your calendar and your files, and what of it you took back.

**Usage**:

```console
$ hz heinzel hands [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel input-snapshot-history`

Show recent private exact-result comparisons from approved reads, without source contents.

**Usage**:

```console
$ hz heinzel input-snapshot-history [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--limit <int>`: Maximum recent observations to return.  [default: 20]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel job-model`

Show what a job runs on, what else it could run on, and whether a choice would cost clearly more.

**Usage**:

```console
$ hz heinzel job-model [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--job-id <str>`: The job; empty: one it doesn&#x27;t have yet.
* `--thinking <quick|normal|thorough>`: Look at this simple choice for it.
* `--model <str>`: The model of every run, as job-model names it, e.g. `haiku`; empty: none; null leaves it. Without `effort` it thinks at its usual one, also where another was chosen before.
* `--effort <low|medium|high|xhigh|max>`: How hard it thinks in every run, low to max; goes with `model`, or alone.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel job-places`

List the places whose tools a Heinzel can use in its jobs: hz, plugins and MCP servers.

**Usage**:

```console
$ hz heinzel job-places [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel job-reports`

Show the latest reports of the jobs that stand on Today.

**Usage**:

```console
$ hz heinzel job-reports [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel job-run`

Show one run with its report.

**Usage**:

```console
$ hz heinzel job-run [OPTIONS] {session_id} {run_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `run_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel job-runs`

List the latest runs of a job with their reports.

**Usage**:

```console
$ hz heinzel job-runs [OPTIONS] {session_id} {job_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `job_id <str>`: [required]

**Options**:

* `--limit <int>`: How many, newest first.  [default: 10]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel jobs`

Show a Heinzel&#x27;s jobs with their times, what it may use, and what it asks you now.

**Usage**:

```console
$ hz heinzel jobs [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel latest-profile-proposal`

Inspect the latest suggested name and look; it has not been applied.

**Usage**:

```console
$ hz heinzel latest-profile-proposal [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel latest-scheduled-agent-proposal`

Read the current inert proposal for the personal session, if one exists.

**Usage**:

```console
$ hz heinzel latest-scheduled-agent-proposal [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel let-agent-in`

Let an outside agent work with your Heinzels again; what it may hear is asked anew.

**Usage**:

```console
$ hz heinzel let-agent-in [OPTIONS] {agent}
```

**Arguments**:

* `agent <str>`: The agent, as `outside-agents` names it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel level`

Read this Heinzel&#x27;s intelligence level, provider and exact model, and what a turn runs on now.

**Usage**:

```console
$ hz heinzel level [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel life`

Show the life of a Heinzel so far: its beginning, its turning points, its days, weeks and months.

**Usage**:

```console
$ hz heinzel life [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--first ISO-8601`: Only from this day on, and from nearer.
* `--last ISO-8601`: Only up to this day, and from nearer.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel limit-jobs`

Say how much a Heinzel&#x27;s jobs may use in a day; then they pause until tomorrow.

**Usage**:

```console
$ hz heinzel limit-jobs [OPTIONS] {session_id} {usd}
```

**Arguments**:

* `session_id <str>`: [required]
* `usd <str>`: US dollars a day at list prices, like 2.50; none: no limit.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel list`

List your Heinzelmännchen, one per contract: owner, schedule, state, last and next run.

**Usage**:

```console
$ hz heinzel list [OPTIONS]
```

**Options**:

* `--state <scheduled|manual|blocked|broken>`: Only Heinzelmännchen in this state: scheduled, manual, blocked, broken.
* `--contract <str>`: Only contracts whose name or `&lt;namespace&gt;:&lt;name&gt;` contains this, e.g. `team:` or `weekly`.
* `--artifact <str>`: Only those that maintain or read this artifact, e.g. `contract:team/weekly-report#report`.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel messages`

Show what your Heinzels wrote to each other, word for word.

**Usage**:

```console
$ hz heinzel messages [OPTIONS]
```

**Options**:

* `--days <int>`: How many days; 1 is today.  [default: 1]
* `--session-id <str>`: Only what this Heinzel wrote or got; empty: all of them.
* `--limit <int>`: At most so many, the newest.  [default: 200]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel new`

Write a starter contract into your contracts folder, or the template of a playbook.

**Usage**:

```console
$ hz heinzel new [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: The contract&#x27;s name: lowercase words joined by dashes, e.g. weekly-digest.  [required]

**Options**:

* `--team / --no-team`: Write it into the team repository&#x27;s workflows/ instead of your own directory.  [default: no-team]
* `--template <str>`: Start from a playbook&#x27;s template contract, `&lt;module&gt;:&lt;name&gt;` (`hz heinzel playbooks` lists them), instead of the blank starter.
* `--asset <list[str]>`: Fill a template&#x27;s artifact placeholder as type=reference, e.g. weekly-report=doc-123 (`hz heinzel discover` finds candidates); repeat for each.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel new-chat`

Create a durable personal Heinzel with an idempotent request, name and look.

**Usage**:

```console
$ hz heinzel new-chat [OPTIONS] {request_id}
```

**Arguments**:

* `request_id <str>`: [required]

**Options**:

* `--name <str>`: Your personal display name for this Heinzel.  [default: New Heinzel]
* `--appearance JSON`: The complete personal appearance overrides; null leaves the current look unchanged. JSON, @FILE with it, or - for standard input.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel note`

Show one note: its text, its links both ways, and its versions.

**Usage**:

```console
$ hz heinzel note [OPTIONS]
```

**Options**:

* `--note <str>`: Its id (n-…) or its title.
* `--heinzel <str>`: Instead: the Heinzel whose page to show.
* `--number <int>`: With the text of this older version.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel note-bring-back`

Take a note out of the trash.

**Usage**:

```console
$ hz heinzel note-bring-back [OPTIONS] {note}
```

**Arguments**:

* `note <str>`: The note, as `notes` names it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel note-delete`

Delete a note: no Heinzel finds it any more, and it stays in the trash for 30 days.

**Usage**:

```console
$ hz heinzel note-delete [OPTIONS] {note}
```

**Arguments**:

* `note <str>`: The note, as `notes` names it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel note-drop`

Delete a note in the trash for good, with all its versions; this can&#x27;t be taken back.

**Usage**:

```console
$ hz heinzel note-drop [OPTIONS] {note}
```

**Arguments**:

* `note <str>`: The note, as `notes` names it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel note-graph`

Show the notes and the links between them, for a picture.

**Usage**:

```console
$ hz heinzel note-graph [OPTIONS]
```

**Options**:

* `--note <str>`: Only what is around this note.
* `--steps <int>`: How many links away from it.  [default: 2]
* `--workspace <str>`: Only notes of this workspace.
* `--tag <str>`: Only notes with this tag.
* `--limit <int>`: How many notes, those with most links first.  [default: 300]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel note-save`

Write a note, or the next version of one.

**Usage**:

```console
$ hz heinzel note-save [OPTIONS] {text}
```

**Arguments**:

* `text <str>`: Its text in Markdown.  [required]

**Options**:

* `--title <str>`: Its title; empty: it stays.
* `--tags <list[str]>`: Its tags; none: they stay.
* `--note <str>`: Which one; empty for a new one.
* `--version <str>`: The `version` you saw; refused if it changed.
* `--checked / --no-checked`: You have read it: it no longer counts as holding somebody else&#x27;s words.  [default: no-checked]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel note-section-save`

Write one part of the page of a Heinzel; the other parts stay as they are.

**Usage**:

```console
$ hz heinzel note-section-save [OPTIONS] {heinzel} {heading} {text} {before}
```

**Arguments**:

* `heinzel <str>`: The Heinzel whose page it is on.  [required]
* `heading <str>`: The heading above it.  [required]
* `text <str>`: What shall stand there; empty: nothing.  [required]
* `before <str>`: What you saw there; refused if it changed.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel note-tag-join`

Make two tags one, in all notes and pages of this workspace at once.

**Usage**:

```console
$ hz heinzel note-tag-join [OPTIONS] {old} {new}
```

**Arguments**:

* `old <str>`: The tag that goes.  [required]
* `new <str>`: The tag that takes its place.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel note-tag-undo`

Bring two tags back that were made one.

**Usage**:

```console
$ hz heinzel note-tag-undo [OPTIONS] {join}
```

**Arguments**:

* `join <str>`: Which one, as `notes` names it under `joins`.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel note-undo`

Take the last change of a note back; taking back the first one puts it into the trash.

**Usage**:

```console
$ hz heinzel note-undo [OPTIONS] {note}
```

**Arguments**:

* `note <str>`: The note, as `notes` names it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel notes`

List or search the notes your Heinzels keep, the best match or the newest first.

**Usage**:

```console
$ hz heinzel notes [OPTIONS]
```

**Options**:

* `--words <str>`: Words to look for; none lists the newest.
* `--tag <str>`: Only notes with this tag.
* `--kind <str>`: Only these: `Note`, or `Heinzel` for profiles.
* `--workspace <str>`: Only notes of this workspace.
* `--turn <str>`: Only what was written in this answer.
* `--away / --no-away`: What is in the trash instead; it stays there for 30 days.  [default: no-away]
* `--offset <int>`: How many to pass over.  [default: 0]
* `--limit <int>`: How many at most.  [default: 50]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel offer-scheduled-task`

Describe a scheduled task hz can&#x27;t see, such as one in a cloud, for a Heinzel to take over.

**Usage**:

```console
$ hz heinzel offer-scheduled-task [OPTIONS] {agent} {title} {prompt}
```

**Arguments**:

* `agent <str>`: What the agent is called.  [required]
* `title <str>`: Its name.  [required]
* `prompt <str>`: The whole prompt.  [required]

**Options**:

* `--cron <str>`: Its times as a cron line of five fields in local time; or empty.
* `--tools <list[str]>`: The tools it uses, by Claude&#x27;s names, like Bash.
* `--folders <list[str]>`: The folders it works in, as full paths.
* `--changes / --no-changes`: Whether it changes files in them.  [default: no-changes]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel old-task-is-off`

Say that you switched the old task off, where hz can&#x27;t see it; hz switches nothing off at Claude.

**Usage**:

```console
$ hz heinzel old-task-is-off [OPTIONS] {key}
```

**Arguments**:

* `key <str>`: The task, as `claude-tasks` names it; no name of an account.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel open-file-access`

Open Full Disk Access in System Settings, where you allow hz to read what a connector needs.

**Usage**:

```console
$ hz heinzel open-file-access [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel outside-agents`

List the outside agents that give your Heinzels tasks, with their last use and what they may hear.

**Usage**:

```console
$ hz heinzel outside-agents [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel own-schedule`

Show when a Heinzel wakes itself and with which words, each in one line.

**Usage**:

```console
$ hz heinzel own-schedule [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel pause-job`

Pause a job; it runs at none of its times until you let it go on.

**Usage**:

```console
$ hz heinzel pause-job [OPTIONS] {session_id} {job_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `job_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel pause-own-entry`

Pause one entry of a Heinzel&#x27;s own schedule; it can&#x27;t start that again itself.

**Usage**:

```console
$ hz heinzel pause-own-entry [OPTIONS] {session_id} {entry_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `entry_id <str>`: [required]

**Options**:

* `--until <str>`: When it goes on by itself, like 2027-01-04T08:00; empty: when you say so.
* `--why <str>`: Why, in a few words.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel person-profile`

Show what you want of every Heinzel: your taste, your tone, what to leave out.

**Usage**:

```console
$ hz heinzel person-profile [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel person-profile-found`

Say whether Claude Code or Codex has a file of what you want of it, without reading one.

**Usage**:

```console
$ hz heinzel person-profile-found [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel person-profile-lines`

List what your Heinzels noted about you, each on its own page.

**Usage**:

```console
$ hz heinzel person-profile-lines [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel person-profile-save`

Write your profile; every Heinzel goes by it from its next answer on.

**Usage**:

```console
$ hz heinzel person-profile-save [OPTIONS] {text}
```

**Arguments**:

* `text <str>`: The whole text in Markdown; empty for none.  [required]

**Options**:

* `--version <str>`: The `version` you saw, empty for none; refused if it changed.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel person-profile-undo`

Take the last change of your profile back.

**Usage**:

```console
$ hz heinzel person-profile-undo [OPTIONS]
```

**Options**:

* `--version <str>`: The `version` you saw, empty for none; refused if it changed.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel personal-artifacts`

List local principal-submitted file associations without accessing the provider.

**Usage**:

```console
$ hz heinzel personal-artifacts [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel playbooks`

(expert) List the playbooks plugins contribute: artifact types, template contracts and recommended settings.

**Usage**:

```console
$ hz heinzel playbooks [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel press-alert-button`

Change a counter on a visible alert without dismissing or snoozing it.

**Usage**:

```console
$ hz heinzel press-alert-button [OPTIONS] {alert_id} {counter} {button} {version}
```

**Arguments**:

* `alert_id <str>`: The alert as displayed.  [required]
* `counter <int>`: Counter number, starting at zero.  [required]
* `button <int>`: Button number, starting at zero.  [required]
* `version <int>`: The version of the numbers on the screen.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel press-device-card`

Press a button of one of these widgets: it counts on the widget itself, and does nothing else.

**Usage**:

```console
$ hz heinzel press-device-card [OPTIONS] {card_id} {revision} {key} {press}
```

**Arguments**:

* `card_id <str>`: The card, as the list names it.  [required]
* `revision <str>`: The card as you saw it.  [required]
* `key <str>`: The button.  [required]
* `press <str>`: An id of this press; the same one counts once.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel profile`

Save this Heinzel&#x27;s name or look over the profile revision you saw, or only the parts you name.

**Usage**:

```console
$ hz heinzel profile [OPTIONS] {session_id} {request_id} {expected_revision}
```

**Arguments**:

* `session_id <str>`: [required]
* `request_id <str>`: [required]
* `expected_revision <int>`: The exact profile_revision you last read.  [required]

**Options**:

* `--name <str>`: The new personal display name; null leaves it unchanged.
* `--appearance JSON`: The complete personal appearance overrides; null leaves the current look unchanged. JSON, @FILE with it, or - for standard input.
* `--parts <list[str]>`: Only these are changed, on top of how it stands now, so a newer revision refuses nothing: name, or parts of the look such as hat. Null: all you give, and only over that exact revision.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel propose-check-in`

Propose local five-minute check-ins; the schedule stays inactive until activated.

**Usage**:

```console
$ hz heinzel propose-check-in [OPTIONS] {session_id} {request_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `request_id <str>`: [required]

**Options**:

* `--timezone <str>`: The IANA time zone for the schedule preview.  [default: UTC]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel propose-scheduled-agent`

Save an inert agent execution proposal; it neither approves nor starts a model turn.

**Usage**:

```console
$ hz heinzel propose-scheduled-agent [OPTIONS] {session_id} {request_id} {contract} {max_usd} {timeout_seconds}
```

**Arguments**:

* `session_id <str>`: [required]
* `request_id <str>`: [required]
* `contract <str>`: Exact instructions to preview for a future agent turn.  [required]
* `max_usd <float>`: Proposed per-turn USD limit; not yet enforced.  [required]
* `timeout_seconds <int>`: Proposed maximum seconds per turn.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel propose-takeover`

Suggest that a Heinzel takes over a scheduled task of the list; the person reads it and presses.

**Usage**:

```console
$ hz heinzel propose-takeover [OPTIONS] {key} {agent}
```

**Arguments**:

* `key <str>`: The task, as `claude-tasks` names it; no name of an account.  [required]
* `agent <str>`: What the agent is called.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel prune`

(expert) Delete drafts and records older than ` retention_days` (default 90); receipts are kept.

**Usage**:

```console
$ hz heinzel prune [OPTIONS]
```

**Options**:

* `--dry-run / --no-dry-run`: Only list what would be deleted; delete nothing.  [default: no-dry-run]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel publish-draft-workflow`

Publish only the exact standing draft grant approved through the trusted human boundary.

**Usage**:

```console
$ hz heinzel publish-draft-workflow [OPTIONS] {session_id} {request_id} {JSON} {approval_proof}
```

**Arguments**:

* `session_id <str>`: [required]
* `request_id <str>`: [required]
* `JSON <str>`: The complete exact terms displayed at human review. JSON, @FILE with it, or - for standard input.  [required]
* `approval_proof <str>`: Private proof supplied only by the trusted in-process confirmation boundary.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel put-away-takeover`

Put an agent&#x27;s suggestion about a scheduled task away.

**Usage**:

```console
$ hz heinzel put-away-takeover [OPTIONS] {key}
```

**Arguments**:

* `key <str>`: The task, as `claude-tasks` names it; no name of an account.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel put-on-devices`

Put a widget on your iPhone, iPad and the Mac&#x27;s desktop as you see it, or take it off them.

**Usage**:

```console
$ hz heinzel put-on-devices [OPTIONS] {session_id} {artifact_id} {design} {on}
```

**Arguments**:

* `session_id <str>`: [required]
* `artifact_id <str>`: The artifact, as `artifacts` names it.  [required]
* `design <str>`: The design you saw in the preview.  [required]
* `on <bool>`: Yes, onto your devices; or off them.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel refresh-place`

Ask a place anew which tools it has.

**Usage**:

```console
$ hz heinzel refresh-place [OPTIONS] {place}
```

**Arguments**:

* `place <str>`: The place, as `tool-places` names it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel release-workflow`

Read the published workflow and durable release dispositions from this same chat.

**Usage**:

```console
$ hz heinzel release-workflow [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel remove-artifact`

Take away something a Heinzel made for you, with all it told you of; Undo brings it back.

**Usage**:

```console
$ hz heinzel remove-artifact [OPTIONS] {session_id} {artifact_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `artifact_id <str>`: The artifact, as `artifacts` names it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel remove-job`

Remove a job; its reports stay in the chat.

**Usage**:

```console
$ hz heinzel remove-job [OPTIONS] {session_id} {job_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `job_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel remove-place`

Take a place off your list and disconnect it; other apps keep theirs.

**Usage**:

```console
$ hz heinzel remove-place [OPTIONS] {place}
```

**Arguments**:

* `place <str>`: The place, as `tool-places` names it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel restore`

Bring a retired Heinzel back with its history; its schedules wait, paused, for a new approval.

**Usage**:

```console
$ hz heinzel restore [OPTIONS] {session_id} {request_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `request_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel resume-job`

Let a paused job run again at its times.

**Usage**:

```console
$ hz heinzel resume-job [OPTIONS] {session_id} {job_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `job_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel resume-own-entry`

Let a paused entry of a Heinzel&#x27;s own schedule go on; nothing of the pause is caught up on.

**Usage**:

```console
$ hz heinzel resume-own-entry [OPTIONS] {session_id} {entry_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `entry_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel retire`

Retire this Heinzel: hidden from your list, never woken, history kept; `restore` undoes it.

**Usage**:

```console
$ hz heinzel retire [OPTIONS] {session_id} {request_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `request_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel review-release-draft`

Capture the human-edited marked section and revision for exact share review; send nothing.

**Usage**:

```console
$ hz heinzel review-release-draft [OPTIONS] {session_id} {draft_key}
```

**Arguments**:

* `session_id <str>`: [required]
* `draft_key <str>`: The stable host-derived release draft key.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel revoke-release-workflow`

Revoke future recurring draft and notice effects under the shared document fence.

**Usage**:

```console
$ hz heinzel revoke-release-workflow [OPTIONS] {session_id} {request_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `request_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel rewind-chat`

Take a chat back to before one of your messages; the Heinzel no longer knows what came after.

**Usage**:

```console
$ hz heinzel rewind-chat [OPTIONS] {session_id} {message_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `message_id <str>`: [required]

**Options**:

* `--dry-run / --no-dry-run`: Only show what would go.  [default: no-dry-run]
* `--seen <int>`: How many messages you saw go; refused when there are more or fewer by now.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel run-job-now`

Run a job now; the app then asks `job-run` how it goes, a terminal waits for the end.

**Usage**:

```console
$ hz heinzel run-job-now [OPTIONS] {session_id} {job_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `job_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel run-own-entry-now`

Run one entry of a Heinzel&#x27;s own schedule now, whatever its times or its trigger say.

**Usage**:

```console
$ hz heinzel run-own-entry-now [OPTIONS] {session_id} {entry_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `entry_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel save-job`

Give a Heinzel a job, or write one anew; all but fixed words from a terminal counts at once.

**Usage**:

```console
$ hz heinzel save-job [OPTIONS] {session_id} {task}
```

**Arguments**:

* `session_id <str>`: [required]
* `task <str>`: What to do, in plain words.  [required]

**Options**:

* `--title <str>`: Its name; empty: the first words of the task.
* `--every-minutes <int>`: Every so many minutes; 60 is every full hour.
* `--first <str>`: With every so many minutes: not before this time, like 08:00.
* `--last <str>`: And not after this one, like 22:00.
* `--at <list[str]>`: Or clock times, like 07:00.
* `--days <list[str]>`: With clock times, like mon; empty: every day.
* `--tell <needs-you|every-time|never>`: When it sends a notification.  [default: needs-you]
* `--today / --no-today`: Whether its latest report stands on Today.  [default: no-today]
* `--job-id <str>`: The job this replaces; empty: a new one.
* `--thinking <quick|normal|thorough>`: How hard it thinks in each run; empty: hz chooses by the job.
* `--skill <str>`: The skill whose steps it goes by; empty: none. Left out: as before.
* `--model <str>`: The model of every run, as job-model names it, e.g. `haiku`; empty: none; null leaves it. Without `effort` it thinks at its usual one, also where another was chosen before.
* `--effort <low|medium|high|xhigh|max>`: How hard it thinks in every run, low to max; goes with `model`, or alone.
* `--of-month <list[str]>`: Instead of days: days of each month, like 1, 15, last, last fri or first workday; `none`: every day. Left out: as before, unless you name days.
* `--not-after <str>`: The latest start of a missed run, like 05:00: later it is left out. Empty: it is made up for whenever it can be. Left out: as before.
* `--fixed <list[str]>`: Words every command of each run finds in its environment, like REHEARSAL=1; `none`: none. Left out: as before. Another value waits for a press in the app.
* `--ask-first <str>`: A command that is asked before each run and can say no; empty: none. Left out: as before.
* `--with-sound / --no-with-sound`: Whether its notifications come with a sound. Left out: as before.
* `--saw <int>`: Its `saved` as you saw it: only what you changed since counts. 0: all of it.  [default: 0]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel save-own-entry`

Wake a Heinzel at times with your words, or write an entry of its schedule anew; it counts at once.

**Usage**:

```console
$ hz heinzel save-own-entry [OPTIONS] {session_id} {what} {prompt}
```

**Arguments**:

* `session_id <str>`: [required]
* `what <str>`: What it does: “looks whether the parcel came”.  [required]
* `prompt <str>`: The words it wakes with.  [required]

**Options**:

* `--every-minutes <int>`: Every so many minutes.
* `--first <str>`: With every so many minutes: not before this time, like 08:00.
* `--last <str>`: And not after this one, like 22:00.
* `--at <list[str]>`: Or clock times, like 07:00.
* `--days <list[str]>`: Only on these days, like mon; empty: every day.
* `--once <str>`: Or one moment, like 2027-01-04T15:30; then it is over.
* `--until <str>`: When all of it ends: a moment or a day; empty: no end.
* `--times <int>`: Only so many times; empty: no end.
* `--starts ISO-8601`: The first day; empty: at once.
* `--every-weeks <int>`: With days: every so many weeks.
* `--of-month <list[str]>`: Or days of each month: 1, last, last fri, first workday.
* `--not-on ISO-8601`: Days it leaves out, like 2027-02-02.
* `--tell <needs-you|every-time|never>`: When it sends you a notification.  [default: needs-you]
* `--where <phone|here|both>`: Where it comes: phone, here or both; empty: as before, else hz decides.
* `--with-sound / --no-with-sound`: Whether it comes with a sound; empty: as before, else without.
* `--entry-id <str>`: The entry this replaces; empty: a new one.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel schedule-control`

Pause a schedule; activation and resume require an exact-intent approval from a trusted issuer.

**Usage**:

```console
$ hz heinzel schedule-control [OPTIONS] {session_id} {request_id} {expected_revision} {action}
```

**Arguments**:

* `session_id <str>`: [required]
* `request_id <str>`: [required]
* `expected_revision <int>`: The schedule revision you last inspected.  [required]
* `action <activate|pause|resume>`: Explicitly activate the proposal, pause it, or resume a paused schedule.  [required]

**Options**:

* `--approval-proof <str>`: Human-issued exact-intent proof required to activate or resume; never returned by reads. On CLI, pass `-` to read it from hidden input or stdin.
* `--expected-contract-version <int>`: The contract version in the schedule preview.  [default: 1]
* `--expected-preview-hash <str>`: The preview hash shown for this exact schedule.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel scheduled-agent-proposal`

Inspect the exact inert proposal; a separate future human approval is required to run it.

**Usage**:

```console
$ hz heinzel scheduled-agent-proposal [OPTIONS] {session_id} {request_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `request_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel sent`

(expert) Record how much of a draft you changed before sending it; `hz heinzel show` reports it.

**Usage**:

```console
$ hz heinzel sent [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: The contract&#x27;s name, or `&lt;namespace&gt;:&lt;name&gt;` (`team:` or `me:`) when both have it.  [required]

**Options**:

* `--file <path>`: What you finally sent, saved as a text or Markdown file; or give --ref.
* `--ref <str>`: The document the approved version lives in, read through the documents capability.
* `--draft <path>`: The draft it was edited from; the contract&#x27;s newest draft if omitted.
* `--edit-minutes <float>`: Your own estimate of the minutes you spent editing; optional.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel session`

Open one durable Heinzel at its newest messages, or at an older page, even during an active turn.

**Usage**:

```console
$ hz heinzel session [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--cursor <str>`: A page&#x27;s earlier_cursor or next_cursor; none: the newest.
* `--limit <int>`: The most messages returned in this page.  [default: 50]
* `--place <int>`: Open around the message of this number instead.
* `--at ISO-8601`: Open around the first message said from this moment on instead.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel sessions`

List your durable personal Heinzels, including new conversations without an approved contract.

**Usage**:

```console
$ hz heinzel sessions [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel set-chat-model`

Choose the model and effort of a talk with a Heinzel, from its next answer on; its jobs keep theirs.

**Usage**:

```console
$ hz heinzel set-chat-model [OPTIONS] {session_id} {request_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `request_id <str>`: [required]

**Options**:

* `--model <str>`: A model chat-model offers, e.g. `haiku`; empty: back to the usual; null leaves it.
* `--effort <low|medium|high|xhigh|max>`: low, medium, high, xhigh or max; null leaves it.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel set-level`

Set this Heinzel&#x27;s level, provider or exact model.

**Usage**:

```console
$ hz heinzel set-level [OPTIONS] {session_id} {request_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `request_id <str>`: [required]

**Options**:

* `--expected-revision <int>`: The exact profile_revision you last read: another one by now refuses this. Left out: only what you name here is changed, on top of how it stands now.
* `--level <auto|low|medium|high>`: auto, low, medium or high; null leaves it unchanged.
* `--provider <str>`: An AI access option&#x27;s name; empty for the configured one; null leaves it.
* `--model <str>`: An exact model id; empty clears it; null leaves it unchanged.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel set-role`

Say what a Heinzel is there for; it hears that in every run.

**Usage**:

```console
$ hz heinzel set-role [OPTIONS] {session_id} {role}
```

**Arguments**:

* `session_id <str>`: [required]
* `role <str>`: What it is there for, in plain words.  [required]

**Options**:

* `--saw <str>`: The words you write this over; others by now: refused.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel share-draft-link`

Deliver one document link for the exact edited revision approved by its owner.

**Usage**:

```console
$ hz heinzel share-draft-link [OPTIONS] {session_id} {request_id} {JSON} {approval_proof}
```

**Arguments**:

* `session_id <str>`: [required]
* `request_id <str>`: [required]
* `JSON <str>`: The complete exact terms displayed at human review. JSON, @FILE with it, or - for standard input.  [required]
* `approval_proof <str>`: Private proof supplied only by the trusted in-process confirmation boundary.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel show`

Show a contract as the daemon runs it: schedule, requirements, adapters, readiness, next steps.

**Usage**:

```console
$ hz heinzel show [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: The contract&#x27;s name, or `&lt;namespace&gt;:&lt;name&gt;` (`team:` or `me:`) when both have it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel show-place`

Bring back a place you removed.

**Usage**:

```console
$ hz heinzel show-place [OPTIONS] {place}
```

**Arguments**:

* `place <str>`: The place, as `tool-places` names it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel skill`

Show one skill: its steps, its files, its versions and when it was used.

**Usage**:

```console
$ hz heinzel skill [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: The skill, by its name.  [required]

**Options**:

* `--number <int>`: With the text of this older version.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel skill-allow`

Say yes to a skill that lies in the folder and waits: your Heinzels can use it from now on.

**Usage**:

```console
$ hz heinzel skill-allow [OPTIONS] {name} {saw}
```

**Arguments**:

* `name <str>`: The skill, by its name.  [required]
* `saw <str>`: Its `print`, as you have read it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel skill-back-to`

Go back to an older version of a skill; those after it are kept.

**Usage**:

```console
$ hz heinzel skill-back-to [OPTIONS] {name} {number}
```

**Arguments**:

* `name <str>`: The skill, by its name.  [required]
* `number <int>`: The version that shall count again.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel skill-bring-back`

Take a skill out of the trash.

**Usage**:

```console
$ hz heinzel skill-bring-back [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: The skill, by its name.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel skill-bring-in`

Bring in a skill from somewhere else, such as one of Claude&#x27;s: first it is shown, then you say yes.

**Usage**:

```console
$ hz heinzel skill-bring-in [OPTIONS]
```

**Options**:

* `--place <str>`: A skill&#x27;s folder, its SKILL.md, or a .skill or .zip file.
* `--files JSON`: Or its files, by their path. JSON, @FILE with it, or - for standard input.
* `--name <str>`: What it is called here; empty: as it says.
* `--seen <str>`: Its `print` once you have read it. Empty: it is only shown.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel skill-deleted-there`

Say what happens here with skills that were deleted on another of your Macs.

**Usage**:

```console
$ hz heinzel skill-deleted-there [OPTIONS] {names}... {keep}
```

**Arguments**:

* `names... <list[str]>`: The skills with `leaving`, as you saw them.  [required]
* `keep <bool>`: Keep them, here and on your other Macs; else they go here too.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel skill-draft`

Read exact private skill draft files and requested sharing scope.

**Usage**:

```console
$ hz heinzel skill-draft [OPTIONS] {session_id} {request_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `request_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel skill-drafts`

List private draft references without file contents.

**Usage**:

```console
$ hz heinzel skill-drafts [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--cursor <int>`: Resume after this session journal position.  [default: 0]
* `--limit <int>`: The most private draft references returned in this page.  [default: 20]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel skill-drop`

Delete a skill in the trash for good, with all its versions; this can&#x27;t be taken back.

**Usage**:

```console
$ hz heinzel skill-drop [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: The skill, by its name.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel skill-retire`

Put a skill away: no Heinzel finds it any more, and it stays in the trash for 30 days.

**Usage**:

```console
$ hz heinzel skill-retire [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: The skill, by its name.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel skill-save`

Write a skill, or the next version of one.

**Usage**:

```console
$ hz heinzel skill-save [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: The skill, by its name.  [required]

**Options**:

* `--text <str>`: Its steps in Markdown; none: they stay.
* `--description <str>`: What it is for and when to use it.
* `--files JSON`: Files beside it that differ, by their path; null removes one. JSON, @FILE with it, or - for standard input.
* `--new-name <str>`: What it is called from now on.
* `--needs <list[str]>`: What its steps use: commands, web, calendar, mail, places, files. It gives none of it.
* `--saw <str>`: Its `print` as you saw it; refused if it changed since.
* `--new / --no-new`: Write a new one; refused if there is one of this name.  [default: no-new]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel skill-switch`

Switch a skill off for one Heinzel, or on again.

**Usage**:

```console
$ hz heinzel skill-switch [OPTIONS] {name} {heinzel} {on}
```

**Arguments**:

* `name <str>`: The skill, by its name.  [required]
* `heinzel <str>`: The Heinzel.  [required]
* `on <bool>`: Whether it can use the skill.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel skill-undo`

Take the last change of a skill back; taking back the first one puts it into the trash.

**Usage**:

```console
$ hz heinzel skill-undo [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: The skill, by its name.  [required]

**Options**:

* `--version <int>`: The version you saw; refused if another one counts by now. 0: whichever.  [default: 0]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel skills`

List the skills of your Heinzels: what each is for, who uses it, when, and how it went.

**Usage**:

```console
$ hz heinzel skills [OPTIONS]
```

**Options**:

* `--heinzel <str>`: For the page of this Heinzel: `learns` is about this one.
* `--away / --no-away`: What is in the trash instead; it stays there for 30 days.  [default: no-away]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel sound-alert-right`

Let what a Heinzel alerts you to make a sound, or none again.

**Usage**:

```console
$ hz heinzel sound-alert-right [OPTIONS] {session_id} {right_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `right_id <str>`: The right, as `alert-rights` names it.  [required]

**Options**:

* `--on / --no-on`: Whether it makes a sound.  [default: on]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel sound-own-entry`

Let one entry of a Heinzel&#x27;s own schedule tell you with a sound, or without one again.

**Usage**:

```console
$ hz heinzel sound-own-entry [OPTIONS] {session_id} {entry_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `entry_id <str>`: [required]

**Options**:

* `--on / --no-on`: Whether its notification comes with a sound.  [default: on]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel start-release-workflow`

Create a named Heinzel from one prompt, then review and publish its bounded recurring draft grant.

**Usage**:

```console
$ hz heinzel start-release-workflow [OPTIONS] {request_id} {prompt}
```

**Arguments**:

* `request_id <str>`: [required]
* `prompt <str>`: The exact first chat message, including name and both supplied links.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel stop-chat-turn`

Stop the answer that is being written; what it has done stays, a change that has begun is finished.

**Usage**:

```console
$ hz heinzel stop-chat-turn [OPTIONS] {session_id} {request_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `request_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel stop-device-readings`

Stop what hz reads again by itself for a widget on your devices; it stays there as it is.

**Usage**:

```console
$ hz heinzel stop-device-readings [OPTIONS] {session_id} {artifact_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `artifact_id <str>`: The artifact, as `artifacts` names it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel stop-sum-up`

Stop the summary that is being written; the chat stays as it was.

**Usage**:

```console
$ hz heinzel stop-sum-up [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel sum-up`

Sum up the older part of a chat now, so that it takes less room; the messages stay as they are.

**Usage**:

```console
$ hz heinzel sum-up [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel sum-up-at`

Choose how long a chat may get before its older part is summed up; it holds from the next answer on.

**Usage**:

```console
$ hz heinzel sum-up-at [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--kb <int>`: How long the talk may get, in kB; left out: by itself.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel switch-place`

Switch a place on or off, for all your Heinzels or for one chat; jobs go by their own yes.

**Usage**:

```console
$ hz heinzel switch-place [OPTIONS] {place} {on}
```

**Arguments**:

* `place <str>`: The place, as `tool-places` names it.  [required]
* `on <bool>`: Whether your Heinzels may use it.  [required]

**Options**:

* `--session-id <str>`: Only for this Heinzel&#x27;s chat, from its next question on.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel take-access`

Take back all a Heinzel may use; its jobs go on without it.

**Usage**:

```console
$ hz heinzel take-access [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel take-away-agent`

Take an outside agent&#x27;s access to your Heinzels away: its tasks stop, and it hears nothing more.

**Usage**:

```console
$ hz heinzel take-away-agent [OPTIONS] {agent}
```

**Arguments**:

* `agent <str>`: The agent, as `outside-agents` names it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel take-back-data`

Take back that this Heinzel may read a kind of your data, also in an answer that runs.

**Usage**:

```console
$ hz heinzel take-back-data [OPTIONS] {session_id} {kind}
```

**Arguments**:

* `session_id <str>`: [required]
* `kind <work-items|mail|calendar|documents|messages>`: The kind of your data.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel take-out-of-summary`

Take a line of yours out of a chat&#x27;s summary again.

**Usage**:

```console
$ hz heinzel take-out-of-summary [OPTIONS] {session_id} {line_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `line_id <str>`: The line, as `chat-summary` names it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel take-over`

Make a Heinzel that does this scheduled task too, by a press in the app; the old one stays as it is.

**Usage**:

```console
$ hz heinzel take-over [OPTIONS] {key} {digest}
```

**Arguments**:

* `key <str>`: The task, as `claude-tasks` names it; no name of an account.  [required]
* `digest <str>`: The digest of the plan you read.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel task-give`

(expert) Give a Heinzel a task as an outside agent; it answers at once with the task&#x27;s id.

**Usage**:

```console
$ hz heinzel task-give [OPTIONS] {task}
```

**Arguments**:

* `task <str>`: What to do, with all it needs.  [required]

**Options**:

* `--named <str>`: What the agent is called, as in its MCP settings; it sees only the tasks of this name.  [default: An agent]
* `--to <str>`: The Heinzel&#x27;s name, or the id of its chat; left out: whoever fits.
* `--done-when <str>`: How one sees that it is done.
* `--request <str>`: An id of your own: the same call sent again then does it once.
* `--program <str>`: What its program calls itself, such as `claude-code`: a yes of the person is for that AI company.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel task-rule`

Show the trigger of a task: its rule, what each part says now, and why it did or didn&#x27;t run.

**Usage**:

```console
$ hz heinzel task-rule [OPTIONS] {session_id} {task_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `task_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel task-runs-on`

Let a task run on its schedule or on its trigger; the other side is kept for when you switch back.

**Usage**:

```console
$ hz heinzel task-runs-on [OPTIONS] {session_id} {task_id} {side}
```

**Arguments**:

* `session_id <str>`: [required]
* `task_id <str>`: [required]
* `side <schedule|trigger>`: What it runs on from now on.  [required]

**Options**:

* `--rule <str>`: With trigger: a new rule as JSON; empty: the one it had.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel task-say`

(expert) Answer a Heinzel&#x27;s question about a task of an outside agent, or add something to the task.

**Usage**:

```console
$ hz heinzel task-say [OPTIONS] {task} {text}
```

**Arguments**:

* `task <str>`: The task&#x27;s id, as task-give gave it.  [required]
* `text <str>`: Your answer, or what is new.  [required]

**Options**:

* `--named <str>`: What the agent is called, as in its MCP settings; it sees only the tasks of this name.  [default: An agent]
* `--request <str>`: An id of your own: the same call sent again then does it once.
* `--program <str>`: What its program calls itself, such as `claude-code`: a yes of the person is for that AI company.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel task-wait`

(expert) Wait until a task of an outside agent is over or wants something.

**Usage**:

```console
$ hz heinzel task-wait [OPTIONS] {task}
```

**Arguments**:

* `task <str>`: The task&#x27;s id, as task-give gave it.  [required]

**Options**:

* `--named <str>`: What the agent is called, as in its MCP settings; it sees only the tasks of this name.  [default: An agent]
* `--most <int>`: Wait so many seconds at most.  [default: 3600]
* `--program <str>`: What its program calls itself, such as `claude-code`: a yes of the person is for that AI company.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel todo`

Show what a Heinzel has to do.

**Usage**:

```console
$ hz heinzel todo [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: The Heinzel whose list it is.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel todo-change`

Add to a Heinzel&#x27;s list, tick something, or strike it out.

**Usage**:

```console
$ hz heinzel todo-change [OPTIONS] {session_id} {do} {what}
```

**Arguments**:

* `session_id <str>`: The Heinzel whose list it is.  [required]
* `do <add|tick|untick|strike>`: `strike` takes it out.  [required]
* `what <str>`: The words of the item.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel tool-activity`

Show owner-private host-observed tool decisions, without their arguments.

**Usage**:

```console
$ hz heinzel tool-activity [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--limit <int>`: Maximum recent recorded tool events to return.  [default: 30]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel tool-places`

List the places whose tools your Heinzels can use, and what each needs; none is asked.

**Usage**:

```console
$ hz heinzel tool-places [OPTIONS]
```

**Options**:

* `--session-id <str>`: The Heinzel whose yes stands on each row; none in Settings.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel topic`

Read what was said in a topic, word for word, from its first day on.

**Usage**:

```console
$ hz heinzel topic [OPTIONS] {topic}
```

**Arguments**:

* `topic <str>`: The topic, a tag; with or without #.  [required]

**Options**:

* `--words <str>`: Only messages with all of these words.
* `--before <str>`: Only messages older than this one.
* `--limit <int>`: At most so many, the newest.  [default: 200]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel topic-follow`

Let a Heinzel follow a topic, or follow it yourself: then you get a notice for each message there.

**Usage**:

```console
$ hz heinzel topic-follow [OPTIONS] {topic}
```

**Arguments**:

* `topic <str>`: The topic, a tag; with or without #.  [required]

**Options**:

* `--session-id <str>`: Which Heinzel; empty: you yourself.
* `--stop / --no-stop`: Whether to stop following it, and the alerts for it.  [default: no-stop]
* `--at-once / --no-at-once`: Whether each message wakes the Heinzel at once; otherwise it hears within ten minutes. Empty leaves it as it is.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel topic-write`

Write into a topic: every Heinzel that follows it hears of it.

**Usage**:

```console
$ hz heinzel topic-write [OPTIONS] {topic} {text}
```

**Arguments**:

* `topic <str>`: The topic, a tag; with or without #.  [required]
* `text <str>`: What you want to say there.  [required]

**Options**:

* `--request-id <str>`: An id of your own; the same again writes nothing new.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel topics`

List the topics of your Heinzels: who follows each, and how much was said there.

**Usage**:

```console
$ hz heinzel topics [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel topics-of`

List the topics a Heinzel follows and those it writes to.

**Usage**:

```console
$ hz heinzel topics-of [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel turns-compare`

Compare how a Heinzel&#x27;s turns went by model, version and effort: time, tokens, cost, failures.

**Usage**:

```console
$ hz heinzel turns-compare [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--days <int>`: How many days back.  [default: 30]
* `--kind <chat|job|helper>`: Only chat, job or helper; empty: all of them.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel undo-change`

Take one change back; the old words, times or look count again at once.

**Usage**:

```console
$ hz heinzel undo-change [OPTIONS] {session_id} {change_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `change_id <str>`: The change, as `changes` names it.  [required]

**Options**:

* `--also <list[str]>`: Every later change that goes with it, as `changes` names them.
* `--newest <str>`: The newest change you saw; refused when the same thing changed since.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel undo-dream`

Take back one thing a night did; the note is as it was, and what went into it is back.

**Usage**:

```console
$ hz heinzel undo-dream [OPTIONS] {session_id} {night} {number}
```

**Arguments**:

* `session_id <str>`: [required]
* `night <str>`: The night, as `dreams` names it.  [required]
* `number <int>`: The change, as `dreams` numbers it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel undo-offered`

Press the Undo button under an answer; refused when it says something else by now.

**Usage**:

```console
$ hz heinzel undo-offered [OPTIONS] {session_id} {turn_id} {digest}
```

**Arguments**:

* `session_id <str>`: [required]
* `turn_id <str>`: The answer the button is under.  [required]
* `digest <str>`: As `changes` gave it with the button.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel undo-rewind`

Let the part of a chat count again that you went back from; only until you write something new.

**Usage**:

```console
$ hz heinzel undo-rewind [OPTIONS] {session_id} {rewind_id}
```

**Arguments**:

* `session_id <str>`: [required]
* `rewind_id <str>`: The time you went back, as its answer names it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel use-account`

Switch on every connector that works in your Claude account; each can be switched off again.

**Usage**:

```console
$ hz heinzel use-account [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel wake`

Wake a Heinzelmännchen now: fetch its inputs, run the agent, save the draft; nothing is published.

**Usage**:

```console
$ hz heinzel wake [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: The contract&#x27;s name, or `&lt;namespace&gt;:&lt;name&gt;` (`team:` or `me:`) when both have it.  [required]

**Options**:

* `--dry-run / --no-dry-run`: Only fetch the inputs and show the packet; run no agent.  [default: no-dry-run]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel web-search-standing`

Show who searches the web for your Heinzels, and how many searches are left this month; asks nobody.

**Usage**:

```console
$ hz heinzel web-search-standing [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz heinzel web-searches`

Show what this Heinzel looked up in the web, and the search or the page it asks you to allow.

**Usage**:

```console
$ hz heinzel web-searches [OPTIONS] {session_id}
```

**Arguments**:

* `session_id <str>`: [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

## `hz join`

Join a team from its invite line: finds out who you are, joins the team, then sets up what is missing.

**Usage**:

```console
$ hz join [OPTIONS] {URL}
```

**Arguments**:

* `URL <str>`: The team repository&#x27;s URL, the invite: https, ssh or a local path.  [required]

**Options**:

* `--yes`: Make it your team without asking (when its roster lists you).
* `--propose`: When the roster doesn&#x27;t list you, ask its owners to add you without asking: opens a pull request.
* `--role <str>`: Your role, so hz doesn&#x27;t ask it.
* `--handle, --as <str>`: Your handle in the team&#x27;s roster.
* `--answers <file>`: Answer in advance from a TOML file with a table per module, e.g. `role = &quot;engineer&quot;` in the org table; runs without a terminal, for coding agents and teams. Never put secrets in it.
* `--json`: Print what happened as JSON on stdout.
* `--help`: Show this message and exit.

## `hz mail`

(expert) Your new mail as one list: who wrote, about what, and how it begins.

**Usage**:

```console
$ hz mail [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `new`: (expert) Show new mail in your inbox, and...
* `show`: (expert) Show one mail of the last days...
* `whom`: (expert) Show whom an answer to a mail...

### `hz mail new`

(expert) Show new mail in your inbox, and since when: who wrote, about what, if you read it, how it begins.

**Usage**:

```console
$ hz mail new [OPTIONS]
```

**Options**:

* `--hours <int>`: How far back to look, in hours, at most three days.  [default: 24]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz mail show`

(expert) Show one mail of the last days with its whole text.

**Usage**:

```console
$ hz mail show [OPTIONS] {which}
```

**Arguments**:

* `which <str>`: The mail, by its sign in `hz mail new`.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz mail whom`

(expert) Show whom an answer to a mail goes to, about what, and from which mailbox.

**Usage**:

```console
$ hz mail whom [OPTIONS] {which}
```

**Arguments**:

* `which <str>`: The mail, by its sign in `hz mail new`.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

## `hz org`

Your profile, and the team, org and company you work with.

**Usage**:

```console
$ hz org [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `agenda`: (expert) Show the meeting you are in now...
* `calendar`: (expert) Show a week from your selected...
* `calendar-contract`: (expert) Read this week through your...
* `calendar-reminder-worker`: (expert) Run the supervised calendar...
* `calendar-reminders-install`: (expert) Install a supervised worker;...
* `calendar-reminders-status`: (expert) Show calendar reminder consent...
* `calendar-reminders-uninstall`: (expert) Stop and remove the supervised...
* `calendars`: (expert) List the calendars hz reads for...
* `coming`: (expert) Show all of today and the next...
* `free`: (expert) Work out when you are free, from...
* `show`: Show your profile: who you are, your role,...
* `sync`: Show what your team recommends beside what...

### `hz org agenda`

(expert) Show the meeting you are in now and your next one, from your selected calendars (all by default).

**Usage**:

```console
$ hz org agenda [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz org calendar`

(expert) Show a week from your selected calendars (all by default; `selection` overrides for this read).

**Usage**:

```console
$ hz org calendar [OPTIONS]
```

**Options**:

* `--offset <int>`: Weeks before or after this week.  [default: 0]
* `--selection <str>`: Calendar exclusions and their adapter as JSON.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz org calendar-contract`

(expert) Read this week through your calendar connector; report what fills contract 2 and what is wrong.

**Usage**:

```console
$ hz org calendar-contract [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz org calendar-reminder-worker`

(expert) Run the supervised calendar reminder worker until its periodic restart.

**Usage**:

```console
$ hz org calendar-reminder-worker [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz org calendar-reminders-install`

(expert) Install a supervised worker; separately enable calendar reminders to consent to background reads.

**Usage**:

```console
$ hz org calendar-reminders-install [OPTIONS]
```

**Options**:

* `--confirm / --no-confirm`: Confirm installing a persistent login worker for this profile.  [default: no-confirm]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz org calendar-reminders-status`

(expert) Show calendar reminder consent and who delivers them: the background service or the separate worker.

**Usage**:

```console
$ hz org calendar-reminders-status [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz org calendar-reminders-uninstall`

(expert) Stop and remove the supervised calendar reminder worker.

**Usage**:

```console
$ hz org calendar-reminders-uninstall [OPTIONS]
```

**Options**:

* `--confirm / --no-confirm`: Confirm removing this profile&#x27;s reminder login worker.  [default: no-confirm]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz org calendars`

(expert) List the calendars hz reads for you, by name, and the ones you have switched off.

**Usage**:

```console
$ hz org calendars [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz org coming`

(expert) Show all of today and the next days in your calendars; never call a time empty that was not read.

**Usage**:

```console
$ hz org coming [OPTIONS]
```

**Options**:

* `--days <int>`: How many days, today included; at least two are read.  [default: 2]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz org free`

(expert) Work out when you are free, from every calendar you show, your working hours and the way to places.

**Usage**:

```console
$ hz org free [OPTIONS] {ISO-8601} {ISO-8601}
```

**Arguments**:

* `ISO-8601 <str>`: The first day, as 2027-01-04.  [required]
* `ISO-8601 <str>`: The last day, itself included.  [required]

**Options**:

* `--minutes <int>`: How long it has to be, in minutes.  [default: 60]
* `--between <str>`: Clock times such as `18:00-21:00`; none: the working hours of your profile.
* `--weekends / --no-weekends`: Whether Saturday and Sunday count too.  [default: no-weekends]
* `--away / --no-away`: Whether it is at a place you have to go to.  [default: no-away]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz org show`

Show your profile: who you are, your role, time zone and working hours, and what is still missing.

**Usage**:

```console
$ hz org show [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz org sync`

Show what your team recommends beside what you have; apply only what you accept, to your user file.

**Usage**:

```console
$ hz org sync [OPTIONS]
```

**Options**:

* `--accept <str>`: Recommendations to apply, by id and comma-separated (binding:documents), or all.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

## `hz report`

Telemetry: log what a Heinzelmännchen did, for your team&#x27;s graph (`hz report published &lt;id&gt; &lt;url&gt;`).

**Usage**:

```console
$ hz report [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `approved`: Log that a Heinzelmännchen&#x27;s draft was...
* `drafted`: Log that a Heinzelmännchen put a draft...
* `fell-back`: Log that a Heinzelmännchen used a stale...
* `heartbeat`: Log that a Heinzelmännchen is alive; one a...
* `published`: Log where a Heinzelmännchen published: a...
* `read`: Log that a Heinzelmännchen read an...
* `sync`: (expert) Copy your Heinzelmännchen&#x27;s logs...

### `hz report approved`

Log that a Heinzelmännchen&#x27;s draft was approved, by whom; the entry&#x27;s time is when.

**Usage**:

```console
$ hz report approved [OPTIONS] {heinzel} {target} {by}
```

**Arguments**:

* `heinzel <str>`: The Heinzelmännchen&#x27;s id, a slug unique in your team, e.g. costas-tracker.  [required]
* `target <str>`: What it acted on: an https URL, an email address, contract:team/&lt;name&gt;#&lt;output&gt; or chat:&lt;channel&gt;.  [required]
* `by <str>`: Who approved it, by roster handle.  [required]

**Options**:

* `--description <str>`: One line a reader of the team&#x27;s graph should know; never content or addresses.
* `--contract <str>`: The team contract it keeps, team:&lt;name&gt;.
* `--part <str>`: The part of the target it concerns, e.g. its row in a tracker.
* `--at ISO-8601`: When it happened, ISO 8601 with offset, within the last 30 days; now by default.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz report drafted`

Log that a Heinzelmännchen put a draft where it will be approved, and from which contract version.

**Usage**:

```console
$ hz report drafted [OPTIONS] {heinzel} {target}
```

**Arguments**:

* `heinzel <str>`: The Heinzelmännchen&#x27;s id, a slug unique in your team, e.g. costas-tracker.  [required]
* `target <str>`: What it acted on: an https URL, an email address, contract:team/&lt;name&gt;#&lt;output&gt; or chat:&lt;channel&gt;.  [required]

**Options**:

* `--contract-version <str>`: The contract&#x27;s version it drafted from.
* `--description <str>`: One line a reader of the team&#x27;s graph should know; never content or addresses.
* `--contract <str>`: The team contract it keeps, team:&lt;name&gt;.
* `--part <str>`: The part of the target it concerns, e.g. its row in a tracker.
* `--at ISO-8601`: When it happened, ISO 8601 with offset, within the last 30 days; now by default.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz report fell-back`

Log that a Heinzelmännchen used a stale version of an input to keep its deadline.

**Usage**:

```console
$ hz report fell-back [OPTIONS] {heinzel} {target} {input}
```

**Arguments**:

* `heinzel <str>`: The Heinzelmännchen&#x27;s id, a slug unique in your team, e.g. costas-tracker.  [required]
* `target <str>`: What it acted on: an https URL, an email address, contract:team/&lt;name&gt;#&lt;output&gt; or chat:&lt;channel&gt;.  [required]
* `input <str>`: The input whose stale version it used, as a target.  [required]

**Options**:

* `--description <str>`: One line a reader of the team&#x27;s graph should know; never content or addresses.
* `--contract <str>`: The team contract it keeps, team:&lt;name&gt;.
* `--part <str>`: The part of the target it concerns, e.g. its row in a tracker.
* `--at ISO-8601`: When it happened, ISO 8601 with offset, within the last 30 days; now by default.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz report heartbeat`

Log that a Heinzelmännchen is alive; one a day is enough for the team to see it isn&#x27;t offline.

**Usage**:

```console
$ hz report heartbeat [OPTIONS] {heinzel}
```

**Arguments**:

* `heinzel <str>`: The Heinzelmännchen&#x27;s id, a slug unique in your team, e.g. costas-tracker.  [required]

**Options**:

* `--contract <str>`: The team contract it keeps, team:&lt;name&gt;.
* `--at ISO-8601`: When it happened, ISO 8601 with offset, within the last 30 days; now by default.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz report published`

Log where a Heinzelmännchen published: a document, an email address, a chat channel.

**Usage**:

```console
$ hz report published [OPTIONS] {heinzel} {target}
```

**Arguments**:

* `heinzel <str>`: The Heinzelmännchen&#x27;s id, a slug unique in your team, e.g. costas-tracker.  [required]
* `target <str>`: What it acted on: an https URL, an email address, contract:team/&lt;name&gt;#&lt;output&gt; or chat:&lt;channel&gt;.  [required]

**Options**:

* `--version <str>`: The artifact&#x27;s version, as its source names it.
* `--description <str>`: One line a reader of the team&#x27;s graph should know; never content or addresses.
* `--contract <str>`: The team contract it keeps, team:&lt;name&gt;.
* `--part <str>`: The part of the target it concerns, e.g. its row in a tracker.
* `--at ISO-8601`: When it happened, ISO 8601 with offset, within the last 30 days; now by default.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz report read`

Log that a Heinzelmännchen read an artifact, which version, and by when its contract needs it.

**Usage**:

```console
$ hz report read [OPTIONS] {heinzel} {target}
```

**Arguments**:

* `heinzel <str>`: The Heinzelmännchen&#x27;s id, a slug unique in your team, e.g. costas-tracker.  [required]
* `target <str>`: What it acted on: an https URL, an email address, contract:team/&lt;name&gt;#&lt;output&gt; or chat:&lt;channel&gt;.  [required]

**Options**:

* `--version <str>`: The artifact&#x27;s version, as its source names it.
* `--needed-by ISO-8601`: By when the reader&#x27;s contract needs it, ISO 8601 with offset.
* `--description <str>`: One line a reader of the team&#x27;s graph should know; never content or addresses.
* `--contract <str>`: The team contract it keeps, team:&lt;name&gt;.
* `--part <str>`: The part of the target it concerns, e.g. its row in a tracker.
* `--at ISO-8601`: When it happened, ISO 8601 with offset, within the last 30 days; now by default.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz report sync`

(expert) Copy your Heinzelmännchen&#x27;s logs into your team repository&#x27;s checkout, for you to commit and push.

**Usage**:

```console
$ hz report sync [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

## `hz setup`

Set up what is still missing, wizard style: every step not finished yet, in order; optional steps can be skipped, and a run continues where the last one stopped. A step&#x27;s missing tools are installed first, after you agree. With MODULE, set up only that module.

**Usage**:

```console
$ hz setup [OPTIONS] [MODULE]
```

**Arguments**:

* `MODULE <str>`: Set up only this module, by qualified name (`hz setup clock`); every module when left out.

**Options**:

* `--restart`: Forget which steps finished and go through every one again.
* `--answers <file>`: Answer in advance from a TOML file with a table per module, e.g. `role = &quot;engineer&quot;` in the org table; runs without a terminal, for coding agents and teams. Never put secrets in it.
* `--print-answers`: Print the answers of the steps that finished as an answers file, and run nothing.
* `--json`: Print the outcome of every step as JSON on stdout; questions, if any, go to stderr.
* `--help`: Show this message and exit.

## `hz shot`

(expert) Take a picture of one of hz&#x27;s own pages, as you see it; nothing on the page is pressed or changed.

**Usage**:

```console
$ hz shot [OPTIONS] {page}
```

**Arguments**:

* `page <str>`: The page&#x27;s path inside hz, such as `heinzel`; for a plugin&#x27;s page `acme/board` is enough.  [required]

**Options**:

* `--width <int>`: The page&#x27;s width; 440 is a phone.  [default: 1280]
* `--height <int>`: The height of the picture; without it, the whole page.
* `--dark / --no-dark`: The dark page.  [default: no-dark]
* `--light / --no-light`: The light page; that is also what you get without a choice.  [default: no-light]
* `--lang <str>`: The browser&#x27;s language, such as `en` or `de`; a page follows it as far as it is translated.  [default: en]
* `--open <str>`: A plugin&#x27;s footer pane to show open, such as `acme:library`; `library` when that is clear.
* `--out <path>`: The PNG file to write; without it, a name after the page, in this folder. Nothing is written over: the next free name is taken.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

## `hz suggest`

(expert) Suggest a change to Heinzel: it becomes an issue in the tracker you choose for it.

**Usage**:

```console
$ hz suggest [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `list`: (expert) Show what you suggested from this...
* `send`: (expert) File a suggestion about Heinzel...

### `hz suggest list`

(expert) Show what you suggested from this computer and how each one stands now in the tracker that got it.

**Usage**:

```console
$ hz suggest list [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz suggest send`

(expert) File a suggestion about Heinzel as an issue in the tracker you chose, with its place and a picture.

**Usage**:

```console
$ hz suggest send [OPTIONS] {text}
```

**Arguments**:

* `text <str>`: What should be different.  [required]

**Options**:

* `--title <str>`: The issue&#x27;s title; your first sentence if left out.
* `--kind <wish|bug>`: A wish, or a bug: something that is broken.  [default: wish]
* `--page <str>`: The page it is about, e.g. `Today`.
* `--element <str>`: The element it is about, by the name you see.
* `--window <str>`: The window&#x27;s size, e.g. `1440 x 900`.
* `--theme <str>`: The app&#x27;s look, e.g. `dark`.
* `--picture <str>`: A PNG or JPEG of at most 3 MB: the path of the file; the app sends it as base64.
* `--to-tracker <str>`: Send it only if this is the tracker it goes to, e.g. `issues`.
* `--to-project <str>`: Send it only if this is the project it goes to.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

## `hz system`

Inspect, configure, diagnose and update Heinzelmännchen itself.

**Usage**:

```console
$ hz system [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `agent`: (expert) Install the Heinzelmännchen...
* `bookmark`: (expert) Keep the built-in browser&#x27;s...
* `capability`: (expert) Show which adapters serve which...
* `changelog`: (expert) Release notes of the installed...
* `channel`: Show the update channel, or say what...
* `claude`: (expert) See the MCP servers and skills...
* `config`: (expert) Show, get, set and initialize...
* `connector`: (expert) Show whether each connector is...
* `credential`: (expert) Store and check the credentials...
* `daemon`: (expert) Run modules&#x27; jobs in the...
* `doctor`: Check that Heinzelmännchen and its modules...
* `expert`: Expert mode: list every command, or just...
* `info`: (expert) Show versions, interpreter,...
* `keep`: Keep a plugin from git at its installed...
* `layer`: (expert) Show the layer plugins installed...
* `modules`: (expert) List every module and the lets it...
* `notify`: (expert) Pop up what deserves your...
* `place`: Where you are and where this workspace...
* `plugin`: (expert) Find, add, remove, enable,...
* `prerequisite`: (expert) Inspect and prepare the external...
* `release`: (expert) Ask where Heinzelmännchen was...
* `runner`: Run bounded agent sessions with Claude...
* `serve`: (expert) Serve every operation to coding...
* `skill`: (expert) List the skills plugins ship for...
* `sound`: (expert) Pick the web app&#x27;s soundscape:...
* `state`: (expert) Note how hz is used on this...
* `theme`: (expert) Pick how the web app looks: the...
* `tools`: (expert) List every operation and tool...
* `ui`: (expert) List what modules add to the web...
* `uninstall`: Uninstall the verified Heinzel tool...
* `update`: Update Heinzelmännchen, every plugin and...
* `write`: (expert) See what agents changed, and...

### `hz system agent`

(expert) Install the Heinzelmännchen skills for coding agents.

**Usage**:

```console
$ hz system agent [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `install`: (expert) Copy Heinzelmännchen&#x27;s skills...
* `skills`: (expert) List the Agent Skills that ship...
* `uninstall`: (expert) Remove Heinzelmännchen&#x27;s skills...

#### `hz system agent install`

(expert) Copy Heinzelmännchen&#x27;s skills into each configured agent skill directory.

**Usage**:

```console
$ hz system agent install [OPTIONS]
```

**Options**:

* `--replace / --no-replace`: Replace a folder of the same name that hz did not make.  [default: no-replace]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system agent skills`

(expert) List the Agent Skills that ship with Heinzelmännchen.

**Usage**:

```console
$ hz system agent skills [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system agent uninstall`

(expert) Remove Heinzelmännchen&#x27;s skills from each configured agent skill directory.

**Usage**:

```console
$ hz system agent uninstall [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system bookmark`

(expert) Keep the built-in browser&#x27;s bookmarks: a tree of folders and bookmarks.

**Usage**:

```console
$ hz system bookmark [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `add`: (expert) Add a bookmark; an address...
* `edit`: (expert) Rename a bookmark or folder, or...
* `folder`: (expert) Add an empty bookmark folder.
* `list`: (expert) List the bookmarks and folders in...
* `move`: (expert) Move a bookmark or folder into...
* `remove`: (expert) Remove a bookmark, or a folder...
* `restore`: (expert) Bring back a removed bookmark or...

#### `hz system bookmark add`

(expert) Add a bookmark; an address already in that folder is kept once.

**Usage**:

```console
$ hz system bookmark add [OPTIONS] {url}
```

**Arguments**:

* `url <str>`: The page&#x27;s https:// address.  [required]

**Options**:

* `--title <str>`: The name shown; the host when left out.
* `--parent <str>`: The folder&#x27;s id to put it in; the top level when left out.
* `--before <str>`: The id of the entry in that folder to put it before; else last.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system bookmark edit`

(expert) Rename a bookmark or folder, or change a bookmark&#x27;s address.

**Usage**:

```console
$ hz system bookmark edit [OPTIONS] {entry}
```

**Arguments**:

* `entry <str>`: The entry&#x27;s id, as `hz system bookmark list` shows it.  [required]

**Options**:

* `--title <str>`: The new name.
* `--url <str>`: The new https:// address of a bookmark.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system bookmark folder`

(expert) Add an empty bookmark folder.

**Usage**:

```console
$ hz system bookmark folder [OPTIONS] {title}
```

**Arguments**:

* `title <str>`: The folder&#x27;s name.  [required]

**Options**:

* `--parent <str>`: The folder&#x27;s id to put it in; the top level when left out.
* `--before <str>`: The id of the entry in that folder to put it before; else last.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system bookmark list`

(expert) List the bookmarks and folders in their order, with each entry&#x27;s id and folder.

**Usage**:

```console
$ hz system bookmark list [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system bookmark move`

(expert) Move a bookmark or folder into another folder or to another place in its own.

**Usage**:

```console
$ hz system bookmark move [OPTIONS] {entry}
```

**Arguments**:

* `entry <str>`: The entry&#x27;s id, as `hz system bookmark list` shows it.  [required]

**Options**:

* `--parent <str>`: The folder&#x27;s id to put it in; the top level when left out.
* `--before <str>`: The id of the entry in that folder to put it before; else last.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system bookmark remove`

(expert) Remove a bookmark, or a folder with everything in it; `restore` brings it back.

**Usage**:

```console
$ hz system bookmark remove [OPTIONS] {entry}
```

**Arguments**:

* `entry <str>`: The entry&#x27;s id, as `hz system bookmark list` shows it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system bookmark restore`

(expert) Bring back a removed bookmark or folder to where it was.

**Usage**:

```console
$ hz system bookmark restore [OPTIONS]
```

**Options**:

* `--entry <str>`: The removed entry&#x27;s id; the latest removal when left out.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system capability`

(expert) Show which adapters serve which capabilities, and who reads and writes what.

**Usage**:

```console
$ hz system capability [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `list`: (expert) List capabilities, their bindings...

#### `hz system capability list`

(expert) List capabilities, their bindings and adapters, and every requirement with its adapter and hosts.

**Usage**:

```console
$ hz system capability list [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system changelog`

(expert) Release notes of the installed version and of newer releases.

**Usage**:

```console
$ hz system changelog [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--newer / --no-newer`: Show what the newer releases of your update channel bring instead, newest first, at most ten; asks PyPI and GitHub. As JSON: a list of {version, date, notes, url}.  [default: no-newer]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

**Commands**:

* `news`: (expert) Show what is new in your version...
* `released`: (expert) Show the installed version&#x27;s...

#### `hz system changelog news`

(expert) Show what is new in your version and the ones before it, in at most eight plain sentences each.

**Usage**:

```console
$ hz system changelog news [OPTIONS]
```

**Options**:

* `--newer / --no-newer`: Show what the newer releases of your update channel bring instead; asks PyPI and GitHub.  [default: no-newer]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system changelog released`

(expert) Show the installed version&#x27;s GitHub publication time or changelog date.

**Usage**:

```console
$ hz system changelog released [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system channel`

Show the update channel, or say what switching changes and, with `--yes`, switch.

**Usage**:

```console
$ hz system channel [OPTIONS]
```

**Options**:

* `--to <stable|beta|dev|main>`: The channel to move to; without it, shows the current one.
* `--yes / --no-yes`: Make the change that was described; without it, nothing changes.  [default: no-yes]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system claude`

(expert) See the MCP servers and skills you already set up for Claude, and switch servers off or on.

**Usage**:

```console
$ hz system claude [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `acknowledge`: (expert) Close the notice about...
* `disable`: (expert) Switch a found MCP server off for...
* `enable`: (expert) Switch a found MCP server back on...
* `list`: (expert) List the MCP servers and skills...
* `summary`: (expert) Count the MCP servers and skills...

#### `hz system claude acknowledge`

(expert) Close the notice about switched-on servers; it comes back when a new server is found.

**Usage**:

```console
$ hz system claude acknowledge [OPTIONS]
```

**Options**:

* `--servers <list[str]>`: Ids of the servers the notice showed; every server found now when not given.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system claude disable`

(expert) Switch a found MCP server off for Heinzels; it stays off, also when its entry changes.

**Usage**:

```console
$ hz system claude disable [OPTIONS] {server}
```

**Arguments**:

* `server <str>`: The server&#x27;s id, as `hz system claude list --json` shows it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system claude enable`

(expert) Switch a found MCP server back on for Heinzels; nothing is started.

**Usage**:

```console
$ hz system claude enable [OPTIONS] {server}
```

**Arguments**:

* `server <str>`: The server&#x27;s id, as `hz system claude list --json` shows it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system claude list`

(expert) List the MCP servers and skills Claude has here, and which servers are on; none is run.

**Usage**:

```console
$ hz system claude list [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system claude summary`

(expert) Count the MCP servers and skills found in Claude&#x27;s configuration per source, without their names.

**Usage**:

```console
$ hz system claude summary [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system config`

(expert) Show, get, set and initialize configuration.

**Usage**:

```console
$ hz system config [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `get`: (expert) Show one setting in effect, with...
* `init`: (expert) Write a configuration file with...
* `reveal`: (expert) Show a configuration file in...
* `reveal-setting`: (expert) Show the file or folder a path...
* `set`: (expert) Change a setting in the user or...
* `set-many`: (expert) Change several settings at once:...
* `show`: (expert) Show the configuration files...
* `unset`: (expert) Remove a setting from the user or...

#### `hz system config get`

(expert) Show one setting in effect, with its environment variable.

**Usage**:

```console
$ hz system config get [OPTIONS] {key}
```

**Arguments**:

* `key <str>`: Setting as section.key, e.g. hz.log_level or example.greeting.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system config init`

(expert) Write a configuration file with every setting commented out, ready to edit.

**Usage**:

```console
$ hz system config init [OPTIONS]
```

**Options**:

* `--path <path>`: Where to write; defaults to the user configuration file.
* `--force / --no-force`: Overwrite an existing file.  [default: no-force]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system config reveal`

(expert) Show a configuration file in Finder, Explorer or your desktop&#x27;s file manager; nothing is created.

**Usage**:

```console
$ hz system config reveal [OPTIONS] {scope}
```

**Arguments**:

* `scope <site|user|project>`: Which configuration file: site, user or project.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system config reveal-setting`

(expert) Show the file or folder a path setting names, such as hz.log_dir, in your file manager.

**Usage**:

```console
$ hz system config reveal-setting [OPTIONS] {key}
```

**Arguments**:

* `key <str>`: Setting as section.key, e.g. hz.log_level or example.greeting.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system config set`

(expert) Change a setting in the user or project configuration file, after validating it.

**Usage**:

```console
$ hz system config set [OPTIONS] {key} {value}
```

**Arguments**:

* `key <str>`: Setting as section.key, e.g. hz.log_level or example.greeting.  [required]
* `value <str>`: New value; TOML syntax for numbers, booleans and lists.  [required]

**Options**:

* `--scope <user|project>`: Which file to change: user, or the project&#x27;s hz.toml.  [default: user]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system config set-many`

(expert) Change several settings at once: validated together, then written in one save or not at all.

**Usage**:

```console
$ hz system config set-many [OPTIONS]
```

**Options**:

* `--assign <list[str]>`: A change as KEY=VALUE, the value in TOML syntax as for set; repeat for each.
* `--unset <list[str]>`: A setting to remove so its default applies again; repeat for each.
* `--scope <user|project>`: Which file to change: user, or the project&#x27;s hz.toml.  [default: user]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system config show`

(expert) Show the configuration files Heinzelmännchen reads and every setting in effect.

**Usage**:

```console
$ hz system config show [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system config unset`

(expert) Remove a setting from the user or project configuration file, so its default applies again.

**Usage**:

```console
$ hz system config unset [OPTIONS] {key}
```

**Arguments**:

* `key <str>`: Setting as section.key, e.g. hz.log_level or example.greeting.  [required]

**Options**:

* `--scope <user|project>`: Which file to change: user, or the project&#x27;s hz.toml.  [default: user]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system connector`

(expert) Show whether each connector is signed in and serves something, and test one live.

**Usage**:

```console
$ hz system connector [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `access`: (expert) Show who a connector is signed in...
* `cancel`: (expert) Stop a sign-in that is waiting...
* `connect`: (expert) Sign a connector in through its...
* `disconnect`: (expert) Sign a connector&#x27;s tool out, or...
* `flow`: (expert) Show where a sign-in started here...
* `list`: (expert) List connectors with their...
* `open`: (expert) Open a sign-in&#x27;s consent page in...
* `rename`: (expert) Give one of a connector&#x27;s...
* `test`: (expert) Test a connector live: one cheap...

#### `hz system connector access`

(expert) Show who a connector is signed in as, which of its grants hold, and its latest sign-in here.

**Usage**:

```console
$ hz system connector access [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: The connector, as `hz system connector list` names it, e.g. `github`.  [required]

**Options**:

* `--live / --no-live`: Ask the vendor too: confirms the account and which grants hold.  [default: no-live]
* `--account <str>`: One of its accounts, by the name you gave it, when it reads several; its own without.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system connector cancel`

(expert) Stop a sign-in that is waiting for consent; nothing changes in your account.

**Usage**:

```console
$ hz system connector cancel [OPTIONS] {flow}
```

**Arguments**:

* `flow <str>`: The sign-in, by the id `connect` returned.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system connector connect`

(expert) Sign a connector in through its vendor&#x27;s own page, keeping what it holds and adding what you allow.

**Usage**:

```console
$ hz system connector connect [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: The connector, as `hz system connector list` names it, e.g. `github`.  [required]

**Options**:

* `--allow <list[str]>`: A grant to add, such as `calendar-write`, as `access` lists them; repeat for each. Without any, what you allowed last time.
* `--wait / --no-wait`: Wait here until it ends, opening the consent page in this machine&#x27;s browser; only where a person is told (the terminal). Elsewhere it returns at once: poll `flow`, open the page with `open`.  [default: wait]
* `--show / --no-show`: Open the consent page in the browser of the computer hz runs on as soon as it is there, without waiting for the end: what the web app&#x27;s one button asks for.  [default: no-show]
* `--account <str>`: For another account beside its own: what you call it, such as Family; a new name adds one.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system connector disconnect`

(expert) Sign a connector&#x27;s tool out, or remove one of its accounts; reading and writing through it stop.

**Usage**:

```console
$ hz system connector disconnect [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: The connector, as `hz system connector list` names it, e.g. `github`.  [required]

**Options**:

* `--account <str>`: One of its accounts, by the name you gave it, when it reads several; its own without.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system connector flow`

(expert) Show where a sign-in started here is: waiting for your consent, or how it ended.

**Usage**:

```console
$ hz system connector flow [OPTIONS] {flow}
```

**Arguments**:

* `flow <str>`: The sign-in, by the id `connect` returned.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system connector list`

(expert) List connectors with their sign-in, what they serve and their tools; offline.

**Usage**:

```console
$ hz system connector list [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system connector open`

(expert) Open a sign-in&#x27;s consent page in the browser of the machine hz runs on, where the vendor returns to.

**Usage**:

```console
$ hz system connector open [OPTIONS] {flow}
```

**Arguments**:

* `flow <str>`: The sign-in, by the id `connect` returned.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system connector rename`

(expert) Give one of a connector&#x27;s accounts another name, such as Family.

**Usage**:

```console
$ hz system connector rename [OPTIONS] {name} {account} {to}
```

**Arguments**:

* `name <str>`: The connector, as `hz system connector list` names it, e.g. `github`.  [required]
* `account <str>`: One of its accounts, by the name you gave it.  [required]
* `to <str>`: What to call it from now on.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system connector test`

(expert) Test a connector live: one cheap read-only call through its tool, with a short timeout.

**Usage**:

```console
$ hz system connector test [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: The connector, as `hz system connector list` names it, e.g. `github`.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system credential`

(expert) Store and check the credentials modules need, in the OS keychain.

**Usage**:

```console
$ hz system credential [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `list`: (expert) List the credentials modules...
* `remove`: (expert) Remove a credential&#x27;s value from...
* `set`: (expert) Store a credential, read from...

#### `hz system credential list`

(expert) List the credentials modules declare and whether each is stored, never their values.

**Usage**:

```console
$ hz system credential list [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system credential remove`

(expert) Remove a credential&#x27;s value from the keychain.

**Usage**:

```console
$ hz system credential remove [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: Name of the credential, as `hz system credential list` shows it.  [required]

**Options**:

* `--service <str>`: Service it is kept under; needed only when several services declare the name.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system credential set`

(expert) Store a credential, read from standard input or a hidden prompt, never from the command line.

**Usage**:

```console
$ hz system credential set [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: Name of the credential, as `hz system credential list` shows it.  [required]

**Options**:

* `--service <str>`: Service it is kept under; needed only when several services declare the name.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system daemon`

(expert) Run modules&#x27; jobs in the background, supervised by launchd or systemd.

**Usage**:

```console
$ hz system daemon [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `allow-background`: (expert) Open System Settings where you...
* `install`: (expert) Install and load the background...
* `jobs`: (expert) List every job with its schedule,...
* `logs`: (expert) Show the latest lines of the...
* `pause`: (expert) Pause the daemon: no job starts...
* `restart`: (expert) Restart the daemon so it runs...
* `resume`: (expert) Resume a paused daemon.
* `resume-job`: (expert) Let a job the background service...
* `run-job`: (expert) Run one job once and write its...
* `serve`: (expert) Run the resident background...
* `status`: (expert) Check-ins need a resumed daemon...
* `tick`: (expert) Run the jobs that are due and...
* `uninstall`: (expert) Unload and remove the daemon&#x27;s...

#### `hz system daemon allow-background`

(expert) Open System Settings where you allow Heinzel in the background.

**Usage**:

```console
$ hz system daemon allow-background [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system daemon install`

(expert) Install and load the background service for scheduled Heinzels; the notifier is a separate choice.

**Usage**:

```console
$ hz system daemon install [OPTIONS]
```

**Options**:

* `--interval <str>`: Minutes between ticks, dividing an hour: 1m … 30m, or 1h.  [default: 5m]
* `--dry-run / --no-dry-run`: Only show the unit that would be written.  [default: no-dry-run]
* `--notifier / --no-notifier`: Also install the native notifier; otherwise choose it separately.  [default: no-notifier]
* `--mode <resident|tick>`: resident: one background process runs every task when due; tick: a timer every --interval. By default the `mode` setting, resident unless changed.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system daemon jobs`

(expert) List every job with its schedule, next slot and last run, or why it is quarantined.

**Usage**:

```console
$ hz system daemon jobs [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system daemon logs`

(expert) Show the latest lines of the daemon&#x27;s log.

**Usage**:

```console
$ hz system daemon logs [OPTIONS]
```

**Options**:

* `--lines <int>`: How many of the latest lines to show.  [default: 50]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system daemon pause`

(expert) Pause the daemon: no job starts and no meeting reminder comes until resumed.

**Usage**:

```console
$ hz system daemon pause [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system daemon restart`

(expert) Restart the daemon so it runs with the installed hz.

**Usage**:

```console
$ hz system daemon restart [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system daemon resume`

(expert) Resume a paused daemon.

**Usage**:

```console
$ hz system daemon resume [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system daemon resume-job`

(expert) Let a job the background service stopped after repeated failures run again.

**Usage**:

```console
$ hz system daemon resume-job [OPTIONS] {job}
```

**Arguments**:

* `job <str>`: The job, as `&lt;module&gt;:&lt;job&gt;` from `hz system daemon jobs`.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system daemon run-job`

(expert) Run one job once and write its receipt; what the background service starts for each run.

**Usage**:

```console
$ hz system daemon run-job [OPTIONS] {job}
```

**Arguments**:

* `job <str>`: The job, as `&lt;module&gt;:&lt;job&gt;` from `hz system daemon jobs`.  [required]

**Options**:

* `--slot <str>`: The schedule slot this run covers, as ISO 8601; none for a resident job.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system daemon serve`

(expert) Run the resident background service: start each due task as its own process until stopped.

**Usage**:

```console
$ hz system daemon serve [OPTIONS]
```

**Options**:

* `--foreground / --no-foreground`: Run the background service in this terminal instead of under launchd or systemd.  [default: no-foreground]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system daemon status`

(expert) Check-ins need a resumed daemon with 5m ticks and a matching service version.

**Usage**:

```console
$ hz system daemon status [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system daemon tick`

(expert) Run the jobs that are due and write a receipt for each; exits with 1 if any job failed.

**Usage**:

```console
$ hz system daemon tick [OPTIONS]
```

**Options**:

* `--dry-run / --no-dry-run`: Only show which jobs are due; run nothing.  [default: no-dry-run]
* `--job <str>`: Run this job now, as `&lt;module&gt;:&lt;job&gt;` from `hz system daemon jobs`.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system daemon uninstall`

(expert) Unload and remove the daemon&#x27;s unit; receipts and logs stay.

**Usage**:

```console
$ hz system daemon uninstall [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system doctor`

Check that Heinzelmännchen and its modules are healthy.

**Usage**:

```console
$ hz system doctor [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

**Commands**:

* `activity`: (expert) Show where the long-lived hz...
* `fix`: Repair the installation, the daemon and...
* `heal`: (expert) Check the background services and...

#### `hz system doctor activity`

(expert) Show where the long-lived hz processes spend their CPU time, by connector, job, area and head.

**Usage**:

```console
$ hz system doctor activity [OPTIONS]
```

**Options**:

* `--window <int>`: How far back to look, in seconds: 60, 300 or 3600.  [default: 300]
* `--pid <int>`: Show only the hz process with this process id.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system doctor fix`

Repair the installation, the daemon and the web service; in a terminal it guides you step by step.

**Usage**:

```console
$ hz system doctor fix [OPTIONS]
```

**Options**:

* `--dry-run / --no-dry-run`: Only say what is wrong and what each fix would do.  [default: no-dry-run]
* `--yes / --no-yes`: Don&#x27;t ask: apply only the automatic fixes, which remove doubt and never change software.  [default: no-yes]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system doctor heal`

(expert) Check the background services and repair what hz may repair by itself, rate limited.

**Usage**:

```console
$ hz system doctor heal [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system expert`

Expert mode: list every command, or just the everyday ones.

**Usage**:

```console
$ hz system expert [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

**Commands**:

* `off`: Turn expert mode off: help, completion and...
* `on`: Turn expert mode on: help, completion and...

#### `hz system expert off`

Turn expert mode off: help, completion and the web app list the everyday commands.

**Usage**:

```console
$ hz system expert off [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system expert on`

Turn expert mode on: help, completion and the web app list every command.

**Usage**:

```console
$ hz system expert on [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system info`

(expert) Show versions, interpreter, settings, modules and what modules report.

**Usage**:

```console
$ hz system info [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system keep`

Keep a plugin from git at its installed version in every update, or undo that with `--undo`.

**Usage**:

```console
$ hz system keep [OPTIONS] [plugin]
```

**Arguments**:

* `plugin <str>`: The plugin from git to keep as installed; without it, lists the kept ones.

**Options**:

* `--undo / --no-undo`: Let the plugin update again.  [default: no-undo]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system layer`

(expert) Show the layer plugins installed and the stack you are in, general to specific.

**Usage**:

```console
$ hz system layer [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `list`: (expert) List the installed layer plugins:...
* `show`: (expert) Show your stack: company, org and...

#### `hz system layer list`

(expert) List the installed layer plugins: where each sits, what it brings and what is wrong with the tree.

**Usage**:

```console
$ hz system layer list [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system layer show`

(expert) Show your stack: company, org and site, team; what the layers bring and the settings they recommend.

**Usage**:

```console
$ hz system layer show [OPTIONS]
```

**Options**:

* `--layer <str>`: Show this layer&#x27;s stack instead of yours, e.g. acme-payments-checkout.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system modules`

(expert) List every module and the lets it advertises.

**Usage**:

```console
$ hz system modules [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system notify`

(expert) Pop up what deserves your attention: in the web app while it is open, else natively.

**Usage**:

```console
$ hz system notify [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `ack`: (expert) Mark notices as shown, so the...
* `chat`: (expert) Show whether notices and...
* `clean`: (expert) End leftover Heinzel Notifier...
* `install`: (expert) Install the native notifier...
* `list`: (expert) Show the latest notices, whether...
* `push`: (expert) Show whether notices are also...
* `push-allow`: (expert) Let a removed device register for...
* `push-unregister`: (expert) Remove a device: forget it here...
* `resolve`: (expert) Resolve shown notices whose...
* `settings`: (expert) Open a window on this computer:...
* `test`: (expert) Record a test notice, report each...

#### `hz system notify ack`

(expert) Mark notices as shown, so the daemon doesn&#x27;t pop them up again.

**Usage**:

```console
$ hz system notify ack [OPTIONS] {ids}
```

**Arguments**:

* `ids <str>`: Ids of the notices that were shown, from `list`, separated by commas.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system notify chat`

(expert) Show whether notices and questions also reach you in chat, and through which connector.

**Usage**:

```console
$ hz system notify chat [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system notify clean`

(expert) End leftover Heinzel Notifier processes and make macOS forget its stray copies.

**Usage**:

```console
$ hz system notify clean [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system notify install`

(expert) Install the native notifier (Heinzel Notifier on macOS) and pop up a test notification now.

**Usage**:

```console
$ hz system notify install [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system notify list`

(expert) Show the latest notices, whether each popped up and who showed it, and how they reach you.

**Usage**:

```console
$ hz system notify list [OPTIONS]
```

**Options**:

* `--limit <int>`: How many of the latest notices to show.  [default: 50]
* `--before <str>`: Only notices older than this id, for the next page.
* `--resolved / --no-resolved`: Include notices that resolved by themselves and disappeared, for their history.  [default: no-resolved]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system notify push`

(expert) Show whether notices are also pushed to your Apple devices, which kinds, and to which devices.

**Usage**:

```console
$ hz system notify push [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system notify push-allow`

(expert) Let a removed device register for pushes again.

**Usage**:

```console
$ hz system notify push-allow [OPTIONS] {device}
```

**Arguments**:

* `device <str>`: The removed device&#x27;s id, from `push`.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system notify push-unregister`

(expert) Remove a device: forget it here and at the relay, and refuse it until `push-allow`.

**Usage**:

```console
$ hz system notify push-unregister [OPTIONS] {device}
```

**Arguments**:

* `device <str>`: The device&#x27;s id, from `push`.  [required]

**Options**:

* `--own / --no-own`: The device switched itself off: forget it without refusing its id later.  [default: no-own]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system notify resolve`

(expert) Resolve shown notices whose condition holds, such as &quot;hz X is available&quot; once X is installed.

**Usage**:

```console
$ hz system notify resolve [OPTIONS]
```

**Options**:

* `--apply / --no-apply`: Resolve the notices whose condition holds; without it only report how many.  [default: no-apply]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system notify settings`

(expert) Open a window on this computer: the system&#x27;s notification settings, to allow hz&#x27;s pop-ups there.

**Usage**:

```console
$ hz system notify settings [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system notify test`

(expert) Record a test notice, report each way it can reach you, and exit 1 if nothing pops it up.

**Usage**:

```console
$ hz system notify test [OPTIONS]
```

**Options**:

* `--native / --no-native`: Pop it up through the native notifier now too, as the web app&#x27;s test button does.  [default: no-native]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system place`

Where you are and where this workspace runs, for the weather, the time and your Heinzels.

**Usage**:

```console
$ hz system place [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `change-named`: Call a place you named something else, or...
* `forget`: Forget the place of a device, or of the...
* `forget-named`: Forget a place you named.
* `look-up`: Find the town set by hand, online when...
* `name-here`: Name the place where you are now; one that...
* `named`: List the places you named, whether you are...
* `restore-named`: Undo: bring a place back that you forgot,...
* `show`: Show where you are and where this...
* `switch`: Change whether hz knows where a device is,...
* `tell-others`: Change whether other programs, such as an...
* `town`: (expert) Tell the town and the time zone...

#### `hz system place change-named`

Call a place you named something else, or change how near counts as being there.

**Usage**:

```console
$ hz system place change-named [OPTIONS] {place}
```

**Arguments**:

* `place <str>`: The place, by its name or its id.  [required]

**Options**:

* `--name <str>`: What you call it from now on.
* `--km <float>`: How near counts as being there, 0.2 to 100 kilometres.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system place forget`

Forget the place of a device, or of the workspace, at once.

**Usage**:

```console
$ hz system place forget [OPTIONS]
```

**Options**:

* `--device <str>`: Which device, or `workspace` for this Mac; this device when left out.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system place forget-named`

Forget a place you named.

**Usage**:

```console
$ hz system place forget-named [OPTIONS] {place}
```

**Arguments**:

* `place <str>`: The place, by its name or its id.  [required]

**Options**:

* `--sure / --no-sure`: Also when tasks need it; that part is then not known.  [default: no-sure]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system place look-up`

Find the town set by hand, online when hz&#x27;s own list doesn&#x27;t have it; takes 5 seconds at most.

**Usage**:

```console
$ hz system place look-up [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system place name-here`

Name the place where you are now; one that has this name already moves here.

**Usage**:

```console
$ hz system place name-here [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: What you call it: home, work or any other.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system place named`

List the places you named, whether you are there, and which device tells it.

**Usage**:

```console
$ hz system place named [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system place restore-named`

Undo: bring a place back that you forgot, within a day.

**Usage**:

```console
$ hz system place restore-named [OPTIONS] {place} {name} {km} {point}
```

**Arguments**:

* `place <str>`: The id it had in the list.  [required]
* `name <str>`: What it was called.  [required]
* `km <float>`: How near counted as being there, in kilometres.  [required]
* `point <str>`: Which point it was, by its id in the list.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system place show`

Show where you are and where this workspace runs, with the clock of each.

**Usage**:

```console
$ hz system place show [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system place switch`

Change whether hz knows where a device is, and whether your jobs and alerts use it.

**Usage**:

```console
$ hz system place switch [OPTIONS]
```

**Options**:

* `--know / --no-know`: Whether hz may know where the device is; off forgets it.
* `--jobs / --no-jobs`: Whether jobs and alerts use its place.
* `--device <str>`: Which device, as `show` lists it; this one when left out.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system place tell-others`

Change whether other programs, such as an agent over MCP, may hear the workspace&#x27;s town.

**Usage**:

```console
$ hz system place tell-others [OPTIONS] {tell}
```

**Arguments**:

* `tell <bool>`: Whether other programs may hear the workspace&#x27;s town.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system place town`

(expert) Tell the town and the time zone this workspace runs in; never where its person is.

**Usage**:

```console
$ hz system place town [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system plugin`

(expert) Find, add, remove, enable, disable, list and scaffold plugins.

**Usage**:

```console
$ hz system plugin [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `add`: (expert) Show what a plugin would install,...
* `add-extra`: (expert) Add an optional client of hz...
* `bind`: (expert) Write the connector bindings...
* `checklist`: (expert) List each connector a playbook...
* `develop`: (expert) Add the plugin in a directory on...
* `disable`: (expert) Switch a plugin off without...
* `docs`: (expert) Document installed plugins: what...
* `enable`: (expert) Switch a disabled plugin on again.
* `history`: (expert) List plugin changes made on this...
* `list`: (expert) List installed plugins, enabled...
* `look`: (expert) Ask the updater to look for new...
* `new`: (expert) Scaffold a plugin repository from...
* `operation`: (expert) Read the status and result of a...
* `pending`: (expert) List plugins changed on this...
* `refresh`: (expert) Update a plugin from its local...
* `remove`: (expert) Remove a plugin; one that is...
* `repair`: (expert) Install every plugin an installed...
* `restore`: (expert) Add back the recorded plugins the...
* `sdk`: (expert) Export the versioned plugin view...
* `search`: (expert) Find plugins to install:...
* `setup`: (expert) Set up a module&#x27;s playbook...
* `showcase`: (expert) Preview an owning public plugin&#x27;s...
* `unbind`: (expert) Undo the connector bindings setup...
* `unpin`: (expert) Remove an exact index version pin...

#### `hz system plugin add`

(expert) Show what a plugin would install, then add it with `--confirm`; adding it again replaces it.

**Usage**:

```console
$ hz system plugin add [OPTIONS] {spec}
```

**Arguments**:

* `spec <str>`: A first-party plugin by name (`github`, `acme`), a PyPI package named heinzel-&lt;name&gt; (`heinzel-crm==1.2.0`), or a git repository over https (`git+https://github.com/acme-example/heinzel-crm@v1.0.0`), or a git repository on this machine: an absolute path or `~/...` (`~/Code/heinzel-crm`), or `git+file:///abs/path@v1.0.0#subdirectory=dir`; it installs the commit of the ref (else HEAD), not editable, and moving to a newer commit means adding it again (pull first: only what is committed is installed). A plain path works when the repository holds one plugin; from one that holds several, pick with `&quot;heinzel-&lt;name&gt; @ git+file:///abs/path&quot;` or `&quot;git+file:///abs/path#subdirectory=plugins/heinzel-&lt;name&gt;&quot;`. Private GitHub repositories use your gh login. If the repository&#x27;s distribution name cannot be resolved, provide its actual name in a named requirement, such as `heinzel-example @ git+https://example.com/repository`. Pass `requirement` from an earlier answer to install exactly what it showed.  [required]

**Options**:

* `--confirm / --no-confirm`: Install it. Without it, nothing is installed: the answer shows the source, version and publisher to confirm first, because a plugin runs with your rights.  [default: no-confirm]
* `--operation-id <str>`: Opaque receipt returned by a preview; confirms that exact candidate only once.
* `--with-recommended / --no-with-recommended`: Also install the plugins it recommends (its connectors). Off: they are only offered. Decided by the preview: a receipt installs what its preview showed.  [default: with-recommended]
* `--bind / --no-bind`: After installing, set the connector bindings its playbooks recommend; a binding you set is always kept, and `hz system plugin unbind &lt;module&gt;` undoes them.  [default: bind]
* `--restart / --no-restart`: The CLI only: after a confirmed install that needs it, restart hz ui so the plugin is loaded; `--no-restart` leaves it. Unset, a terminal asks. The app has a Restart now button.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin add-extra`

(expert) Add an optional client of hz itself, such as OpenAI&#x27;s for the ChatGPT plan; a restart loads it.

**Usage**:

```console
$ hz system plugin add-extra [OPTIONS] {extra}
```

**Arguments**:

* `extra <openai|anthropic>`: The optional client of hz itself: `openai` (Model API, ChatGPT plan) or `anthropic`.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin bind`

(expert) Write the connector bindings installed playbooks recommend; a binding you set is always kept.

**Usage**:

```console
$ hz system plugin bind [OPTIONS]
```

**Options**:

* `--plugin <list[str]>`: Only the playbooks of this plugin distribution; repeat for each. Every plugin&#x27;s if omitted.
* `--module <str>`: Only this module&#x27;s playbook.
* `--operation-id <str>`: The plugin operation that installed it, remembered with each binding.
* `--once / --no-once`: Consider each playbook once per version of its plugin, as an automatic repair does.  [default: no-once]
* `--decline / --no-decline`: Write nothing; remember the playbooks as considered, so a repair leaves them.  [default: no-decline]
* `--dry-run / --no-dry-run`: Say what it would write; write nothing.  [default: no-dry-run]
* `--automatic / --no-automatic`: As an install or a repair asks: only company, org, site or team plugins bind, and never a binding you undid.  [default: no-automatic]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin checklist`

(expert) List each connector a playbook needs, how it stands and the one next step, mostly your sign-ins.

**Usage**:

```console
$ hz system plugin checklist [OPTIONS]
```

**Options**:

* `--module <str>`: The module whose playbook it is; every installed playbook&#x27;s if omitted.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin develop`

(expert) Add the plugin in a directory on this machine, to try a plugin you are writing.

**Usage**:

```console
$ hz system plugin develop [OPTIONS] {path}
```

**Arguments**:

* `path <path>`: The plugin&#x27;s checkout, e.g. `.` in a repository scaffolded by `new`.  [required]

**Options**:

* `--restart / --no-restart`: The CLI only: after a confirmed install that needs it, restart hz ui so the plugin is loaded; `--no-restart` leaves it. Unset, a terminal asks. The app has a Restart now button.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin disable`

(expert) Switch a plugin off without removing it, in ` disabled_modules` of your user file.

**Usage**:

```console
$ hz system plugin disable [OPTIONS] {distribution}
```

**Arguments**:

* `distribution <str>`: Distribution name, as `hz system plugin list` shows it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin docs`

(expert) Document installed plugins: what each brings, as a model and as Markdown pages.

**Usage**:

```console
$ hz system plugin docs [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `build`: (expert) Write a Markdown page per...
* `show`: (expert) Show what each installed plugin...

##### `hz system plugin docs build`

(expert) Write a Markdown page per installed plugin, with theme swatches and its recordings when they exist.

**Usage**:

```console
$ hz system plugin docs build [OPTIONS]
```

**Options**:

* `--directory <path>`: Where the pages go: one `&lt;distribution&gt;/index.md` each, with an `assets/` beside it.  [default: docs/plugins]
* `--plugin <str>`: One plugin, by its short name (`clock`) or distribution (`heinzel-clock`); every one if absent.
* `--scenes <path>`: The `docs/scenes.toml` declaring what to record for the plugin (ADR 0082); when the default doesn&#x27;t exist, a CLI scene is derived from the operations.  [default: docs/scenes.toml]
* `--builtin / --no-builtin`: Include Heinzelmännchen&#x27;s own modules as the page `heinzel`.  [default: no-builtin]
* `--index / --no-index`: Also write `README.md`, a gallery of the pages built.  [default: index]
* `--check / --no-check`: Write nothing; report the pages that differ from what would be written, for CI.  [default: no-check]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

##### `hz system plugin docs show`

(expert) Show what each installed plugin brings; `--json` is the full model its page is built from.

**Usage**:

```console
$ hz system plugin docs show [OPTIONS]
```

**Options**:

* `--plugin <str>`: One plugin, by its short name (`clock`) or distribution (`heinzel-clock`); every one if absent.
* `--scenes <path>`: The `docs/scenes.toml` declaring what to record for the plugin (ADR 0082); when the default doesn&#x27;t exist, a CLI scene is derived from the operations.  [default: docs/scenes.toml]
* `--builtin / --no-builtin`: Include Heinzelmännchen&#x27;s own modules as the page `heinzel`.  [default: no-builtin]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin enable`

(expert) Switch a disabled plugin on again.

**Usage**:

```console
$ hz system plugin enable [OPTIONS] {distribution}
```

**Arguments**:

* `distribution <str>`: Distribution name, as `hz system plugin list` shows it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin history`

(expert) List plugin changes made on this machine, oldest first: what was installed, from where, by whom.

**Usage**:

```console
$ hz system plugin history [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin list`

(expert) List installed plugins, enabled or not, with their source and the modules and adapters they bring.

**Usage**:

```console
$ hz system plugin list [OPTIONS]
```

**Options**:

* `--fresh / --no-fresh`: Read the installed environment in a fresh interpreter, without reloading this server.  [default: no-fresh]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin look`

(expert) Ask the updater to look for new plugin releases now, and say what it found; this installs nothing.

**Usage**:

```console
$ hz system plugin look [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin new`

(expert) Scaffold a plugin repository from the Heinzelmännchen template, asking for answers not given.

**Usage**:

```console
$ hz system plugin new [OPTIONS] {destination}
```

**Arguments**:

* `destination <path>`: Directory for the new plugin repository.  [required]

**Options**:

* `--data <list[str]>`: Answer a template question as key=value, e.g. plugin_name=crm; repeat for each.
* `--template <str>`: Copier template: a git URL, gh:owner/repo or a local path.  [default: gh:helmut-hoffer-von-ankershoffen/heinzel]
* `--ref <str>`: Template version; defaults to this Heinzelmännchen&#x27;s release tag.
* `--defaults / --no-defaults`: Use template defaults without interactive questions.  [default: no-defaults]
* `--layout <standalone|collection>`: A standalone repository, or only owning files inside a plugin collection.  [default: standalone]
* `--preset <minimal|contributions>`: One operation and test, or the complete UI and notification example.  [default: minimal]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin operation`

(expert) Read the status and result of a plugin add without repeating it.

**Usage**:

```console
$ hz system plugin operation [OPTIONS] {operation_id}
```

**Arguments**:

* `operation_id <str>`: Receipt id from a plugin preview.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin pending`

(expert) List plugins changed on this machine since this server started: what a restart would load.

**Usage**:

```console
$ hz system plugin pending [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin refresh`

(expert) Update a plugin from its local checkout or folder; automatic updates never do.

**Usage**:

```console
$ hz system plugin refresh [OPTIONS] {distribution}
```

**Arguments**:

* `distribution <str>`: Distribution name, as `hz system plugin list` shows it.  [required]

**Options**:

* `--preview / --no-preview`: Only say whether the update would work; change nothing.  [default: no-preview]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin remove`

(expert) Remove a plugin; one that is recorded but not installed is only forgotten.

**Usage**:

```console
$ hz system plugin remove [OPTIONS] {distribution}
```

**Arguments**:

* `distribution <str>`: Distribution name, as `hz system plugin list` shows it.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin repair`

(expert) Install every plugin an installed plugin requires that is missing or too old, from the same catalog.

**Usage**:

```console
$ hz system plugin repair [OPTIONS]
```

**Options**:

* `--automatic / --no-automatic`: As the automatic updater asks: try each missing plugin once per version of the plugin that requires it, so a failure isn&#x27;t retried every half hour.  [default: no-automatic]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin restore`

(expert) Add back the recorded plugins the environment lacks, as after a rebuilt tool environment.

**Usage**:

```console
$ hz system plugin restore [OPTIONS]
```

**Options**:

* `--confirm / --no-confirm`: Add them back. Without it, only show which recorded plugins are missing.  [default: no-confirm]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin sdk`

(expert) Export the versioned plugin view SDK from this installation, without a core checkout.

**Usage**:

```console
$ hz system plugin sdk [OPTIONS] {destination}
```

**Arguments**:

* `destination <path>`: New directory for the installed view SDK and TypeScript definitions.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin search`

(expert) Find plugins to install: first-party ones, and community ones by querying the GitHub API.

**Usage**:

```console
$ hz system plugin search [OPTIONS] [text]
```

**Arguments**:

* `text <str>`: Words that name or describe the plugin, e.g. `calendar`; sent to GitHub&#x27;s search. All plugins if omitted.

**Options**:

* `--refresh / --no-refresh`: Ask GitHub again instead of using the answer kept for the last minute.  [default: no-refresh]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin setup`

(expert) Set up a module&#x27;s playbook without questions: its connectors, its settings, then the checklist.

**Usage**:

```console
$ hz system plugin setup [OPTIONS] {module}
```

**Arguments**:

* `module <str>`: The module whose playbook to set up, e.g. `acme`.  [required]

**Options**:

* `--answer <list[str]>`: A playbook setting to accept, as `key=value` (the value as JSON, else text), e.g. `acme.region=lisbon`; repeat for each.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin showcase`

(expert) Preview an owning public plugin&#x27;s UI and CLI screenshots without installing it.

**Usage**:

```console
$ hz system plugin showcase [OPTIONS] {spec}
```

**Arguments**:

* `spec <str>`: The selected catalog plugin&#x27;s install specification.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin unbind`

(expert) Undo the connector bindings setup wrote for a module; one you changed since stays as you set it.

**Usage**:

```console
$ hz system plugin unbind [OPTIONS] {by}
```

**Arguments**:

* `by <str>`: The module whose recommended bindings to remove, e.g. `acme`.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system plugin unpin`

(expert) Remove an exact index version pin while keeping the installed plugin.

**Usage**:

```console
$ hz system plugin unpin [OPTIONS] {distribution}
```

**Arguments**:

* `distribution <str>`: Distribution name, as `hz system plugin list` shows it.  [required]

**Options**:

* `--confirm <str>`: Confirm the exact installation generation and version shown by the unpin preview.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system prerequisite`

(expert) Inspect and prepare the external tools modules need.

**Usage**:

```console
$ hz system prerequisite [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `check`: (expert) Check locally whether the...
* `install`: (expert) Install missing tools with...
* `list`: (expert) List the external tools modules...

#### `hz system prerequisite check`

(expert) Check locally whether the declared tools are usable, without installing anything or signing in.

**Usage**:

```console
$ hz system prerequisite check [OPTIONS]
```

**Options**:

* `--owner <str>`: Qualified module that declares the tool; every enabled module if left out.
* `--context <install|setup|feature>`: `install`: the standard app; `setup`: also what setup needs; `feature`: also named features.  [default: setup]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system prerequisite install`

(expert) Install missing tools with Homebrew on macOS, or show what to do by hand; nothing is signed in.

**Usage**:

```console
$ hz system prerequisite install [OPTIONS]
```

**Options**:

* `--owner <str>`: Qualified module that declares the tool; every enabled module if left out.
* `--context <install|setup|feature>`: `install`: the standard app; `setup`: also what setup needs; `feature`: also named features.  [default: setup]
* `--confirm / --no-confirm`: Agree to install the missing tools that Homebrew can install.  [default: no-confirm]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system prerequisite list`

(expert) List the external tools modules declare and how each is installed, without checking this machine.

**Usage**:

```console
$ hz system prerequisite list [OPTIONS]
```

**Options**:

* `--owner <str>`: Qualified module that declares the tool; every enabled module if left out.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system release`

(expert) Ask where Heinzelmännchen was installed from for its latest release, and whether to update.

**Usage**:

```console
$ hz system release [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system runner`

Run bounded agent sessions with Claude Code or a configured command.

**Usage**:

```console
$ hz system runner [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `ask`: (expert) Ask the bound agent runner,...

#### `hz system runner ask`

(expert) Ask the bound agent runner, read-only and within a cost cap; this may cost money.

**Usage**:

```console
$ hz system runner ask [OPTIONS] {prompt}
```

**Arguments**:

* `prompt <str>`: What to ask: a question, or the conversation so far ending with one; nothing is kept between calls.  [required]

**Options**:

* `--budget-usd <float>`: Most this answer may cost in US dollars, at most the setting system.runner.ask_max_usd.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system serve`

(expert) Serve every operation to coding agents (MCP) or over HTTP (REST), or run the daemon in the foreground.

**Usage**:

```console
$ hz system serve [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `api`: (expert) Serve every operation as a REST...
* `daemon`: (expert) Run the daemon&#x27;s tick in the...
* `mcp`: (expert) Serve every operation as an MCP...
* `mcp-check`: (expert) Authenticate and initialize a...
* `mcp-check-project`: (expert) Say whether a harness&#x27;s MCP...
* `mcp-install`: (expert) Add hz&#x27;s stdio server to a...
* `mcp-install-project`: (expert) Create a new project MCP config;...
* `mcp-owned-check`: (expert) Ask the Heinzel app whether its...
* `mcp-owned-start`: (expert) Ask the Heinzel app to start its...
* `mcp-owned-stop`: (expert) Ask the Heinzel app to stop its...
* `mcp-start`: (expert) Serve MCP to other agents at /mcp...
* `mcp-status`: (expert) Say whether MCP is on, where it...
* `mcp-stop`: (expert) Stop serving MCP at /mcp; open...
* `mcp-token`: Make, list and revoke the tokens agents...
* `mcp-uninstall-project`: (expert) Remove a harness&#x27;s MCP config...

#### `hz system serve api`

(expert) Serve every operation as a REST endpoint on this computer; OpenAPI docs at /docs.

**Usage**:

```console
$ hz system serve api [OPTIONS]
```

**Options**:

* `--host <str>`: Interface to listen on.  [default: 127.0.0.1]
* `--port <int>`: Port to listen on.  [default: 8000]
* `--private`: Require a server-scoped bearer for private operations.
* `--credential-file <path>`: New owner-only file for the private API credential; never put the token in arguments.
* `--help`: Show this message and exit.

#### `hz system serve daemon`

(expert) Run the daemon&#x27;s tick in the foreground every interval, printing each result as a JSON line.

**Usage**:

```console
$ hz system serve daemon [OPTIONS]
```

**Options**:

* `--interval DURATION`: Time between ticks, e.g. 30s, 5m or 1h.  [default: 5m]
* `--help`: Show this message and exit.

#### `hz system serve mcp`

(expert) Serve every operation as an MCP tool, e.g. `claude mcp add hz -- hz system serve mcp`.

**Usage**:

```console
$ hz system serve mcp [OPTIONS]
```

**Options**:

* `--transport <stdio|streamable-http>`: stdio for agents that start hz; streamable-http to share, with a token per agent.  [default: stdio]
* `--host <str>`: Interface for streamable-http; loopback unless --expose.  [default: 127.0.0.1]
* `--port <int>`: Port for streamable-http.  [default: 8765]
* `--expose`: Allow a --host other devices reach, with --allowed-host; Tailscale Serve needs neither.
* `--allowed-host <list[str]>`: Also accept this Host: a Tailscale Serve name (port 443 implied), or name-or-ip:PORT or name-or-ip:* with --expose; repeatable.
* `--chat SESSION`: Serve the tools of this chat session: reads run, everything else waits for your confirmation in the chat. Started by `hz chat` for its agent, over stdio only.
* `--project <path>`: Read the configuration as if started in this directory (its hz.toml), as the chat does.
* `--chat-tools <everyday|all|personal-check-in>`: With --chat: the everyday operations as tools (cheaper messages), or all of them.  [default: everyday]
* `--crew`: Only the tools to find Heinzels and give them tasks, over stdio; hz must run here.
* `--as <str>`: With --crew: what the agent is called, e.g. `Claude on the Pro`.  [default: An agent]
* `--help`: Show this message and exit.

#### `hz system serve mcp-check`

(expert) Authenticate and initialize a loopback MCP endpoint; this does not prove worker ownership.

Input waits for a line or EOF; the network check then has a ten-second limit.

**Usage**:

```console
$ hz system serve mcp-check [OPTIONS]
```

**Options**:

* `--url <str>`: Loopback HTTP MCP endpoint, including /mcp.  [required]
* `--token-stdin`: Read the bearer from standard input; the network timeout starts after input arrives.
* `--help`: Show this message and exit.

#### `hz system serve mcp-check-project`

(expert) Say whether a harness&#x27;s MCP config has hz: missing, matching or conflicting; reads only.

Matching means this hz and the fixed stdio command. The file&#x27;s contents are never printed.

**Usage**:

```console
$ hz system serve mcp-check-project [OPTIONS]
```

**Options**:

* `--client <claude|codex|cursor>`: Client whose configuration to look at.  [required]
* `--scope <user|project>`: Your own configuration (user) or one project&#x27;s (needs --project).  [default: user]
* `--project <path>`: Project directory other than home, with --scope project.
* `--help`: Show this message and exit.

#### `hz system serve mcp-install`

(expert) Add hz&#x27;s stdio server to a harness&#x27;s MCP config: shows the change, writes only once confirmed.

Without --confirm it prints the file, the change and the digest, and writes nothing. With it, hz backs the file
up, adds its `heinzel` server and keeps everything else; it refuses a file that changed since, or one that
already has another `heinzel` server. Removal (`mcp-uninstall-project`) takes only the entry hz wrote.

**Usage**:

```console
$ hz system serve mcp-install [OPTIONS]
```

**Options**:

* `--client <claude|codex|cursor>`: Client to install hz into.  [required]
* `--scope <user|project>`: Your own configuration (user) or a new project file (needs --project).  [default: user]
* `--project <path>`: Project directory other than home, with --scope project.
* `--confirm <str>`: The digest the change was shown with; without it the change is only shown.
* `--help`: Show this message and exit.

#### `hz system serve mcp-install-project`

(expert) Create a new project MCP config; existing configs are never replaced.

The client may require project trust or approval. Connection readiness is not verified.

**Usage**:

```console
$ hz system serve mcp-install-project [OPTIONS]
```

**Options**:

* `--client <claude|codex|cursor>`: Client whose project configuration to create.  [required]
* `--project <path>`: Existing project directory other than home; no global configuration is changed.  [required]
* `--help`: Show this message and exit.

#### `hz system serve mcp-owned-check`

(expert) Ask the Heinzel app whether its MCP server answers an authenticated initialize.

**Usage**:

```console
$ hz system serve mcp-owned-check [OPTIONS]
```

**Options**:

* `--json`: Print JSON.
* `--help`: Show this message and exit.

#### `hz system serve mcp-owned-start`

(expert) Ask the Heinzel app to start its own MCP server: a fresh profile and read token each time.

The app chooses which hz runs; nothing here can change that.

**Usage**:

```console
$ hz system serve mcp-owned-start [OPTIONS]
```

**Options**:

* `-y, --yes`: Don&#x27;t ask; for scripts.
* `--json`: Print JSON.
* `--help`: Show this message and exit.

#### `hz system serve mcp-owned-stop`

(expert) Ask the Heinzel app to stop its MCP server; processes the server started are not checked.

**Usage**:

```console
$ hz system serve mcp-owned-stop [OPTIONS]
```

**Options**:

* `-y, --yes`: Don&#x27;t ask; for scripts.
* `--json`: Print JSON.
* `--help`: Show this message and exit.

#### `hz system serve mcp-start`

(expert) Serve MCP to other agents at /mcp on the web app&#x27;s address; the running web app follows at once.

It sets ` mcp_http`, the switch Settings, MCP shows too. Nothing else has to run beyond `hz ui serve`.

**Usage**:

```console
$ hz system serve mcp-start [OPTIONS]
```

**Options**:

* `--json`: Print JSON.
* `--help`: Show this message and exit.

#### `hz system serve mcp-status`

(expert) Say whether MCP is on, where it is served and whether the web app answers it.

**Usage**:

```console
$ hz system serve mcp-status [OPTIONS]
```

**Options**:

* `--json`: Print JSON.
* `--help`: Show this message and exit.

#### `hz system serve mcp-stop`

(expert) Stop serving MCP at /mcp; open agent sessions end, the tokens stay.

**Usage**:

```console
$ hz system serve mcp-stop [OPTIONS]
```

**Options**:

* `--json`: Print JSON.
* `--help`: Show this message and exit.

#### `hz system serve mcp-token`

Make, list and revoke the tokens agents send to `hz system serve mcp --transport streamable-http`.

**Usage**:

```console
$ hz system serve mcp-token [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `create`: Make a token for one agent and print it...
* `list`: List the tokens: id, actor, scope, expiry...
* `revoke`: Revoke a token (or `all`); the agent&#x27;s...

##### `hz system serve mcp-token create`

Make a token for one agent and print it once; only its SHA-256 is kept.

**Usage**:

```console
$ hz system serve mcp-token create [OPTIONS]
```

**Options**:

* `--actor <str>`: Which agent it is for, e.g. codex-desktop; logged with each call.  [required]
* `--scope <read|write>`: read: read-only tools only; write: every tool the head serves.  [default: read]
* `--expires DURATION`: How long it works, e.g. 30d.  [default: 90d]
* `--json`: Print JSON.
* `--help`: Show this message and exit.

##### `hz system serve mcp-token list`

List the tokens: id, actor, scope, expiry and last use; never the tokens themselves.

**Usage**:

```console
$ hz system serve mcp-token list [OPTIONS]
```

**Options**:

* `--json`: Print JSON.
* `--help`: Show this message and exit.

##### `hz system serve mcp-token revoke`

Revoke a token (or `all`); the agent&#x27;s next request is refused.

**Usage**:

```console
$ hz system serve mcp-token revoke [OPTIONS] {which}
```

**Arguments**:

* `which <str>`: A token id from `list`, or `all`.  [required]

**Options**:

* `--json`: Print JSON.
* `--help`: Show this message and exit.

#### `hz system serve mcp-uninstall-project`

(expert) Remove a harness&#x27;s MCP config only when it holds hz&#x27;s entry and nothing else.

A file with other servers or settings is left as it is; the error names it.

**Usage**:

```console
$ hz system serve mcp-uninstall-project [OPTIONS]
```

**Options**:

* `--client <claude|codex|cursor>`: Client whose configuration to look at.  [required]
* `--scope <user|project>`: Your own configuration (user) or one project&#x27;s (needs --project).  [default: user]
* `--project <path>`: Project directory other than home, with --scope project.
* `--help`: Show this message and exit.

### `hz system skill`

(expert) List the skills plugins ship for AI, and hand chosen ones to Claude Code.

**Usage**:

```console
$ hz system skill [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `export`: (expert) Export the skills you name for...
* `list`: (expert) List the skills in effect: which...
* `show`: (expert) Show a skill: where it comes...
* `unexport`: (expert) Remove skills hz exported for...

#### `hz system skill export`

(expert) Export the skills you name for Claude Code, as `heinzel-&lt;name&gt;` in each export directory.

**Usage**:

```console
$ hz system skill export [OPTIONS]
```

**Options**:

* `--name <list[str]>`: A skill to export, e.g. explain-heinzel; repeat for each.
* `--all-skills / --no-all-skills`: Export every skill in effect but your own.  [default: no-all-skills]
* `--sync / --no-sync`: Only remove exports whose skill is gone or changed; never add one.  [default: no-sync]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system skill list`

(expert) List the skills in effect: which module offers each, what it hides, and where it is exported.

**Usage**:

```console
$ hz system skill list [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system skill show`

(expert) Show a skill: where it comes from, its files and hints, and its body.

**Usage**:

```console
$ hz system skill show [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: The skill, one `hz system skill list` shows, e.g. `explain-heinzel`.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system skill unexport`

(expert) Remove skills hz exported for Claude Code; directories hz didn&#x27;t write are left alone.

**Usage**:

```console
$ hz system skill unexport [OPTIONS]
```

**Options**:

* `--name <list[str]>`: A skill to remove from the export; repeat for each.
* `--all-skills / --no-all-skills`: Remove every skill hz exported.  [default: no-all-skills]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system sound`

(expert) Pick the web app&#x27;s soundscape: off or one an installed plugin offers.

**Usage**:

```console
$ hz system sound [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `list`: (expert) List the soundscapes of the web...
* `use`: (expert) Pick the web app&#x27;s soundscape,...

#### `hz system sound list`

(expert) List the soundscapes of the web app, where each comes from, which one is picked and which plays.

**Usage**:

```console
$ hz system sound list [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system sound use`

(expert) Pick the web app&#x27;s soundscape, `off` for none; turns off theme following and saves your choice.

**Usage**:

```console
$ hz system sound use [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: The soundscape to play, one `hz system sound list` shows, or `off`.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system state`

(expert) Note how hz is used on this machine and push it to your own state repository.

**Usage**:

```console
$ hz system state [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `push`: (expert) Push this machine&#x27;s new presence...
* `reset`: (expert) Start this machine&#x27;s clone of its...
* `status`: (expert) Show where this machine&#x27;s state...

#### `hz system state push`

(expert) Push this machine&#x27;s new presence and adoption lines to your personal state repository now.

**Usage**:

```console
$ hz system state push [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system state reset`

(expert) Start this machine&#x27;s clone of its branch afresh after a refused push; the old one is kept aside.

**Usage**:

```console
$ hz system state reset [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system state status`

(expert) Show where this machine&#x27;s state goes, what is still to push and how the last push went.

**Usage**:

```console
$ hz system state status [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system theme`

(expert) Pick how the web app looks: the built-in theme or one a plugin offers.

**Usage**:

```console
$ hz system theme [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `list`: (expert) List the themes of the web app,...
* `signals`: (expert) Show the signals themes follow...
* `use`: (expert) Use a theme in the web app:...

#### `hz system theme list`

(expert) List the themes of the web app, with every colour, font and size, and which one is in effect.

**Usage**:

```console
$ hz system theme list [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system theme signals`

(expert) Show the signals themes follow now: the time of day, and the weather when a plugin provides it.

**Usage**:

```console
$ hz system theme signals [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system theme use`

(expert) Use a theme in the web app: writes ` name` to your configuration file.

**Usage**:

```console
$ hz system theme use [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: The theme to use, one `hz system theme list` shows, e.g. `default`.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system tools`

(expert) List every operation and tool with its heads, parameters and result, in four formats.

**Usage**:

```console
$ hz system tools [OPTIONS]
```

**Options**:

* `--output <text|markdown|yaml|json>`: How to write the list; the CLI&#x27;s own `--format json` wraps the whole result instead.  [default: text]
* `--head <all|cli|mcp|rest|web>`: Only what this head exposes; its input schemas too.  [default: all]
* `--module <list[str]>`: Only these modules and the ones under them, e.g. `system.config`.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system ui`

(expert) List what modules add to the web app: status items, header actions and Today widgets.

**Usage**:

```console
$ hz system ui [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `actions`: (expert) List the buttons modules add to...
* `hide`: (expert) Hide a contribution from a slot...
* `list`: (expert) List every contribution to the...
* `navigation`: (expert) List active providers&#x27; navigation...
* `restore`: (expert) Bring back every contribution you...
* `save-on-click`: (expert) Turn saving on your click on or...
* `saves-on-click`: (expert) List the plugin actions that may...
* `select`: (expert) Choose which view a Today card...
* `show`: (expert) Put a contribution into a slot of...
* `status`: (expert) List the status items modules add...
* `views`: (expert) List active installed views,...
* `waiting`: (expert) List how many things wait behind...
* `widgets`: (expert) List the widgets modules add to...

#### `hz system ui actions`

(expert) List the buttons modules add to the web app&#x27;s header, with what each does and its badge.

**Usage**:

```console
$ hz system ui actions [OPTIONS]
```

**Options**:

* `--item <str>`: Only this one, by id (`&lt;module&gt;:&lt;name&gt;`), e.g. `clock:primary-zone`.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system ui hide`

(expert) Hide a contribution from a slot of the web app, such as the clock from the footer.

**Usage**:

```console
$ hz system ui hide [OPTIONS] {item}
```

**Arguments**:

* `item <str>`: The contribution, by id (`&lt;module&gt;:&lt;name&gt;`), e.g. `clock:primary-zone`.  [required]

**Options**:

* `--slot <str>`: Where: `footer`, `sidebar`, `header` or `today`; needed when it may show in several.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system ui list`

(expert) List every contribution to the web app, where it may show and whether it does; nothing runs.

**Usage**:

```console
$ hz system ui list [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system ui navigation`

(expert) List active providers&#x27; navigation and owned Settings metadata without running their operations.

**Usage**:

```console
$ hz system ui navigation [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system ui restore`

(expert) Bring back every contribution you hid from a slot, such as the widgets hidden from Today.

**Usage**:

```console
$ hz system ui restore [OPTIONS]
```

**Options**:

* `--slot <footer|sidebar|header|today>`: Where to bring hidden items back: `today` (default), `footer`, `sidebar` or `header`.  [default: today]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system ui save-on-click`

(expert) Turn saving on your click on or off for a plugin&#x27;s actions, or allow one of them.

**Usage**:

```console
$ hz system ui save-on-click [OPTIONS] {plugin} {state}
```

**Arguments**:

* `plugin <str>`: The plugin, e.g. `heinzel-example`; `hz` for a built-in module.  [required]
* `state <on|off>`: `on`: its listed actions save on your click. `off`: each asks in a dialog again.  [required]

**Options**:

* `--operation <str>`: Allow only this action, as `&lt;module&gt;:&lt;operation&gt;` from `hz system ui saves-on-click`.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system ui saves-on-click`

(expert) List the plugin actions that may save on your click, whether each does, and each plugin&#x27;s switch.

**Usage**:

```console
$ hz system ui saves-on-click [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system ui select`

(expert) Choose which view a Today card with several views shows; the web app remembers it the same way.

**Usage**:

```console
$ hz system ui select [OPTIONS] {item} {view}
```

**Arguments**:

* `item <str>`: The contribution, by id (`&lt;module&gt;:&lt;name&gt;`), e.g. `clock:primary-zone`.  [required]
* `view <str>`: The view, by its `id` in `hz system ui widgets`, e.g. `cores`.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system ui show`

(expert) Put a contribution into a slot of the web app, such as the clock into the sidebar.

**Usage**:

```console
$ hz system ui show [OPTIONS] {item}
```

**Arguments**:

* `item <str>`: The contribution, by id (`&lt;module&gt;:&lt;name&gt;`), e.g. `clock:primary-zone`.  [required]

**Options**:

* `--slot <str>`: Where: `footer`, `sidebar`, `header` or `today`; needed when it may show in several.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system ui status`

(expert) List the status items modules add to the web app&#x27;s status bar, with what each shows now.

**Usage**:

```console
$ hz system ui status [OPTIONS]
```

**Options**:

* `--item <str>`: Only this one, by id (`&lt;module&gt;:&lt;name&gt;`), e.g. `clock:primary-zone`.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system ui views`

(expert) List active installed views, their compatible bundles and read-only operation calls.

**Usage**:

```console
$ hz system ui views [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system ui waiting`

(expert) List how many things wait behind each sidebar entry that shows a number, from what the plugins keep.

**Usage**:

```console
$ hz system ui waiting [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system ui widgets`

(expert) List the widgets modules add to the web app&#x27;s Today screen, with what each shows now.

**Usage**:

```console
$ hz system ui widgets [OPTIONS]
```

**Options**:

* `--item <str>`: Only this one, by id (`&lt;module&gt;:&lt;name&gt;`), e.g. `clock:primary-zone`.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system uninstall`

Uninstall the verified Heinzel tool offline, keeping your data and configuration.

**Usage**:

```console
$ hz system uninstall [OPTIONS]
```

**Options**:

* `--dry-run / --no-dry-run`: Show what would go and what would stay; change nothing.  [default: no-dry-run]
* `--yes / --no-yes`: Do not ask for confirmation at a terminal.  [default: no-yes]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system update`

Update Heinzelmännchen, every plugin and the desktop app in one pass, without asking anything.

**Usage**:

```console
$ hz system update [OPTIONS] [version]
```

**Arguments**:

* `version <str>`: Only on Dev: exactly this version, e.g. 0.9.99rc76, also one that did not pass its tests; hz then says so and asks first in a terminal, else it needs `--yes`. Never an older one than installed.

**Options**:

* `--source <str>`: Install from here instead, e.g. git+https://github.com/org/heinzel@v1.2.0 or a wheel.
* `--channel <stable|beta|dev|main|release>`: Follow `stable` (the default, setting `update_channel`; `release` is its earlier name): the newest final release that passed its tests, also from the other channels once it is as new; `beta`: the newest accepted candidate, or stable once it is newer; `dev`: the newest build or candidate that passed its tests, or stable once it is newer; or `main`: its newest commit.
* `--plan <str>`: The `token` of the plan that was shown (`--preview`). The update then installs exactly that plan; if a release appeared since, it changes nothing and answers with the new plan.
* `--preview / --no-preview`: Only show what the update would change (`plan`); nothing is installed.  [default: no-preview]
* `--keep-pins / --no-keep-pins`: Leave plugins pinned to an exact version or a commit where they are.  [default: no-keep-pins]
* `--skip <list[str]>`: Skip this plugin from git: it stays at its installed version, installed from its own files, and its repository is not needed; hz and the other plugins update. Repeatable. Once its repository can be read again, an update (automatic ones too) takes it from there. `hz system keep` keeps it for good.
* `--desktop-app / --no-desktop-app`: Whether to bring an installed desktop app along with `hz app install`; `--no-desktop-app` leaves it.  [default: desktop-app]
* `--desktop-app-restart / --no-desktop-app-restart`: Whether an open desktop app is quit and reopened so it can be replaced. `--no-desktop-app-restart` never quits it: it then installs when you quit it. The app&#x27;s own service never quits the app, whatever this says.  [default: desktop-app-restart]
* `--daemon / --no-daemon`: Whether the daemon and the web server are restarted onto what was installed. `--no-daemon` leaves them running and says which version they still run.  [default: daemon]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz system write`

(expert) See what agents changed, and allow a plugin&#x27;s writes to run without asking.

**Usage**:

```console
$ hz system write [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `allow`: (expert) Allow the writes a plugin marks...
* `list`: (expert) List the writes agents asked for:...
* `plugins`: (expert) List the plugin operations that...

#### `hz system write allow`

(expert) Allow the writes a plugin marks direct to run without asking, for its installed version.

**Usage**:

```console
$ hz system write allow [OPTIONS] {plugin}
```

**Arguments**:

* `plugin <str>`: The plugin, e.g. `crm` or `heinzel-crm`.  [required]

**Options**:

* `--revoke / --no-revoke`: Take the allowance back: its writes are proposed again.  [default: no-revoke]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system write list`

(expert) List the writes agents asked for: what ran, what waited for you, and a line per agent.

**Usage**:

```console
$ hz system write list [OPTIONS]
```

**Options**:

* `--caller <str>`: Only this agent, e.g. `token:k1a2b3` or `heinzel:&lt;session&gt;`.
* `--unattended / --no-unattended`: Only writes of turns nobody watched.  [default: no-unattended]
* `--limit <int>`: How many entries, latest first.  [default: 50]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

#### `hz system write plugins`

(expert) List the plugin operations that ask to run directly for agents, and whether you allowed them.

**Usage**:

```console
$ hz system write plugins [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

## `hz team`

Your team&#x27;s repository: create one (`hz team new`), join one by its URL (`hz team join`), add people to it.

**Usage**:

```console
$ hz team [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `add`: Add someone to your team&#x27;s roster, as one...
* `adopt`: (expert) Make an existing checkout your...
* `join`: Clone a team repository with your own...
* `new`: Create a team repository from the...
* `show`: Show your team: its repository, checkout...

### `hz team add`

Add someone to your team&#x27;s roster, as one of its owners: a pull request the other owners see.

**Usage**:

```console
$ hz team add [OPTIONS] {handle}
```

**Arguments**:

* `handle <str>`: Their handle: lowercase letters, digits, dashes.  [required]

**Options**:

* `--login <str>`: Their GitHub login; an owner needs one.
* `--role <str>`: Their role: one of engineer, engineering-manager, product-manager, program-manager.  [default: engineer]
* `--owner / --no-owner`: Make them an owner: they approve roster changes.  [default: no-owner]
* `--by <str>`: Your own GitHub login, when `gh` isn&#x27;t signed in as you.
* `--yes / --no-yes`: Carry out the steps that wait for you: remote changes, and making the team yours.  [default: no-yes]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz team adopt`

(expert) Make an existing checkout your team repository.

**Usage**:

```console
$ hz team adopt [OPTIONS] {path}
```

**Arguments**:

* `path <path>`: A checkout of your team repository you already have.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz team join`

Clone a team repository with your own access, find you in its roster, and make it your team.

**Usage**:

```console
$ hz team join [OPTIONS] {url}
```

**Arguments**:

* `url <str>`: The team repository&#x27;s URL, the invite: https, ssh or a local path.  [required]

**Options**:

* `--propose / --no-propose`: When the roster doesn&#x27;t list you, open a pull request adding you; owners merge it.  [default: no-propose]
* `--handle <str>`: Your handle: the roster entry that is you when it has no login yet, or the one to propose.
* `--role <str>`: Your role when you propose to be added: one of engineer, engineering-manager, product-manager, program-manager.  [default: engineer]
* `--login <str>`: Your GitHub login, when `gh` isn&#x27;t signed in; asked of `gh api user` otherwise.
* `--yes / --no-yes`: Carry out the steps that wait for you: remote changes, and making the team yours.  [default: no-yes]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz team new`

Create a team repository from the template: you its first owner, its roster drafted for review.

**Usage**:

```console
$ hz team new [OPTIONS] {name}
```

**Arguments**:

* `name <str>`: The team&#x27;s name: lowercase words joined by dashes, e.g. payments.  [required]

**Options**:

* `--github <str>`: Create it on GitHub as this private repository, owner/name; only on this machine if none.
* `--roster <str>`: Draft the roster from a GitHub team you can read: github:&lt;org&gt;/&lt;team&gt;, or github:&lt;org&gt;.
* `--role <str>`: Your role: one of engineer, engineering-manager, product-manager, program-manager.  [default: engineering-manager]
* `--handle <str>`: Your handle in the team; defaults to your GitHub login.
* `--login <str>`: Your GitHub login, when `gh` isn&#x27;t signed in; asked of `gh api user` otherwise.
* `--yes / --no-yes`: Carry out the steps that wait for you: remote changes, and making the team yours.  [default: no-yes]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz team show`

Show your team: its repository, checkout and members, and what is wrong with them.

**Usage**:

```console
$ hz team show [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

## `hz tracker`

(expert) The work items in your own tracker: see, file and note them.

**Usage**:

```console
$ hz tracker [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `file`: (expert) File a work item in your tracker,...
* `list`: (expert) Show your work items: what is...
* `note`: (expert) Add a note to a work item in your...
* `show`: (expert) Show one work item: how it...

### `hz tracker file`

(expert) File a work item in your tracker, in your name; it gets the label `from-hz` and its kind.

**Usage**:

```console
$ hz tracker file [OPTIONS] {title}
```

**Arguments**:

* `title <str>`: What it is about, in one line.  [required]

**Options**:

* `--text <str>`: What should happen, or what is broken and how to see it.
* `--kind <task|wish|bug>`: A task, a wish, or a bug: something that is broken.  [default: task]
* `--project <str>`: One of the projects in your settings; the first one if left out.
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz tracker list`

(expert) Show your work items: what is open, who works on it and how it stands.

**Usage**:

```console
$ hz tracker list [OPTIONS]
```

**Options**:

* `--which <open|closed|all>`: Open ones, closed ones, or all.  [default: open]
* `--project <str>`: One of the projects in your settings; left out, a read looks in all of them.
* `--days <int>`: Only what changed within this many days.  [default: 90]
* `--limit <int>`: At most this many, the one that changed last first.  [default: 50]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz tracker note`

(expert) Add a note to a work item in your tracker, in your name.

**Usage**:

```console
$ hz tracker note [OPTIONS] {key} {text}
```

**Arguments**:

* `key <str>`: The work item&#x27;s key, e.g. `APP-123`.  [required]
* `text <str>`: What the note says.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz tracker show`

(expert) Show one work item: how it stands, who works on it, and where to open it.

**Usage**:

```console
$ hz tracker show [OPTIONS] {key}
```

**Arguments**:

* `key <str>`: The work item&#x27;s key, e.g. `APP-123`.  [required]

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

## `hz ui`

Open the web workspace or manage its optional persistent service.

**Usage**:

```console
$ hz ui [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `attach`: Start the owned web service if needed and...
* `browser`: (expert) Let a Heinzel or an outside agent...
* `install`: Install web availability after login,...
* `open`: Open the owned web service, or run in the...
* `restart`: Restart the owned web service with its...
* `serve`: Run the web server in the foreground;...
* `status`: Show service readiness and recently...
* `uninstall`: Remove only the owned web login service,...

### `hz ui attach`

Start the owned web service if needed and print its session link; never serves.

**Usage**:

```console
$ hz ui attach [OPTIONS]
```

**Options**:

* `--json`: Print JSON.
* `--bridge-token-stdin`: Read the desktop app&#x27;s browser-bridge token from standard input and register it.
* `--cookie-bridge-token-stdin`: Read the Mac app&#x27;s bridge token from standard input and register it for the import of Chrome sign-ins alone; the desktop app keeps the built-in browser.
* `--tabs-bridge-token-stdin`: Read one more token of the Mac app from standard input, on a line of its own after the other, and register it for the tabs of agents; a desktop app that has them keeps them.
* `--help`: Show this message and exit.

### `hz ui browser`

(expert) Let a Heinzel or an outside agent use its own tabs in the desktop app&#x27;s browser.

**Usage**:

```console
$ hz ui browser [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `cookie`: (expert) Bring your Chrome sign-ins into...

#### `hz ui browser cookie`

(expert) Bring your Chrome sign-ins into the built-in browser, one site at a time.

**Usage**:

```console
$ hz ui browser cookie [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `import`: (expert) Import the chosen sites&#x27; Chrome...
* `imported`: (expert) List the sites whose Chrome...
* `preview`: (expert) Show which sites a Chrome profile...
* `profiles`: (expert) List the Chrome profiles on this...
* `remove`: (expert) Take a site&#x27;s imported cookies...
* `status`: (expert) Say whether sign-ins from Chrome...

##### `hz ui browser cookie import`

(expert) Import the chosen sites&#x27; Chrome cookies into the Mac app&#x27;s browser; it asks you first.

**Usage**:

```console
$ hz ui browser cookie import [OPTIONS] {site}...
```

**Arguments**:

* `site... <list[str]>`: A site as the dry run lists it, such as example.org; repeat for each.  [required]

**Options**:

* `--profile <str>`: Chrome&#x27;s profile folder, such as Default or Profile 1.  [default: Default]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

##### `hz ui browser cookie imported`

(expert) List the sites whose Chrome cookies are in the built-in browser.

**Usage**:

```console
$ hz ui browser cookie imported [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

##### `hz ui browser cookie preview`

(expert) Show which sites a Chrome profile has cookies for, never a cookie; nothing is imported.

**Usage**:

```console
$ hz ui browser cookie preview [OPTIONS]
```

**Options**:

* `--profile <str>`: Chrome&#x27;s profile folder, such as Default or Profile 1.  [default: Default]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

##### `hz ui browser cookie profiles`

(expert) List the Chrome profiles on this Mac you can import sign-ins from.

**Usage**:

```console
$ hz ui browser cookie profiles [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

##### `hz ui browser cookie remove`

(expert) Take a site&#x27;s imported cookies out of the built-in browser again; its app asks you first.

**Usage**:

```console
$ hz ui browser cookie remove [OPTIONS]
```

**Options**:

* `--site <list[str]>`: An imported site to take out again; repeat for each.
* `--every / --no-every`: Remove the imported cookies of every site.  [default: no-every]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

##### `hz ui browser cookie status`

(expert) Say whether sign-ins from Chrome can be imported here, without looking at Chrome.

**Usage**:

```console
$ hz ui browser cookie status [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz ui install`

Install web availability after login, separately from scheduled Heinzels.

**Usage**:

```console
$ hz ui install [OPTIONS]
```

**Options**:

* `--port <int>`: Fixed loopback port for the web workspace.  [default: 8737]
* `--dry-run / --no-dry-run`: Show the exact service definition without changing anything.  [default: no-dry-run]
* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz ui open`

Open the owned web service, or run in the foreground when none is installed.

**Usage**:

```console
$ hz ui open [OPTIONS]
```

**Options**:

* `--port <int>`: Port on 127.0.0.1;  ui_port by default, 0 picks a free one.
* `--browser / --no-browser`: Open the default browser at the app; --no-browser prints only its URL.  [default: browser]
* `--devices`: List the browsers and installed apps paired with hz, then stop.
* `--revoke <str>`: Unpair a device by its id from --devices, or `all`, with everything it holds, then stop. At a terminal it first says what ends and asks.
* `--yes`: With --revoke: don&#x27;t ask first.
* `--help`: Show this message and exit.

### `hz ui restart`

Restart the owned web service with its existing port and authenticated session.

**Usage**:

```console
$ hz ui restart [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz ui serve`

Run the web server in the foreground; Ctrl-C stops it.

**Usage**:

```console
$ hz ui serve [OPTIONS]
```

**Options**:

* `--port <int>`: Port on 127.0.0.1;  ui_port by default, 0 picks a free one.
* `--browser / --no-browser`: Open the default browser at the app; --no-browser prints only its URL.  [default: browser]
* `--devices`: List the browsers and installed apps paired with hz, then stop.
* `--revoke <str>`: Unpair a device by its id from --devices, or `all`, with everything it holds, then stop. At a terminal it first says what ends and asks.
* `--yes`: With --revoke: don&#x27;t ask first.
* `--help`: Show this message and exit.

### `hz ui status`

Show service readiness and recently observed desktop use (never live connections).

**Usage**:

```console
$ hz ui status [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

### `hz ui uninstall`

Remove only the owned web login service, preserving your data and paired devices.

**Usage**:

```console
$ hz ui uninstall [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.

## `hz work`

(expert) Let a Heinzel work in a folder you give it, inside a boundary (preview).

**Usage**:

```console
$ hz work [OPTIONS] COMMAND [ARGS]...
```

**Options**:

* `--help`: Show this message and exit.

**Commands**:

* `check`: (expert) Try on this Mac whether a program...

### `hz work check`

(expert) Try on this Mac whether a program inside hz&#x27;s boundary could get out; exits with 1 if it could.

**Usage**:

```console
$ hz work check [OPTIONS]
```

**Options**:

* `--format <text|json>`: Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.
* `--json`: Shorthand for --format json, for scripts and agents.
* `--help`: Show this message and exit.
