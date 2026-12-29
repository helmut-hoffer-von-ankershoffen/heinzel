"""`hz system serve mcp-token`: make, list and revoke the tokens agents send to MCP over HTTP."""

import json
from typing import TYPE_CHECKING, Annotated

import typer
from rich.console import Console
from typer.core import TyperGroup

from heinzel.heads._compose import JsonOption, TokenScope, duration, message
from heinzel.kernel import HeinzelError, parse_duration

if TYPE_CHECKING:
    from heinzel.modules.system.client import McpToken, McpTokens


def mcp_token_group(group_cls: type[TyperGroup], footer: str | None, err_console: Console) -> typer.Typer:
    """`hz system serve mcp-token`: the agents' tokens for MCP over HTTP; never an MCP tool or REST endpoint."""
    group = typer.Typer(
        name="mcp-token",
        help="Make, list and revoke the tokens agents send to `hz system serve mcp --transport streamable-http`.",
        epilog=footer,
        cls=group_cls,
        no_args_is_help=True,
    )

    @group.command(epilog=footer)
    def create(
        actor: Annotated[str, typer.Option(help="Which agent it is for, e.g. codex-desktop; logged with each call.")],
        scope: Annotated[
            TokenScope, typer.Option(help="read: read-only tools only; write: every tool the head serves.")
        ] = TokenScope.READ,
        expires: Annotated[
            str, typer.Option(help="How long it works, e.g. 30d.", parser=duration, metavar="DURATION")
        ] = "90d",
        json_output: JsonOption = False,
    ) -> None:
        """Make a token for one agent and print it once; only its SHA-256 is kept.

        \f

        Raises:
            typer.Exit: With 1 when the actor name is invalid or too many tokens exist.
        """  # noqa: D301 - Typer ends the help at a real form feed
        try:
            record, token = _tokens().create(actor, scope.value, parse_duration(expires), made_on="cli")
        except HeinzelError as exc:
            err_console.print(message("Can't make the token:", str(exc)))
            raise typer.Exit(1) from None
        if json_output:
            typer.echo(json.dumps({**_public(record), "token": token}))
            return
        err_console.print(
            message(
                f"Token {record.id} for {record.actor} ({record.scope}), until {record.expires:%Y-%m-%d}:",
                "shown this once; send it as `Authorization: Bearer <token>`.",
            )
        )
        typer.echo(token)

    @group.command(name="list", epilog=footer)
    def list_tokens(json_output: JsonOption = False) -> None:
        """List the tokens: id, actor, scope, expiry and last use; never the tokens themselves."""
        _print_tokens(_tokens().tokens(), json_output=json_output)

    @group.command(epilog=footer)
    def revoke(
        which: Annotated[str, typer.Argument(help="A token id from `list`, or `all`.")],
        json_output: JsonOption = False,
    ) -> None:
        """Revoke a token (or `all`); the agent's next request is refused.

        \f

        Raises:
            typer.Exit: With 1 when no token has that id, or the list can't be read now.
        """  # noqa: D301 - Typer ends the help at a real form feed
        try:
            gone = _tokens().revoke(which)
        except HeinzelError as exc:
            err_console.print(message("Not revoked:", str(exc)))
            raise typer.Exit(1) from None
        if not gone:
            err_console.print(message("No such token:", f"{which}; `hz system serve mcp-token list` lists them"))
            raise typer.Exit(1)
        _print_revoked(gone, json_output=json_output)

    return group


def _public(record: "McpToken") -> dict[str, object]:
    """A token's record as JSON without its digest."""
    return record.model_dump(mode="json", exclude={"sha256"})


def _print_tokens(records: "list[McpToken]", *, json_output: bool) -> None:
    """`mcp-token list`: one line per token, or a JSON list; never a token or its digest."""
    if json_output:
        typer.echo(json.dumps([_public(record) for record in records]))
        return
    if not records:
        typer.echo("No MCP tokens; `hz system serve mcp-token create --actor NAME` makes one.")
        return
    for record in records:
        used = "never" if record.last_used is None else f"{record.last_used:%Y-%m-%d}"
        typer.echo(f"{record.id}  {record.actor}  {record.scope}  expires {record.expires:%Y-%m-%d}, last used {used}")


def _print_revoked(gone: "list[McpToken]", *, json_output: bool) -> None:
    """`mcp-token revoke`: what was revoked, as lines or JSON."""
    if json_output:
        typer.echo(json.dumps({"revoked": [_public(record) for record in gone]}))
        return
    for record in gone:
        typer.echo(f"Revoked {record.id} ({record.actor}).")


def _tokens() -> "McpTokens":
    from heinzel.modules.system.client import tokens_for_user  # noqa: PLC0415 - only when managing tokens

    return tokens_for_user()
