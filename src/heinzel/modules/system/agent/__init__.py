"""The agent module: Heinzelmännchen's Agent Skills and their installation for coding agents."""

from typing import Annotated

from pydantic import Field

from heinzel import Module
from heinzel.modules.system.agent._models import AgentSettings, InstalledSkill, Skill
from heinzel.modules.system.agent._service import AgentService

module = Module("agent", "Install the Heinzelmännchen skills for coding agents.")
module.settings(AgentSettings)
module.service(AgentService)


@module.operation
def skills(service: AgentService) -> list[Skill]:
    """List the Agent Skills that ship with Heinzelmännchen."""
    return service.skills()


@module.operation(read_only=False, agents="approve")
def install(
    service: AgentService,
    *,
    replace: Annotated[bool, Field(description="Replace a folder of the same name that hz did not make.")] = False,
) -> list[InstalledSkill]:
    """Copy Heinzelmännchen's skills into each configured agent skill directory.

    A folder of the same name that hz did not make is refused unless `replace` is set.
    """
    return service.install(replace=replace)


@module.operation(read_only=False, agents="approve")
def uninstall(service: AgentService) -> list[InstalledSkill]:
    """Remove Heinzelmännchen's skills from each configured agent skill directory."""
    return service.uninstall()


__all__ = ["AgentService", "AgentSettings", "InstalledSkill", "Skill", "module"]
