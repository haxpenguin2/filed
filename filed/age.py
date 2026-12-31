"""Passphrase-based age file operations for Filed.

The age CLI intentionally reads passphrases from a controlling terminal rather
than stdin.  Drive it through a private pseudo-terminal so passwords never
appear in argv, environment variables, or a temporary password file.
"""

import os
import pty
import re
import select
import shutil
import signal
import tempfile
import termios
import time
from pathlib import Path


class AgeError(ValueError):
    """An age operation could not be completed safely."""


_PROMPT_RE = re.compile(rb"(?:enter|confirm)\s+passphrase[^:\r\n]*:", re.IGNORECASE)
_MAX_PASSWORD_BYTES = 4096
_DEFAULT_TIMEOUT = 6 * 60 * 60


def age_binary():
    """Return the configured age executable or a useful installation error."""
    configured = os.environ.get("FILED_AGE_BINARY", "age").strip() or "age"
    binary = shutil.which(configured)
    if not binary:
        raise AgeError(
            "The age command is not installed on the Filed server. Install the 'age' package and restart Filed."
        )
    return binary


def validate_passphrase(passphrase):
    if not isinstance(passphrase, str) or not passphrase:
        raise AgeError("Enter the age passphrase")
    try:
        encoded = passphrase.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise AgeError("The passphrase contains invalid characters") from exc
    if len(encoded) > _MAX_PASSWORD_BYTES or b"\x00" in encoded or b"\n" in encoded or b"\r" in encoded:
        raise AgeError("Passphrases must be at most 4096 bytes and cannot contain line breaks")
    return encoded


def _run_age(arguments, passphrase, binary=None, timeout=_DEFAULT_TIMEOUT):
    """Run age with a passphrase prompt handled over a no-echo pseudo-terminal."""
    password = validate_passphrase(passphrase)
    executable = binary or age_binary()
    argv = [executable] + [str(value) for value in arguments]
    try:
        pid, master_fd = pty.fork()
    except OSError as exc:
        raise AgeError("Unable to create a secure age prompt") from exc

    if pid == 0:  # pragma: no cover - executed in the forked child
        try:
            os.execv(executable, argv)
        except Exception:
            os._exit(127)

    tail = bytearray()
    prompts_sent = 0
    started = time.monotonic()
    child_status = None
    try:
        # Set no-echo immediately. age also disables echo while reading, but this
        # closes the small race between the prompt and its own terminal setup.
        try:
            terminal = termios.tcgetattr(master_fd)
            terminal[3] &= ~termios.ECHO
            termios.tcsetattr(master_fd, termios.TCSANOW, terminal)
        except (OSError, termios.error):
            pass

        while True:
            if time.monotonic() - started > timeout:
                raise AgeError("The age operation timed out")
            readable, _, _ = select.select([master_fd], [], [], 0.2)
            if readable:
                try:
                    chunk = os.read(master_fd, 8192)
                except OSError:
                    chunk = b""
                if chunk:
                    tail.extend(chunk)
                    if len(tail) > 65536:
                        del tail[:-65536]
                    prompt_count = len(list(_PROMPT_RE.finditer(bytes(tail))))
                    while prompts_sent < prompt_count:
                        os.write(master_fd, password + b"\n")
                        prompts_sent += 1
            waited, status = os.waitpid(pid, os.WNOHANG)
            if waited == pid:
                child_status = status
                break

        # A child can exit immediately after writing its final diagnostic.
        try:
            while True:
                readable, _, _ = select.select([master_fd], [], [], 0)
                if not readable:
                    break
                chunk = os.read(master_fd, 8192)
                if not chunk:
                    break
                tail.extend(chunk)
                if len(tail) > 65536:
                    del tail[:-65536]
        except (OSError, ValueError):
            pass

        return_code = os.waitstatus_to_exitcode(child_status)
        if return_code != 0:
            # Do not echo the command's full output: it can contain untrusted
            # filenames. The UI only needs a safe, actionable failure message.
            if prompts_sent:
                raise AgeError("age could not decrypt or encrypt the file. Check the passphrase and try again.")
            raise AgeError("age could not process this file. Check that it is a valid age file.")
        if prompts_sent == 0:
            raise AgeError("age did not request a passphrase; the file may use a key instead of a passphrase")
    except Exception:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            os.waitpid(pid, 0)
        except OSError:
            pass
        raise
    finally:
        try:
            os.close(master_fd)
        except OSError:
            pass


def _operate(source, destination, passphrase, encrypt, binary=None):
    source = Path(source)
    destination = Path(destination)
    if source.is_symlink() or not source.is_file():
        raise AgeError("Choose a regular file, not a folder or symbolic link")
    if destination.exists() or destination.is_symlink():
        raise AgeError("A file named '%s' already exists" % destination.name)
    destination.parent.mkdir(parents=True, exist_ok=True)

    # age creates the output itself and refuses an already-existing --output
    # path, so reserve a private sibling directory rather than an empty file.
    temporary_directory = Path(tempfile.mkdtemp(prefix=".filed-age-", dir=str(destination.parent)))
    try:
        os.chmod(temporary_directory, 0o700)
        temporary = temporary_directory / "output"
        if encrypt:
            arguments = ["--encrypt", "--passphrase", "--output", str(temporary), str(source)]
        else:
            arguments = ["--decrypt", "--output", str(temporary), str(source)]
        _run_age(arguments, passphrase, binary=binary)
        if temporary.is_symlink() or not temporary.is_file():
            raise AgeError("age did not create a valid output file")
        os.chmod(temporary, 0o600)
        # A hard link gives us atomic, no-overwrite installation even when a
        # second request races this one after the initial existence check.
        try:
            os.link(temporary, destination)
        except FileExistsError as exc:
            raise AgeError("A file named '%s' already exists" % destination.name) from exc
        os.chmod(destination, 0o600)
        return destination
    finally:
        shutil.rmtree(temporary_directory, ignore_errors=True)


def encrypt_file(source, destination, passphrase, binary=None):
    """Encrypt a regular file with an age passphrase into a new .age file."""
    return _operate(source, destination, passphrase, True, binary=binary)


def decrypt_file(source, destination, passphrase, binary=None):
    """Decrypt a regular age file into a new file without overwriting anything."""
    return _operate(source, destination, passphrase, False, binary=binary)
