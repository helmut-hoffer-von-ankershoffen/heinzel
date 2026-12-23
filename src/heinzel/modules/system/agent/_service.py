"""Service of the agent module."""

__lazy_modules__ = [
    "heinzel.modules.system.agent._earlier_skills",
    "heinzel.modules.system.agent._models",
]

import hashlib
import logging
import shutil
from datetime import UTC, datetime
from importlib.resources import as_file, files
from pathlib import Path

from heinzel import HeinzelError, Progress
from heinzel.kernel._logging import log_event
from heinzel.modules.system.agent._earlier_skills import EARLIER
from heinzel.modules.system.agent._models import AgentSettings, InstalledSkill, Skill

_log = logging.getLogger(__name__)

SKILL_FILE = "SKILL.md"
MARKER = ".heinzel-skill"
"""A file hz puts into each skill folder it makes: install replaces and uninstall removes only folders that carry it."""
_IGNORED = {MARKER, ".DS_Store"}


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
                    kept = _clear(target, skill.path)
                    shutil.copytree(skill.path, target)
                    (target / MARKER).write_text(f"{skill.name}\n{skill_digest(target)}\n", encoding="utf-8")
                    installed.append(InstalledSkill(name=skill.name, target=target, kept=kept))
                    advance(1)
        return installed

    def uninstall(self) -> list[InstalledSkill]:
        """Remove Heinzelmännchen's skills from every configured skill directory; other folders are left alone."""
        removed: list[InstalledSkill] = []
        for skill_dir in self._settings.skill_dirs:
            for skill in self.skills():
                target = skill_dir.expanduser() / skill.name
                if target.is_dir() and not target.is_symlink() and _is_ours(target, skill.path):
                    removed.append(InstalledSkill(name=skill.name, target=target, kept=_clear(target, skill.path)))
                elif target.exists():
                    log_event(_log, "agent.uninstall.kept", target=str(target), reason="not made by hz")
        return removed


def skill_digest(folder: Path) -> str | None:
    """The digest of a skill folder (relative paths and bytes; hz's mark and Finder's `.DS_Store` do not count).

    The rule is the one of `scripts/skill_digests.py`. A folder with a link inside has none.
    """
    whole = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.name not in _IGNORED):
        if path.is_symlink():
            return None
        if path.is_file():
            name = path.relative_to(folder).as_posix()
            whole.update(name.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return whole.hexdigest()


def _clear(target: Path, shipped: Path) -> Path | None:
    """Make room for a skill: a copy exactly as hz made it goes; anything else (edited, or replaced) is moved.

    It goes to `<skills folder>-kept/NAME-DATE`, beside the skills folder, so no coding agent reads it as a skill.
    """
    if target.is_symlink():
        target.unlink()
        return None
    if not target.exists():
        return None
    mark = target / MARKER
    made = set(mark.read_text(encoding="utf-8").split()) if mark.is_file() and not mark.is_symlink() else set[str]()
    if skill_digest(target) in {skill_digest(shipped), *EARLIER.get(shipped.name, frozenset()), *made}:
        shutil.rmtree(target)
        return None
    folder = target.parent.with_name(f"{target.parent.name}-kept")
    folder.mkdir(parents=True, exist_ok=True)
    kept = folder / f"{target.name}-{datetime.now(UTC):%Y%m%d-%H%M%S-%f}"
    return Path(shutil.move(target, kept))


def _is_ours(target: Path, shipped: Path) -> bool:
    """Whether hz made this folder: it has hz's mark, or it is a copy of a skill hz published (older installs)."""
    if target.is_symlink() or not target.is_dir():
        return False
    mark = target / MARKER
    if mark.is_file() and not mark.is_symlink():
        return True
    digest = skill_digest(target)
    return digest is not None and (digest == skill_digest(shipped) or digest in EARLIER.get(shipped.name, frozenset()))
