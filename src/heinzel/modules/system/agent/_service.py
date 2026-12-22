"""Service of the agent module."""

__lazy_modules__ = [
    "heinzel.modules.system.agent._models",
]

import shutil
from importlib.resources import as_file, files
from pathlib import Path

from heinzel import HeinzelError, Progress
from heinzel.modules.system.agent._models import AgentSettings, InstalledSkill, Skill

SKILL_FILE = "SKILL.md"
MARKER = ".heinzel-skill"
"""A file hz puts into each skill folder it makes: install replaces and uninstall removes only folders that carry it."""


def parse_frontmatter(text: str) -> dict[str, str]:
    """Read the flat `key: value` frontmatter of a SKILL.md; enough for name and description."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    fields: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return fields
        key, sep, value = line.partition(":")
        if sep and not key.startswith(" "):
            fields[key.strip()] = value.strip()
    return {}


def bundled_skills_dir() -> Path:
    """Where the bundled skills are: inside the installed package, or `agent-skills/skills` in a checkout.

    Raises:
        HeinzelError: If the skills are not part of this installation.
    """
    with as_file(files("heinzel").joinpath("skills")) as packaged:
        if packaged.is_dir():
            return packaged
    source_tree = Path(__file__).resolve().parents[5] / "agent-skills" / "skills"
    if source_tree.is_dir():
        return source_tree
    msg = "Heinzelmännchen's skills are not packaged with this installation."
    raise HeinzelError(msg)


class AgentService:
    """Lists Heinzelmännchen's skills and installs them for coding agents."""

    def __init__(self, settings: AgentSettings, progress: Progress, skills_dir: Path | None = None) -> None:
        """Create the service; settings and progress are injected."""
        self._settings = settings
        self._progress = progress
        self._skills_dir = skills_dir

    def skills(self) -> list[Skill]:
        """The skills that ship with Heinzelmännchen."""
        root = self._skills_dir or bundled_skills_dir()
        skills: list[Skill] = []
        for skill_file in sorted(root.glob(f"*/{SKILL_FILE}")):
            meta = parse_frontmatter(skill_file.read_text(encoding="utf-8"))
            skills.append(
                Skill(
                    name=meta.get("name", skill_file.parent.name),
                    description=meta.get("description", ""),
                    path=skill_file.parent,
                )
            )
        return skills

    def install(self, *, replace: bool = False) -> list[InstalledSkill]:
        """Copy every skill into every configured skill directory, replacing the copies hz made earlier.

        A folder of the same name that hz did not make (it has no hz mark and is not an unchanged copy of the skill)
        is refused before anything is copied, unless `replace` says to replace it.

        Raises:
            HeinzelError: If a folder of a skill's name is not hz's and `replace` is not set.
        """
        skills = self.skills()
        foreign = [
            target
            for skill_dir in self._settings.skill_dirs
            for skill in skills
            if (target := skill_dir.expanduser() / skill.name).exists() and not _is_ours(target, skill.path)
        ]
        if foreign and not replace:
            msg = (
                f"{', '.join(str(path) for path in foreign)} {'is' if len(foreign) == 1 else 'are'} not made by hz; "
                "nothing was changed. Move it away, or run `hz system agent install --replace` to replace it."
            )
            raise HeinzelError(msg)
        installed: list[InstalledSkill] = []
        with self._progress.task("Installing skills", total=len(skills) * len(self._settings.skill_dirs)) as advance:
            for skill_dir in self._settings.skill_dirs:
                base = skill_dir.expanduser()
                for skill in skills:
                    target = base / skill.name
                    if target.is_symlink():
                        target.unlink()
                    elif target.exists():
                        shutil.rmtree(target)
                    shutil.copytree(skill.path, target)
                    (target / MARKER).write_text(f"{skill.name}\n", encoding="utf-8")
                    installed.append(InstalledSkill(name=skill.name, target=target))
                    advance(1)
        return installed

    def uninstall(self) -> list[InstalledSkill]:
        """Remove Heinzelmännchen's skills from every configured skill directory; other folders are left alone."""
        removed: list[InstalledSkill] = []
        for skill_dir in self._settings.skill_dirs:
            for skill in self.skills():
                target = skill_dir.expanduser() / skill.name
                if target.is_dir() and not target.is_symlink() and _is_ours(target, skill.path):
                    shutil.rmtree(target)
                    removed.append(InstalledSkill(name=skill.name, target=target))
        return removed


def _is_ours(target: Path, shipped: Path) -> bool:
    """Whether hz made this folder: it carries hz's mark, or it is an unchanged copy of the skill (older installs)."""
    if target.is_symlink() or not target.is_dir():
        return False
    mark = target / MARKER
    if mark.is_file() and not mark.is_symlink():
        return True
    return _same_tree(target, shipped)


def _same_tree(first: Path, second: Path) -> bool:
    """Whether both folders hold the same files with the same bytes (links count as different)."""
    listed = [
        sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.name != MARKER) for root in (first, second)
    ]
    if listed[0] != listed[1]:
        return False
    for name in listed[0]:
        one, other = first / name, second / name
        if one.is_symlink() or other.is_symlink() or one.is_dir() != other.is_dir():
            return False
        if one.is_file() and one.read_bytes() != other.read_bytes():
            return False
    return True
