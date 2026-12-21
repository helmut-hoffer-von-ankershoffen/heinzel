"""Every browser driver that opens the app does so through `openAppWithSetupClosed` (web/e2e/chat-ready.mjs).

The 0.9.59 drivers fell behind the UI three times (setup dialog gating, restart bar, timezone picker) because each
opened the app with its own `page.goto`; the shared helper waits for the profile's answer, closes setup and waits until
the app takes input (learning L12). A driver that tests setup itself opens the app its own way on purpose.
"""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

E2E = Path(__file__).resolve().parents[2] / "web" / "e2e"
HELPER = "chat-ready.mjs"
# Shared modules the drivers import; they open no page of their own.
SHARED = frozenset({HELPER, "transient-goto.mjs"})
# A raw `page.goto(url)` or the retrying `gotoWithRetry(page, url)` from transient-goto.mjs.
GOTO = re.compile(r"(?:\.goto|\bgotoWithRetry)\(\s*(?:page,\s*)?([^\n]*)")
# A component harness page, a blank page or the web manifest is no app page.
NOT_THE_APP = re.compile(r"/e2e/[a-z0-9-]+\.html|about:blank|manifest\.webmanifest")
IMPORT = re.compile(r'import\s*\{[^}]*\bopenAppWithSetupClosed\b[^}]*\}\s*from\s*"\./chat-ready\.mjs"')

SETUP_DRIVERS = frozenset({"onboarding-team-name.mjs", "auto-update.mjs"})
"""Drivers that test setup or the update flow it interrupts: they open the app their own way on purpose."""

LEGACY = frozenset(
    {
        "ai-access-install-ownership.mjs",
        "bookmarks.mjs",
        "calendar.mjs",
        "chatgpt-sign-in.mjs",
        "chrome-cookies.mjs",
        "connector-bindings.mjs",
        "connector-pages.mjs",
        "design-tokens.mjs",
        "device-live-restart.mjs",
        "device-reopen.mjs",
        "doctor-notice-recovery.mjs",
        "durable-composer.mjs",
        "footer.mjs",
        "from-claude-switch.mjs",
        "layout-audit.mjs",
        "media-layers.mjs",
        "mobile-responsive.mjs",
        "multi-documents.mjs",
        "native-audio.mjs",
        "navigation.mjs",
        "no-horizontal-pan.mjs",
        "phone-mounted.mjs",
        "plugin-gallery-proof.mjs",
        "plugin-install-confirm.mjs",
        "plugin-models.mjs",
        "plugins-pending.mjs",
        "pwa-reconnect.mjs",
        "search-field-font.mjs",
        "self-chat.mjs",
        "settings-unlisted.mjs",
        "sidebar-resize.mjs",
        "sidebar-rows.mjs",
        "signin-paste.mjs",
        "sound-picker.mjs",
        "sw-activation-bound.mjs",
        "titlebar.mjs",
        "ui.mjs",
        "view-form-submit.mjs",
        "web-server-restart.mjs",
    }
)
"""Drivers from before this rule that still open a page with a raw `page.goto`. The list only shrinks: a driver leaves
it when it moves to `openAppWithSetupClosed` (or, if it opens no app page, when NOT_THE_APP names its page), and
the test below fails until it is removed. A new driver never joins it."""


def drivers() -> list[Path]:
    """The browser drivers: every web/e2e/*.mjs but the Vitest files and the shared modules."""
    return [
        path for path in sorted(E2E.glob("*.mjs")) if not path.name.endswith(".test.mjs") and path.name not in SHARED
    ]


def opens_the_app(source: str) -> bool:
    """Whether a driver navigates to anything but a harness page, a blank page or the manifest."""
    return any(not NOT_THE_APP.search(match.group(1)) for match in GOTO.finditer(source))


def uses_the_helper(source: str) -> bool:
    """Whether a driver imports the shared helper from chat-ready.mjs and calls it."""
    return IMPORT.search(source) is not None and "openAppWithSetupClosed(" in IMPORT.split(source, maxsplit=1)[-1]


def test_the_helper_is_where_the_drivers_import_it_from():
    source = (E2E / HELPER).read_text(encoding="utf-8")
    assert "export async function openAppWithSetupClosed(page, url)" in source
    assert 'getByRole("dialog", { name: "Set up hz" })' in source


def test_every_driver_that_opens_the_app_uses_open_app_with_setup_closed():
    offenders = [
        path.name
        for path in drivers()
        if path.name not in SETUP_DRIVERS | LEGACY
        and opens_the_app(source := path.read_text(encoding="utf-8"))
        and not uses_the_helper(source)
    ]
    assert offenders == [], (
        "open the app with openAppWithSetupClosed(page, url) from ./chat-ready.mjs, which closes the setup dialog and "
        f"waits until the app takes input: {offenders}"
    )


def test_the_legacy_list_only_shrinks():
    names = {path.name for path in drivers()}
    assert names >= SETUP_DRIVERS
    assert not SETUP_DRIVERS & LEGACY
    stale = sorted(
        name
        for name in LEGACY
        if name not in names
        or not opens_the_app(source := (E2E / name).read_text(encoding="utf-8"))
        or uses_the_helper(source)
    )
    assert stale == [], f"remove from LEGACY, they open the app through the helper now or are gone: {stale}"


@pytest.mark.parametrize(
    ("source", "opens", "uses"),
    [
        ("await page.goto(url.href);", True, False),
        ("await page.goto(`http://127.0.0.1:${port}/e2e/owner-player.html`);", False, False),
        ('await page.goto("about:blank");', False, False),
        (
            'import { openAppWithSetupClosed } from "./chat-ready.mjs";\nawait openAppWithSetupClosed(page, url);',
            False,
            True,
        ),
        ('import { appTakesInput, openAppWithSetupClosed } from "./chat-ready.mjs";\nawait page.goto(x);', True, False),
        (
            'import { openAppWithSetupClosed } from "./other.mjs";\nawait openAppWithSetupClosed(page, url);',
            False,
            False,
        ),
    ],
)
def test_the_lint_reads_navigation_and_the_helper_call(source, opens, uses):
    assert opens_the_app(source) is opens
    assert uses_the_helper(source) is uses
