"""What a long-running service writes when nothing catches an error: its kind and place, never its words (ADR 0138)."""

import subprocess
import sys
import threading

import pytest
from typer.testing import CliRunner

from heinzel import Module
from heinzel.heads import api, web
from heinzel.heads import daemon as daemon_head
from heinzel.heads.cli import build
from heinzel.testing import scaled

pytestmark = pytest.mark.integration

BROKEN = """
import asyncio, gc, logging, sys, threading
from heinzel.kernel._logging import log_event, wordless_errors
from heinzel.modules.org._extend_followup import in_background
from heinzel.services.core._service_log import service_log

WORDS = 'No user ada@example.com for "Salary round"'

def bad(*_):
    raise RuntimeError(WORDS)

class Held:
    def __del__(self):
        bad()

async def lost():
    asyncio.get_running_loop().call_soon(bad, WORDS)
    task = asyncio.get_running_loop().create_task(asyncio.to_thread(bad))
    await asyncio.sleep(0.2)
    del task
    gc.collect()

terminal = logging.StreamHandler()
terminal.addFilter(wordless_errors)
logging.basicConfig(level="WARNING", format="%(message)s", handlers=[terminal])
with service_log():
    threading.Thread(target=bad, name="hm band status").start()
    in_background(bad).join()
    held = Held()
    del held
    asyncio.run(lost())
    log = logging.getLogger("heinzel.heads._stream")
    log_event(log, "stream.operation.failed", level=logging.ERROR, operation="go")
    bad()
"""


def test_nothing_that_breaks_in_a_service_writes_its_words() -> None:
    ended = subprocess.run(
        [sys.executable, "-c", BROKEN], capture_output=True, text=True, timeout=scaled(60), check=False
    )
    said = ended.stderr
    assert ended.returncode == 1
    assert "ada@example.com" not in said
    assert "Salary round" not in said
    assert 'service.thread.failed error="RuntimeError in __main__:10" thread_name="hm band status"' in said
    assert "thread_name=hz-meeting-extend" in said
    assert "service.finalizer.failed" in said
    assert "Exception in callback bad (RuntimeError" in said
    assert "Task exception was never retrieved (RuntimeError" in said
    assert "stream.operation.failed operation=go" in said, "what a failed operation left is in the log of the service"
    assert "service.process.failed" in said
    assert "Traceback" not in said


HOOKS = "heinzel.services.core._service_log"


@pytest.mark.parametrize(
    ("head", "arguments"),
    [
        (web, ["ui", "serve", "--no-browser"]),
        (api, ["system", "serve", "api"]),
        (daemon_head, ["system", "serve", "daemon"]),
    ],
    ids=["web", "api", "daemon"],
)
def test_every_service_starts_with_it_and_leaves_python_as_it_was(make_kernel, monkeypatch, head, arguments) -> None:
    seen: list[str] = []
    monkeypatch.setattr(head, "serve", lambda *_, **__: seen.append(threading.excepthook.__module__))
    before = threading.excepthook, sys.unraisablehook, sys.excepthook
    result = CliRunner().invoke(build(make_kernel(builtins=True)), arguments)
    assert seen == [HOOKS], result.output
    assert (threading.excepthook, sys.unraisablehook, sys.excepthook) == before


def test_so_does_a_job_the_background_service_started(make_kernel) -> None:
    seen: list[str] = []
    module = Module("example", "Jobs for tests.")

    @module.job(resident=True)
    def watch() -> None:
        """Look."""
        seen.append(threading.excepthook.__module__)

    result = CliRunner().invoke(
        build(make_kernel(builtins=True, example=module)), ["system", "daemon", "run-job", "example:watch"]
    )
    assert seen == [HOOKS], result.output
