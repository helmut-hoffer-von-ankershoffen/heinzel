"""The look before an update asks the install's own index, never that of the project hz was started in (ADR 0116).

Real uv, with two package indexes on this computer: one in the person's uv settings, as a company has it, and one in the
settings of the project folder the server was started in.
"""

import hashlib
import json
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler
from types import SimpleNamespace

import pytest

from heinzel.modules.system.updater._announced import Announcement
from heinzel.modules.system.updater._download import NotThereYetError
from heinzel.modules.system.updater._there import require_there
from heinzel.testing import scaled
from tests.fixtures.local_http import LoopbackThreadingHTTPServer
from tests.integration.auto_update_real_uv_test import needs_uv, wheel  # noqa: F401 - the autouse fixture

pytestmark = [pytest.mark.integration]


@pytest.fixture
def indexes(tmp_path):
    """`offer(name, version)` publishes heinzel-clock at `version` on the index `name`; returns its address."""
    asked = []

    class Index(BaseHTTPRequestHandler):
        def do_GET(self):
            _, name, kind, *rest = self.path.split("/")
            folder = tmp_path / "indexes" / name
            asked.append(name)
            if kind == "files":
                body, content = (folder / rest[0]).read_bytes(), "application/octet-stream"
            else:
                files = [
                    {
                        "filename": file.name,
                        "url": f"/{name}/files/{file.name}",
                        "hashes": {"sha256": hashlib.sha256(file.read_bytes()).hexdigest()},
                        "upload-time": "2026-12-01T00:00:00Z",
                        "size": file.stat().st_size,
                    }
                    for file in sorted(folder.glob("*.whl"))
                ]
                body = json.dumps({"meta": {"api-version": "1.1"}, "name": rest[0], "files": files}).encode()
                content = "application/vnd.pypi.simple.v1+json"
            self.send_response(200)
            self.send_header("Content-Type", content)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = LoopbackThreadingHTTPServer(("127.0.0.1", 0), Index)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def offer(name, version):
        folder = tmp_path / "indexes" / name
        folder.mkdir(parents=True)
        wheel(folder, "heinzel-clock", version)
        return f"http://127.0.0.1:{server.server_port}/{name}/simple"

    yield offer, asked
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("settings", ["pyproject.toml", "uv.toml"])
@pytest.mark.parametrize(("company", "project", "there"), [("2.0.0", "9.0.0", True), ("9.0.0", "2.0.0", False)])
def test_the_look_asks_the_persons_index_and_not_the_projects(  # noqa: PLR0913, PLR0917 - the indexes, the fixtures
    tmp_path, monkeypatch, indexes, settings, company, project, there
):
    offer, asked = indexes
    person, folder = tmp_path / "person" / "uv", tmp_path / "project"
    person.mkdir(parents=True)
    folder.mkdir()
    (person / "uv.toml").write_text(f'[[index]]\nurl = "{offer("company", company)}"\ndefault = true\n')
    table = "tool.uv.index" if settings == "pyproject.toml" else "index"
    (folder / settings).write_text(f'[[{table}]]\nurl = "{offer("project", project)}"\ndefault = true\n')
    monkeypatch.setenv("XDG_CONFIG_HOME", str(person.parent))
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "cache"))
    for variable in (
        "UV_NO_CONFIG",
        "UV_CONFIG_FILE",
        "UV_DEFAULT_INDEX",
        "UV_INDEX",
        "UV_INDEX_URL",
        "UV_EXCLUDE_NEWER",
    ):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.chdir(folder)

    def attempt(command, _activity, environment):
        return subprocess.run(command, env=environment, capture_output=True, text=True, check=False, timeout=scaled(60))

    installation = SimpleNamespace(uv=shutil.which("uv"), attempt=attempt)
    news = Announcement(None, {"heinzel-clock": "2.0.0"})
    if there:
        require_there(installation, news, "heinzel")
    else:
        with pytest.raises(NotThereYetError):
            require_there(installation, news, "heinzel")
    assert set(asked) == {"company"}
