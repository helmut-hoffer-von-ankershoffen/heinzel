"""Backward-compatible skill API (ADR 0061)."""

import re
import stat
import sys as _sys
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import ModuleType as _ModuleType
from typing import Annotated, Literal, cast

import yaml
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, ValidationError

import heinzel.services.ai._skill_files as _files
import heinzel.services.ai._skill_runtime as _runtime
import heinzel.spec._skill_declarations as _declarations
import heinzel.spec._text as _text_helpers
from heinzel.kernel._lets import Let

__all__ = [
    "HINT_KEYS",
    "MAX_DEPTH",
    "MAX_DESCRIPTION",
    "MAX_FILE",
    "MAX_FILES",
    "MAX_FRONTMATTER",
    "MAX_HINT",
    "MAX_INDEX",
    "MAX_INDEX_ENTRIES",
    "MAX_LOAD",
    "MAX_NAME",
    "MAX_READ",
    "MAX_SKILL_FILE",
    "MAX_TOTAL",
    "RESERVED_PREFIXES",
    "SKILL_FILE",
    "SKILL_NAME",
    "AfterValidator",
    "Annotated",
    "BaseModel",
    "Callable",
    "Collection",
    "ConfigDict",
    "Field",
    "Let",
    "Literal",
    "LoadedSkill",
    "Path",
    "PurePosixPath",
    "Sequence",
    "Skill",
    "SkillEntry",
    "SkillFile",
    "SkillKind",
    "SkillLet",
    "SkillName",
    "SkillSource",
    "Skills",
    "StringConstraints",
    "ValidationError",
    "cast",
    "clean_text",
    "dataclass",
    "fingerprint",
    "name_problem",
    "re",
    "read_beneath",
    "read_skill",
    "read_skill_file",
    "redact_emails",
    "skill_frame",
    "skill_instructions",
    "skill_text",
    "skill_tools",
    "skills_in",
    "stat",
    "yaml",
]

fingerprint = _runtime.fingerprint
read_beneath = _runtime.read_beneath
read_skill = _runtime.read_skill
read_skill_file = _runtime.read_skill_file
skill_frame = _runtime.skill_frame
skill_instructions = _runtime.skill_instructions
skill_text = _runtime.skill_text
skill_tools = _runtime.skill_tools
skills_in = _runtime.skills_in
HINT_KEYS = _declarations.HINT_KEYS
MAX_DEPTH = _declarations.MAX_DEPTH
MAX_DESCRIPTION = _declarations.MAX_DESCRIPTION
MAX_FILE = _declarations.MAX_FILE
MAX_FILES = _declarations.MAX_FILES
MAX_FRONTMATTER = _declarations.MAX_FRONTMATTER
MAX_HINT = _declarations.MAX_HINT
MAX_INDEX = _declarations.MAX_INDEX
MAX_INDEX_ENTRIES = _declarations.MAX_INDEX_ENTRIES
MAX_LOAD = _declarations.MAX_LOAD
MAX_NAME = _declarations.MAX_NAME
MAX_READ = _declarations.MAX_READ
MAX_SKILL_FILE = _declarations.MAX_SKILL_FILE
MAX_TOTAL = _declarations.MAX_TOTAL
RESERVED_PREFIXES = _declarations.RESERVED_PREFIXES
SKILL_FILE = _declarations.SKILL_FILE
SKILL_NAME = _declarations.SKILL_NAME
LoadedSkill = _declarations.LoadedSkill
Skill = _declarations.Skill
SkillEntry = _declarations.SkillEntry
SkillFile = _declarations.SkillFile
SkillKind = _declarations.SkillKind
SkillLet = _declarations.SkillLet
SkillName = _declarations.SkillName
Skills = _declarations.Skills
SkillSource = _declarations.SkillSource
name_problem = _declarations.name_problem
clean_text = _text_helpers.clean_text
redact_emails = _text_helpers.redact_emails


_KINDS = _declarations.KINDS
_IGNORED = _declarations.IGNORED
_SECRETS = _declarations.SECRETS
_relative = _declarations.relative_path
_problems = _declarations.validation_problems
_walk = _runtime.walk
_entry_kind = _runtime.entry_kind
_text = _runtime.decode_text
_visible = _runtime.visible
_no_secret = _runtime.no_secret
_frontmatter = _runtime.frontmatter
_hints = _runtime.hints
_hint = _runtime.hint
_scalar = _runtime.scalar
_DIRECTORY = _runtime.DIRECTORY
_NOFOLLOW = _runtime.NOFOLLOW
_NONBLOCK = _runtime.NONBLOCK
_is_link = _runtime.is_link
_read_parts = _runtime.read_parts
_read_regular = _runtime.read_regular
_sha = _runtime.sha256_hex


# Explicit legacy globals read by the extracted implementations.
_PATCH_POINTS: dict[str, tuple[tuple[_ModuleType, str], ...]] = {
    "HINT_KEYS": ((_runtime, "HINT_KEYS"),),
    "MAX_DEPTH": ((_runtime, "MAX_DEPTH"),),
    "MAX_FILE": ((_runtime, "MAX_FILE"),),
    "MAX_FILES": ((_runtime, "MAX_FILES"),),
    "MAX_FRONTMATTER": ((_runtime, "MAX_FRONTMATTER"),),
    "MAX_HINT": ((_runtime, "MAX_HINT"),),
    "MAX_INDEX": ((_runtime, "MAX_INDEX"),),
    "MAX_INDEX_ENTRIES": ((_runtime, "MAX_INDEX_ENTRIES"),),
    "MAX_NAME": ((_declarations, "MAX_NAME"),),
    "MAX_READ": ((_runtime, "MAX_READ"),),
    "MAX_SKILL_FILE": (
        (_declarations, "MAX_SKILL_FILE"),
        (_runtime, "MAX_SKILL_FILE"),
    ),
    "MAX_TOTAL": ((_runtime, "MAX_TOTAL"),),
    "PurePosixPath": (
        (_declarations, "PurePosixPath"),
        (_files, "PurePosixPath"),
    ),
    "RESERVED_PREFIXES": ((_declarations, "RESERVED_PREFIXES"),),
    "SKILL_FILE": ((_runtime, "SKILL_FILE"),),
    "SKILL_NAME": ((_declarations, "SKILL_NAME"),),
    "Skill": (
        (_declarations, "Skill"),
        (_runtime, "Skill"),
    ),
    "SkillFile": (
        (_declarations, "SkillFile"),
        (_runtime, "SkillFile"),
    ),
    "_DIRECTORY": ((_files, "_DIRECTORY"), (_files, "DIRECTORY")),
    "_IGNORED": ((_runtime, "IGNORED"),),
    "_KINDS": ((_runtime, "KINDS"),),
    "_NOFOLLOW": ((_files, "_NOFOLLOW"), (_files, "NOFOLLOW")),
    "_NONBLOCK": ((_files, "_NONBLOCK"), (_files, "NONBLOCK")),
    "_SECRETS": ((_runtime, "SECRETS"),),
    "_entry_kind": ((_runtime, "entry_kind"),),
    "_frontmatter": ((_runtime, "frontmatter"),),
    "_hint": ((_runtime, "hint"),),
    "_hints": ((_runtime, "hints"),),
    "_is_link": (
        (_runtime, "is_link"),
        (_files, "_is_link"),
        (_files, "is_link"),
    ),
    "_no_secret": ((_runtime, "no_secret"),),
    "_problems": (
        (_declarations, "validation_problems"),
        (_runtime, "validation_problems"),
    ),
    "_read_parts": ((_files, "_read_parts"), (_files, "read_parts")),
    "_read_regular": ((_files, "_read_regular"), (_files, "read_regular")),
    "_scalar": ((_runtime, "scalar"),),
    "_sha": (
        (_runtime, "sha256_hex"),
        (_files, "_sha"),
        (_files, "sha256_hex"),
    ),
    "_text": ((_runtime, "decode_text"),),
    "_visible": ((_runtime, "visible"),),
    "_walk": ((_runtime, "walk"),),
    "clean_text": ((_runtime, "clean_text"),),
    "fingerprint": (
        (_runtime, "fingerprint"),
        (_files, "fingerprint"),
    ),
    "name_problem": (
        (_declarations, "name_problem"),
        (_runtime, "name_problem"),
    ),
    "re": ((_declarations, "re"),),
    "read_beneath": (
        (_runtime, "read_beneath"),
        (_files, "read_beneath"),
    ),
    "read_skill": ((_runtime, "read_skill"),),
    "redact_emails": ((_runtime, "redact_emails"),),
    "skill_frame": ((_runtime, "skill_frame"),),
    "stat": (
        (_runtime, "stat"),
        (_files, "stat"),
    ),
    "yaml": ((_runtime, "yaml"),),
}


class _CompatibilityModule(_ModuleType):
    """Keep legacy patch points synchronized, including deletion and restoration."""

    def __setattr__(self, name: str, value: object) -> None:
        for leaf, target in _PATCH_POINTS.get(name, ()):
            setattr(leaf, target, value)
        super().__setattr__(name, value)

    def __delattr__(self, name: str) -> None:
        super().__delattr__(name)
        for leaf, target in _PATCH_POINTS.get(name, ()):
            delattr(leaf, target)


_sys.modules[__name__].__class__ = _CompatibilityModule
