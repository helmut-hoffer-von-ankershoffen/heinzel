"""Where a plugin was installed from, as `hz --version`, the lists and the web app show it."""

import importlib.metadata
import json
from importlib.metadata import PathDistribution

import pytest

from heinzel import Module
from heinzel.kernel._install_source import installed_from
from heinzel.modules.system._service import SystemService

pytestmark = pytest.mark.unit
COMMIT = "0123456789abcdef0123456789abcdef01234567"
GIT = {"vcs": "git", "commit_id": COMMIT}


def installed(folder, record):
    info = folder / "heinzel_example-1.0.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: heinzel-example\nVersion: 1.0.0\n"
        "Project-URL: Repository, https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins\n"
    )
    if record is not None:
        (info / "direct_url.json").write_text(record if isinstance(record, str) else json.dumps(record))
    return PathDistribution(info)


@pytest.mark.parametrize(
    ("record", "shown"),
    [
        (
            {"url": "file:///srv/example%20repo", "vcs_info": GIT, "subdirectory": "plugins/heinzel-example"},
            "/srv/example repo#subdirectory=plugins/heinzel-example (commit 0123456)",
        ),
        ({"url": "file:///srv/example", "dir_info": {"editable": True}}, "/srv/example"),
        (
            {"url": "https://user:secret@github.com/acme-example/fork.git?token=x", "vcs_info": GIT},
            "https://github.com/acme-example/fork.git (commit 0123456)",
        ),
        ({"url": "git+ssh://git@example.test/a/b", "vcs_info": GIT}, "ssh://example.test/a/b (commit 0123456)"),
        ({"url": "git@github.com:acme-example/fork", "vcs_info": {}}, "github.com:acme-example/fork"),
        (None, None),  # an index
        ("not json", None),
        ([1], None),
        ({}, None),
    ],
)
def test_the_install_source_is_what_was_installed_not_the_homepage(tmp_path, record, shown):
    assert installed_from(installed(tmp_path, record)) == shown


def test_a_distribution_that_is_not_installed_has_no_source():
    assert installed_from("heinzel-no-such-example") is None
    assert installed_from(None) is None


def test_listing_modules_searches_the_installed_packages_once(make_kernel, monkeypatch):
    asked = []
    real = importlib.metadata.distributions
    monkeypatch.setattr(importlib.metadata, "distributions", lambda: (asked.append(1), real())[1])
    monkeypatch.setattr(importlib.metadata, "distribution", lambda name: pytest.fail(f"searched again for {name}"))
    installed = {f"fixture{index}": Module(f"fixture{index}", "Fictional.") for index in range(5)}
    kernel = make_kernel(builtins=True, **installed)

    listed = kernel.resolve_builtin_service(SystemService, "system").modules()

    assert {f"fixture{index}" for index in range(5)} <= {info.qualname.rpartition(".")[2] for info in listed}
    assert len(asked) == 1
