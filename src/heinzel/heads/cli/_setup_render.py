"""Terminal presentation of setup step outcomes."""

from typing import TYPE_CHECKING

from rich.table import Table
from rich.text import Text

if TYPE_CHECKING:
    from heinzel.heads.cli._setup import StepResult


def summary_table(results: list["StepResult"], *, table_type: type[Table], text_type: type[Text]) -> Table:
    """A table of every step and what became of it."""
    table = table_type(title="Setup")
    for column in ("Module", "Step", "Outcome", "Detail"):
        table.add_column(column, overflow="fold")
    for result in results:
        kind = "required" if result.required else "optional"
        if result.prerequisites:
            kind = "tools"
        table.add_row(text_type(result.module), kind, result.outcome.value, text_type(result.detail))
    return table


def step_json(result: "StepResult") -> dict[str, object]:
    """One step's outcome as `hz setup --json` prints it."""
    return {
        "module": result.module,
        "required": result.required,
        "outcome": result.outcome.value,
        "detail": result.detail,
        "prerequisites": result.prerequisites,
    }
