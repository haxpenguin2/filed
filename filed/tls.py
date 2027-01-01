"""Native HTTPS for Filed, so passwords and session cookies never cross a network in clear text.

Set ``FILED_TLS_CERT`` and ``FILED_TLS_KEY`` (PEM files).  The certificate is re-read
automatically when the files change, so renewals (certbot, ``tailscale cert``) need no restart.
``FILED_TLS_KEY_PASSWORD_FILE`` may name a file holding the key's passphrase.

Settings: TLS 1.2 minimum, forward-secret AEAD cipher suites only, no compression, server
cipher preference.  TLS 1.3 suites are always strong and are left at the library defaults.
"""

import datetime
import ipaddress
import os
import ssl
import threading
import time
from pathlib import Path

CERT_ENV = "FILED_TLS_CERT"
KEY_ENV = "FILED_TLS_KEY"
KEY_PASSWORD_FILE_ENV = "FILED_TLS_KEY_PASSWORD_FILE"
HANDSHAKE_TIMEOUT = 10.0
RELOAD_CHECK_SECONDS = 30.0
TLS12_CIPHERS = "ECDHE+AESGCM:ECDHE+CHACHA20"


class TLSConfigError(Exception):
    pass


def build_context(cert_file, key_file, key_password=None):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.set_ciphers(TLS12_CIPHERS)
    context.options |= ssl.OP_NO_COMPRESSION | ssl.OP_CIPHER_SERVER_PREFERENCE
    try:
        context.set_alpn_protocols(["http/1.1"])
    except NotImplementedError:  # pragma: no cover - very old OpenSSL
        pass
    try:
        context.load_cert_chain(certfile=str(cert_file), keyfile=str(key_file), password=key_password)
    except (OSError, ssl.SSLError) as exc:
        raise TLSConfigError("cannot load the TLS certificate/key (%s, %s): %s" % (cert_file, key_file, exc))
    return context


class ReloadingContext:
    """Holds the live SSLContext and swaps in a fresh one when the certificate files change."""

    def __init__(self, cert_file, key_file, key_password=None, check_seconds=RELOAD_CHECK_SECONDS, clock=time.monotonic):
        self.cert_file = Path(cert_file)
        self.key_file = Path(key_file)
        self._password = key_password
        self._check_seconds = check_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._signature = self._stat_signature()
        self._context = build_context(self.cert_file, self.key_file, self._password)
        self._checked = clock()

    def _stat_signature(self):
        try:
            cert, key = self.cert_file.stat(), self.key_file.stat()
        except OSError:
            return None
        # st_ino is part of the signature: a renewal written via rename/replace
        # swaps the inode, which detects the change even when the coarse
        # timestamp granularity (a few ms) would hide it from mtime alone.
        return (cert.st_ino, cert.st_mtime_ns, cert.st_size, key.st_ino, key.st_mtime_ns, key.st_size)

    @property
    def context(self):
        now = self._clock()
        if now - self._checked >= self._check_seconds:
            with self._lock:
                if now - self._checked >= self._check_seconds:
                    self._checked = now
                    signature = self._stat_signature()
                    if signature is not None and signature != self._signature:
                        try:
                            self._context = build_context(self.cert_file, self.key_file, self._password)
                            self._signature = signature
                        except TLSConfigError:
                            # Keep serving the old certificate rather than going down mid-renewal.
                            pass
        return self._context


def from_environment(environ=None):
    """Return a ReloadingContext when TLS is configured, None when it is not."""
    environ = os.environ if environ is None else environ
    cert = str(environ.get(CERT_ENV, "")).strip()
    key = str(environ.get(KEY_ENV, "")).strip()
    if not cert and not key:
        return None
    if not cert or not key:
        raise TLSConfigError("set both %s and %s (or neither)" % (CERT_ENV, KEY_ENV))
    password = None
    password_file = str(environ.get(KEY_PASSWORD_FILE_ENV, "")).strip()
    if password_file:
        try:
            password = Path(password_file).read_text(encoding="utf-8").rstrip("\r\n")
        except OSError as exc:
            raise TLSConfigError("cannot read %s %s: %s" % (KEY_PASSWORD_FILE_ENV, password_file, exc.strerror or exc))
    return ReloadingContext(cert, key, password)


def generate_self_signed(cert_path, key_path, names, days=397):
    """Create a self-signed ECDSA P-256 server certificate (for a LAN or VPN without a public name).

    Browsers will warn until the certificate is trusted on each device, so prefer a real
    certificate (Let's Encrypt, ``tailscale cert``) when you can.  Refuses to overwrite files.
    """
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    except ImportError:
        raise TLSConfigError("generating a certificate needs the 'cryptography' package "
                             "(sudo apt install python3-cryptography) or use openssl yourself")
    names = [str(name).strip() for name in names if str(name).strip()]
    if not names:
        raise TLSConfigError("give at least one host name or IP address for the certificate")
    cert_path, key_path = Path(cert_path), Path(key_path)
    for target in (cert_path, key_path):
        if target.exists() or target.is_symlink():
            raise TLSConfigError("%s already exists; refusing to overwrite it" % target)
    key = ec.generate_private_key(ec.SECP256R1())
    alternatives = []
    for name in names:
        try:
            alternatives.append(x509.IPAddress(ipaddress.ip_address(name)))
        except ValueError:
            alternatives.append(x509.DNSName(name))
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, names[0][:64]),
                         x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Filed")])
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject).issuer_name(subject).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=int(days)))
        .add_extension(x509.SubjectAlternativeName(alternatives), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                                     data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                     crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(key, hashes.SHA256())
    )
    cert_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(str(key_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))
    cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    return cert_path, key_path
