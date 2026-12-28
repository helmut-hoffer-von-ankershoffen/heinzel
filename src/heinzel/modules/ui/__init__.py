"""Keep the authenticated web workspace available through the user's own service manager."""

__lazy_modules__ = ["heinzel.modules.system.lifecycle._runtime"]

import os
from pathlib import Path
from typing import Annotated

from pydantic import Field, JsonValue

from heinzel import Check, Config, Kernel, Module, Progress, Settings, Status, __version__
from heinzel import HeinzelError as HeinzelError
from heinzel.kernel import HeadRefresh, Installation, OwnedWebFacts, PersistentWeb, WebHeadRefresh, WebOverview
from heinzel.kernel._desktop_app import desktop_app_here
from heinzel.modules.system.lifecycle._runtime import desktop_app_checks, runtime_checks
from heinzel.modules.system.lifecycle._service import WebService
from heinzel.modules.system.lifecycle._web_models import WebChange, WebRestart
from heinzel.modules.ui._clients import UiStatus, read_status, render_status
from heinzel.modules.ui._overview import WebOverviewService
from heinzel.services.install._follows_releases import follows_releases
from heinzel.services.install._receipt_pins import CorePin
from heinzel.services.install._updates_itself import updates_itself
from heinzel.spec._picture_sessions import PictureSessions

module = Module("ui", "Open the web workspace or manage its optional persistent service.")
module.service(WebService, WebService.for_user)
module.service(WebOverview, WebOverviewService)


def _persistent_web(kernel: Kernel) -> PersistentWeb:
    def open_local() -> str | None:
        settings = Config.load(Path.home()).settings(Settings, "hz")
        try:
            (settings.state_dir / "ui/service.json").lstat()
        except FileNotFoundError:
            return None
        return kernel.resolve(WebService).open_local(new=True)

    def attach(port: int, bridge: str | None) -> str:
        return kernel.resolve(WebService).attach(port, bridge=bridge)

    return PersistentWeb(open_local=open_local, attach=attach)


module.service(PersistentWeb, _persistent_web)


def _picture_sessions(kernel: Kernel) -> PictureSessions:
    def ask(command: str) -> dict[str, JsonValue] | None:
        try:
            return kernel.resolve(WebService).verified_answer(command)
        except (OSError, HeinzelError):
            return None

    return PictureSessions(ask)


module.service(PictureSessions, _picture_sessions)


def _owned_web_facts(kernel: Kernel) -> OwnedWebFacts:
    def read() -> tuple[int, frozenset[str]] | None:
        try:
            return kernel.resolve(WebService).web_facts()
        except (OSError, HeinzelError):
            return None

    return OwnedWebFacts(read=read)


module.service(OwnedWebFacts, _owned_web_facts)


def _web_head_refresh(kernel: Kernel) -> WebHeadRefresh:
    # Resolve before the updater replaces its own installation. Resolving afterwards can boot a mixture of
    # already-imported old modules and new files on disk, which cannot reliably import either generation.
    try:
        settings = Config.load(Path.home()).settings(Settings, "hz")
    except Exception as exc:  # noqa: BLE001 - a failed head must not prevent the core update
        result = HeadRefresh(head="web", status="failed", detail=f"The web service can't be inspected ({exc}).")
        return WebHeadRefresh(refresh=lambda _target: result)
    record = settings.state_dir / "ui/service.json"
    try:
        record.lstat()
    except FileNotFoundError:
        if os.path.lexists(settings.state_dir / "ui/launcher-transition.json"):
            return _resolved_web_head(kernel)  # an interrupted removal: the update finishes it first

        def absent(_target: str) -> HeadRefresh:
            try:
                record.lstat()
            except FileNotFoundError:
                return HeadRefresh(head="web", status="not-installed")
            except OSError as exc:
                return HeadRefresh(head="web", status="failed", detail=f"The web service record can't be read ({exc}).")
            return HeadRefresh(
                head="web",
                status="pending",
                detail="The web service was installed during the update. Run `hz ui status`.",
            )

        return WebHeadRefresh(refresh=absent)
    except Exception as exc:  # noqa: BLE001 - a failed head must not prevent the core update
        result = HeadRefresh(head="web", status="failed", detail=f"The web service record can't be read ({exc}).")
        return WebHeadRefresh(refresh=lambda _target: result)
    return _resolved_web_head(kernel)


def _resolved_web_head(kernel: Kernel) -> WebHeadRefresh:
    try:
        service = kernel.resolve(WebService)
    except Exception as exc:  # noqa: BLE001 - a failed head must not prevent the core update
        result = HeadRefresh(
            head="web", status="failed", detail=f"The web service can't be inspected ({exc}). Run `hz ui status`."
        )
        return WebHeadRefresh(refresh=lambda _target: result)

    # A launcher service resolved from the previous generation can refresh but cannot attest recovery.
    recovery_ready = getattr(service, "recovery_ready", None)
    return WebHeadRefresh(
        refresh=service.refresh, recovery_ready=recovery_ready, recover=getattr(service, "recover_transition", None)
    )


module.service(WebHeadRefresh, _web_head_refresh)


def _pin(kernel: Kernel, settings: Settings) -> CorePin | None:
    """What holds hz, so that neither it nor its app is updated by itself; None when it follows its releases or main."""
    try:
        pin = kernel.resolve(Installation).core_pin()
    except (HeinzelError, OSError):  # the doctor says it of the installation itself
        return None
    follows = settings.update_channel == "main" or follows_releases(settings.state_dir, pin, settings.update_channel)
    return None if follows else pin


@module.health
def runtime(kernel: Kernel) -> list[Check]:
    """One owned web backend per user: it serves the installed version, and the desktop app followed it."""
    settings = kernel.fresh_settings()
    pin = _pin(kernel, settings)
    automatic = updates_itself(settings) and pin is None
    app = desktop_app_checks(__version__, desktop_app_here(), Path.home(), automatic=automatic, pin=pin)
    try:
        service = kernel.resolve(WebService)
    except HeinzelError as exc:
        return [Check(name="runtime: one backend", status=Status.UP, detail=f"no owned web service here ({exc})"), *app]
    return [*runtime_checks(service.status, __version__), *app]


@module.operation(read_only=False, heads={"cli"}, audience="everyday")
def install(
    service: WebService,
    progress: Progress,
    port: Annotated[int, Field(description="Fixed loopback port for the web workspace.", ge=1, le=65535)] = 8737,
    dry_run: Annotated[bool, Field(description="Show the exact service definition without changing anything.")] = False,
) -> WebChange:
    """Install web availability after login, separately from scheduled Heinzels."""
    return service.install(port, dry_run=dry_run, progress=progress)


@module.operation(heads={"cli"}, audience="everyday", render=render_status)
def status(service: WebService) -> UiStatus:
    """Show service readiness and recently observed desktop use (never live connections)."""
    return read_status(service)


@module.operation(read_only=False, heads={"cli"}, audience="everyday")
def restart(service: WebService) -> WebRestart:
    """Restart the owned web service with its existing port and authenticated session."""
    return service.restart()


@module.operation(read_only=False, heads={"cli"}, audience="everyday")
def uninstall(service: WebService, progress: Progress) -> WebChange:
    """Remove only the owned web login service, preserving your data and paired devices."""
    return service.uninstall(progress=progress)
