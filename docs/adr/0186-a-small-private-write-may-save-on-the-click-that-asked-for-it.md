---
status: proposed
date: 2026-12-17
implementation: built
implemented-by: 1302
decision-makers: owner (behaviour), architect (shape)
amends: 0056
amends-0056: a declared small private write saves on a genuine click; its dialog asks in words
related: 0003, 0045, 0047, 0094, 0137, 0162
---

# 0186: A small private write may save on the click that asked for it

## Context and Problem Statement

A plugin view sends what the person typed or chose to a declared action with `submit` (ADR 0056, its amendment
on view forms). Every such call opens the operation dialog, and that dialog prints the exact `hz` command with its JSON
argument. For a page where the person reviews items and presses Save, this is a second, technical question about a
choice they made a moment ago: the owner asked for saving approvals to be joyful, without a screen of JSON that is "in
the end submitted to some terminal". The question is when a write may run on the click itself, who decides that, and
how the remaining confirmation reads.

## Decision Drivers

- Nothing writes silently: what runs without a dialog must be small, the person's own, reversible, and started by
  the person's own click or key press, never by a page's code alone (ADR 0045, ADR 0056).
- The host decides, from the operation's declaration; a view's browser code can't ask for less confirmation.
- Agents never get the shortcut (ADR 0162): an action an agent could call can't skip the dialog.
- Plugins update by themselves (ADR 0137), so a newly declared shortcut must not take effect unseen.
- Every other confirmation stays exactly as it is; the exact command stays reachable.

## Considered Options

- **A consent level on the operation, resolved by the server, honoured by the app only on a genuine click** (chosen)
- **A flag on the view's action or a `submit` option**: the plugin's page or action would decide how much the person
  is asked; the declaration of the operation itself, which says what it writes, would not.
- **Fold the command for every write and keep the dialog**: still a modal question for each save.
- **Per-operation switches only, off by default**: safe, but the owner would have to find a setting before saving
  becomes simple.

## Decision Outcome

Chosen option: **a consent level on the operation, resolved by the server, honoured by the app only on a genuine
click**, because the operation's author states what the write is, the host checks that it qualifies, and the person
keeps the last word.

- **Declaration.** `@module.operation(read_only=False, private=True, agents="never", reversible=True,
  consent="click")`. `consent` is `"confirm"` (the default, today's dialog) or `"click"`. `reversible` (default false)
  says the person can undo the write; `destructive` (default false) says it deletes or removes. Registration refuses
  `consent="click"` unless the operation writes, is private, has `agents="never"` (not a per-argument marker), is
  declared reversible, is not declared destructive, requires no capability at all (no `requires` on either the
  operation or its module, read or write:
  mail, chat, a calendar, documents, `ai-access:read`; a read may still reach outward, such as handing the person's
  text to a model provider; only the plugin's own data qualifies, since `private` means behind the token, not that
  the write stays with the person), has a name of lowercase words joined by `-` or `_`, and has no word in it that
  removes or sends (`delete`, `clear`, `reset`, `revoke`, `send`, `publish`, `pay`, `mail`, `share`, `upload`, ...,
  anywhere in the name, with an optional `re`/`un` prefix, plural `s` or trailing digits, so `send_mail`, `resend`,
  `unpublish` and `send2` count). A refused harmless name is renamed or keeps the dialog: fail-safe by design.
- **Resolution.** `system.ui` resolves the actions of plugin views and adds `consent` to the server-built call:
  `click` (saves on a genuine click), `offer` (asks once, offering to save on click from then on) or none (the
  dialog), with `consent_operation` and `consent_plugin` naming the action and whose switch it follows. A declared
  click operation is `offer` until the person allowed it, `click` once allowed, and none while the person turned
  saving on click off for that plugin or the table is not valid. Status items, header actions and widgets get none.
- **The person's choice.** `[system.ui] save_on_click` in the user file, and only there (a site file or an
  environment variable never allows a click), holds per plugin (the distribution; `hz` for a
  built-in module) whether saving on click is on and which actions the person allowed. `hz system ui saves-on-click`
  lists them; `hz system ui save-on-click PLUGIN on|off [--operation ID]` writes it (private, `agents="never"`); allowing one action
  is refused while the plugin's switch is off, so a page still offering it can't undo the person's off.
  The plugin's page in Settings lists in plain words which actions save on click and which ask once first, with a
  switch that turns saving on click off (back to the dialog) or on (allowing the actions listed there).
- **A new declaration is never silent.** An action the person has not allowed asks first, with a checked box "Save on
  click from now on"; so a plugin that installs or updates itself into a new click action asks once before it saves
  on click. The consent for adding or enabling a plugin says that its save-on-click actions ask once first and can be
  turned off in its Settings; an automatic update has no consent screen, and the host can't read a plugin's
  declarations before its code is loaded, so the first use is where the specific action is named.
- **Genuine activation.** The app runs a `click` call directly only when a trusted press of a control (a button, a
  checkbox or radio, `role="button"`; Enter or Space only on such a control, never typing in a field) landed inside
  that view within the last 1.5 s, the browser reports transient user activation (where it can tell), the view is
  visible and the document is not hidden, and no other click save of the view is running. A press is used up by the
  first write it covers: one press saves one operation with one set of values. Otherwise it falls back to the dialog.
  The view's code can't set `consent`; that comes from the server.
- **The check is in the app only.** The server can't tell a write saved on a click from a confirmed one: both are the
  same request. A view bundle is trusted installed code in the app's own page (ADR 0094): it could replace the
  browser functions the check reads, or call the endpoint itself, with or without this decision. So the check keeps a
  well-meant view from saving by mistake or by habit; it is not a boundary against a hostile one, which plugin review
  and the install consent are. Turning saving on click off takes effect at once in the tab that did it; another open
  tab or device follows when it next reads its views.
- **Result.** A direct run shows a small toast, never a modal: "Saving …", then "Saved", or "Not saved" with the reason
  and Retry. It calls the same `POST /api/stream/<path>` as the dialog, so the receipt and audit record are the same.
- **Plain words in the dialog of an action that may save on click.** When such an action still asks (the first time,
  while the person turned it off, or without a genuine press), the dialog shows its headline, the line under it and
  the values that will be sent as labelled rows (a list as its count) first; the exact command, JSON included, sits
  behind a closed "Show the exact command" disclosure with Show all for long values. Every other write, in a view or
  elsewhere, asks as before, with the exact command shown, as ADR 0056 promised.
- **SDK.** `sdk.features` includes `save-on-click`; `submit` and `run` keep their signatures, so a plugin needs no
  code to benefit. A plugin that also runs on an older hz always passes `agents="never"` and passes `reversible` and
  `consent` only when `"consent" in inspect.signature(Module.operation).parameters`, so an older hz keeps every
  restriction.

### Consequences

- Good: saving a page of choices is one click with a quiet "Saved", and the person can turn it back into a dialog per
  plugin.
- Good: the shortcut is bounded by what the operation declares and what the host checks; agents and other surfaces are
  untouched.
- Bad: the first use of every click action still asks once; a plugin's author must state `reversible` truthfully, and
  review of a plugin must read it.
- Bad: `reversible` and `destructive` are claims the host can't verify, and the name check catches only the obvious
  words; it is limited to private writes that reach no capability.
- Bad: the click check runs in the browser only (see above); there is no server-side proof of the click and the audit
  record doesn't say which writes ran without a dialog. A marker the stream endpoint checks against the person's
  current choice would close the stale-tab gap and mark the audit record; it is left for a later decision.
- Bad: an allowance names the action, not what it was when allowed: a plugin update that changes the operation's
  parameters or effect keeps saving on click. Storing a digest of what was agreed to would ask again.
- Bad: where the browser doesn't report user activation, the check rests on the trusted event and the time window.

### Confirmation

Unit tests refuse every disqualifying declaration (writes to mail, chat, a calendar or documents, and removal or send
words anywhere in the name included) and check the server's resolution with the person's choices, the user file
alone, and that allowing an action never undoes the off. Component tests count only a trusted press of a control
(never typing), use a press up on its first write (a second write of the same click asks), run a click call through
the same stream endpoint as the dialog, fall back to the dialog otherwise, allow nothing when the box is unchecked or
the question cancelled, show the toast's states and Retry, fold the exact command only for an action that may save on
click and show it for every other write. Integration tests drive a declared action and the person's switch through the
web head, keep both operations off the unauthenticated REST head and show that an agent over MCP can do neither. The
plugin template's test checks that `agents="never"` doesn't depend on the hz version.

At run time a click operation may use no capability, also through another module's service. The kernel marks the
context the click runs in, and the mark follows what the click starts: a thread or timer started from a marked context
is marked for its whole life, and a task given to a thread pool (`concurrent.futures.ThreadPoolExecutor`, so also
`asyncio.to_thread` and `run_in_executor`) runs under the mark of the context that submitted it; an asyncio task or
callback copies its context as always. Every capability call in a marked context is refused, during the click and
after it returned, also through `Kernel.call` and for hz's own adapter access (`self_chat`, `ai_models`). A click's
result is turned into plain data inside the mark; a generator or awaitable is refused.

The operation's `render` and `exit_code` get the declared type again, built from that data and never from the original.
By then the click has saved: when they cannot read the answer, the command line says "Saved." and prints the plain data.

The mark is in the context only; there is no process-wide state. Work that does not descend from a click is never
refused, whatever click runs or hangs elsewhere. A pool worker serves each task under its submitter's mark, so a
shared pool is not spoilt by a click that happened to start its worker: the worker thread itself is never marked. A long-lived thread that a click is the first
to start (a service built lazily inside a click that starts its own worker) stays refused until hz restarts: refusal
is the chosen side there.

The check catches honest mistakes; it is not a boundary, since a plugin runs in-process. Not covered: a value a
service read earlier; a job of the same module that declares `requires=`; work a click hands to a thread that was
already running through a queue or event of its own (data flow, like the first two); a thread started below
`threading.Thread.start` (`_thread.start_new_thread`); the initializer of a thread pool and a callback on a
`concurrent.futures.Future` (`add_done_callback`), which run on the unmarked worker; another interpreter
(`InterpreterPoolExecutor`, whose tasks are passed on untouched); another process.

## More Information

- ADR 0056 keeps its server-built call and its dialog for every other write; this ADR adds `consent` to that call.
- PR 1240 (installing attested own plugins at once) was reverted for an unrelated red integration test; this decision
  does not change how plugins install or update.

**Amendment: what the page hears, where the toast stands and what it says.**

- **A retry settles the page's promise.** "Not saved" rejected the view's `submit` promise at once, so a page never
  learned that the toast's Retry had worked and went on offering its own. The promise now stays open while the toast
  offers Retry and ends with the retry's result, or with the error once nothing offers a retry any more: the toast is
  closed, another save takes its place or the view goes. A view that only handles success and failure needs no change;
  `sdk.features` includes `save-retry` for one that wants to know.
- **The toast is never in the way.** "Saving" and "Saved" take no press, so a button under them works at once; only "Not
  saved" with its Retry does. The toast stands above or below the control that was pressed when it would cover it.
- **An action may name its words.** `saving`, `saved` and `not_saved` on `RunOperation`, optional, plain text of at most
  40 characters, because "Saved" is wrong for a question that was asked. The operation's declaration still decides
  everything else.

**Amendment: a view may ask what a press does.**

- **The question.** `pressDoes(action)`, a prop beside `run` and `submit`, answers `saves` or `asks` for a write the view
  declares, so a page can word its button by it. Asking once with the offer to save from then on is `asks` too: the
  person meets the same confirmation. A name that is no write of this view gets `undefined`, whether it exists elsewhere
  or not. `sdk.features` includes `press-answer`; an older hz has no such prop.
- **Information, never a consent.** The answer and the press read the same rule in the app (`savesOnPress`), but the press
  reads it anew, with the checks of a genuine activation. The server and what it sends are unchanged.
- **Live, without a poll of its own.** The view is drawn again when the listed views change: at once in the window where
  the person chose. A window that comes back to the front now reads its views again, so a choice made in another window
  or on the command line arrives then, at the latest with the regular refresh; the same narrows how long another tab
  goes on saving on click after it was turned off.
