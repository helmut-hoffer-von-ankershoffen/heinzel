"""Effects: what a click does, and the call `system.ui` builds for an operation (ADR 0056).

`heinzel.kernel.look._contributions` stays the published path: every class and function here keeps it as its
`__module__`, and a process that holds a class there keeps its own after a wheel swap.
"""

import re
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, Field, model_validator

from heinzel.spec._contributions import (
    JsonArgument,
    Navigate,
    OpenUrl,
    Scalar,
    Text,
    _command,
    _Data,
    _published_data,
)
from heinzel.spec._lets import NAME_PATTERN


@_published_data
class OperationCall(_Data):
    """How the app runs an `operation` effect, built by `system.ui` from the operation itself, never by a plugin."""

    method: Literal["GET", "POST"] = Field(description="`GET` for a read-only operation, `POST` for one that writes.")
    path: str = Field(description="The operation's path under `/api`, e.g. `/clock`.")
    query: dict[str, Scalar] = Field(description="Validated query arguments; empty for private mutations.")
    body: dict[str, JsonArgument] | None = Field(
        default=None, description="Validated flat JSON arguments for a private mutation; never a query fallback."
    )
    command: str = Field(description="The same call as a person reads it, e.g. `hz clock`.")
    summary: str = Field(description="What the operation does: the first line of its docstring.")
    read_only: bool = Field(description="Whether it only reads; the app asks before running one that doesn't.")
    confirm: str | None = Field(
        default=None, description="From the effect: the confirmation's headline and button; else `summary`."
    )
    confirm_detail: str | None = Field(default=None, description="From the effect: one line under the headline.")
    show_command: bool = Field(
        default=True, description="From the effect: false folds the exact command behind *Show details*."
    )
    saving: str | None = Field(default=None, description="From the effect: what the toast says while it runs.")
    saved: str | None = Field(default=None, description="From the effect: what the toast says once it is done.")
    not_saved: str | None = Field(
        default=None, description="From the effect: what the toast says before the reason when it failed."
    )
    consent: Literal["click", "offer"] | None = Field(
        default=None,
        description="How the app asks (ADR 0186), set only by the server for a plugin view's action that may save on "
        "click: `click`, it saves on the person's genuine click; `offer`, a dialog that offers to save on click from "
        "then on. None: the dialog, as for every other write.",
    )
    consent_operation: str | None = Field(
        default=None,
        description="The operation as `<module>:<operation>` when it may save on click, for `offer` and Settings.",
    )
    consent_plugin: str | None = Field(
        default=None, description="Whose switch it follows: its plugin, or `hz` for a built-in module."
    )


TOAST_WORDS = ("saving", "saved", "not_saved")
"""The words an action may name for the toast of a save on click, on the effect and on the call built from it."""
PLACEHOLDER = re.compile(r"\{([a-z_][a-z0-9_]*)\}")
"""`{name}` in a confirmation's words: what the person typed into the input `name`."""


MAX_TOAST = 40
"""The longest words an action gives the toast of a save on click; it is one short line beside an icon."""
_Toast = Annotated[Text, Field(max_length=MAX_TOAST)]


@_published_data
class RunOperation(_Data):
    """Run an operation of the contributing module with fixed arguments; one that writes only after confirmation."""

    kind: Literal["operation"] = Field(default="operation", description="Run an operation of the module.")
    operation: str = Field(pattern=NAME_PATTERN.pattern, description="The operation's name in its module, e.g. `sync`.")
    arguments: dict[Annotated[str, Field(pattern=r"^[a-z_][a-z0-9_]*$")], JsonArgument] = Field(
        default_factory=dict[str, JsonArgument],
        max_length=32,
        description="Fixed JSON arguments by parameter name; structured values require a private mutation.",
    )
    inputs: tuple[Annotated[str, Field(pattern=r"^[a-z_][a-z0-9_]*$")], ...] = Field(
        default=(),
        max_length=8,
        description="Parameters the person fills in, in a view's form, e.g. `text`; only for a private mutation, "
        "and still confirmed before it runs.",
    )
    confirm: Text | None = Field(
        default=None,
        description="The confirmation's headline and its button in the person's words, e.g. `Save {count} verdicts`; "
        "`{name}` stands for what the person typed into the input `name`. Default: the first line of the "
        "operation's docstring as the headline, *Run it* as the button.",
    )
    confirm_detail: Text | None = Field(
        default=None,
        description="One line under the headline, e.g. `Your verdicts go to the shared sheet.`; may use `{name}` "
        "like `confirm`. Default: the first line of the operation's docstring, when `confirm` is set.",
    )
    show_command: bool = Field(
        default=True,
        description="Whether the confirmation shows the exact `hz` command; false folds it and every long value "
        "behind *Show details*, so the dialog asks in words and the inputs stay out of sight.",
    )
    saving: _Toast | None = Field(
        default=None,
        description="For an operation that saves on click: what its toast says while it runs, e.g. `Asking`, plain "
        "text of at most 40 characters; may use `{name}` like `confirm`. Default: *Saving*.",
    )
    saved: _Toast | None = Field(
        default=None, description="Like `saving`, once it is done, e.g. `Asked`. Default: *Saved*."
    )
    not_saved: _Toast | None = Field(
        default=None,
        description="Like `saving`, before the reason when it failed, e.g. `Not asked`. Default: *Not saved*.",
    )
    call: OperationCall | None = Field(
        default=None, description="Filled in by `system.ui`; whatever a plugin sets here is replaced."
    )

    @model_validator(mode="after")
    def _placeholders_name_inputs(self) -> Self:
        """`{name}` in the action's words names one of the action's inputs; any other brace is refused.

        Raises:
            ValueError: If a brace is no placeholder, or a placeholder names no input of the action.
        """
        for field in ("confirm", "confirm_detail", *TOAST_WORDS):
            words = getattr(self, field) or ""
            names = PLACEHOLDER.findall(words)
            if "{" in PLACEHOLDER.sub("", words) or "}" in PLACEHOLDER.sub("", words):
                msg = f"{field}: write a placeholder as {{name}} of an input, e.g. {{count}}"
                raise ValueError(msg)
            if unknown := sorted(set(names) - set(self.inputs)):
                msg = f"{field}: {{{unknown[0]}}} names no input of this action"
                raise ValueError(msg)
        return self


@_published_data
class RunCommand(_Data):
    """Open the terminal with an `hz` command."""

    kind: Literal["command"] = Field(default="command", description="Open the terminal with an `hz` command.")
    command: Annotated[str, AfterValidator(_command)] = Field(description="e.g. `hz clock`.")
    runs: bool = Field(
        default=False,
        description="Filled in by `system.ui`: whether it names a read-only operation, so the terminal may press "
        "Enter; otherwise the person does.",
    )


Effect = Annotated[Navigate | OpenUrl | RunOperation | RunCommand, Field(discriminator="kind")]
"""What a click does: exactly one of navigate, open, operation and command."""

__all__ = ["PLACEHOLDER", "TOAST_WORDS", "Effect", "OperationCall", "RunCommand", "RunOperation"]
