---
status: proposed
date: 2026-12-17
implementation: built
decision-makers: owner (behaviour), architect (shape)
amends: 0056
amends-0056: a declared small private write saves on a genuine click; the rest asks in words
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
  declared reversible, is not declared destructive and is not named like a removal (`delete`, `remove`, `uninstall`).
- **Resolution.** `system.ui` resolves the actions of plugin views and adds `consent` to the server-built call:
  `click` (saves on a genuine click), `offer` (asks once, offering to save on click from then on) or none (the
  dialog), with `consent_operation` and `consent_plugin` naming the action and whose switch it follows. A declared
  click operation is `offer` until the person allowed it, `click` once allowed, and none while the person turned
  saving on click off for that plugin or the table is not valid. Status items, header actions and widgets get none.
- **The person's choice.** `[system.ui] save_on_click` in the user file holds per plugin (the distribution; `hz` for a
  built-in module) whether saving on click is on and which actions the person allowed. `hz system ui saves-on-click`
  lists them; `hz system ui save-on-click PLUGIN --on|--off [--operation ID]` writes it (private, `agents="never"`).
  The plugin's page in Settings lists in plain words which actions save on click and which ask once first, with a
  switch that turns saving on click off (back to the dialog) or on (allowing the actions listed there).
- **A new declaration is never silent.** An action the person has not allowed asks first, with a checked box "Save on
  click from now on"; so a plugin that installs or updates itself into a new click action asks once before it saves
  on click. The install and update consent says that a plugin's save-on-click actions ask once first and can be
  turned off in its Settings; the host can't read a plugin's declarations before its code is loaded, so the first use
  is where the specific action is named.
- **Genuine activation.** The app runs a `click` call directly only when a trusted pointer or key event landed inside
  that view within the last 1.5 s, the browser reports transient user activation (where it can tell), the view is
  visible and the document is not hidden. Otherwise it falls back to the dialog. The view's code can't forge the
  trusted event and can't set `consent`.
- **Result.** A direct run shows a small toast, never a modal: "Saving …", then "Saved", or "Not saved" with the reason
  and Retry. It calls the same `POST /api/stream/<path>` as the dialog, so the receipt and audit record are the same.
- **Plain words in the remaining dialog.** A view's write that still asks shows its headline, the line under it and
  the values that will be sent as labelled rows (a list as its count) first; the exact command, JSON included, sits
  behind a closed "Show the exact command" disclosure with Show all for long values. Confirmations outside plugin
  views are unchanged.
- **SDK.** `sdk.features` includes `save-on-click`; `submit` and `run` keep their signatures, so a plugin needs no
  code to benefit, and a plugin that also runs on an older hz passes `consent="click"` only when
  `"consent" in inspect.signature(Module.operation).parameters`.

### Consequences

- Good: saving a page of choices is one click with a quiet "Saved", and the person can turn it back into a dialog per
  plugin.
- Good: the shortcut is bounded by what the operation declares and what the host checks; agents and other surfaces are
  untouched.
- Bad: the first use of every click action still asks once; a plugin's author must state `reversible` truthfully, and
  review of a plugin must read it.
- Bad: `reversible` is a claim the host can't verify; it is limited to private writes the person makes for themselves.

### Confirmation

Unit tests refuse every disqualifying declaration and check the server's resolution with the person's choices;
component tests run a click call only when the gesture check passes, through the same stream endpoint as the dialog,
fall back to the dialog otherwise, show the toast's states and Retry, and keep the exact command behind a closed
disclosure. An integration test drives a declared action and the person's switch through the web head and keeps both
operations off the unauthenticated REST head.

## More Information

- ADR 0056 keeps its server-built call and its dialog for every other write; this ADR adds `consent` to that call.
- PR 1240 (installing attested own plugins at once) was reverted for an unrelated red integration test; this decision
  does not change how plugins install or update.
