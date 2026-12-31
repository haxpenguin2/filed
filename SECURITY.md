# Filed security guide (release 1.2.210)

Nothing is "completely secure", and a document that claims so is lying to you. What this release
does is remove every way in that depends on *knowing the source code*, put real encryption
around your data and secrets, and make attacks that remain slow, loud and limited. This page says
exactly what is and is not covered.

## The principle: the source is public, the keys are not

Assume an attacker has read every line of Filed (this zip included). They should still get
nowhere, because everything that grants access is a *secret you hold*, never something written in
the code:

| Previously in the source / predictable | Now |
|---|---|
| An account named **`alice`** silently had full admin powers. Anyone who registered that name on a fresh or cleaned-up install became administrator. | No default administrator exists. Superusers are only those you list in `FILED_SUPERUSERS`, and sign-up **refuses** those names (and look-alikes such as `adm1n`, `Admin`, `root`, `everyone`). Create the account locally with `python3 -m filed --create-user NAME`. |
| `Server: Filed/1.2.198` told scanners the exact version. | `Server: Filed`. |
| Server IPs and logins were hard-coded in the deploy scripts. | Moved to a private `~/.config/filed-deploy.env` (see `deploy.env.example`). |
| Login pages were reachable over an optional unencrypted listener that was **on by default** (port 8081), with the `Secure` flag stripped from cookies. | Off by default; opting in prints a loud warning. |

What an attacker with the source still cannot do: guess a session (HMAC-signed with a random
per-install key), forge a cookie, read a password out of any file, or register as an administrator.
What the source does reveal is *how* things work, which is fine: the design does not depend on it
being secret.

## Encryption

### 1. Your files and databases (bulk data): encrypt the drive

Filed streams, seeks into, transcodes, unzips and mirrors your files. Encrypting bytes *inside*
the application would break every one of those and would be a home-made format far weaker than the
operating system's. So bulk data is encrypted at the block layer with **LUKS2 / dm-crypt**
(AES-256-XTS, Argon2id), which covers *everything on the drive at once*: files, the chat database
and its journal, thumbnails, transcode caches, mirror replicas.

* `tools/encrypt-drives.sh` builds a new encrypted volume safely (dry run by default; refuses
  anything mounted or already holding data). You then copy your data across.
* **Filed verifies it.** `python3 -m filed --security-check` reports, per directory, whether the
  storage is encrypted (LUKS, LVM-on-LUKS, gocryptfs, eCryptfs, CryFS and others are recognised).
  With `FILED_REQUIRE_ENCRYPTED_STORAGE=enforce` Filed **refuses to start** if any data directory
  or mirror is not on encrypted storage, so a forgotten mount can never silently write to a plain
  disk. Encryption Filed cannot see (ZFS native, fscrypt, self-encrypting drives) can be declared with
  `FILED_STORAGE_ENCRYPTION_ATTEST=/path,/other`; attested paths are reported as such.

What this protects against: a stolen, sold, RMA'd or discarded drive; a drive pulled from the
server. What it does not: someone who gets into the *running* machine while the volume is unlocked.

### 2. Filed's own secrets: AES-256-GCM with a key that is not on the drive

The password verifiers (`credentials.json`, `admin.json`) and the key that signs every login cookie
(`chat/secret`) are sealed with **AES-256-GCM** under a master key kept *off* the data drives.
A leaked backup, an unencrypted mirror or a copied disk then reveals nothing usable. Each file is
bound to its purpose, so copying one sealed file over another is detected and rejected.

```
sudo python3 -m filed --gen-master-key /etc/filed/master.key      # then back this file up OFF the server
```

Give it to the service as a systemd credential (`LoadCredential=filed-master-key:/etc/filed/master.key`,
see `filed.service.example`), or via `FILED_MASTER_KEY_FILE` (must be mode 600). Existing plain files
are sealed in place on first start. Modes: `FILED_SECRET_ENCRYPTION=auto` (seal if a key exists),
`required` (refuse to run without one), `off`. Requires `python3-cryptography`.

**If you lose the master key** the sealed files cannot be read; you would re-run `--setup` /
`--admin-setup` and everyone would log in again. Your chat history and files are unaffected.

### 3. In transit: HTTPS only

Filed can serve TLS itself: set `FILED_TLS_CERT` and `FILED_TLS_KEY` (TLS 1.2 minimum, forward-secret
AEAD ciphers only; certificates are re-read on renewal; handshakes run in worker threads under a
timeout so a stalled client cannot block others). `python3 -m filed --make-self-signed-cert
host.lan,192.168.1.5` makes a certificate for a LAN/VPN (browsers warn until trusted; prefer Let's
Encrypt or `tailscale cert`). Alternatively keep `FILED_HOST=127.0.0.1` behind an HTTPS proxy.
HSTS is sent on every HTTPS reply.

## Login hardening

* **Passwords**: scrypt (memory-hard; N=2^15, r=8, p=3) instead of PBKDF2. Existing accounts are
  upgraded automatically the next time they log in. The shared server password and admin password
  move to scrypt the next time you run `--setup` / `--admin-setup`; until then they keep verifying with
  the old PBKDF2 (still functional, just cheaper to crack offline if the file is stolen, which is
  another reason to seal it with the master key). New passwords must be 12+ characters, not a
  common password, and not contain the username.
* **No username probing**: a login for an unknown name now costs the same time as a wrong password.
* **Back-off**: failed logins are throttled per client address *and* per account with exponential
  delay, on top of the existing rate limits. (Per-address throttling needs the app to see real
  client addresses: with a reverse proxy on another machine, list it in `FILED_TRUSTED_PROXIES`.)
* **Real logout for accounts**: logging out revokes that account cookie on the server, and **changing
  your password signs out every other device**, so a stolen account cookie no longer lives for 30 days.
  (The shared server-password cookie and the admin cookie are stateless: re-running `--setup` /
  `--admin-setup` invalidates all of them at once; the admin one also expires after 8 hours.)
* **Admin console sessions last 8 hours** (`FILED_ADMIN_SESSION_HOURS`), not 30 days.
* Baseline headers on every reply: HSTS, `nosniff`, `Referrer-Policy: no-referrer`, COOP,
  Permissions-Policy, plus the existing CSP, frame and cache controls.

## Upgrading from 1.2.198: read before deploying

1. **Back up first**: the code *and* your chat database (`.nasdrive-chat/chat.sqlite3`) and both
   credential files. After accounts upgrade to scrypt, 1.2.198 cannot verify those passwords, so a
   rollback needs the pre-upgrade database.
2. **Your administrator will lose implicit powers** until you set `FILED_SUPERUSERS=<your username>`
   (that account keeps working; the separate admin password and `/admin` are unaffected).
3. **Remove `FILED_HTTP_PORT=8081`** from your service file. The old example set it explicitly, so it
   stays on unless you delete it. Old Android clients that need plain http:// can only use it on a
   network you fully trust (e.g. a private VPN).
4. `FILED_REQUIRE_ENCRYPTED_STORAGE` defaults to `warn`, so upgrading never stops your server. Move to
   `enforce` once `--security-check` shows everything encrypted.
5. Install the dependency: `sudo apt install python3-cryptography`.

## Recommended order

1. Back up. 2. `sudo apt install python3-cryptography`. 3. `--gen-master-key`, back it up elsewhere.
4. TLS (`--make-self-signed-cert` or a real certificate). 5. Set `FILED_SUPERUSERS`; remove `FILED_HTTP_PORT`.
6. Build an encrypted volume (`tools/encrypt-drives.sh`), copy data, verify. 7. `python3 -m filed
--security-check` until clean, then `FILED_REQUIRE_ENCRYPTED_STORAGE=enforce`.

## Known limits (honest list)

* **Drive encryption is the operating system's job.** Filed can verify it and refuse to run without
  it, but cannot create it for you, and I could not run the LUKS script against real hardware: test
  `tools/encrypt-drives.sh` on a spare drive first.
* **A running, unlocked server is readable by anyone who controls it** (root, or the service user).
* The Content-Security-Policy still allows inline scripts (`'unsafe-inline'`); the UI is built on
  them. A stored-XSS bug elsewhere would therefore not be stopped by CSP.
* The shared "server password" gate and the admin gate use a single global lockout after repeated
  failures. That stops distributed guessing, but lets someone temporarily lock everyone out of those
  two pages.
* The chat SQLite database is protected by drive encryption, not by a separate in-app cipher.
* `cluster.json` holds the node-to-node shared secret in a plain file; keep it mode 600 on an
  encrypted drive.
* The version number still appears in asset URLs (`?v=...`), used for cache busting.
* Filed is only as secure as the machine and network around it: patch the OS, use a firewall, and
  don't expose it more widely than you need.

## Environment variables added in this release

| Variable | Purpose | Default |
|---|---|---|
| `FILED_TLS_CERT`, `FILED_TLS_KEY`, `FILED_TLS_KEY_PASSWORD_FILE` | native HTTPS | off |
| `FILED_MASTER_KEY_FILE` / systemd credential `filed-master-key` / `FILED_MASTER_KEY` | key for sealing secrets | none |
| `FILED_SECRET_ENCRYPTION` | `auto`, `required`, `off` | `auto` |
| `FILED_REQUIRE_ENCRYPTED_STORAGE` | `off`, `warn`, `enforce` | `warn` |
| `FILED_STORAGE_ENCRYPTION_ATTEST` | comma list of paths you declare encrypted | empty |
| `FILED_SUPERUSERS` | comma list of administrator usernames | **empty** (was `alice`) |
| `FILED_ADMIN_SESSION_HOURS` | admin console login lifetime | 8 |
| `FILED_HTTP_PORT` / `FILED_HTTP_HOST` | optional unencrypted listener | off / 127.0.0.1 |
| `FILED_KDF_CONCURRENCY` | max simultaneous password hashes | 3 |

Command-line tools: `--gen-master-key PATH`, `--make-self-signed-cert NAMES`, `--security-check`,
`--create-user NAME`.
