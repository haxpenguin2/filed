"""Encryption of Filed's own secrets at rest.

What this protects
------------------
Filed keeps a handful of small, extremely sensitive files: the password verifiers
(``credentials.json`` / ``admin.json``), the key that signs every login cookie, and the
chat secret.  Anyone who can read them can forge sessions.  This module seals them with
AES-256-GCM under a *master key that is deliberately kept off the data drives*, so a stolen
disk, a leaked backup or an unencrypted mirror replica reveals nothing usable.

The master key comes from, in order:

1. ``FILED_MASTER_KEY_FILE``  - path to a file holding the key (must be mode 0600 or tighter)
2. ``$CREDENTIALS_DIRECTORY/filed-master-key`` - a systemd credential (``LoadCredential=`` or
   TPM-sealed ``LoadCredentialEncrypted=``)
3. ``FILED_MASTER_KEY``       - the key itself (hex or base64).  Convenient, but environment
   variables are visible to root and to the service user, so prefer 1 or 2.

``FILED_SECRET_ENCRYPTION`` selects the policy:

``auto`` (default)  seal when a key is configured, otherwise keep today's plain 0600 files
                    (and say so at start-up)
``required``        refuse to start without a key and refuse plain secret files
``off``             never seal (an already-sealed file still needs its key to be read)

Plain files found while a key is configured are sealed in place the first time they are read.

This is *not* a substitute for encrypting the drives themselves (see storage_guard.py); it
protects the secrets even where whole-disk encryption is absent or already unlocked.
"""

import base64
import binascii
import hashlib
import hmac
import os
import secrets
import stat
from pathlib import Path

MAGIC = b"FILED-SEALED-1\n"
KEY_FILE_ENV = "FILED_MASTER_KEY_FILE"
KEY_ENV = "FILED_MASTER_KEY"
MODE_ENV = "FILED_SECRET_ENCRYPTION"
CREDENTIAL_NAME = "filed-master-key"
KEY_BYTES = 32
NONCE_BYTES = 12
MODES = ("auto", "required", "off")


class VaultError(Exception):
    """Raised for any problem that must stop start-up rather than be guessed around."""


def _aesgcm_class():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:  # pragma: no cover - exercised only on hosts without the package
        raise VaultError(
            "Encrypting secrets needs the 'cryptography' package. Install it with: "
            "sudo apt install python3-cryptography   (or: pip install cryptography)"
        )
    return AESGCM


def mode(environ=None):
    environ = os.environ if environ is None else environ
    value = str(environ.get(MODE_ENV, "auto")).strip().lower() or "auto"
    if value not in MODES:
        raise VaultError("%s must be one of: %s" % (MODE_ENV, ", ".join(MODES)))
    return value


def parse_key_text(text):
    """Accept a 32-byte key written as 64 hex characters or as base64."""
    value = str(text).strip()
    if not value:
        raise VaultError("the master key is empty")
    if len(value) == KEY_BYTES * 2:
        try:
            return binascii.unhexlify(value)
        except (binascii.Error, ValueError):
            pass
    try:
        raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    except (binascii.Error, ValueError):
        raw = b""
    if len(raw) != KEY_BYTES:
        raise VaultError("the master key must be exactly 32 random bytes, written as 64 hex "
                         "characters or as base64 (create one with: python3 -m filed --gen-master-key PATH)")
    return raw


def _read_key_file(path, label):
    path = Path(path)
    try:
        info = path.stat()
    except OSError as exc:
        raise VaultError("cannot read the %s %s: %s" % (label, path, exc.strerror or exc))
    if not stat.S_ISREG(info.st_mode):
        raise VaultError("the %s %s is not a regular file" % (label, path))
    if info.st_mode & 0o077:
        raise VaultError("the %s %s is accessible by other users; run: chmod 600 %s" % (label, path, path))
    try:
        return parse_key_text(path.read_text(encoding="ascii", errors="strict"))
    except UnicodeDecodeError:
        raise VaultError("the %s %s is not a text key file" % (label, path))


def load_master_key(environ=None):
    """Return the 32-byte master key, or None when none is configured."""
    environ = os.environ if environ is None else environ
    key_file = str(environ.get(KEY_FILE_ENV, "")).strip()
    if key_file:
        return _read_key_file(key_file, "master key file")
    directory = str(environ.get("CREDENTIALS_DIRECTORY", "")).strip()
    if directory:
        candidate = Path(directory) / CREDENTIAL_NAME
        if candidate.exists():
            # systemd hands credentials over in a private, root-only tmpfs; the mode is its business.
            try:
                return parse_key_text(candidate.read_text(encoding="ascii"))
            except (OSError, UnicodeDecodeError) as exc:
                raise VaultError("cannot read the systemd credential %s: %s" % (candidate, exc))
    inline = str(environ.get(KEY_ENV, "")).strip()
    if inline:
        return parse_key_text(inline)
    return None


def _hkdf(master, purpose, length=KEY_BYTES):
    """HKDF-SHA256 (RFC 5869) so each kind of secret is sealed under its own derived key."""
    prk = hmac.new(b"filed-vault-v1", master, hashlib.sha256).digest()
    info = b"filed-vault-v1:" + purpose.encode("utf-8")
    output, block, counter = b"", b"", 1
    while len(output) < length:
        block = hmac.new(prk, block + info + bytes([counter]), hashlib.sha256).digest()
        output += block
        counter += 1
    return output[:length]


def is_sealed(blob):
    return bytes(blob).startswith(MAGIC)


def seal(plaintext, purpose, master):
    """Encrypt ``plaintext`` for ``purpose``; the purpose is authenticated, so blobs cannot be swapped."""
    AESGCM = _aesgcm_class()
    nonce = secrets.token_bytes(NONCE_BYTES)
    aad = b"filed-vault-v1:" + purpose.encode("utf-8")
    ciphertext = AESGCM(_hkdf(master, purpose)).encrypt(nonce, bytes(plaintext), aad)
    return MAGIC + base64.b64encode(nonce + ciphertext) + b"\n"


def unseal(blob, purpose, master):
    AESGCM = _aesgcm_class()
    blob = bytes(blob)
    if not blob.startswith(MAGIC):
        raise VaultError("not a sealed Filed secret")
    try:
        raw = base64.b64decode(blob[len(MAGIC):].strip(), validate=True)
        nonce, ciphertext = raw[:NONCE_BYTES], raw[NONCE_BYTES:]
        aad = b"filed-vault-v1:" + purpose.encode("utf-8")
        return AESGCM(_hkdf(master, purpose)).decrypt(nonce, ciphertext, aad)
    except VaultError:
        raise
    except Exception:
        # Wrong key, wrong purpose or a damaged/tampered file all look identical on purpose.
        raise VaultError("could not decrypt %s: wrong master key, or the file was damaged or altered" % purpose)


def write_private_file(path, data):
    """Atomically write ``data`` with mode 0600 (no window where it is world-readable)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp-%d" % os.getpid())
    descriptor = os.open(str(temporary), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(str(temporary), str(path))
        os.chmod(str(path), 0o600)
    except BaseException:
        try:
            os.unlink(str(temporary))
        except OSError:
            pass
        raise
    try:
        directory = os.open(str(path.parent), os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except OSError:
        pass


def write_secret_file(path, data, purpose, environ=None):
    """Store a secret, sealed whenever policy and key allow it."""
    environ = os.environ if environ is None else environ
    policy = mode(environ)
    master = load_master_key(environ) if policy != "off" else None
    if policy == "required" and master is None:
        raise VaultError("%s=required but no master key is configured (%s, systemd credential '%s' or %s)"
                         % (MODE_ENV, KEY_FILE_ENV, CREDENTIAL_NAME, KEY_ENV))
    payload = seal(data, purpose, master) if master is not None else bytes(data)
    write_private_file(path, payload)


def read_secret_file(path, purpose, environ=None):
    """Read a secret, decrypting it, and sealing a still-plain file in place when a key exists.

    Raises FileNotFoundError when the file is missing so callers keep their existing
    "not configured" handling.
    """
    environ = os.environ if environ is None else environ
    path = Path(path)
    blob = path.read_bytes()
    policy = mode(environ)
    master = load_master_key(environ)
    if is_sealed(blob):
        if master is None:
            raise VaultError("%s is encrypted but no master key is configured (%s, systemd credential '%s' or %s)"
                             % (path, KEY_FILE_ENV, CREDENTIAL_NAME, KEY_ENV))
        return unseal(blob, purpose, master)
    if policy == "required":
        if master is None:
            raise VaultError("%s=required but no master key is configured" % MODE_ENV)
        # Seal the legacy plain file now; verify the round trip before replacing it.
        sealed = seal(blob, purpose, master)
        if unseal(sealed, purpose, master) != blob:
            raise VaultError("internal error while sealing %s; file left unchanged" % path)
        write_private_file(path, sealed)
        return blob
    if policy == "auto" and master is not None:
        sealed = seal(blob, purpose, master)
        if unseal(sealed, purpose, master) != blob:
            raise VaultError("internal error while sealing %s; file left unchanged" % path)
        write_private_file(path, sealed)
    return blob


def generate_master_key_file(path):
    """Create a new random master key file (0600). Refuses to overwrite an existing file."""
    path = Path(path)
    if path.exists() or path.is_symlink():
        raise VaultError("%s already exists; refusing to overwrite a master key" % path)
    path.parent.mkdir(parents=True, exist_ok=True)
    key_text = base64.b64encode(secrets.token_bytes(KEY_BYTES)).decode("ascii")
    descriptor = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="ascii") as stream:
        stream.write(key_text + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    return path


def status(environ=None):
    """One line for the start-up banner."""
    environ = os.environ if environ is None else environ
    policy = mode(environ)
    if policy == "off":
        return "secret encryption: off (FILED_SECRET_ENCRYPTION=off)"
    master = load_master_key(environ)
    if master is None:
        if policy == "required":
            raise VaultError("%s=required but no master key is configured" % MODE_ENV)
        return "secret encryption: NOT ACTIVE (no master key configured; password verifiers and login-signing keys are stored as plain 0600 files)"
    return "secret encryption: active (AES-256-GCM, key held outside the data drives)"
