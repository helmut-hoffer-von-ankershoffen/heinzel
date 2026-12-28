"""The places whose tools a Heinzel may use by itself, as they stand in a yes and on a card (ADR 0197). Records only.

A file of its own, which no published hz has loaded (ADR 0180): one that runs on after an update holds the older
`_job_models`, which know no places.
"""

from typing import Annotated, Literal

from pydantic import AfterValidator, ConfigDict, Field, StringConstraints

from heinzel.spec._model import BaseModel

_ONE_LINE = StringConstraints(pattern=r"^[^\x00-\x1f\x7f\x85\u2028\u2029]*$")
PlaceId = Annotated[
    str, StringConstraints(max_length=130, pattern=r"^(?:hz|(?:plugin|mcp):[A-Za-z0-9_][A-Za-z0-9._-]*)$")
]
"""Where tools come from: hz itself, one of its plugins, or an MCP server the person has set up."""


def _only_words(text: str) -> str:
    """`text`, if there is nothing in it but letters and digits of any script, blanks, dots and dashes.

    Raises:
        ValueError: If there is.
    """
    if not all(each.isalnum() or each in " .-" for each in text):
        msg = "A tool's words are letters, digits, blanks, dots and dashes"
        raise ValueError(msg)
    return text


ToolWords = Annotated[str, StringConstraints(min_length=1, max_length=60), AfterValidator(_only_words)]
"""What a tool is called, as words; nothing else goes in, for the name may be a stranger's."""


ToolMark = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class MayTools(BaseModel):
    """Use the tools of one place by itself: look there, and with `changes` prepare changes that wait for the person.

    hz fills in everything but `place` and `changes`, when it is asked for; it is what the person sees and approves.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["tools"] = Field(default="tools", description="This entry uses the tools of one place.")
    place: PlaceId = Field(
        description="Where they come from: `hz` itself, `plugin:NAME` or `mcp:NAME`, an MCP server set up in Claude."
    )
    changes: bool = Field(
        default=False,
        description="Whether it may also prepare changes there; each waits for the person's press. Otherwise it only "
        "looks.",
    )
    name: Annotated[str, _ONE_LINE] = Field(default="", max_length=130, description="The place's name; hz fills it in.")
    looks: list[ToolWords] = Field(
        default_factory=list[ToolWords], max_length=200, description="What it can look up there; hz fills it in."
    )
    prepares: list[ToolWords] = Field(
        default_factory=list[ToolWords], max_length=200, description="Which changes it can prepare; hz fills it in."
    )
    stamp: str = Field(
        default="",
        max_length=64,
        pattern=r"^[a-f0-9]*$",
        description="Which program or address stands behind an MCP server's name, as a digest; hz fills it in. "
        "Another one behind the same name needs another yes.",
    )
    behind: Annotated[str, _ONE_LINE] = Field(
        default="",
        max_length=200,
        description="The program with its arguments, or the address, behind an MCP server's name, with dots for each "
        "value that may be a key; hz fills it in.",
    )
    known: list[ToolMark] = Field(
        default_factory=list[ToolMark],
        max_length=200,
        description="The tools under `looks`, each by a digest of its name and, at an MCP server, of all it says of "
        "itself; hz fills it in. One that is new, or another one by now, is not in the yes: it waits for a press.",
    )


class JobPlace(BaseModel):
    """A place whose tools a Heinzel could use by itself here, once the person says yes on a card."""

    place: PlaceId = Field(description="What to ask for: `hz`, `plugin:NAME` or `mcp:NAME`.")
    name: str = Field(description="What a person calls it.")


__all__ = ["JobPlace", "MayTools", "PlaceId"]
