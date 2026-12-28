"""A throwaway hz leaves the keychain of its Mac alone, whatever backend its other credentials have (ADR 0219).

In a process of its own, because what hz declares is decided once at its start. The keychain is a made-up one that
counts as the Mac's own and writes down every question.
"""

import json
import os
import subprocess
import sys

import pytest

from heinzel.testing import process_hang

pytestmark = pytest.mark.integration

ASKS = """
import json, sys
import keyring
from keyring.backend import KeyringBackend

asked = []

class Keyring(KeyringBackend):
    priority = 1
    kept = {}
    def get_password(self, service, name):
        asked.append(["get", service, name])
        return self.kept.get((service, name))
    def set_password(self, service, name, value):
        asked.append(["set", service, name])
        self.kept[service, name] = value
    def delete_password(self, service, name):
        asked.append(["delete", service, name])

Keyring.__module__ = "keyring.backends.macOS"
keyring.set_keyring(Keyring())

from heinzel import Credentials, HeinzelError
from heinzel.kernel import Kernel, Settings
from heinzel.kernel._discovery import discover
from heinzel.modules.heinzel._between import Between
from heinzel.modules.heinzel._between_keys import new_key
from heinzel.modules.system.credential._service import CredentialService

kernel = Kernel(Settings(), discover(plugins=False)[0])
credentials = kernel.resolve(Credentials)
keys = kernel.resolve(Between)._keys
said = {"backend": credentials.backend.name, "problem": keys.problem()}
try:
    keys.keep("ws-" + "0" * 32, new_key())
    said["kept"] = keys.get("ws-" + "0" * 32) is not None
    keys.drop("ws-" + "0" * 32)
except HeinzelError as no:
    said["refused"] = str(no)
CredentialService(credentials).checks()  # looks for every declared one
said["asked"] = asked
print(json.dumps(said))
"""


def ask(tmp_path, keys: str | None) -> dict:
    env = {name: value for name, value in os.environ.items() if not name.startswith("HZ_")}
    folders = {f"HZ_{name}_DIR": str(tmp_path / name.lower()) for name in ("DATA", "CACHE", "STATE", "LOG")}
    env |= folders | {"HZ_CONFIG_HOME": str(tmp_path / "config"), "HZ_SYSTEM_CREDENTIAL__BACKEND": "auto"}
    if keys is not None:
        env["HZ_BETWEEN_KEYS"] = keys
    done = subprocess.run(
        [sys.executable, "-c", ASKS], env=env, capture_output=True, text=True, timeout=process_hang(), check=False
    )
    assert done.returncode == 0, done.stderr[-3_000:]
    return json.loads(done.stdout.splitlines()[-1])


def ours(said: dict) -> list:
    return [each for each in said["asked"] if "workspace-connections" in each[2]]


def test_the_folder_wins_over_auto_and_the_keychain_is_never_asked_for_our_key(tmp_path):
    said = ask(tmp_path, "folder")
    assert said["backend"] != "environment"  # the other credentials do have the keychain
    assert said["asked"]  # and are looked for in it
    assert (said["problem"], said["kept"], ours(said)) == ("", True, [])
    assert (tmp_path / "state" / "heinzel" / "between" / "keys.json").exists()


def test_without_the_variable_it_is_the_keychain(tmp_path):
    said = ask(tmp_path, None)
    assert said["kept"]
    assert {each[0] for each in ours(said)} >= {"get", "set"}
    assert not (tmp_path / "state" / "heinzel" / "between" / "keys.json").exists()


@pytest.mark.parametrize("odd", ["Folder", "folders", "1", "keychain"])
def test_an_odd_value_connects_nothing_and_asks_nobody(tmp_path, odd):
    said = ask(tmp_path, odd)
    assert "can only be" in said["refused"]
    assert ours(said) == []


def test_a_process_that_lost_the_variable_does_not_turn_to_the_keychain(tmp_path):
    ask(tmp_path, "folder")
    said = ask(tmp_path, None)
    assert "Start it with HZ_BETWEEN_KEYS=folder" in said["refused"]
    assert [each for each in ours(said) if each[0] != "get"] == []
