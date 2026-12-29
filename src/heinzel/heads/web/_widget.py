"""A device-scoped, read-only snapshot, separate from the web API's bearer acceptance.

PersonalSessionRepository stores each principal under the installation's trusted state root, independent of
project configuration. The random workspace id identifies this server state, not the owner or network origin.

Version 1 returns a UTC `generated_at`, `fresh_for_seconds` (300), `workspace_id`, capped `awake` and
`waiting` counts and at most 40 roster items. `waiting` counts non-retired Heinzels with pending owner asks.
Names are capped at 128 characters and per-Heinzel ask counts at 9999. Clients must reject a different workspace
and treat the snapshot as stale after its freshness interval.

Request ?version=2 to receive `calendar_heinzel` (the session id of the Heinzel that keeps the owner's calendar, or
null), the workspace host label, full eligible roster count and total open asks,
bounded to 9999, with explicit nullable scheduling information and appearance data for the returned rows.
With &words=1 each returned row also has `says` (the beginning of its latest message as plain text, at most 180
characters), `said_by`, `said_at`, `question` (it asks the person something), `wrote_at` and `wants` (what waits for an
answer, in hz's words). A job's report is never in it (ADR 0194), only that there is one, and the app shows none of
these words on a locked screen.
The weak ETag identifies the authorized projection for one credential, independent of the observation clock.
"""

import hmac
import json
from datetime import UTC, datetime
from functools import partial
from socket import gethostname
from typing import TYPE_CHECKING

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from heinzel.heads.web._pairing import add_pairing, device_access
from heinzel.heads.web._place import forget_unpaired
from heinzel.heads.web._sign_ins import SignIns
from heinzel.heads.web._widget_fence_routes import add_widget_fence, paired_token
from heinzel.kernel import CallIdentity, CurrentUser, HeinzelError, NoticeKind, Notifications, OperationLet

if TYPE_CHECKING:
    from heinzel.kernel import _head_view

from heinzel.kernel._identity import LOCAL_READ_PERMISSIONS
from heinzel.modules.system.client import Devices, McpTokens

NO_STORE = {"Cache-Control": "no-store"}

type WidgetDevices = Devices
"""The paired devices, for the other widget routes: a head names the `client` context in one file."""


def _snapshot_operation(kernel: "_head_view.HeadKernel", name: str = "sessions") -> OperationLet | None:
    """Select only a built-in, read-only operation of the Heinzels for the widget identity."""
    return next(
        (
            op
            for record, op in kernel.lets(OperationLet)
            if record.qualname == "heinzel" and record.origin.builtin and op.name == name and op.read_only
        ),
        None,
    )


def _workspace_label() -> str | None:
    try:
        label = gethostname().strip()[:128]
    except OSError:
        return None
    return label if label and label.isprintable() else None


def _calendar_heinzel(kernel: "_head_view.HeadKernel") -> str | None:
    """The session id of the Heinzel that keeps the owner's calendar; None when there is none or it can't be read."""
    try:
        # Imported here: a published process finishing its update on this tree may not have the name yet.
        from heinzel import CalendarHeinzel  # noqa: PLC0415

        found = kernel.resolve(CalendarHeinzel).speaker()
    except (ImportError, HeinzelError, OSError, ValueError, NotImplementedError):
        return None
    return found.session if found else None


def _add_words(kernel: "_head_view.HeadKernel", roster: list[dict[str, object]]) -> None:
    """What each Heinzel said last and what it asks; a row stays without when it can't be read."""
    operation = _snapshot_operation(kernel, "last-words")
    if operation is None or not roster:
        return
    try:
        said = {item.session_id: item for item in kernel.invoke(operation, session_ids=[row["id"] for row in roster])}
    except (HeinzelError, OSError, ValueError):
        return
    for row in roster:
        if (item := said.get(str(row["id"]))) is not None:
            row.update(
                says=item.words,
                said_by=item.by,
                said_at=item.at.timestamp() if item.at else None,
                wants=item.asks,
                question=item.question,
                wrote_at=item.wrote_at.timestamp() if item.wrote_at else None,
            )
            # Only a card with a single Heinzel has room for more of the talk.
            if len(roster) == 1:
                row["talk"] = [line.model_dump() for line in item.talk]


def conditional_tag(token: str, representation: str) -> str:
    # Each credential sees an independent opaque value, including when a workspace is empty.
    digest = hmac.digest(token.encode(), representation.encode(), "sha256").hex()
    return f'W/"{digest}"'


def _snapshot_response(
    kernel: "_head_view.HeadKernel", operation: OperationLet, request: Request, workspace: str, token: str
) -> Response:
    active = [item for item in kernel.invoke(operation).sessions if item.state != "retired"]
    roster: list[dict[str, object]] = [
        {
            "id": item.session_id,
            "name": item.name[:128],
            "state": item.state,
            "activity": item.activity,
            "asks": min(item.waiting_count, 9999),
        }
        for item in active[:40]
    ]
    projection: dict[str, object] = {
        "workspace_id": workspace,
        "version": 1,
        "fresh_for_seconds": 300,
        "awake": min(9999, sum(s.state == "awake" for s in active)),
        "waiting": min(9999, sum(s.waiting_count > 0 for s in active)),
        "roster": roster,
    }
    headers = dict(NO_STORE)
    version = request.query_params.get("version", "1")
    if version == "2":
        projection.update(
            version=2,
            workspace_display_name=_workspace_label(),
            roster_count=min(9999, len(active)),
            open_asks=min(9999, sum(item.waiting_count for item in active)),
            calendar_heinzel=_calendar_heinzel(kernel),
        )
        for row, item in zip(roster, active[:40], strict=True):
            artwork = item.appearance.model_dump(include={"age", "beard", "hat", "shirt", "build"})
            artwork["accessories"] = list(dict.fromkeys(item.appearance.accessories))
            row.update(
                updated_at=item.updated_at.isoformat(),
                last_approved_at=item.last_approved_at.isoformat() if item.last_approved_at else None,
                next_wake_at=None,
                artwork=artwork,
            )
        if request.query_params.get("words") == "1":
            _add_words(kernel, roster)
        tag = conditional_tag(token, json.dumps(projection, sort_keys=True, separators=(",", ":")))
        headers["ETag"] = tag
        candidates = {value.strip().removeprefix("W/") for value in request.headers.get("if-none-match", "").split(",")}
        if "*" in candidates or tag.removeprefix("W/") in candidates:
            headers["X-Hz-Widget-Observed-At"] = datetime.now(UTC).isoformat()
            return Response(status_code=304, headers=headers)
    elif version != "1":
        return JSONResponse({"error": "Unsupported widget snapshot version."}, status_code=400, headers=NO_STORE)
    return JSONResponse({**projection, "generated_at": datetime.now(UTC).isoformat()}, headers=headers)


def _end_pushes(kernel: "_head_view.HeadKernel", *, last: bool) -> None:
    """End the pushes of a device that was just unpaired (ADR 0176); say so when some may still be its own."""
    if not kernel.provides(Notifications):
        return
    notifications = kernel.resolve(Notifications)
    if unlinked := notifications.device_unpaired(last=last):
        notifications.emit(
            NoticeKind.DOCTOR,
            "An unpaired device may still get push notices",
            f"Not known to which paired device they belong: {', '.join(unlinked)}. If one was the device you just "
            "unpaired, remove it: `hz system notify push` lists the ids for `push-unregister`.",
            route="/settings",
            command="hz system notify push",
            key="push-unlinked:" + ",".join(unlinked),
        )


def add_widget(  # noqa: PLR0913, PLR0917 - both apps, the kernel and the three credential stores
    app: FastAPI,
    endpoints: FastAPI,
    devices: Devices,
    kernel: "_head_view.HeadKernel",
    sessions: SignIns,
    tokens: McpTokens,
) -> None:
    """Install device-only issuance and a separately authenticated snapshot route."""
    ends, forgets = partial(_end_pushes, kernel), partial(forget_unpaired, kernel)
    add_pairing(endpoints, device_access(devices, tokens), sessions, lambda last: ends(last=last), forgets)
    user = kernel.resolve(CurrentUser)
    add_widget_fence(endpoints, devices, user)

    @endpoints.post("/_web/widget-credential", include_in_schema=False)
    def issue(request: Request) -> JSONResponse:
        if getattr(request.state, "auth", None) != "device":
            return JSONResponse({"error": "A paired device is required."}, status_code=403, headers=NO_STORE)
        issued = devices.widget_issue(request.state.device, user.principal().id, paired_token(request))
        if issued is None:
            return JSONResponse({"error": "The device is no longer paired."}, status_code=403, headers=NO_STORE)
        token, workspace, expires = issued
        return JSONResponse(
            {"token": token, "workspace_id": workspace, "expires_at": expires.isoformat()}, headers=NO_STORE
        )

    @endpoints.delete("/_web/widget-credential", include_in_schema=False)
    def revoke(request: Request) -> JSONResponse:
        if getattr(request.state, "auth", None) != "device":
            return JSONResponse({"error": "A paired device is required."}, status_code=403, headers=NO_STORE)
        revoked = devices.widget_revoke(request.state.device, paired_token(request))
        return JSONResponse({"revoked": revoked}, status_code=200 if revoked else 409, headers=NO_STORE)

    @app.get("/api/_web/widget-snapshot", include_in_schema=False)
    def snapshot(request: Request) -> Response:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        workspace = request.headers.get("x-hz-workspace-id", "")
        try:
            owner = user.owner()
            device = devices.widget_check(token, owner.id, workspace) if scheme == "Bearer" else None
            if not device:
                return JSONResponse({"error": "Invalid widget credential."}, status_code=401, headers=NO_STORE)
            identity = CallIdentity(owner, "web-device", device, "hz-widget", LOCAL_READ_PERMISSIONS)
            with user.using(identity):
                operation = _snapshot_operation(kernel)
                if operation is None:
                    return JSONResponse({"error": "Widget snapshot unavailable."}, status_code=503, headers=NO_STORE)
                return _snapshot_response(kernel, operation, request, workspace, token)
        except (HeinzelError, OSError, ValueError):
            return JSONResponse({"error": "Widget snapshot unavailable."}, status_code=503, headers=NO_STORE)
