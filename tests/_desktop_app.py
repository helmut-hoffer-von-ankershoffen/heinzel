"""Inert desktop app bundles for the installer's tests: the native app, and hz's Electron app as an older hz left it."""

import ctypes
import os
import plistlib
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel.heads import _desktop_installation as desktop
from heinzel.heads import _desktop_receipt
from heinzel.heads._desktop_receipt import Receipt
from heinzel.kernel._desktop_app import BUNDLE_NAME, EXECUTABLES, VARIANTS

LIBRARY = "/usr/lib/libSystem.B.dylib"
IDS = {variant: bundle_id for bundle_id, variant in VARIANTS.items()}


def make_bundle(folder: Path, version: str, variant: str = "native", **info: str) -> Path:
    """An app of `version` in `folder` with the identity the installer checks; `info` adds to its Info.plist."""
    bundle, name = folder / BUNDLE_NAME, EXECUTABLES[variant]  # type: ignore[index]
    macos = bundle / "Contents/MacOS"
    macos.mkdir(parents=True)
    (bundle / "release").write_text(version)
    identity = {
        "CFBundleIdentifier": IDS[variant],  # type: ignore[index]
        "CFBundleExecutable": name,
        "CFBundleShortVersionString": version,
    }
    (bundle / "Contents/Info.plist").write_bytes(plistlib.dumps(identity | info))
    (macos / name).write_bytes(struct.pack("<8I", 0xFEEDFACF, 0x0100000C, 0, 2, 0, 0, 0, 0))
    (macos / name).chmod(0o700)
    return bundle


def extract_native(archive: Path, staging: Path) -> Path:
    """In place of `extract_bundle`: the native app of the version the fake archive holds."""
    return make_bundle(staging, archive.read_text())


def install_electron(home: Path, executable: Path, version: str, applications: Path | None = None) -> Path:
    """hz's Electron app with its record, as an hz that still had one for the Mac installed it."""
    folder = applications or home / "Applications"
    folder.mkdir(mode=0o700, exist_ok=True)
    config = home / ".config/heinzel"
    for path in (config.parent, config):
        path.mkdir(mode=0o700, exist_ok=True)
    bundle = make_bundle(folder, version, "electron")
    record = Receipt.create(bundle, version, executable, native=False)
    for name, data in ((desktop._RECEIPT, record.metadata()), (desktop._BINDING, record.binding())):
        (config / name).write_bytes(data)
        (config / name).chmod(0o600)
    return bundle


def no_native_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    """No process of this Mac runs from a test's bundle, and none is registered with macOS."""
    monkeypatch.setattr(desktop.widget, "inventory", lambda: ())
    monkeypatch.setattr(desktop.widget, "Native", lambda: SimpleNamespace(register=lambda _bundle: True))


def _rename(source: Path, target: Path, *, swap: bool = False) -> None:
    """In place of the installer's `_rename`, but not atomic."""
    if not swap:
        if os.path.lexists(target):
            raise FileExistsError(target)
        source.rename(target)
        return
    holding = source.with_name("swap")
    source.rename(holding)
    target.rename(source)
    holding.rename(target)


def no_mac_library(monkeypatch: pytest.MonkeyPatch) -> None:
    """The installer's two calls into macOS's library, for a test that says it runs on a Mac and may be on Linux.

    A Mac then refuses the library as Linux does, so that a call without a stand-in fails on both.
    """
    load = ctypes.CDLL

    def only_others(name: str | None, *args: object, **kwargs: object) -> object:
        if name == LIBRARY:
            msg = f"{name}: only a Mac has it, and CI runs this test on Linux too"
            raise OSError(msg)
        return load(name, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(ctypes, "CDLL", only_others)
    monkeypatch.setattr(desktop, "_rename", _rename)
    monkeypatch.setattr(_desktop_receipt, "_volume_uuid", lambda _bundle: None)
