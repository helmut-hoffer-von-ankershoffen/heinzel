"""The login keychain by its path, for an hz with a name of its own; macOS is made up here, no keychain is opened."""

from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest
from keyring.errors import PasswordDeleteError

from heinzel import HeinzelError
from heinzel.modules.system.credential import _login_keychain, _service
from heinzel.modules.system.credential._login_keychain import LoginKeychain
from heinzel.modules.system.credential._service import KeyringBackend, is_os_keychain, select_backend
from heinzel.services.ai._sign_in import keep_key
from heinzel.services.core._own_keychain import KeychainClosedError
from heinzel.spec._web_search import WebSearchSource

pytestmark = pytest.mark.unit

FILE_REF, NOT_FOUND, LOCKED, WRONG_KIND = 77, -25300, -25308, -50


class MadeUpMac:
    """macOS as `LoginKeychain` calls it: one opened file, and what is asked of it."""

    class Error(Exception):
        @classmethod
        def raise_for_status(cls, status):
            if status == NOT_FOUND:
                raise MadeUpMac.NotFound
            if status:
                raise MadeUpMac.Error(status)

    class NotFound(Error):  # noqa: N818 - the name keyring has
        pass

    def __init__(self) -> None:
        self.items = {("heinzel/brave", "api-key"): "of the usual hz"}
        self.opened, self.windows, self.unlocked, self.seen = [], True, True, None
        self.refuses, self.forgets = False, False
        self._sec = SimpleNamespace(
            SecKeychainSetUserInteractionAllowed=self._windows,
            SecKeychainOpen=self._open,
            SecKeychainGetStatus=self._status,
            SecItemUpdate=partial(self._changed),
        )
        self.bytes: list[bytes] = []
        self._found = SimpleNamespace(CFDataCreate=partial(self._data), CFRelease=partial(self._freed))

    def _freed(self, made):
        if isinstance(made, dict):  # what named the change; it holds the bytes too
            made.clear()
        else:
            self.bytes[made.value - 1] = b""

    def _data(self, _allocator, raw, length):
        self.bytes.append(raw[:length])
        return len(self.bytes)

    def _windows(self, allowed):
        self.windows = bool(allowed.value)
        return 0

    def _open(self, path, into):
        assert not self.windows
        self.opened.append(path.decode())
        into._obj.value = FILE_REF
        return 0

    def _status(self, keychain, into):
        assert keychain.value == FILE_REF
        into._obj.value = int(self.unlocked)
        return 0

    @staticmethod
    def k_(name):
        return name

    @staticmethod
    def create_query(**asked):
        return asked

    def _key(self, asked, where):
        assert asked[where] == ([FILE_REF] if where == "kSecMatchSearchList" else FILE_REF)  # this file and no other
        assert asked["kSecClass"] == "kSecClassGenericPassword"
        return asked["kSecAttrService"], asked["kSecAttrAccount"]

    def SecItemCopyMatching(self, asked, _into):  # noqa: N802 - the name macOS has
        self.seen = self.items.get(self._key(asked, "kSecMatchSearchList"))
        return NOT_FOUND if self.seen is None else 0

    def SecItemAdd(self, asked, _into):  # noqa: N802 - the name macOS has
        if self.refuses:
            return LOCKED
        if self.forgets:
            return 0
        where = {**asked, "kSecUseKeychain": asked["kSecUseKeychain"].value}
        self.items[self._key(where, "kSecUseKeychain")] = asked["kSecValueData"]
        return 0

    def _changed(self, asked, change):
        if self.refuses:
            return LOCKED
        key = self._key(asked, "kSecMatchSearchList")
        if key not in self.items:
            return NOT_FOUND
        if isinstance(change["kSecValueData"], str):  # macOS takes only bytes here (tried on 2026-12-26)
            return WRONG_KIND
        self.items[key] = self.bytes[change["kSecValueData"].value - 1].decode()
        return 0

    def SecItemDelete(self, asked):  # noqa: N802 - the name macOS has
        return 0 if self.items.pop(self._key(asked, "kSecMatchSearchList"), None) is not None else NOT_FOUND

    def cfstr_to_str(self, _data):
        return self.seen


@pytest.fixture
def mac(tmp_path, monkeypatch):
    made, file = MadeUpMac(), tmp_path / "login.keychain-db"
    file.write_bytes(b"made up")
    monkeypatch.setattr(_login_keychain, "login_keychain", lambda: file)
    monkeypatch.setattr(LoginKeychain, "_api", made)
    monkeypatch.setattr(LoginKeychain, "_alone", lambda _self, keychain: [keychain.value])
    made.file = file
    return made


def test_a_key_is_kept_read_and_removed_in_this_one_file_without_a_window(mac):
    own = LoginKeychain("heinzel-try-out/")
    assert own.get_password("heinzel-try-out/brave", "api-key") is None
    for value in ("first", "second"):
        own.set_password("heinzel-try-out/brave", "api-key", value)
        assert own.get_password("heinzel-try-out/brave", "api-key") == value
    assert mac.bytes
    assert not any(mac.bytes)  # no copy of a key stays in memory
    own.delete_password("heinzel-try-out/brave", "api-key")
    with pytest.raises(PasswordDeleteError):
        own.delete_password("heinzel-try-out/brave", "api-key")
    assert mac.items == {("heinzel/brave", "api-key"): "of the usual hz"}
    assert set(mac.opened) == {str(mac.file)}
    assert not mac.windows


@pytest.mark.parametrize(
    "service",
    [
        "heinzel/brave",
        "heinzel-other/brave",
        "heinzel-try-out",
        "",
        "Chrome Safe Storage",
        "Chrome Safe Storage/heinzel-try-out/",
    ],
)
def test_an_entry_of_any_other_name_is_refused_before_the_file_is_opened(mac, service):
    own = LoginKeychain("heinzel-try-out/")
    for do in (own.get_password, own.delete_password, lambda s, n: own.set_password(s, n, "x")):
        with pytest.raises(HeinzelError, match="heinzel-try-out/"):
            do(service, "api-key")
    assert mac.opened == []


@pytest.mark.parametrize(
    "prefix", ["", "/", "Chrome", "Chrome Safe Storage/", "heinzel/", "heinzel-try-out", "heinzel-a/b/"]
)
def test_only_the_name_of_a_second_hz_opens_it(mac, prefix):
    with pytest.raises(HeinzelError, match="name of a second hz"):
        LoginKeychain(prefix)
    assert mac.opened == []


def test_a_locked_or_missing_file_is_said_and_nothing_is_made(mac):
    own = LoginKeychain("heinzel-try-out/")
    mac.unlocked = False
    with pytest.raises(HeinzelError, match="locked"):
        own.set_password("heinzel-try-out/brave", "api-key", "x")
    mac.file.unlink()
    with pytest.raises(HeinzelError, match="not where"):
        own.set_password("heinzel-try-out/brave", "api-key", "x")
    assert len(mac.items) == 1
    assert not mac.file.exists()


def test_the_file_is_the_account_s_whatever_the_home_says(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(_login_keychain.pwd, "getpwuid", lambda _uid: SimpleNamespace(pw_dir="/Users/ada"))
    assert _login_keychain.login_keychain() == Path("/Users/ada/Library/Keychains/login.keychain-db")


class Usual:
    """keyring's own backend for a Mac, which must not be used by an hz with a name of its own."""

    name = "macOS Keyring"

    def get_password(self, *_):
        pytest.fail("the usual keychain was asked")


Usual.__module__, Usual.__qualname__ = "keyring.backends.macOS", "Keyring"


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_only_an_hz_with_a_name_of_its_own_on_a_mac_takes_the_file(monkeypatch, mac, platform):
    monkeypatch.setattr("keyring.get_keyring", Usual)
    monkeypatch.setattr(_service.sys, "platform", platform)
    assert isinstance(select_backend("auto").keychain, Usual)
    monkeypatch.setenv("HZ_KEYCHAIN_NAME", "heinzel-try-out")
    own = select_backend("auto")
    assert isinstance(own, KeyringBackend)
    assert isinstance(own.keychain, LoginKeychain) is (platform == "darwin")
    assert own.os_keychain
    if platform == "darwin":
        assert is_os_keychain(own.keychain)
        assert own.get("brave", "api-key") is None


def test_a_stand_in_store_is_left_as_it_is(monkeypatch, mac):
    stand_in = SimpleNamespace(name="a stand-in", get_password=lambda *_: None)
    monkeypatch.setattr("keyring.get_keyring", lambda: stand_in)
    monkeypatch.setattr(_service.sys, "platform", "darwin")
    monkeypatch.setenv("HZ_KEYCHAIN_NAME", "heinzel-try-out")
    assert select_backend("keyring").keychain is stand_in


@pytest.mark.parametrize("key", ["made-up-key-0123", None])
def test_the_page_says_that_the_keychain_is_locked_and_never_the_key(mac, monkeypatch, key):
    mac.unlocked = False
    monkeypatch.setenv("HZ_KEYCHAIN_NAME", "heinzel-try-out")
    backend = KeyringBackend(LoginKeychain("heinzel-try-out/"))
    adapter = SimpleNamespace(
        keep_key=lambda value: backend.set("brave", "api-key", value),
        forget_key=lambda: backend.delete("brave", "api-key"),
    )
    with pytest.raises(HeinzelError) as said:
        keep_key(WebSearchSource("brave-search", "heinzel-brave", "0.1.0", adapter), key)
    done = "removed" if key is None else "kept"
    assert str(said.value) == f"The key was not {done}. The login keychain is locked; unlock it and try again."


def test_a_closed_keychain_without_words_is_still_one_sentence():
    def refuse(_key):
        raise KeychainClosedError

    source = WebSearchSource("brave-search", "heinzel-brave", "0.1.0", SimpleNamespace(keep_key=refuse))
    with pytest.raises(HeinzelError, match=r"^The key was not kept\. The keychain refused\.$"):
        keep_key(source, "made-up-key-0123")


def test_a_new_key_that_can_not_be_stored_leaves_the_old_one(mac):
    own, at = LoginKeychain("heinzel-try-out/"), ("heinzel-try-out/brave", "api-key")
    own.set_password(*at, "old")
    mac.refuses = True
    with pytest.raises(MadeUpMac.Error):
        own.set_password(*at, "new")
    assert own.get_password(*at) == "old"


def test_a_key_that_can_not_be_read_back_is_not_called_kept(mac):
    mac.forgets = True
    with pytest.raises(KeychainClosedError, match="could not be read back"):
        LoginKeychain("heinzel-try-out/").set_password("heinzel-try-out/brave", "api-key", "new")
