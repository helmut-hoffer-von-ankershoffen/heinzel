"""Failed private publication exposes only stable, credential-free diagnostics."""

import os
import sys
from pathlib import Path

import pytest

from heinzel.heads.web import _supervision
from heinzel.heads.web._sign_ins import FULL
from heinzel.kernel import HeinzelError
from heinzel.modules.system.lifecycle import _supervision as lifecycle_supervision
from heinzel.modules.system.lifecycle import _web_support

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("error", "category", "number"),
    [
        (OSError(13, "private-error-body", "/private/example#token=secret"), "os", "13"),
        (ValueError("private-error-body #token=secret"), "value", "none"),
        (HeinzelError("private-error-body /private/example"), "ownership", "none"),
        (OSError("private-error-body"), "os", "none"),
        (OSError(123456, "private-error-body"), "os", "none"),
    ],
)
def test_publication_failure_keeps_shutdown_and_sanitizes_error(caplog, monkeypatch, error, category, number):
    def refused(*args, **kwargs):
        raise error

    monkeypatch.setattr(lifecycle_supervision, "SupervisedWeb", refused)
    stopped, announced = [], []
    publication = _supervision.WebPublication(
        Path("/private/example"),
        "a" * 32,
        12345,
        "b" * 32,
        "0.9.14",
        lambda: "#token=secret",
        lambda: None,
        lambda: stopped.append(True),
    )
    publication.publish(announced.append, browser=False)
    assert stopped == [True]
    assert announced == []
    assert publication.control is None
    assert len(caplog.records) == 1
    assert not caplog.records[0].exc_info
    record = caplog.records[0]
    assert (record.getMessage(), record.category, record.errno) == ("web.publication.failed", category, number)
    assert "private-error-body" not in caplog.text
    assert "/private/example" not in caplog.text
    assert "#token=" not in caplog.text


def test_a_link_to_hand_on_comes_from_the_service_or_with_its_reason():
    def service(answers):
        def control(command):
            if command not in answers:  # an older hz answers without its identity, which is refused
                raise HeinzelError(command)
            return answers[command]

        return control

    own = {"open": {"url": "own"}}
    assert _web_support.sign_in_link(service(own | {"link": {"url": "new"}}), new=True) == "new"
    assert _web_support.sign_in_link(service(own | {"link": {"url": "new"}}), new=False) == "own"
    assert _web_support.sign_in_link(service(own), new=True) == "own"

    def full():
        raise HeinzelError(FULL)

    with pytest.raises(HeinzelError, match="hz ui serve --devices"):
        _web_support.sign_in_link(service(own | {"link": lifecycle_supervision._link(full)}), new=True)
    assert lifecycle_supervision._link(lambda: "new") == {"url": "new"}


def _write_stderr(log_dir: Path) -> None:
    saved = os.dup(2)
    try:
        assert _supervision.redirect_supervised_stderr(log_dir) == log_dir / _supervision.SUPERVISED_LOG
        os.write(2, b"startup failed: why\n")
    finally:
        sys.stderr.flush()
        os.dup2(saved, 2)
        os.close(saved)


def test_supervised_stderr_goes_to_a_private_log_and_rotates(tmp_path):
    log_dir = tmp_path / "log"
    _write_stderr(log_dir)
    log = log_dir / _supervision.SUPERVISED_LOG
    assert log.read_text() == "startup failed: why\n"
    assert log.stat().st_mode & 0o777 == 0o600
    log.write_bytes(b"x" * (lifecycle_supervision.SUPERVISED_LOG_LIMIT + 1))
    _write_stderr(log_dir)
    assert log.read_text() == "startup failed: why\n"
    assert (
        log.with_name(f"{_supervision.SUPERVISED_LOG}.1").stat().st_size
        == lifecycle_supervision.SUPERVISED_LOG_LIMIT + 1
    )


def test_supervised_stderr_refuses_a_linked_log(tmp_path):
    log_dir = tmp_path / "log"
    log_dir.mkdir(mode=0o700)
    target = tmp_path / "elsewhere"
    target.write_text("")
    (log_dir / _supervision.SUPERVISED_LOG).symlink_to(target)
    assert _supervision.redirect_supervised_stderr(log_dir) is None
    assert target.read_text() == ""


def test_supervised_stderr_refuses_a_shared_log(tmp_path):
    log_dir = tmp_path / "log"
    log_dir.mkdir(mode=0o700)
    log = log_dir / _supervision.SUPERVISED_LOG
    log.write_text("")
    log.chmod(0o644)
    assert _supervision.redirect_supervised_stderr(log_dir) is None
    assert log.read_text() == ""
