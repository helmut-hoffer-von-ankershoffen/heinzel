"""Whom hz believes about a site: a certificate that is not right is refused wherever hz itself opens a connection."""

import contextlib
import datetime as dt
import socket
import ssl
import sys
import threading
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from heinzel.modules.heinzel import _between_call, _page_fetch
from heinzel.modules.system.claude import _oauth_http
from heinzel.services.core._bounded_process import ProcessOutcome
from heinzel.services.core._outside import PinnedHTTPS
from heinzel.testing import process_hang

pytestmark = pytest.mark.unit

NAME = "larch.net"
PEM = serialization.Encoding.PEM


def made(name, *, by=None, days=(-1, 1), root=False):
    """A key and a certificate for `name`, vouched for by `by` or by itself; worth nothing."""
    key = ec.generate_private_key(ec.SECP256R1())
    called = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
    signer, issuer = (by[0], by[1].subject) if by else (key, called)
    now = dt.datetime.now(dt.UTC)
    built = x509.CertificateBuilder().subject_name(called).issuer_name(issuer).public_key(key.public_key())
    built = built.serial_number(x509.random_serial_number())
    built = built.not_valid_before(now + dt.timedelta(days=days[0])).not_valid_after(now + dt.timedelta(days=days[1]))
    built = built.add_extension(x509.BasicConstraints(ca=root, path_length=None), critical=True)
    built = built.add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
    own = x509.SubjectKeyIdentifier.from_public_key(key.public_key())
    theirs = x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key())
    built = built.add_extension(own, critical=False).add_extension(theirs, critical=False)
    if root:
        use = dict.fromkeys(
            ("digital_signature", "content_commitment", "key_encipherment", "data_encipherment", "key_agreement"), False
        )
        signs = x509.KeyUsage(**use, key_cert_sign=True, crl_sign=True, encipher_only=False, decipher_only=False)
        built = built.add_extension(signs, critical=True)
    return key, built.sign(signer, hashes.SHA256())


@pytest.fixture(scope="module")
def shown(tmp_path_factory):
    """The one who vouches in this test, and the file a server shows for each case."""
    folder, root = tmp_path_factory.mktemp("certificates"), made("Larch Root", root=True)
    files = {"root": root[1].public_bytes(PEM).decode()}
    for case, (key, one) in {
        "good": made(NAME, by=root),
        "nobody vouches for it": made(NAME),
        "for another name": made("birch.org", by=root),
        "has run out": made(NAME, by=root, days=(-9, -2)),
        "not valid yet": made(NAME, by=root, days=(2, 9)),
    }.items():
        files[case] = folder / f"{len(files)}.pem"
        secret = key.private_bytes(PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        files[case].write_bytes(secret + one.public_bytes(PEM))
    return files


@contextlib.contextmanager
def server(file):
    """The port of a server on this computer that shows this certificate to one visitor."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(file)
    with socket.create_server(("127.0.0.1", 0)) as door:
        door.settimeout(process_hang())

        def serve():
            with contextlib.suppress(OSError):
                visitor, _ = door.accept()
                with visitor, context.wrap_socket(visitor, server_side=True) as safe:
                    safe.recv(1)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        yield door.getsockname()[1]
        thread.join(process_hang())


def page(port):
    return PinnedHTTPS(NAME, port, "127.0.0.1", _page_fetch.well_known(), 5)


def workspace(port):
    return _between_call._Secure(SimpleNamespace(host=NAME, port=port), "127.0.0.1")


def sign_in(port):
    return _oauth_http._Pinned(NAME, port, "127.0.0.1", 5)


WAYS = pytest.mark.parametrize("way", [page, workspace, sign_in])


@pytest.fixture
def vouched(shown, monkeypatch):
    """This computer believes the one who vouches in this test, beside whom it believes anyway."""
    before = ssl.create_default_context

    def context(*args, **kwargs):
        made_here = before(*args, **kwargs)
        made_here.load_verify_locations(cadata=shown["root"])
        return made_here

    monkeypatch.setattr(ssl, "create_default_context", context)


@WAYS
def test_a_right_certificate_is_taken_and_nothing_older_than_tls_1_2(way, shown, vouched):
    with server(shown["good"]) as port, contextlib.closing(way(port)) as connection:
        connection.connect()
        assert connection.sock.version() in {"TLSv1.2", "TLSv1.3"}
        assert connection.sock.context.minimum_version == ssl.TLSVersion.TLSv1_2


@WAYS
@pytest.mark.parametrize("case", ["nobody vouches for it", "for another name", "has run out", "not valid yet"])
def test_a_wrong_certificate_is_refused(way, case, shown, vouched):
    refused = pytest.raises(ssl.SSLCertVerificationError)
    with server(shown[case]) as port, contextlib.closing(way(port)) as connection, refused:
        connection.connect()


def test_hz_believes_only_who_may_vouch_for_sites():
    """macOS's file also names who may vouch for mail or programs only: none of them comes along."""
    alone = {*ssl.create_default_context().get_ca_certs(binary_form=True)}
    context = _page_fetch.well_known()
    more = [ssl.DER_cert_to_PEM_cert(each) for each in context.get_ca_certs(binary_form=True) if each not in alone]
    prints = {x509.load_pem_x509_certificate(each.encode()).fingerprint(hashes.SHA256()).hex() for each in more}
    assert prints <= _page_fetch._WEB_ROOTS
    assert bool(_page_fetch._more_roots()) is (sys.platform == "darwin")
    assert (context.verify_mode, context.check_hostname) == (ssl.CERT_REQUIRED, True)
    assert context.minimum_version == ssl.TLSVersion.TLSv1_2


@pytest.mark.parametrize("failed", [None, 1, OSError("no such tool")])
def test_a_list_that_could_not_be_read_once_is_read_the_next_time(failed, monkeypatch):
    root = made("Larch Root", root=True)[1]
    answers = [failed, ProcessOutcome(returncode=0, stdout=root.public_bytes(PEM).decode(), stderr="")]

    def run(*_args, **_kwargs):
        answer = answers.pop(0)
        if isinstance(answer, OSError):
            raise answer
        return answer if isinstance(answer, ProcessOutcome) else ProcessOutcome(answer, "", "")

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(_page_fetch, "run_bounded_process", run)
    monkeypatch.setattr(_page_fetch, "_WEB_ROOTS", {root.fingerprint(hashes.SHA256()).hex()})
    _page_fetch._read_roots.cache_clear()
    try:
        assert _page_fetch._more_roots() == ""
        assert "BEGIN CERTIFICATE" in _page_fetch._more_roots()
        assert _page_fetch._more_roots(), "a good answer is kept: nobody is asked a third time"
    finally:
        _page_fetch._read_roots.cache_clear()
