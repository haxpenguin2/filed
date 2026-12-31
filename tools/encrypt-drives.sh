#!/usr/bin/env bash
# Prepare a NEW, EMPTY drive as an encrypted LUKS2 volume for Filed's data.
#
#   sudo tools/encrypt-drives.sh --device /dev/sdb1 --name filed-data --mountpoint /mnt/nas
#       (dry run: prints exactly what it WOULD do and changes nothing)
#   sudo tools/encrypt-drives.sh --device /dev/sdb1 --name filed-data --mountpoint /mnt/nas --execute
#
# WHY A NEW DRIVE: encrypting in place is risky and slow. The safe migration is: build a fresh
# encrypted volume, copy your data across, check it, and only then retire the old drive.
# This script never touches a device that is mounted or that already holds a filesystem,
# RAID member or LUKS header, and it never copies or deletes your existing data.
#
# Options
#   --device PATH       partition or disk to turn into the encrypted volume (ERASED if --execute)
#   --name NAME         mapper name (default: filed-data) -> /dev/mapper/NAME
#   --mountpoint DIR    where to mount it (default: /mnt/nas)
#   --keyfile PATH      use a key file instead of a typed passphrase (created if missing; keep it
#                       OFF this drive, e.g. on the system disk or a USB stick, and BACK IT UP)
#   --execute           actually do it (otherwise: dry run)
#   --verify            just report whether DIR/NAME is encrypted, then exit
set -Eeuo pipefail

DEVICE=""; NAME="filed-data"; MOUNTPOINT="/mnt/nas"; KEYFILE=""; EXECUTE=0; VERIFY=0

usage() { sed -n '2,24p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

while [[ $# -gt 0 ]]; do
    case "$1" in
        --device) DEVICE="${2:-}"; shift 2 ;;
        --name) NAME="${2:-}"; shift 2 ;;
        --mountpoint) MOUNTPOINT="${2:-}"; shift 2 ;;
        --keyfile) KEYFILE="${2:-}"; shift 2 ;;
        --execute) EXECUTE=1; shift ;;
        --verify) VERIFY=1; shift ;;
        -h|--help) usage 0 ;;
        *) die "unknown option: $1 (try --help)" ;;
    esac
done

[[ "$NAME" =~ ^[A-Za-z0-9_.-]+$ ]] || die "--name may only contain letters, digits, _ . -"

if [[ "$VERIFY" -eq 1 ]]; then
    command -v cryptsetup >/dev/null || die "cryptsetup is not installed"
    cryptsetup status "$NAME" || die "no active encrypted volume named $NAME"
    command -v findmnt >/dev/null && findmnt "$MOUNTPOINT" || true
    echo "Now run:  python3 -m filed --security-check"
    exit 0
fi

[[ -n "$DEVICE" ]] || die "--device is required (try --help)"
[[ -b "$DEVICE" ]] || die "$DEVICE is not a block device"
if [[ "$EXECUTE" -eq 1 ]]; then
    [[ "$(id -u)" -eq 0 ]] || die "run as root (sudo) with --execute"
    command -v cryptsetup >/dev/null || die "cryptsetup is not installed (sudo apt install cryptsetup)"
    command -v mkfs.ext4 >/dev/null || die "mkfs.ext4 is not installed"
fi

# ---- safety checks: refuse anything that is in use or holds data -------------------------
if command -v findmnt >/dev/null && findmnt -rn -S "$DEVICE" >/dev/null 2>&1; then
    die "$DEVICE is currently mounted. Refusing."
fi
if command -v lsblk >/dev/null && lsblk -rno MOUNTPOINT "$DEVICE" 2>/dev/null | grep -q .; then
    die "$DEVICE (or a partition on it) is mounted. Refusing."
fi
if command -v blkid >/dev/null; then
    signature="$(blkid -p -o value -s TYPE "$DEVICE" 2>/dev/null || true)"
    if [[ -n "$signature" ]]; then
        die "$DEVICE already contains a '$signature' signature. Refusing to overwrite it. If you are SURE it is disposable, wipe it yourself first (wipefs -a $DEVICE)."
    fi
fi
if command -v cryptsetup >/dev/null && cryptsetup isLuks "$DEVICE" 2>/dev/null; then
    die "$DEVICE is already a LUKS volume. Refusing."
fi
[[ ! -e "/dev/mapper/$NAME" ]] || die "/dev/mapper/$NAME already exists. Choose another --name."

KEYARGS=()
if [[ -n "$KEYFILE" ]]; then KEYARGS=(--key-file "$KEYFILE"); fi

run() {
    printf '  $ %s\n' "$*"
    if [[ "$EXECUTE" -eq 1 ]]; then "$@"; fi
}

echo
if [[ "$EXECUTE" -eq 1 ]]; then echo "EXECUTING. This will ERASE everything on $DEVICE."; else echo "DRY RUN (nothing will be changed). Planned steps for $DEVICE:"; fi
echo

if [[ "$EXECUTE" -eq 1 ]]; then
    echo "Type the device path again to confirm ($DEVICE):"
    read -r confirmation
    [[ "$confirmation" == "$DEVICE" ]] || die "confirmation did not match; nothing was changed"
    if [[ -n "$KEYFILE" && ! -e "$KEYFILE" ]]; then
        echo "Creating key file $KEYFILE (mode 600). BACK IT UP somewhere safe and OFF this drive."
        umask 077
        mkdir -p "$(dirname "$KEYFILE")"
        head -c 64 /dev/urandom > "$KEYFILE"
        chmod 600 "$KEYFILE"
    fi
else
    [[ -z "$KEYFILE" ]] || echo "  (would create key file $KEYFILE with 64 random bytes, mode 600 if it does not exist)"
fi

# AES-256 in XTS mode with an Argon2id-hardened passphrase: the current LUKS2 recommendation.
run cryptsetup luksFormat --type luks2 --cipher aes-xts-plain64 --key-size 512 --hash sha256 --pbkdf argon2id "${KEYARGS[@]}" "$DEVICE"
run cryptsetup open "${KEYARGS[@]}" "$DEVICE" "$NAME"
run mkfs.ext4 -L "$NAME" "/dev/mapper/$NAME"
run mkdir -p "$MOUNTPOINT"
run mount "/dev/mapper/$NAME" "$MOUNTPOINT"

cat <<EOF

Next steps (done by you, deliberately):

  1. Copy your data onto the new volume and verify it, e.g.
       sudo rsync -aHAX --info=progress2 /old/mount/point/ $MOUNTPOINT/
       sudo diff -rq /old/mount/point $MOUNTPOINT      # should print nothing

  2. Unlocking at boot. You choose the trade-off:
       - Passphrase typed at boot: strongest, but the server waits for a human after a reboot.
       - Key file on the system disk (/etc/crypttab): the server boots unattended, and the data
         is still protected if the DATA DRIVE is stolen/sold/RMA'd on its own - but not if the
         whole machine (system disk too) is taken.
     /etc/crypttab line:   $NAME  UUID=\$(blkid -s UUID -o value $DEVICE)  ${KEYFILE:-none}  luks
     /etc/fstab line:      /dev/mapper/$NAME  $MOUNTPOINT  ext4  defaults,nofail  0  2

  3. Back up the LUKS header (losing it = losing ALL data):
       sudo cryptsetup luksHeaderBackup $DEVICE --header-backup-file ~/$NAME.luks-header
     Store that file (and any key file) somewhere safe that is NOT this drive.

  4. Verify, then enforce:
       python3 -m filed --security-check
     and set FILED_REQUIRE_ENCRYPTED_STORAGE=enforce in the service so Filed refuses to run
     from an unencrypted location.

EOF
