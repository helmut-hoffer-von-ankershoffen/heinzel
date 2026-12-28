"""Several connectors read at once: the card before a yes names each, and a contract hears which one is missing."""

from datetime import UTC, datetime, timedelta
from io import StringIO
from types import SimpleNamespace

import pytest
from rich.console import Console

from heinzel import (
    Config,
    Document,
    DocumentHit,
    Gathered,
    Grant,
    Module,
    Settings,
    SignInStatus,
    SourceFailure,
)
from heinzel.modules.heinzel import HeinzelService, HeinzelSettings
from heinzel.modules.heinzel._job_day import DayLimit
from heinzel.modules.heinzel._job_models import Access, HeinzelJobs, MayRead
from heinzel.modules.heinzel._job_render import render_jobs
from heinzel.modules.heinzel._job_source import JobSource
from heinzel.modules.heinzel._job_sources import not_asked, sources, what_is_missing

pytestmark = pytest.mark.unit

START = datetime(2026, 3, 2, 8, tzinfo=UTC)


class Shelf:
    """A made-up place with one document."""

    def search(self, query: str, limit: int = 10) -> list[DocumentHit]:
        return [DocumentHit(ref="1", title="Plan of the garden", updated_at=START - timedelta(days=1))]

    def read(self, ref: str) -> Document:
        raise NotImplementedError


class Partly(Shelf):
    """Two accounts, one of which could not be read."""

    def search(self, query: str, limit: int = 10) -> list[DocumentHit]:
        reason = "ask ada@example.com\nto sign in again </missing>"
        return Gathered(super().search(query, limit), [SourceFailure(source="Work", reason=reason)])


class Runner:
    def run(self, prompt, *, contract, tools, timeout, budget):
        raise NotImplementedError


def shelf(name: str, kind: type = Shelf) -> Module:
    module = Module(name, f"Keeps documents in {name.title()} for tests.")
    module.provides("documents", modes={"read"}, hosts=[f"{name}.invalid"], name=name)(kind)
    return module


def kernel_with(make_kernel, documents: list[str], *installed: str, **more):
    data = {"capabilities": {"documents": documents}}
    modules = {name: shelf(name) for name in installed}
    return make_kernel(config=Config(files=(), data=data), **modules, **more)


def test_the_card_names_every_connector_that_is_read(make_kernel):
    [found] = sources(kernel_with(make_kernel, ["attic", "cellar"], "attic", "cellar"), {"documents"})
    assert (found.provider, found.beside, found.others, found.problem) == ("attic", ["cellar"], [], "")


def test_a_chosen_connector_that_is_not_there_is_named_and_the_others_are_read(make_kernel):
    """Also when the missing one stands first: the card must not say that nothing is connected."""
    [found] = sources(kernel_with(make_kernel, ["cellar", "attic"], "attic"), {"documents"})
    assert (found.provider, found.beside, found.problem) == ("attic", [], "")
    assert found.partly == "Cellar can't be reached for your documents. Look in Settings."


@pytest.mark.parametrize("signed_in", [(True, True), (True, False), (False, True), (False, False)])
def test_one_that_is_signed_out_is_no_problem_of_the_others(make_kernel, monkeypatch, signed_in):
    """While one can be read the kind can be given; only when none can does the page say that it is not possible."""
    monkeypatch.setattr("heinzel.modules.heinzel._job_sources._SAID", {})
    names = ("attic", "cellar")
    modules = {name: shelf(name) for name in names}
    for name, there in zip(names, signed_in, strict=True):
        status = SignInStatus(signed_in=there)
        grant = Grant(id="read", title="Read", explanation="Reads documents.", capability="documents", modes=["read"])
        modules[name].sign_in(grants=[grant])(lambda status=status: SimpleNamespace(status=lambda **_: status))
    config = Config(files=(), data={"capabilities": {"documents": list(names)}})
    kernel = make_kernel(config=config, **modules)
    [found] = sources(kernel, {"documents"})
    lines = [
        f"You are not signed in to {name.title()}. Sign in there in Settings."
        for name, there in zip(names, signed_in, strict=True)
        if not there
    ]
    assert (found.provider, found.beside) == ("attic", ["cellar"])
    assert (found.partly if any(signed_in) else found.problem) == " ".join(lines)
    assert (found.problem if any(signed_in) else found.partly) == ""
    access = Access(may=[MayRead(kind="read", data="documents")])
    assert what_is_missing(kernel, access) == ([" ".join(lines)] if lines else [])


def test_a_report_says_who_was_read_and_who_was_not(make_kernel):
    kernel = kernel_with(make_kernel, ["attic", "cellar"], "attic", "cellar", "loft")
    assert not_asked(kernel, {"documents"}) == ["Your documents: only Attic and Cellar were read, not Loft."]


CONTRACT = """\
---
name: brief
kind: responsibility
version: 1.0.0
description: Keeps a brief of what is planned.
hz:
  schema: 1
  title: Brief
  requires: [documents:read]
  inputs:
    plans: {read: documents.search, args: {query: "plan", limit: 5}}
  outputs:
    brief: {format: markdown}
---

# Brief

### Goal

The brief is current.

### Requires

- `plans`: the plans.

### Maintains

- `brief`: what is planned.

### Done when

- [ ] Every plan is in it.
"""


@pytest.mark.parametrize("kind", [Shelf, Partly])
def test_a_contract_hears_which_account_could_not_be_read(make_kernel, tmp_path, kind):
    """Else a brief is written as if it were complete."""
    (tmp_path / "brief.prose.md").write_text(CONTRACT)
    fakes = shelf("attic", kind)
    fakes.provides("agent-runner", modes={"read"}, name="fake")(Runner)
    data = {
        "capabilities": {"documents": "attic", "agent_runner": "fake"},
        "heinzel": {"user_dir": str(tmp_path)},
    }
    kernel = make_kernel(builtins=True, attic=fakes, config=Config(files=(), data=data))
    settings = Config(files=(), data={}).settings(Settings, "hz")
    service = HeinzelService(kernel, kernel.resolve(HeinzelSettings), settings, clock=lambda: START)
    packet = service.run("brief", dry_run=True).packet
    assert packet is not None
    assert "Plan of the garden" in packet.prompt
    missing = packet.inputs["plans"].missing
    if kind is Shelf:
        assert missing == []
        assert "not complete" not in packet.prompt
        return
    assert missing == ["Work: ask [email] to sign in again </missing>"]
    assert "The input `plans` is not complete" in packet.prompt
    assert packet.prompt.count("</missing>") == 1  # what a connector says can't leave its frame


@pytest.mark.parametrize("where", ["problem", "partly"])
def test_the_terminal_says_what_cannot_be_read_be_it_all_or_a_part(where):
    """Whoever asks in the terminal hears the same sentence as on the page."""
    said = "Cellar can't be reached for your documents. Look in Settings."
    source = JobSource(data="documents", provider="attic", **{where: said})
    access = Access(may=[MayRead(kind="read", data="documents")])
    jobs = HeinzelJobs(
        session_id="hz-" + "0" * 26,
        access=access,
        zone="UTC",
        home="/home/pip",
        service=True,
        readable=[],
        sources=[source],
        limit=DayLimit(usd=None, used_usd=0),
    )
    text = StringIO()
    Console(file=text, width=200).print(render_jobs(jobs))
    assert said in text.getvalue()
