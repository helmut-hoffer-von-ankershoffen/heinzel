"""What came of a card stands under its answer in every window and after a reload: a real hz and three windows."""

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from heinzel import CurrentUser, Notifications
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._other_models import NewSelf, OtherHeinzel
from heinzel.modules.heinzel._personal_profile import HeinzelAppearance
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import MessageRequest, SessionMessage
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.testing import scaled
from tests.e2e._person import known_person
from tests.e2e.chat_profile_color_test import served, web_build
from tests.e2e.template_scheduled_test import MountedNotices
from tests.integration.chat_test import AUTH, web_client

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[2]
GREEN = {"age": "old", "beard": "long", "hat": "green", "shirt": "rose", "build": "round", "accessories": []}


def asks_for_a_blue_hat(crud: SessionCrud, session: str) -> None:
    """One answer of its chat that ends with a card, as after a page it had read."""
    crud.accept(session, MessageRequest(request_id="q1", text="Wear what the page says"))
    turn = interactive_turn_id("q1")
    with crud.repository.control_writer(session) as writer:
        writer.append("interactive.started", key=turn, turn=turn, data={"message_id": "q1"})
    was = HeinzelAppearance.model_validate(GREEN)
    itself = NewSelf(look=was.model_copy(update={"hat": "blue"}), was_look=was, looks="a blue hat")
    other = OtherHeinzel(session_id=session, name="Helmi", itself=itself)
    JobJournal(crud).ask(session, other, by="heinzel", after_reading=True)
    reply = SessionMessage.model_validate(
        {"id": "a1", "seq": 1, "turn_id": turn, "role": "assistant", "text": "One press, please."}
        | {"at": datetime.now(UTC), "status": "completed"}
    )
    with crud.repository.control_writer(session) as writer:
        body = immutable_body(writer, "reply", reply.model_dump(mode="json"), control=True)
        writer.append(
            "message.replied", key=turn, turn=turn, data={"message_id": reply.id, **body.model_dump(mode="json")}
        )


@pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes")
@pytest.mark.timeout(900)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_what_came_of_a_card_is_the_same_in_every_window(make_kernel, tmp_path, monkeypatch, engine):
    web_build.ensure_built()
    known_person(monkeypatch)
    kernel = make_kernel(builtins=True)
    kernel.bind(Notifications, MountedNotices())
    made = web_client(kernel, tmp_path).post(
        "/api/heinzel/new-chat", headers=AUTH, json={"request_id": "new", "name": "Helmi", "appearance": GREEN}
    )
    session = made.json()["session_id"]
    with kernel.resolve(CurrentUser).local("cli"):
        asks_for_a_blue_hat(kernel.resolve(SessionCrud), session)
    run = [sys.executable, str(ROOT / "scripts/web_build.py"), "exec"]
    install = [*run, "playwright-core", "install", engine]
    subprocess.run(install, cwd=ROOT, capture_output=True, check=True, timeout=scaled(600))
    with served(kernel, monkeypatch) as url:
        walk = subprocess.run(
            [*run, "node", "e2e/card-results.mjs", url, session, engine],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=scaled(300),
            check=False,
        )
    token = parse_qs(urlsplit(url).fragment)["token"][0]
    assert walk.returncode == 0, (walk.stderr + "\n" + walk.stdout).replace(token, "<redacted-session>")
    assert json.loads(walk.stdout.strip().splitlines()[-1]) == {"engine": engine, "completed": True}
