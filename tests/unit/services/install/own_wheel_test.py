"""hz's own copy of the release wheel it runs: one, checked each time, and used only for hz's own address."""

import hashlib

import pytest

from heinzel import HeinzelError
from heinzel.services.install._own_wheel import GONE, OwnWheel, explained, from_kept
from heinzel.services.install._receipt_pins import RELEASE_WHEEL_PREFIX

pytestmark = pytest.mark.unit

URL = f"{RELEASE_WHEEL_PREFIX}0.9.100.dev31/heinzel-0.9.100.dev31-py3-none-any.whl"
NEXT = URL.replace("dev31", "dev32")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def command(core, *plugins):
    return ["uv", "tool", "install", "--reinstall", "--python", "/python", core, *plugins]


@pytest.fixture
def store(tmp_path):
    return OwnWheel(tmp_path)


def test_one_wheel_is_kept_and_one_that_is_not_its_digest_never(store):
    assert store.find(URL) is None
    assert not store.folder.exists()  # looking creates nothing
    store.keep(URL, digest(b"old"), b"old")
    with pytest.raises(HeinzelError, match="not the file its digest names"):
        store.keep(NEXT, digest(b"new"), b"other")
    assert store.find(URL).read_bytes() == b"old"
    store.keep(NEXT, digest(b"new"), b"new")
    assert (store.find(URL), store.find(NEXT).read_bytes()) == (None, b"new")
    assert len(list(store.folder.iterdir())) == 1
    store.forget()
    store.forget()
    assert not store.folder.exists()


def test_a_changed_or_linked_copy_is_not_used(store, tmp_path):
    store.keep(URL, digest(b"wheel"), b"wheel")
    path = store.find(URL)
    path.write_bytes(b"tampered")
    assert store.find(URL) is None
    path.unlink()
    (tmp_path / "elsewhere").write_bytes(b"wheel")
    path.symlink_to(tmp_path / "elsewhere")
    assert store.find(URL) is None


def test_only_hzs_own_address_is_replaced_and_its_extras_stay(store):
    store.keep(URL, digest(b"wheel"), b"wheel")
    given, after = from_kept(command(f"heinzel[web] @ {URL}#sha256={digest(b'wheel')}", "--with", "x"), store)
    assert given == command(f"heinzel[web] @ {store.find(URL).as_uri()}", "--with", "x")
    assert after is not None
    for other in (command("heinzel>=0.9"), command(f"heinzel @ {NEXT}"), ["uv", "pip", "install", f"heinzel @ {URL}"]):
        assert from_kept(other, store) == (other, None)
    assert from_kept(command(f"heinzel @ {URL}"), None)[1] is None


@pytest.mark.parametrize(
    ("core", "output", "said"),
    [
        (f"heinzel @ {URL}", f"HTTP status client error (404 Not Found) for url ({URL})", True),
        (f"heinzel @ {URL}", f"Failed to fetch: {URL}: connection refused", False),
        (f"heinzel @ {URL}", "404 Not Found: https://example.invalid/plugin.whl", False),
        ("heinzel>=0.9", f"404 Not Found: {URL}", False),
    ],
)
def test_only_a_deleted_release_of_hz_itself_is_explained(core, output, said):
    assert explained(command(core), output) == (GONE if said else "")
