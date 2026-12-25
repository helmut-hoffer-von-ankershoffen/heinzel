"""A plugin view's form on a mounted server (egm): text goes to a private mutation only after the person confirms.

The fixture module has one page view (`tests/fixtures/view_form`) with a text field, a read source and a private
mutation that takes the typed `text`. The browser types, presses Send, sees the exact command, cancels (the view's
promise rejects, nothing runs), sends again and confirms (the promise settles with the result). A second mutation saves
on click: a real press of the key its button names counts as that click, a typed letter or a script's key does not.
"""

import json
import os
import sys
from pathlib import Path
from typing import Annotated

import pytest
from pydantic import Field

from heinzel import Config, Module, RunOperation, Settings
from tests.e2e._browser_result import check_browser, require_browser, wait_browser
from tests.e2e._mounted import MountedServer
from tests.e2e.docs_test import GuardedCommand
from tests.e2e.durable_five_minute_journey_test import BROWSER_CACHE, web_build

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "tests/fixtures/view_form"


def form_module(received: list[str]) -> Module:
    """`formdemo`: a page view at /formdemo whose Send action types `text` into a private mutation."""
    module = Module("formdemo", "A fixture view with a form.")

    @module.operation(private=True)
    def show() -> dict[str, list[str]]:
        """What the form sent so far."""
        return {"sent": list(received)}

    @module.operation(read_only=False, private=True)
    def submit(text: Annotated[str, Field(description="What the person typed.")]) -> dict[str, str]:
        """Take what the person typed."""
        received.append(text)
        return {"received": text}

    @module.operation(read_only=False, private=True, agents="never", reversible=True, consent="click")
    def keep(text: Annotated[str, Field(description="The note.")]) -> dict[str, int]:
        """Keep a note."""
        received.append(text)
        return {"kept": received.count(text)}

    module.view(
        BUNDLE,
        abi=1,
        name="form",
        source="show",
        title="Form demo",
        fallback="The form demo cannot be shown here.",
        slot="page",
        route="/plugins/formdemo/form",
        actions={
            "send": RunOperation(operation="submit", inputs=("text",)),
            "keep": RunOperation(operation="keep", inputs=("text",), confirm="Keep it"),
        },
    )
    return module


@pytest.mark.timeout(600)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
@pytest.mark.parametrize("viewport", ["phone", "desktop"])
def test_a_view_form_sends_only_after_confirming_and_settles_with_the_result(
    make_kernel, tmp_path, monkeypatch, engine, viewport
):
    web_build.ensure_built()
    for name, folder in {
        "HOME": "home",
        "HZ_CONFIG_HOME": "hz-config",
        "XDG_CONFIG_HOME": "config",
        "XDG_DATA_HOME": "xdg-data",
        "XDG_STATE_HOME": "xdg-state",
        "XDG_CACHE_HOME": "xdg-cache",
    }.items():
        monkeypatch.setenv(name, str(tmp_path / folder))
    (tmp_path / "home").mkdir()
    # A complete profile, so the first-run wizard stays closed over the page.
    (tmp_path / "hz-config").mkdir()
    (tmp_path / "hz-config/config.toml").write_text(
        '[org]\nhandle = "mira"\nrole = "engineer"\ntimezone = "Europe/Berlin"\n', encoding="utf-8"
    )
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(BROWSER_CACHE))
    settings = Settings(
        data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache",
        state_dir=tmp_path / "state",
        log_dir=tmp_path / "logs",
    )
    received: list[str] = []
    kernel = make_kernel(
        builtins=True, settings_=settings, config=Config.load(tmp_path / "home"), formdemo=form_module(received)
    )

    with MountedServer(kernel, monkeypatch) as server:
        token = server.token
        command = [
            sys.executable,
            str(ROOT / "scripts/web_build.py"),
            "exec",
            "node",
            "e2e/view-form-submit.mjs",
            server.url,
            engine,
            viewport,
        ]
        guarded = GuardedCommand(command, cwd=ROOT, env=os.environ.copy())
        try:
            returncode = require_browser(wait_browser(guarded, 240))
        finally:
            guarded.stop()
        stdout, stderr = guarded.capture.text("stdout"), guarded.capture.text("stderr")
        check_browser(returncode, (stderr + "\n" + stdout).replace(token, "<redacted-session>"))
    text = "Hello from the form, it's me"
    assert json.loads(stdout.strip().splitlines()[-1]) == {
        "result": "Result: " + json.dumps({"received": text}, separators=(",", ":"))
    }
    # Cancel ran nothing; the confirmed send ran once, with exactly what was typed. The note: one click and one key.
    assert received == [text, "The note", "The note"]
