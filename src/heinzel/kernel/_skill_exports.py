"""Explicit public re-exports for the skills API."""

from heinzel.kernel.ai._skills import MAX_LOAD as MAX_SKILL_LOAD
from heinzel.kernel.ai._skills import (
    LoadedSkill,
    Skill,
    SkillEntry,
    SkillFile,
    SkillLet,
    Skills,
    SkillSource,
    read_skill,
    read_skill_file,
    skill_frame,
    skill_instructions,
    skill_text,
    skill_tools,
    skills_in,
)
from heinzel.kernel.ai._skills import name_problem as skill_name_problem

__all__ = [
    "MAX_SKILL_LOAD",
    "LoadedSkill",
    "Skill",
    "SkillEntry",
    "SkillFile",
    "SkillLet",
    "SkillSource",
    "Skills",
    "read_skill",
    "read_skill_file",
    "skill_frame",
    "skill_instructions",
    "skill_name_problem",
    "skill_text",
    "skill_tools",
    "skills_in",
]
