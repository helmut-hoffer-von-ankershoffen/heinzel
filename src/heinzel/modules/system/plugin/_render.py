"""How the CLI head presents plugin results."""

__lazy_modules__ = [
    "heinzel.modules.system.plugin._looks",
    "heinzel.modules.system.plugin._models",
    "heinzel.modules.system.plugin._refresh_models",
    "heinzel.modules.system.plugin._setup_models",
]

from rich.console import Group, RenderableType
from rich.markup import escape
from rich.table import Table
from rich.text import Text

from heinzel.kernel import HeadRefresh
from heinzel.modules.system.plugin._looks import PluginLook
from heinzel.modules.system.plugin._models import (
    PluginBinding,
    PluginChange,
    PluginInfo,
    PluginNeed,
    PluginRepair,
    PluginSearch,
    PluginUnpin,
)
from heinzel.modules.system.plugin._refresh_models import PluginRefresh
from heinzel.modules.system.plugin._setup_models import Checklist, SetupBind, SetupResult

RIGHTS = (
    "Plugins run with your rights. Community plugins are not reviewed by the Heinzelmännchen maintainers; "
    "add only those you trust (SECURITY.md)."
)
RESTART = "Every new hz command sees it now; restart a running `hz ui serve` or MCP server to load it there."


class _PasteableGroup(Group):
    """A rendered result with a command people need to paste exactly as shown."""

    soft_wrap = True


def render_unpin(result: PluginUnpin) -> RenderableType:
    """Show the unchanged installed version and a pasteable exact confirmation command."""
    return _PasteableGroup(
        Text(result.message),
        *(Text(command, no_wrap=True, overflow="ignore") for command in result.next),
    )


def render_refresh(result: PluginRefresh) -> RenderableType:
    """The state in one line, then the reason and the fix of a refusal."""
    lines = [Text(result.message)]
    if result.reason and result.reason != result.message:
        lines.append(Text(result.reason))
    if result.fix:
        lines.append(Text(result.fix, no_wrap=True, overflow="ignore"))
    return _PasteableGroup(*lines)


def render_search(result: PluginSearch) -> RenderableType:
    """A table of installable plugins, then any warnings and a reminder that plugins run with your rights."""
    table = Table(title="Installable plugins", expand=True)
    table.add_column("Plugin", overflow="fold")
    table.add_column("Stars", justify="right")
    table.add_column("Description", overflow="fold", ratio=2)
    table.add_column("hz system plugin add …", overflow="fold", ratio=3)
    for plugin in result.plugins:
        source = "[yellow]community, GitHub[/yellow]" if plugin.community else "[green]first-party[/green]"
        install = "(installed)" if plugin.installed else plugin.install_spec
        stars = "" if plugin.stars is None else str(plugin.stars)
        table.add_row(f"{escape(plugin.name)}\n{source}", stars, Text(plugin.description), Text(install))
    parts: list[RenderableType] = [table]
    parts.extend(Text(f"Warning: {warning}", style="yellow") for warning in result.warnings)
    parts.append(Text(RIGHTS, style="dim"))
    return Group(*parts)


def render_list(plugins: list[PluginInfo]) -> RenderableType:
    """A table of installed plugins: version, source, whether enabled, and what each brings."""
    if not plugins:
        return Text("No plugins installed. Find some with `hz system plugin search`.")
    table = Table(title="Installed plugins", expand=True)
    table.add_column("Plugin", overflow="fold")
    table.add_column("Version")
    table.add_column("Source", overflow="fold", ratio=2)
    table.add_column("Brings", overflow="fold", ratio=2)
    for plugin in plugins:
        state = "[green]enabled[/green]" if plugin.enabled else "[yellow]disabled[/yellow]"
        if plugin.error:
            state = "[red]fails to load[/red]"
        origin = "first-party" if plugin.first_party else (plugin.source_kind or "unknown")
        brings = [
            *plugin.modules,
            *plugin.capabilities,
            *(f"layer {layer.module}" for layer in plugin.layers),
            *(f"theme {theme}" for theme in plugin.themes),
        ]
        table.add_row(
            f"{escape(plugin.distribution)}\n{state}",
            f"{plugin.version}\n[green]{escape(plugin.offered)} offered[/green]" if plugin.offered else plugin.version,
            Text(
                f"{origin}: {where}"
                if (where := plugin.source_url or plugin.installed_from or plugin.source_path)
                else origin
            ),
            Text(", ".join(brings)),
        )
    lines = [f"{one.distribution} {one.offered} waits. {one.waits}" for one in plugins if one.offered and one.waits]
    return Group(table, *(Text(line) for line in [*lines, *_look_lines(plugins[0])]))


def render_look(result: PluginLook) -> RenderableType:
    """What the look came to, then each newer version and why it waits, and when hz looks next by itself."""
    lines = [result.message]
    for name, version in result.offered.items():
        why = result.waits.get(name)
        lines.append(f"{name} {version}" + (f" waits. {why}" if why else ""))
    if result.next_look is not None:
        lines.append(f"hz looks again by itself at {result.next_look.astimezone():%H:%M}.")
    return Group(*(Text(line) for line in lines))


def _look_lines(plugin: PluginInfo) -> list[str]:
    """The updater's looks, which are the same for every plugin: the last one, its error, and the next one."""
    lines: list[str] = []
    if plugin.look_error is not None:
        lines.append(f"The last look for new versions failed: {plugin.look_error}")
    elif plugin.last_look is not None:
        lines.append(f"The last look for new versions was at {plugin.last_look.astimezone():%H:%M}.")
    if plugin.next_look is not None:
        now = "`hz system plugin look` asks for it now."
        lines.append(f"It looks next at {plugin.next_look.astimezone():%H:%M}; {now}")
    elif plugin.no_look is not None:
        lines.append(plugin.no_look)
    return lines


def render_change(change: PluginChange) -> RenderableType:
    """For `add` without confirming: what would be installed and the command that confirms; otherwise what was done."""
    parts: list[RenderableType] = []
    if (candidate := change.candidate) is not None and not change.done and change.previewed:
        parts.append(Text("Not installed.", style="bold"))
        parts.extend(Text(f"To install later: {command}", no_wrap=True, overflow="ignore") for command in change.next)
        return _PasteableGroup(*parts)
    if (candidate := change.candidate) is not None and not change.done:
        table = Table.grid(padding=(0, 2))
        table.add_column(style="bold")
        table.add_column(overflow="fold")
        rows = {
            "Plugin": candidate.distribution or "unknown until installed",
            "Version": candidate.version or "unknown",
            "Publisher": candidate.publisher or "unknown",
            "Source": f"{'first-party, ' if candidate.first_party else ''}{candidate.source}: {candidate.url}",
            "Installs": candidate.requirement,
            "Summary": candidate.summary,
            "Needs": candidate.also,
        }
        if candidate.private:
            rows["Visibility"] = "private repository, read with your gh login"
        if candidate.installed_version:
            rows["Replaces"] = candidate.installed_version
        for label, value in rows.items():
            if value:
                table.add_row(label, Text(value))
        parts.append(table)
        parts.extend(Text(f"Warning: {warning}", style="yellow") for warning in candidate.warnings)
        if not candidate.first_party:
            parts.append(Text(RIGHTS, style="dim"))
        parts.append(Text("Not installed yet: this was a preview.", style="bold"))
        # Keep the receipt token on one pasteable output line even in narrow terminals.
        parts.extend(Text(f"To install: {command}", no_wrap=True, overflow="ignore") for command in change.next)
        return _PasteableGroup(*parts)
    if change.action == "add" and change.candidate is not None:
        version = f" {change.candidate.version}" if change.candidate.version else ""
        parts.extend(_need_lines(change.needs))
        parts.append(Text(f"✓ Installed {change.distribution or 'the plugin'}{version}.", style="green"))
        parts.append(
            _restart_line(change.restart)
            or Text("Open hz and click Restart now in the footer, or restart hz ui, to load it.")
        )
        parts.extend(Text(line) for line in _brings(change))
        parts.extend(_binding_lines(change.bindings))
    else:
        parts.extend(_done_lines(change))
    parts.extend(Text(f"Undo with: {command}", style="dim") for command in change.next)
    return Group(*parts)


def _done_lines(change: PluginChange) -> list[Text]:
    """What was carried out, and whether it needs a restart; a change that ran nothing says it in its own words."""
    if change.message:
        return [Text(f"✓ {change.message}", style="green")]
    done = {"add": "Added", "develop": "Added", "remove": "Removed", "enable": "Enabled", "disable": "Disabled"}
    lines = [Text(f"✓ {done[change.action]} {change.distribution or 'the plugin'}.", style="green")]
    if change.restart is not None or change.restart_required:
        lines.append(_restart_line(change.restart) or Text(RESTART, style="dim"))
    return lines


def _restart_line(restart: HeadRefresh | None) -> Text | None:
    """What restarting hz ui after the change did; None when it was not asked."""
    if restart is None:
        return None
    if restart.status == "verified":
        return Text("Restarted hz ui; the plugin is loaded.", style="green")
    if restart.status == "not-installed":
        return Text(
            "hz ui is not running as a service; nothing was restarted. Restart a running `hz ui serve` to load it."
        )
    return Text(restart.detail or "hz ui did not restart. Run `hz ui restart`.", style="yellow")


def render_repair(repair: PluginRepair) -> RenderableType:
    """Each required plugin a repair installed, updated or couldn't install, then what it means."""
    return Group(*_need_lines(repair.needs), *_binding_lines(repair.bindings), Text(repair.message, style="bold"))


def _binding_lines(bindings: list[PluginBinding]) -> list[Text]:
    """One line per recommended connector binding, with what the add did, and how to undo those it set."""
    lines: list[Text] = []
    for binding in bindings:
        if binding.state == "written":
            lines.append(
                Text(f"✓ {binding.capability} → {binding.adapter}, as {binding.by} recommends.", style="green")
            )
        elif binding.state == "kept":
            lines.append(
                Text(
                    f"Kept {binding.capability} ({binding.reason}); {binding.by} recommends {binding.adapter}.",
                    style="dim",
                )
            )
        elif binding.state == "conflict":
            lines.append(Text(f"Choose who serves {binding.capability}: {binding.reason}.", style="yellow"))
        else:
            lines.append(Text(f"{binding.capability} → {binding.adapter}: not set ({binding.reason}).", style="dim"))
    for by in dict.fromkeys(b.by for b in bindings if b.state == "written"):
        lines.append(Text(f"Undo with: hz system plugin unbind {by}", style="dim"))
        lines.append(Text(f"What is still yours to do: hz system plugin checklist --module {by}", style="dim"))
    return lines


def _need_lines(needs: list[PluginNeed]) -> list[Text]:
    """One line per plugin another required or recommended, with its result."""
    lines: list[Text] = []
    for need in needs:
        version = f" {need.version}" if need.version else ""
        if need.state in {"installed", "updated"}:
            verb = "needs" if need.required else "recommends"
            text, style = (
                f"✓ {need.state.capitalize()} {need.distribution}{version}, which {need.needed_by} {verb}.",
                "green",
            )
        elif need.state == "present":
            text, style = f"✓ {need.distribution}{version}, which {need.needed_by} needs, was already installed.", "dim"
        elif need.state == "offered":
            text, style = f"{need.needed_by} recommends {need.distribution}; {need.detail}", "dim"
        elif need.state == "failed":
            text, style = f"✗ {need.distribution}, which {need.needed_by} needs: {need.detail}", "red"
        else:
            text, style = f"{need.distribution}, which {need.needed_by} needs: {need.state}", "yellow"
        lines.append(Text(text, style=style))
    return lines


def _brings(change: PluginChange) -> list[str]:
    """What the plugin just added: its themes and the commands of its modules."""
    info = next((i for i in change.plugins if i.distribution == change.distribution), None)
    if info is None:
        return []
    lines = [
        f"Adds the theme {theme}: after the restart, choose it in Settings > Appearance "
        f"(or `hz system theme use {theme}`)"
        for theme in info.themes
    ]
    if "capability" in info.kinds:
        lines.append(f"Adds commands: hz {info.name} --help")
    lines.extend(f"Adds the integration {capability}." for capability in info.capabilities)
    return lines


MARKS = {
    "connected": "[green]●[/green]",
    "needs-attention": "[yellow]◐[/yellow]",
    "not-connected": "○",
    "not-installed": "○",
}


def render_bind(result: SetupBind) -> RenderableType:
    """Each recommended binding with what setup did, then the one line."""
    table = Table(title="Connector bindings")
    for column in ("Capability", "Connector", "Result", "Why", "Recommended by"):
        table.add_column(column, overflow="fold")
    for binding in result.bindings:
        table.add_row(
            binding.capability, Text(binding.adapter or "-"), binding.state, Text(binding.reason), Text(binding.by)
        )
    return Group(table, Text(result.message))


def render_checklist(checklist: Checklist) -> RenderableType:
    """One row per connector: its state, its line and the command a terminal runs next."""
    title = f"Finish setting up {checklist.module}" if checklist.module else "Finish setting up"
    if checklist.done:
        return Text(f"{checklist.module or 'Everything'} is set up.")
    table = Table(title=title)
    for column in ("", "Connector", "Status", "Next", "Yours"):
        table.add_column(column, overflow="fold")
    for row in checklist.rows:
        command = row.action.command if row.state != "connected" else ""
        table.add_row(
            MARKS[row.state], Text(row.connector), Text(row.line), Text(command), "yes" if row.owner_only else ""
        )
    return table


def render_result(result: SetupResult) -> RenderableType:
    """The steps, the bindings and the checklist."""
    steps = Table(title=f"Setting up {result.module}")
    for column in ("Step", "Result", "Detail"):
        steps.add_column(column, overflow="fold")
    for item in result.steps:
        steps.add_row(item.name, item.state, Text(item.detail))
    return Group(steps, render_checklist(result.checklist))
