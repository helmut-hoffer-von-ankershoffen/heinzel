"""Mount module trees and construct their own-command and deprecated callbacks.

The entry module owns terminal collaborators. Resolve them there when constructing
commands to retain the CLI's existing monkeypatch boundaries.
"""

import inspect
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING, Any

import typer

from heinzel.heads import cli
from heinzel.heads._exposure import collapses, owns_path, restricts
from heinzel.heads.cli._progress import ConsoleProgress
from heinzel.kernel import ModuleRecord, OperationLet
from heinzel.kernel._discovery import core_names

if TYPE_CHECKING:
    from heinzel.kernel import _head_view


@dataclass(frozen=True, slots=True)
class Count:
    """How many commands a part of the tree holds, and how many of them are for experts only."""

    commands: int = 0
    expert: int = 0

    def __add__(self, other: "Count") -> "Count":
        """Both counts together."""
        return Count(self.commands + other.commands, self.expert + other.expert)

    @property
    def all_expert(self) -> bool:
        """Whether every command in it is for experts, so the part as a whole is too."""
        return self.commands > 0 and self.commands == self.expert


@dataclass
class _Mount:
    """Adds modules' operations and submodules to command groups, alphabetically, remembering each group.

    Outside expert mode, expert operations, and groups holding nothing else, are hidden: left out of help and shell
    completion, but they run when typed (ADR 0041). Inside a hidden group nothing is hidden, so its own help lists
    its commands. `plain` (the generated reference) lists everything and marks what is for experts.
    """

    kernel: "_head_view.HeadKernel"
    progress: ConsoleProgress
    footer: str | None
    plain: bool = False
    expert: bool = False
    groups: dict[str, typer.Typer] = field(default_factory=dict[str, typer.Typer])
    counts: dict[str, Count] = field(default_factory=dict[str, Count])
    only: frozenset[str] | None = None
    """The qualified names of the one command to mount and of the groups above it (`command_at`); None for all."""

    def __call__(self, parent: typer.Typer, qualname: str | None) -> Count:
        """Mount the operations and submodules of `qualname` (the top level for None) on `parent`; count them."""
        kernel, footer = self.kernel, self.footer
        entries: list[tuple[str, OperationLet | ModuleRecord]] = []
        if qualname is not None:
            record = kernel.module(qualname)
            # The operation named like its module is the group's own command, not one of its subcommands.
            entries += [(op.name, op) for op in _operations(kernel, record) if not owns_path(kernel, record, op)]
        entries += [(record.module.name, record) for record in kernel.children(qualname)]
        if self.only is not None:
            above = f"{qualname}." if qualname is not None else ""
            entries = [entry for entry in entries if above + entry[0] in self.only]
        count = Count()
        for _, entry in sorted(entries, key=lambda pair: pair[0]):
            match entry:
                case OperationLet():
                    expert = entry.audience == "expert"
                    summary = self.help(entry.summary, expert=expert)
                    detail = None
                    if not self.plain and (qualname, entry.name) == ("system", "update"):
                        detail = inspect.getdoc(entry.func)
                    parent.command(
                        name=entry.name,
                        help=detail or summary,
                        short_help=summary if detail else None,
                        epilog=footer,
                        hidden=self.hides(expert=expert),
                    )(self._command(entry, (qualname, entry.name)))
                    count += _count(entry)
                case ModuleRecord():
                    count += self._module(parent, qualname, entry)
        return count

    def ui(self, app: typer.Typer) -> None:
        """Mount the complete UI subtree without constructing unrelated operation schemas."""
        for record in self.kernel.children(None):
            if record.module.name == "ui":
                self._module(app, None, record)

    def hides(self, *, expert: bool) -> bool:
        """Whether a command or group for experts (when `expert`) is hidden in this tree."""
        return expert and not (self.expert or self.plain)

    def hint(self, group: typer.Typer, count: Count) -> None:
        """End a visible group's help with how many of its commands are hidden, like the start screen's."""
        if self.footer is not None and not count.all_expert and self.hides(expert=count.expert > 0):
            group.info.epilog = f"{self.footer}\n\n{cli.expert_hint(count.expert)}"

    def help(self, text: str, *, expert: bool) -> str:
        """Help text, marked as for experts in the generated reference."""
        return f"{cli.EXPERT_MARK} {text}" if expert and self.plain else text

    def _module(self, parent: typer.Typer, qualname: str | None, record: ModuleRecord) -> Count:
        operations = _operations(self.kernel, record)
        panel = (cli.CORE_PANEL if record.origin.builtin else cli.PLUGINS_PANEL) if qualname is None else None
        plugin = None if self.plain or qualname is not None else cli.plugin_line(record.origin)
        # A setup step never changes the module's command path: it runs as `hz setup <module>` (ADR 0032).
        if collapses(self.kernel, record) and operations:
            operation = operations[0]
            expert = operation.audience == "expert"
            summary = self.help(operation.summary, expert=expert)
            parent.command(
                name=record.module.name,
                help=summary,
                short_help=f"{summary}\n{plugin}" if plugin else None,
                epilog=self.footer,
                rich_help_panel=panel,
                hidden=self.hides(expert=expert),
            )(self._command(operation, (record.qualname, operation.name)))
            return _count(operation)
        if not operations and not self.kernel.children(record.qualname):
            return Count()
        own = next((op for op in operations if owns_path(self.kernel, record, op)), None)
        group = typer.Typer(
            name=record.module.name,
            epilog=self.footer,
            cls=cli.SortedGroup,
            no_args_is_help=own is None,
            invoke_without_command=own is not None,
        )
        self.groups[record.qualname] = group
        count = self(group, record.qualname)
        if own is not None:
            group.callback()(self._own(own, (record.qualname, own.name)))
            count += _count(own)
        if count.all_expert:
            # The group itself is what's hidden; whoever asks for its help or completes in it sees what it holds.
            for command_info in group.registered_commands:
                command_info.hidden = False
            for group_info in group.registered_groups:
                group_info.hidden = False
        self.counts[record.qualname] = count
        self.hint(group, count)
        summary = self.help(record.module.summary, expert=count.all_expert)
        short_help = f"{summary}\n{plugin}" if plugin else None
        parent.add_typer(
            group,
            cls=cli.SortedGroup,
            help=summary,
            rich_help_panel=panel,
            short_help=short_help,
            hidden=self.hides(expert=count.all_expert),
        )
        return count

    def aliases(self, app: typer.Typer) -> None:
        """Mount old command paths of renamed operations as hidden commands that name the new one (ADR 0051).

        A path a module now holds keeps its module's meaning: an alias never shadows a command that exists.
        """
        groups: dict[str, typer.Typer] = {}
        for record, operation in self.kernel.lets(OperationLet):
            if not operation.aliases or not self.kernel.available(operation.func) or restricts(operation.heads, "cli"):
                continue
            path = record.path if owns_path(self.kernel, record, operation) else (*record.path, operation.name)
            new = " ".join(("hz", *path))
            for alias in operation.aliases:
                *words, name = alias.split()
                if words and words[0] in {r.module.name for r in self.kernel.children(None)}:
                    continue
                parent = app
                for depth, word in enumerate(words):
                    key = " ".join(words[: depth + 1])
                    if key not in groups:
                        groups[key] = typer.Typer(name=word, cls=cli.SortedGroup, no_args_is_help=True)
                        parent.add_typer(groups[key], name=word, cls=cli.SortedGroup, hidden=True)
                    parent = groups[key]
                parent.command(name=name, help=f"Deprecated: {new} runs it now.", epilog=self.footer)(
                    self._deprecated(operation, (record.qualname, operation.name), f"hz {alias}", new)
                )

    def _deprecated(
        self, operation: OperationLet, key: tuple[str | None, str], old: str, new: str
    ) -> Callable[..., None]:
        """The command of an old path: one line on stderr naming the new command, then the operation."""
        run = self._command(operation, key)

        def deprecated(**kwargs: Any) -> None:  # noqa: ANN401 - forwarded to the operation
            cli.err_console.print(
                f"{old} is deprecated and goes in the next minor release; use {new}.",
                style="yellow",
                highlight=False,
                soft_wrap=True,
            )
            run(**kwargs)

        deprecated.__signature__ = inspect.signature(run)  # type: ignore[attr-defined]  # Typer reads it
        deprecated.__doc__ = run.__doc__
        return deprecated

    def _own(self, operation: OperationLet, key: tuple[str | None, str]) -> Callable[..., None]:
        """The callback of a group that runs its module's own operation when called without a subcommand."""
        run = self._command(operation, key)

        def own(ctx: typer.Context, **kwargs: Any) -> None:  # noqa: ANN401 - forwarded to the operation
            if ctx.invoked_subcommand is None:
                run(**kwargs)

        context = inspect.Parameter("ctx", inspect.Parameter.KEYWORD_ONLY, annotation=typer.Context)
        own.__signature__ = inspect.Signature([context, *inspect.signature(run).parameters.values()])  # type: ignore[attr-defined]  # Typer reads it
        own.__doc__ = run.__doc__
        return own

    def _command(self, operation: OperationLet, key: tuple[str | None, str]) -> Callable[..., None]:
        # The update notice follows every text output on stderr (ADR 0031); JSON never gets it.
        epilogue = None if key in cli.QUIET else partial(cli.print_notice, self.kernel, cli.err_console)
        prologue = partial(cli.print_changelog_header, self.kernel, cli.console) if key == cli.CHANGELOG else None
        return cli.command(
            self.kernel,
            operation,
            cli.console,
            cli.err_console,
            self.progress,
            prologue=prologue,
            epilogue=epilogue,
            module=key[0] or "",
        )


OF_THE_HEAD = frozenset({"app", "chat", "join", "setup", "ui"})
"""Top-level commands the head itself adds; a path that starts with one is looked up in the whole tree."""
MOVED = "system.runner.chat"
"""The one module whose group the head moves elsewhere (`hz chat`), so its own path runs nothing."""


ASK_ANYWAY = (("system", "daemon"), ("system", "serve"))
"""Core's groups that run or list what plugins bring, so nothing is won by loading those later."""


def looks_like_core(arguments: Sequence[str], *, completing: bool = False) -> bool:
    """Whether `arguments` look like a command of Core, judged by its package's name before anything is loaded.

    A guess: what isn't found among Core's commands loads every plugin then, so a wrong one costs time, not the answer.
    With `completing`, a shell asks what may follow these words; `known_alone` confirms the guess then.
    """
    if not arguments or arguments[0] not in core_names():
        return False
    if completing:
        return True
    of_the_head = arguments[0] in OF_THE_HEAD or tuple(arguments[:2]) in ASK_ANYWAY
    return not of_the_head and {"--help", "-h"}.isdisjoint(arguments)


def known_alone(kernel: "_head_view.HeadKernel", words: Sequence[str]) -> bool:
    """Whether a kernel with only Core loaded knows all that may follow `words`, which begin inside a group of Core.

    No plugin's module ever stands below one of Core's (`ModuleNames`). What a plugin can still do is provide a service
    that an operation of Core lacks, which then appears.
    """
    if words[0] not in {record.module.name for record in kernel.children(None)}:
        return False
    below = (let for owner, let in kernel.lets(OperationLet) if owner.path[0] == words[0])
    return all(kernel.available(let.func) for let in below)


def command_at(kernel: "_head_view.HeadKernel", arguments: Sequence[str]) -> frozenset[str] | None:
    """The one command that `arguments` run and the groups above it, by qualified name; None to need the whole tree.

    Only a path of plain words from the first argument down to an operation counts, and no request for help: a typo,
    a group, an old name and the commands the head adds itself keep the whole tree with its suggestions and aliases.
    `hz --version` alone runs no command, so it needs none.
    """
    if list(arguments) in (["--version"], ["-V"]):
        return frozenset()
    if not arguments or arguments[0] in OF_THE_HEAD or not {"--help", "-h"}.isdisjoint(arguments):
        return None
    above: ModuleRecord | None = None
    taken: list[str] = []
    for word in arguments:
        named = _operations(kernel, above, word) if above is not None else []
        record = next((r for r in kernel.children(above.qualname if above else None) if r.module.name == word), None)
        if named and record is None and above is not None:
            return None if owns_path(kernel, above, named[0]) else frozenset({*taken, f"{above.qualname}.{word}"})
        if named or record is None or record.qualname == MOVED:
            return None
        taken.append(record.qualname)
        if collapses(kernel, record):
            return frozenset(taken) if _operations(kernel, record) else None
        above = record
    return None


def only_reads(kernel: "_head_view.HeadKernel", only: frozenset[str]) -> bool:
    """Whether the command that `command_at` found declares that it changes nothing; a group run as one: all of it."""
    command = max(only, key=len, default="")  # what is above it begins its name
    lets = kernel.lets(OperationLet)
    return all(let.read_only for owner, let in lets if command in {owner.qualname, f"{owner.qualname}.{let.name}"})


def _count(operation: OperationLet) -> Count:
    return Count(1, int(operation.audience == "expert"))


def _operations(kernel: "_head_view.HeadKernel", record: ModuleRecord, name: str | None = None) -> list[OperationLet]:
    """The operations of `record` that the CLI has; with `name` the one so named, without a look at what others need."""
    return [
        let
        for owner, let in kernel.lets(OperationLet)
        if owner.qualname == record.qualname
        and name in {None, let.name}
        and kernel.available(let.func)
        and not restricts(let.heads, "cli")
    ]


Mount = _Mount
CommandMount = _Mount
