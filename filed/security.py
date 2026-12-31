"""Shared security helpers: password hashing, password policy, reserved names, login throttling.

Nothing here depends on the rest of Filed, so it can be tested on its own.
"""

import hashlib
import hmac
import os
import secrets
import threading
import time

# --------------------------------------------------------------------------------------
# Password hashing
# --------------------------------------------------------------------------------------
# scrypt is memory-hard, so a stolen database cannot be cracked cheaply on GPUs/ASICs the way
# the previous PBKDF2-SHA256 could.  The parameters (N=2^15, r=8, p=3) are an OWASP-listed
# equivalent-strength setting that needs only ~32 MiB per hash.
#
# The database columns are unchanged (salt BLOB, password_hash BLOB).  New hashes are
# recognised by a tag at the front of the salt; the old 16-byte salts are PBKDF2 and are
# upgraded to scrypt automatically the next time that person logs in.
SCRYPT_TAG = b"$s1$"
SCRYPT_N = 2 ** 15
SCRYPT_R = 8
SCRYPT_P = 3
SCRYPT_MAXMEM = 96 * 1024 * 1024
SALT_BYTES = 16
HASH_BYTES = 32
LEGACY_PBKDF2_ROUNDS = 310_000

# Hashing is deliberately expensive, so cap how many run at once: a burst of logins must not
# be able to exhaust the server's memory (each scrypt call holds ~32 MiB).
_KDF_SLOTS = threading.BoundedSemaphore(max(1, int(os.environ.get("FILED_KDF_CONCURRENCY", "3") or "3")))


def _scrypt(password_bytes, salt):
    with _KDF_SLOTS:
        return hashlib.scrypt(password_bytes, salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P,
                              maxmem=SCRYPT_MAXMEM, dklen=HASH_BYTES)


def hash_password(password):
    """Return (salt_blob, digest) for a new password."""
    salt = SCRYPT_TAG + secrets.token_bytes(SALT_BYTES)
    return salt, _scrypt(str(password).encode("utf-8"), salt)


def verify_password(password, salt_blob, stored_hash, legacy_rounds=LEGACY_PBKDF2_ROUNDS):
    """Check a password against a stored salt/hash pair.

    Returns (matches, needs_upgrade).  ``needs_upgrade`` is True for a correct password whose
    stored hash still uses the legacy PBKDF2 scheme, so the caller can re-hash it.
    """
    salt_blob = bytes(salt_blob)
    stored_hash = bytes(stored_hash)
    password_bytes = str(password).encode("utf-8")
    if salt_blob.startswith(SCRYPT_TAG):
        candidate = _scrypt(password_bytes, salt_blob)
        return hmac.compare_digest(candidate, stored_hash), False
    with _KDF_SLOTS:
        candidate = hashlib.pbkdf2_hmac("sha256", password_bytes, salt_blob, legacy_rounds, dklen=HASH_BYTES)
    matches = hmac.compare_digest(candidate, stored_hash)
    return matches, matches


_DUMMY_SALT = SCRYPT_TAG + b"\x00" * SALT_BYTES


def burn_password_time(password):
    """Spend the same time as a real check, for logins naming an account that does not exist.

    Without this, "no such user" returns instantly while "wrong password" takes ~0.3 s, which
    lets anyone list valid usernames just by timing the login form.
    """
    _scrypt(str(password).encode("utf-8"), _DUMMY_SALT)


# --------------------------------------------------------------------------------------
# Password policy for new passwords
# --------------------------------------------------------------------------------------
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 256

_COMMON_PASSWORDS = frozenset("""
password password1 password12 password123 password1234 passw0rd p@ssw0rd p@ssword
123456789012 1234567890123 qwertyuiopas qwertyuiop12 qwerty123456 qwertyuiop123
iloveyou1234 letmein12345 welcome12345 administrator admin1234567 changeme1234
abcdefghijkl abcd12345678 111111111111 000000000000 123123123123 321321321321
football1234 baseball1234 dragon123456 monkey123456 sunshine1234 princess1234
trustno1trustno1 correcthorsebatterystaple
""".split())


def password_problem(password, username=""):
    """Return a short human-readable reason a *new* password is unacceptable, or None."""
    password = str(password)
    if len(password) < MIN_PASSWORD_LENGTH or len(password) > MAX_PASSWORD_LENGTH:
        return "Password must be %d–%d characters" % (MIN_PASSWORD_LENGTH, MAX_PASSWORD_LENGTH)
    lowered = password.lower()
    if lowered in _COMMON_PASSWORDS:
        return "That password is too common. Choose something harder to guess"
    if len(set(password)) < 5:
        return "Password needs more variety than a few repeated characters"
    username = str(username or "").strip().lower()
    if len(username) >= 4 and username in lowered:
        return "Password must not contain your username"
    return None


# --------------------------------------------------------------------------------------
# Reserved usernames (so nobody can register as the admin, or as a lookalike of it)
# --------------------------------------------------------------------------------------
BASE_RESERVED_USERNAMES = frozenset({
    "root", "admin", "administrator", "sysadmin", "superuser", "owner", "system", "server", "filed",
    "moderator", "mod", "staff", "support", "security", "webmaster", "official", "everyone", "here",
    "channel", "anonymous", "guest", "nobody", "null", "undefined",
})

_LOOKALIKES = str.maketrans({"0": "o", "1": "l", "i": "l", "3": "e", "4": "a", "5": "s", "7": "t", "_": ""})


def username_skeleton(name):
    """Collapse look-alike characters so 'adm1n', 'Admin' and 'adm_in' all compare equal."""
    return str(name).strip().lower().translate(_LOOKALIKES)


def is_reserved_username(name, extra=()):
    skeleton = username_skeleton(name)
    if not skeleton:
        return True
    reserved = {username_skeleton(item) for item in BASE_RESERVED_USERNAMES}
    reserved.update(username_skeleton(item) for item in extra if str(item).strip())
    return skeleton in reserved


# --------------------------------------------------------------------------------------
# Login throttling with exponential back-off
# --------------------------------------------------------------------------------------
class LoginThrottle:
    """Per-key failure counter. After ``free_failures`` misses each further miss doubles the wait.

    Use one instance keyed by client address and another keyed by account name, so one source
    cannot hammer many accounts and many sources cannot hammer one account.
    """

    def __init__(self, free_failures=5, base_delay=30, max_delay=900, forget_after=3600,
                 max_keys=20000, clock=time.monotonic):
        self.free_failures = int(free_failures)
        self.base_delay = float(base_delay)
        self.max_delay = float(max_delay)
        self.forget_after = float(forget_after)
        self.max_keys = int(max_keys)
        self._clock = clock
        self._state = {}
        self._lock = threading.Lock()

    def _live(self, key, now):
        entry = self._state.get(key)
        if entry is None:
            return None
        if now - entry["last"] > self.forget_after and entry["until"] <= now:
            self._state.pop(key, None)
            return None
        return entry

    def retry_after(self, *keys):
        """Seconds the caller must still wait (0 when attempts are allowed)."""
        now = self._clock()
        wait = 0.0
        with self._lock:
            for key in keys:
                entry = self._live(key, now)
                if entry and entry["until"] > now:
                    wait = max(wait, entry["until"] - now)
        return int(wait) + (1 if wait % 1 else 0)

    def record_failure(self, *keys):
        now = self._clock()
        with self._lock:
            for key in keys:
                entry = self._live(key, now) or {"failures": 0, "until": 0.0, "last": now}
                entry["failures"] += 1
                entry["last"] = now
                excess = entry["failures"] - self.free_failures
                if excess >= 0:
                    entry["until"] = now + min(self.max_delay, self.base_delay * (2 ** min(excess, 20)))
                self._state[key] = entry
            if len(self._state) > self.max_keys:
                for stale in sorted(self._state, key=lambda item: self._state[item]["last"])[:self.max_keys // 4]:
                    self._state.pop(stale, None)

    def record_success(self, *keys):
        with self._lock:
            for key in keys:
                self._state.pop(key, None)


# --------------------------------------------------------------------------------------
# Extra response headers applied to every reply that does not set its own
# --------------------------------------------------------------------------------------
HSTS_HEADER = ("Strict-Transport-Security", "max-age=31536000; includeSubDomains")

BASELINE_HEADERS = (
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("Cross-Origin-Opener-Policy", "same-origin"),
    ("X-Permitted-Cross-Domain-Policies", "none"),
    ("Permissions-Policy",
     "camera=(self), microphone=(self), display-capture=(self), fullscreen=(self), autoplay=(self), "
     "clipboard-read=(self), clipboard-write=(self), geolocation=(), payment=(), usb=(), serial=(), "
     "bluetooth=(), midi=(), accelerometer=(), gyroscope=(), magnetometer=(), interest-cohort=()"),
)
