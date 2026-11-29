"""The setup, playbook and skill registrations of `Module` (refactor 0.9.59, K1e2; ADR 0032, 0037, 0061).

`heinzel.kernel._module.Module` inherits them and stays the published class. They read `SETUP_PHASES`, `templates_in`
and `skills_in` on `heinzel.kernel._module` at call time when it is loaded, so setting one there (a test's
`monkeypatch`) still applies.
"""

import inspect
import sys
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast, overload

from heinzel.services.ai._playbook_setup import PlaybookSetup
from heinzel.services.ai._playbook_templates import templates_in
from heinzel.services.ai._skill_runtime import skills_in
from heinzel.services.core._config import ConfigEditor
from heinzel.services.core._prompter import Prompter
from heinzel.spec._basic_lets import SETUP_PHASES, Let, SetupLet, SetupPhase
from heinzel.spec._playbook_declarations import AssetType, ChatDraftTemplate, ContractTemplate, PlaybookLet
from heinzel.spec._skill_declarations import SkillLet

_PUBLISHED_MODULE = "heinzel.kernel._module"


def _published[T](name: str, default: T) -> T:
    """`name` on the published path when that module is loaded, else `default`: read on every call."""
    published = sys.modules.get(_PUBLISHED_MODULE)
    return default if published is None else cast("T", vars(published).get(name, default))


class AiRegistrations:
    """`Module`'s declarations of its setup step, its playbook and its skills."""

    name: str
    _lets: list[Let]

    if TYPE_CHECKING:

        def add(self, let: Let) -> None:
            """Advertise a let; `Module.add`."""

    @overload
    def setup[F: Callable[..., Any]](self, func: F, /) -> F: ...

    @overload
    def setup[F: Callable[..., Any]](
        self, /, *, required: bool = False, phase: SetupPhase = "connect"
    ) -> Callable[[F], F]: ...

    def setup[F: Callable[..., Any]](
        self, func: F | None = None, /, *, required: bool = False, phase: SetupPhase = "connect"
    ) -> F | Callable[[F], F]:
        """Advertise the module's interactive setup step (ADR 0032): `hz setup <module>`, and part of `hz setup`.

        The function asks for `Prompter` and whatever else it needs by type, like an operation, and writes through
        `ConfigEditor` and `Credentials`. Its docstring is required: the first line introduces the step.

        Args:
            func: The function, when used as a bare decorator.
            required: `hz setup` runs it without offering to skip it; optional steps can be skipped.
            phase: Where in `hz setup` it runs: `identity`, `membership`, `connect` (the default: tools, credentials,
                bindings), `work` or `run` (ADR 0032, amended).

        Raises:
            ValueError: If the docstring is missing, the phase unknown, or the module already has a step.
        """
        phases = _published("SETUP_PHASES", SETUP_PHASES)
        if phase not in phases:
            msg = f"Setup phase {phase!r} is not one of {', '.join(phases)}"
            raise ValueError(msg)

        def decorate(target: F) -> F:
            summary = inspect.getdoc(target)
            if not summary:
                msg = f"Setup step {target.__qualname__} needs a docstring; it introduces the step."
                raise ValueError(msg)
            self.add(
                SetupLet(name=self.name, func=target, summary=summary.splitlines()[0], required=required, phase=phase)
            )
            return target

        return decorate(func) if func is not None else decorate

    def playbook(  # noqa: PLR0913 - independent playbook declarations remain explicit
        self,
        summary: str,
        *,
        assets: Iterable[AssetType] = (),
        templates: Iterable[Path | ContractTemplate] = (),
        chat_drafts: Iterable[ChatDraftTemplate] = (),
        defaults: Mapping[str, Any] | None = None,
        setup: bool = True,
    ) -> PlaybookLet:
        """Advertise the module's playbook (ADR 0037): asset types, template contracts and recommended settings.

        Data only, one per module: `hz heinzel playbooks` lists it, `hz heinzel discover` evaluates its hints
        through read-only capability handles, and `hz heinzel new --template <module>:<name>` writes its templates.
        Unless `setup` is False, it also declares the module's setup step (ADR 0032): `hz setup <module>` and
        `hz setup` propose the recommended settings, the assets the hints find and the templates, and apply only what
        the person accepts. A module with its own setup step passes `setup=False` and asks for `PlaybookSetup` in it.

        Args:
            summary: What the playbook is for, in one sentence.
            assets: The asset types it knows, with discovery hints.
            templates: Template contracts: `ContractTemplate`s, `*.prose.md` files or directories of them, typically
                `Path(__file__).parent / "templates"`; read now, at import.
            chat_drafts: Bounded untrusted text for chat preview and proposals, never legacy workflow templates.
            defaults: Recommended settings by `<section>.<key>`, e.g. `{"capabilities.tracker": "github"}`.
            setup: Declare the module's setup step that walks through the playbook.

        Raises:
            ValueError: If the playbook is malformed or the module already has one.
            OSError: If a template file can't be read.
        """
        if setup and any(isinstance(existing, SetupLet) for existing in self._lets):
            msg = (
                f"Module {self.name!r} already has a setup step; pass module.playbook(..., setup=False) and ask "
                "for heinzel.kernel.PlaybookSetup in it"
            )
            raise ValueError(msg)
        let = PlaybookLet(
            name=self.name,
            summary=summary,
            assets=tuple(assets),
            templates=_published("templates_in", templates_in)(templates),
            chat_drafts=tuple(chat_drafts),
            defaults=dict(defaults or {}),
        )
        self.add(let)
        if setup:

            def walk(playbooks: PlaybookSetup, prompter: Prompter, editor: ConfigEditor) -> None:
                playbooks.run(let, prompter, editor)

            walk.__doc__ = f"Playbook: {let.summary}"
            walk.__qualname__ = f"{self.name}.playbook_setup"
            self.setup(walk)
        return let

    def skill(self, source: Path) -> tuple[SkillLet, ...]:
        """Offer skills (ADR 0061): a skill's directory with a `SKILL.md`, or a directory of them.

        Data only, read and checked now, at import: `hz system skill list` lists them, Pydantic AI turns and MCP
        clients read them through `Skills`, and `hz system skill export` hands chosen ones to Claude Code. Of two
        modules offering a skill of the same name, the more specific layer of the person's stack wins (ADR 0040); a
        plugin outside the stack never hides a core skill. Scripts a skill ships are text: nothing in hz runs them.

        Example:
            ```python
            module.skill(Path(__file__).parent / "skills")
            ```

        Raises:
            ValueError: If a skill breaks a rule of ADR 0061 (frontmatter, sizes, text only, links, a secret, its
                name), or the module already offers a skill of that name.
        """
        lets: list[SkillLet] = []
        for skill, directory in _published("skills_in", skills_in)(source):
            let = SkillLet(name=skill.name, skill=skill, directory=directory)
            self.add(let)
            lets.append(let)
        return tuple(lets)
