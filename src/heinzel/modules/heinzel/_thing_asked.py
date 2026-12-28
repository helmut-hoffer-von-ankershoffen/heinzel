"""What a Heinzel can ask of the files in its chat and in the shared space: the tools as the AI reads them (ADR 0214).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from pydantic import Field, JsonValue

from heinzel.spec._model import BaseModel


class Read(BaseModel):
    """What `file_read` takes."""

    file: str = Field(max_length=1000)
    path: str = Field(default="", max_length=1000)
    page: int = Field(default=1, ge=1)
    to: int | None = Field(default=None, ge=1)
    look: bool = False
    words: list[str] = Field(default_factory=list, max_length=10)


class Find(BaseModel):
    """What `file_find` takes."""

    file: str = Field(max_length=1000)
    words: list[str] = Field(default_factory=list, max_length=10)
    below: str = Field(default="", max_length=1000)


def file_tools() -> list[dict[str, JsonValue]]:
    """Reading a file, finding words in files, and counting a term."""
    file: JsonValue = {
        "type": "string",
        "description": "Its id under `things` or `pointed`, as f-7k2m9q, or its name; `files`: the shared space.",
    }
    words: dict[str, JsonValue] = {"type": "array", "items": {"type": "string"}, "maxItems": 10}
    path: JsonValue = {
        "type": "string",
        "description": "Only for a folder: which file in it, as file_find names it.",
    }
    return [
        _tool(
            "file_read",
            "Read a file of this chat, or one in a folder of this chat: the words of its pages, a photo as a "
            "picture, a table with its columns added up by hz. It says how much of it you got. Before you say all, "
            "none or how many of a table, check each row first, and don't mention that you did.",
            {
                "file": file,
                "path": path,
                "page": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "From which page on, or from which row of a table.",
                },
                "to": {"type": "integer", "minimum": 1, "description": "Up to which page."},
                "look": {
                    "type": "boolean",
                    "description": "true: see the page or photo itself, larger, for small print, a drawing or a "
                    "signature.",
                },
                "words": words | {"description": "Only for a table: just the rows with one of these words."},
            },
            ["file"],
        ),
        _tool(
            "file_find",
            "Find which files of your person say something: in `files`, where they and the Heinzels keep theirs "
            "and no other search looks, or in a folder. Also words in one file, with their pages. Without words it "
            "lists a folder, the newest file first.",
            {
                "file": file,
                "words": words | {"description": "Each is looked for as it is, in the language of the file."},
                "below": {"type": "string", "description": "Only for a folder: just this part of it."},
            },
            ["file"],
        ),
        _tool(
            "date_count",
            "Count a term: the day so many days, weeks, months or years after a day, or before it. Never do that "
            "yourself.",
            {
                "day": {"type": "string", "format": "date", "description": "The day it begins with: 2026-12-31."},
                "amount": {"type": "integer", "minimum": 0},
                "unit": {"type": "string", "enum": ["days", "weeks", "months", "years"]},
                "before": {"type": "boolean", "description": "true: count back."},
            },
            ["day", "amount", "unit"],
        ),
    ]


def _tool(name: str, description: str, takes: dict[str, JsonValue], needs: list[JsonValue]) -> dict[str, JsonValue]:
    schema: dict[str, JsonValue] = {"type": "object", "properties": takes, "required": needs}
    return {"name": name, "description": description, "schema": schema | {"additionalProperties": False}}


__all__ = ["Find", "Read", "file_tools"]
