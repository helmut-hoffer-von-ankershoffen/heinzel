"""Public skill data and read-only service contract (ADR 0061)."""

import re
import sys
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal, cast

from pydantic import AfterValidator, ConfigDict, Field, StringConstraints, ValidationError

from heinzel.spec._basic_lets import Let
from heinzel.spec._model import BaseModel


def _published[T](contract: type[T]) -> type[T]:
    """Preserve resident public classes before building their dependents."""
    contract.__module__ = "heinzel.kernel.ai._skills"
    for path in ("heinzel.kernel.ai._skills",):
        resident = sys.modules.get(path)
        if resident is not None and contract.__name__ in vars(resident):
            return cast("type[T]", vars(resident)[contract.__name__])
    return contract


SKILL_FILE = "SKILL.md"
MAX_NAME = 64
MAX_DESCRIPTION = 1024
MAX_FRONTMATTER = 4 * 1024
MAX_SKILL_FILE = 64 * 1024
MAX_FILE = 200 * 1024
MAX_TOTAL = 1024 * 1024
MAX_FILES = 64
MAX_DEPTH = 4
MAX_HINT = 1024
MAX_LOAD = 24_000
"""Characters of a skill's body a turn gets from `load_skill`; the rest is cut."""
MAX_READ = 24_000
"""Characters of a skill's file a turn gets from `read_skill_file`; the rest is cut."""
MAX_INDEX_ENTRIES = 40
MAX_INDEX = 8_000
"""Characters of the skill index in a turn's instructions."""
SKILL_NAME = r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$"
RESERVED_PREFIXES = ("hz", "heinzel")
"""Names a skill can't start with: the core's Claude Code skills (`hz`, `hz-init`) and exported ones (`heinzel-*`)."""
HINT_KEYS = frozenset(
    {
        "license",
        "compatibility",
        "metadata",
        "allowed-tools",
        "disallowed-tools",
        "argument-hint",
        "disable-model-invocation",
        "user-invocable",
        "model",
    }
)
"""Frontmatter keys of the Agent Skills spec and of Claude Code that hz keeps as hints: shown, never applied."""
SkillKind = Literal["reference", "script", "asset", "template", "other"]
SkillSource = Literal["core", "plugin", "layer", "personal"]
"""Where a skill comes from, general to specific: the core, a plugin, a layer of the person's stack, their own."""
KINDS: dict[str, SkillKind] = {
    "references": "reference",
    "reference": "reference",
    "scripts": "script",
    "assets": "asset",
    "templates": "template",
}
IGNORED = frozenset({"__pycache__"})
SECRETS = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|\bgh[pousr]_[A-Za-z0-9]{36,}"
    r"|\bgithub_pat_[A-Za-z0-9_]{40,}"
    r"|\bxox[abprs]-[A-Za-z0-9-]{10,}"
    r"|\bAKIA[0-9A-Z]{16}\b"
    r"|\bsk-ant-[A-Za-z0-9_-]{20,}"
    r"|\bglpat-[A-Za-z0-9_-]{20,}"
    r"|\bAIza[0-9A-Za-z_-]{35}"
    r"|\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}"
    r"|\b[rs]k_live_[A-Za-z0-9]{20,}"
    r"|\bnpm_[A-Za-z0-9]{36}"
    r"|\bpypi-[A-Za-z0-9_-]{50,}"
)
"""What a secret looks like: a private key block or a common token prefix. A match refuses the skill."""
SkillName = Annotated[str, StringConstraints(pattern=SKILL_NAME, max_length=MAX_NAME)]


def relative_path(path: str) -> str:
    """`path` if it is a relative path with `/` that stays below its root.

    Raises:
        ValueError: If it is absolute, empty, holds NUL, or has a `.` or `..` part.
    """
    parts = PurePosixPath(path).parts
    if not parts or path.startswith("/") or "\x00" in path or any(part in {".", ".."} for part in path.split("/")):
        msg = f"{path!r} isn't a path below the skill's directory"
        raise ValueError(msg)
    return path


@_published
class SkillFile(BaseModel):
    """A file a skill ships beside its `SKILL.md`, by its path below the skill's directory."""

    model_config = ConfigDict(frozen=True)

    path: Annotated[str, AfterValidator(relative_path)] = Field(
        description="Path below the skill's directory, with `/`, e.g. `references/checklist.md`."
    )
    kind: SkillKind = Field(description="What it is, from its top directory: `scripts/` holds `script`s, and so on.")
    size: int = Field(ge=0, description="Size in bytes.")
    sha256: str = Field(description="SHA-256 of its content, so a file changed since import is refused.")


@_published
class Skill(BaseModel):
    """One skill: its frontmatter, its body and the files beside it, as read and checked at import."""

    model_config = ConfigDict(frozen=True)

    name: SkillName = Field(description="Lowercase words joined by dashes, e.g. `review-pull-request`.")
    description: Annotated[str, StringConstraints(min_length=1, max_length=MAX_DESCRIPTION)] = Field(
        description="When to use it, in one line."
    )
    body: str = Field(max_length=MAX_SKILL_FILE, description="The Markdown after the frontmatter.")
    hints: dict[str, str] = Field(
        default_factory=dict[str, str],
        description="Frontmatter keys of the spec and of Claude Code, such as `allowed-tools`: shown, never applied.",
    )
    files: tuple[SkillFile, ...] = Field(default=(), description="The files beside `SKILL.md`, by path.")
    fingerprint: str = Field(description="SHA-256 over every file's path and content, `SKILL.md` too.")
    skill_sha256: str = Field(default="", description="SHA-256 of `SKILL.md`, so one changed since import is refused.")

    def file(self, path: str) -> SkillFile | None:
        """The file at `path`, or None if the skill ships none there."""
        return next((file for file in self.files if file.path == path), None)


@_published
@dataclass(frozen=True, kw_only=True, slots=True)
class SkillLet(Let):
    """A skill a module offers (`module.skill`), named after it; consumed by `system.skill` (ADR 0061)."""

    skill: Skill
    directory: Path
    """The skill's directory, its files' root."""

    def __post_init__(self) -> None:
        """Check the skill's model again, so one built with `model_construct` can't skip its field rules.

        The checks of its files (sizes, text, secrets, links) are `read_skill`'s, which `module.skill` runs; a let
        built by hand from a `Skill` is the plugin's own responsibility, and every read checks its path again.

        Raises:
            ValueError: If the skill isn't valid or the let isn't named after it.
        """
        try:
            skill = Skill.model_validate(self.skill.model_dump())
        except ValidationError as exc:
            msg = f"Skill {self.skill.name!r} isn't valid: {validation_problems(exc)}"
            raise ValueError(msg) from exc
        if self.name != skill.name:
            msg = f"A skill let is named after its skill: {skill.name!r}, not {self.name!r}"
            raise ValueError(msg)
        if name_problem(skill.name):
            raise ValueError(name_problem(skill.name))
        object.__setattr__(self, "skill", skill)


@_published
class SkillEntry(BaseModel):
    """A skill as an index lists it: what it is called, when to use it, and where it comes from."""

    name: str = Field(description="The skill's name, e.g. `review-pull-request`.")
    description: str = Field(description="When to use it, in one line.")
    source: SkillSource = Field(description="Where it comes from: `core`, `plugin`, `layer` or `personal`.")
    module: str | None = Field(default=None, description="The module offering it; none for a personal skill.")
    fingerprint: str = Field(description="SHA-256 over its files, which a turn records when it reads the skill.")
    files: list[str] = Field(default_factory=list[str], description="Paths of the files beside its `SKILL.md`.")
    hints: dict[str, str] = Field(default_factory=dict[str, str], description="Frontmatter hints, never applied.")


@_published
class LoadedSkill(BaseModel):
    """A skill's body as an AI reads it: cleaned, cut, and with where it comes from."""

    name: str = Field(description="The skill's name.")
    source: SkillSource = Field(description="Where it comes from.")
    module: str | None = Field(default=None, description="The module offering it; none for a personal skill.")
    fingerprint: str = Field(description="SHA-256 over its files, for the record of what was read.")
    body: str = Field(description="The body, cleaned and cut at 24,000 characters.")
    files: list[str] = Field(default_factory=list[str], description="Paths `read_skill_file` can read.")


@_published
class Skills:
    """The skills in effect, read-only, for every AI path (ADR 0061); `system.skill` implements it.

    `allowed` names the skills the asker may use, a contract's `hz.uses` or the chat's set; None is the person, who
    may read every skill. A skill outside `allowed` is refused here, in code, whatever an index said.
    """

    def index(self, allowed: Collection[str] | None = None) -> list[SkillEntry]:
        """The skills in effect that `allowed` names, in name order."""
        raise NotImplementedError

    def load(self, name: str, allowed: Collection[str] | None = None) -> LoadedSkill:
        """The body of skill `name`, cleaned and cut.

        Raises:
            HeinzelError: If there is no such skill or `allowed` doesn't name it.
        """
        raise NotImplementedError

    def chat_allowed(self) -> list[str]:
        """The skills the chat may use (`[system.skill] chat`, the core's by default)."""
        raise NotImplementedError

    def read_file(self, name: str, path: str, allowed: Collection[str] | None = None) -> str:
        """The text of file `path` of skill `name`, cleaned; only a path the skill lists.

        Raises:
            HeinzelError: If there is no such skill or file, `allowed` doesn't name it, or the file changed.
        """
        raise NotImplementedError


class SkillFolders:
    """The folders of skills a person keeps elsewhere in hz, which count as their own (ADR 0237).

    Whoever keeps them says which are ready: one that waits for the person's yes is not among them.
    """

    def ready(self) -> list[Path]:
        """The folder of each skill of whoever is signed in."""
        raise NotImplementedError


def name_problem(name: str) -> str | None:
    """Why `name` can't name a skill, or None."""
    if not re.fullmatch(SKILL_NAME, name) or len(name) > MAX_NAME:
        return f"skill name {name!r} must be lowercase words joined by dashes, at most {MAX_NAME} characters"
    if name.startswith(RESERVED_PREFIXES):
        return f"skill name {name!r} can't start with {' or '.join(RESERVED_PREFIXES)}: those are hz's own"
    return None


def validation_problems(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(map(str, error['loc'])) or 'skill'}: {error['msg'].removeprefix('Value error, ')}"
        for error in exc.errors()
    )


# Keep serialized callable references on their established lookup paths.
for _callable, _legacy_name in (
    (relative_path, "_relative"),
    (validation_problems, "_problems"),
):
    _callable.__module__ = "heinzel.kernel.ai._skills"
    _callable.__name__ = _legacy_name
    _callable.__qualname__ = _legacy_name

name_problem.__module__ = "heinzel.kernel.ai._skills"
