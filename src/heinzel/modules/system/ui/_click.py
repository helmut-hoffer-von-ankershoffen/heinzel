"""Saving on click (ADR 0186): which plugin view actions save on the person's click, and the person's choice.

An operation declares `consent="click"`; registration has checked that it is a private, reversible, non-destructive
write no agent calls. Whether it saves on click here is the person's: per plugin, on or off, and which actions they
allowed. An action they have not allowed asks once first, so a plugin that updates itself into a new one never saves
on click unseen.
"""

__lazy_modules__ = ["heinzel.modules.system.ui._choices_lock"]

import inspect
from collections.abc import Mapping
from typing import Literal

from pydantic import ValidationError

from heinzel import Config, ConfigEditor, HeinzelError, Kernel, ModuleRecord, OperationLet
from heinzel.kernel import OperationCall, operation_path
from heinzel.modules.system.ui._choices_lock import choices_locked
from heinzel.modules.system.ui._models import ClickAction, ClickSaving, SaveOnClick, UiSettings

SECTION = "system.ui"
KEY = f"{SECTION}.save_on_click"
HEAD = "web"
BUILTIN_OWNER = "hz"
"""Whose choice a built-in module's click actions follow in `[system.ui] save_on_click`."""

Consent = Literal["confirm", "click", "offer"]


def click_owner(record: ModuleRecord) -> str:
    """Whose switch an operation's saving on click follows: its plugin, or `hz` for a built-in module."""
    return BUILTIN_OWNER if record.origin.builtin else (record.origin.distribution or record.qualname)


def consent_of(key: str, choice: SaveOnClick | None) -> Consent:
    """How the app asks before the click action `key`: `click` once allowed, `confirm` while off, else `offer`."""
    if choice is None:
        return "offer"
    if not choice.on:
        return "confirm"
    return "click" if key in choice.allowed else "offer"


def _first_line(operation: OperationLet) -> str:
    """What the operation does: the first line of its docstring."""
    return next(iter((inspect.getdoc(operation.func) or operation.summary).splitlines()), operation.name)


class SaveOnClickChoices:
    """The person's choices about saving on click, read from and written to the user file."""

    def __init__(self, kernel: Kernel, editor: ConfigEditor) -> None:
        """Keep the kernel (for the declared operations) and the editor (for the user file)."""
        self._kernel = kernel
        self._editor = editor

    def consent(
        self, record: ModuleRecord, operation: OperationLet, call: OperationCall, choices: Mapping[str, SaveOnClick]
    ) -> OperationCall:
        """`call` with how the app asks before it: unchanged unless the operation declares `consent="click"`."""
        if operation.consent != "click":
            return call
        key, owner = f"{record.qualname}:{operation.name}", click_owner(record)
        consent = consent_of(key, choices.get(owner))
        return call.model_copy(
            update={
                "consent": None if consent == "confirm" else consent,
                "consent_operation": key,
                "consent_plugin": owner,
            }
        )

    def choices(self) -> dict[str, SaveOnClick]:
        """The person's choices, from the user file alone: a site file or a variable never allows a click.

        A table that isn't valid turns saving on click off everywhere, never on.
        """
        try:
            return self._in_user_file()
        except HeinzelError:
            return {owner: SaveOnClick(on=False) for owner in self.operations()}

    def operations(self) -> dict[str, list[tuple[ModuleRecord, OperationLet]]]:
        """Every operation declared `consent="click"` that the web head exposes, by its plugin."""
        found: dict[str, list[tuple[ModuleRecord, OperationLet]]] = {}
        for record, operation in self._kernel.lets(OperationLet):
            on_web = operation.heads is None or HEAD in operation.heads
            if operation.consent == "click" and on_web and self._kernel.available(operation.func):
                found.setdefault(click_owner(record), []).append((record, operation))
        return found

    def listing(self) -> list[ClickSaving]:
        """Each plugin's actions that may save on click, whether each does now, and the plugin's switch."""
        choices = self.choices()
        listed: list[ClickSaving] = []
        for owner, operations in sorted(self.operations().items()):
            choice = choices.get(owner)
            actions = [
                ClickAction(
                    id=(key := f"{record.qualname}:{operation.name}"),
                    title=_first_line(operation),
                    command=" ".join(["hz", *operation_path(self._kernel, record, operation)]),
                    saves=consent_of(key, choice) == "click",
                )
                for record, operation in operations
            ]
            on = choice.on if choice is not None else True
            listed.append(ClickSaving(plugin=owner, on=on, actions=sorted(actions, key=lambda a: a.id)))
        return listed

    def write(self, plugin: str, *, on: bool, operation: str | None = None) -> list[ClickSaving]:
        """Turn saving on click on or off for a plugin, or allow one of its actions: writes the user file.

        On without `operation` allows every action the plugin marks now (the person reads them listed); off forgets
        what was allowed, so turning it on again allows only what is listed then.

        Raises:
            HeinzelError: If the plugin marks no action as saving on click, `operation` isn't one of them, comes
                with off or while the plugin's switch is off, or the user file's table isn't valid.
        """
        known = self.operations()
        if plugin not in known:
            msg = f"{plugin!r} marks no action as saving on click; there are: {', '.join(sorted(known)) or 'none'}"
            raise HeinzelError(msg)
        ids = sorted(f"{record.qualname}:{let.name}" for record, let in known[plugin])
        if operation is not None and not on:
            msg = "--operation goes with on: turning saving on click off covers all of the plugin's actions"
            raise HeinzelError(msg)
        if operation is not None and operation not in ids:
            msg = f"{operation!r} isn't an action of {plugin} that saves on click; there are: {', '.join(ids)}"
            raise HeinzelError(msg)
        with choices_locked(self._kernel.settings.state_dir):  # read, change and write in one hold
            chosen = self._in_user_file()
            before = chosen.get(plugin)
            if operation is not None and before is not None and not before.on:
                # A page still offering the action must not undo the person's off.
                msg = f"Saving on click is off for {plugin}; turn it on first: hz system ui save-on-click {plugin} on"
                raise HeinzelError(msg)
            if not on:
                after = SaveOnClick(on=False)
            elif operation is None:
                after = SaveOnClick(on=True, allowed=ids)
            else:
                kept = before.allowed if before is not None else []
                after = SaveOnClick(on=True, allowed=sorted({*kept, operation}))
            if after != before:
                chosen[plugin] = after
                self._editor.write(KEY, {key: value.model_dump() for key, value in chosen.items()}, "user")
        return self.listing()

    def _in_user_file(self) -> dict[str, SaveOnClick]:
        """The choices in the user file alone: a write never copies a site file's or a variable's.

        Raises:
            HeinzelError: If the user file's table isn't valid, rather than overwriting what the person wrote.
        """
        for file, content in Config.load().layers:
            if file.scope == "user":
                table = Config(files=(), data=content).section(SECTION)
                try:
                    found = UiSettings.model_validate({"save_on_click": table.get("save_on_click", {})})
                except ValidationError as exc:
                    msg = f"`[{SECTION}] save_on_click` in {file.path} isn't valid; fix or remove it first"
                    raise HeinzelError(msg) from exc
                return dict(found.save_on_click)
        return {}


__all__ = ["BUILTIN_OWNER", "SaveOnClickChoices", "click_owner", "consent_of"]
