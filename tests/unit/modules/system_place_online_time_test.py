"""One request to the map online: it has one time for all of it, with encryption and without."""

import socket
import ssl
import threading
import time
from collections.abc import Iterator
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from heinzel.modules.system.place import _online
from heinzel.modules.system.place._online import NoAnswerError
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

HEAD = b"HTTP/1.1 200 OK\r\nConnection: close\r\n"


@pytest.fixture(scope="module")
def certificate(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """What a server called localhost shows; whoever is to believe it has to be told so."""
    key, now = ec.generate_private_key(ec.SECP256R1()), datetime.now(UTC)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
    built = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    secret = key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    file = tmp_path_factory.mktemp("certificate") / "localhost.pem"
    file.write_bytes(secret + built.public_bytes(pem))
    return file


class Service:
    """Answers one visitor with `says`, then with one blank after another until the test ends."""

    def __init__(self, certificate: Path) -> None:
        self.certificate, self.ended = certificate, threading.Event()
        self.door = socket.create_server(("127.0.0.1", 0))
        self.thread: threading.Thread | None = None

    def opens(self, scheme: str, says: bytes, *, trickles: bool, silent: bool = False) -> str:
        """Its address; `silent`: it takes the connection and never says a word."""

        def serve() -> None:
            with suppress(OSError):
                visitor, _ = self.door.accept()
                with visitor:
                    if silent:
                        self.ended.wait(scaled(30))
                        return
                    if scheme == "https":
                        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                        context.minimum_version = ssl.TLSVersion.TLSv1_2
                        context.load_cert_chain(self.certificate)
                        visitor = context.wrap_socket(visitor, server_side=True)
                    with visitor:
                        visitor.recv(65536)
                        visitor.sendall(says)
                        for _ in range(600 if trickles else 0):
                            if self.ended.wait(scaled(0.05)):
                                return
                            visitor.sendall(b" ")

        self.thread = threading.Thread(target=serve, daemon=True)
        self.thread.start()
        return f"{scheme}://localhost:{self.door.getsockname()[1]}/reverse"

    def close(self) -> None:
        self.ended.set()
        if self.thread is not None:
            self.thread.join(scaled(30))
        self.door.close()


@pytest.fixture
def service(certificate: Path) -> Iterator[Service]:
    there = Service(certificate)
    yield there
    there.close()


@pytest.mark.parametrize("scheme", ["http", "https"])
@pytest.mark.parametrize("says", [HEAD + b"X-Slow: ", HEAD + b"\r\n"], ids=["the head", "the body"])
def test_an_answer_that_only_trickles_in_ends_with_the_time(
    service: Service, certificate: Path, monkeypatch: pytest.MonkeyPatch, scheme: str, says: bytes
) -> None:
    monkeypatch.setenv("SSL_CERT_FILE", str(certificate))
    address = service.opens(scheme, says, trickles=True)
    begun = time.monotonic()
    with pytest.raises(NoAnswerError):
        _online._get(address, scaled(1))
    assert time.monotonic() - begun < scaled(10)


def test_a_handshake_nobody_answers_ends_with_the_time(service: Service) -> None:
    address = service.opens("https", b"", trickles=False, silent=True)
    begun = time.monotonic()
    with pytest.raises(NoAnswerError):
        _online._get(address, 0.5)
    assert time.monotonic() - begun < scaled(10)


def test_an_encrypted_answer_is_read(service: Service, certificate: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SSL_CERT_FILE", str(certificate))
    assert _online._get(service.opens("https", HEAD + b"\r\n{}", trickles=False), scaled(10)) == b"{}"


def test_a_service_nobody_vouches_for_is_not_believed(service: Service) -> None:
    with pytest.raises(NoAnswerError) as refused:
        _online._get(service.opens("https", HEAD + b"\r\n{}", trickles=False), scaled(10))
    assert "CERTIFICATE_VERIFY_FAILED" in str(refused.value.__cause__)
