#!/usr/bin/env bash
set -euo pipefail

VERSION="1.2.214"
ARCHIVE="${1:-$HOME/Downloads/filed-${VERSION}.zip}"
# Server addresses live in a private file on YOUR machine, never in this bundle.
# Copy deploy.env.example to ~/.config/filed-deploy.env and fill it in.
FILED_DEPLOY_CONFIG="${FILED_DEPLOY_CONFIG:-$HOME/.config/filed-deploy.env}"
if [[ -f "$FILED_DEPLOY_CONFIG" ]]; then
    # shellcheck disable=SC1090
    source "$FILED_DEPLOY_CONFIG"
fi
HP="${FILED_HOST_HP:?Set FILED_HOST_HP (user@host) in $FILED_DEPLOY_CONFIG - see deploy.env.example}"
MAIN="${FILED_HOST_MAIN:?Set FILED_HOST_MAIN (user@host) in $FILED_DEPLOY_CONFIG - see deploy.env.example}"
ARCHIVE_NAME="filed-${VERSION}.zip"

if [[ ! -f "$ARCHIVE" ]]; then
    printf 'Release archive not found: %s\n' "$ARCHIVE" >&2
    exit 1
fi
ARCHIVE="$(realpath "$ARCHIVE")"

printf 'Uploading Filed %s to both servers...\n' "$VERSION"
scp "$ARCHIVE" "$HP:/tmp/$ARCHIVE_NAME"
scp "$ARCHIVE" "$MAIN:/tmp/$ARCHIVE_NAME"

deploy_one() {
    local target="$1"
    printf '\nInstalling Filed %s on %s...\n' "$VERSION" "$target"
    ssh -tt "$target" 'set -euo pipefail
V=1.2.214
ZIP="/tmp/filed-${V}.zip"
D="$HOME/.local/opt"
STAGE="/tmp/filed-deploy-${V}"
[ -f "$D/filed/server.py" ] || { echo "No Filed package found in $D - aborting"; exit 1; }
rm -rf "$STAGE"; mkdir -p "$STAGE"; unzip -q "$ZIP" -d "$STAGE"
SRC="$STAGE/filed-${V}/filed"
[ -f "$SRC/server.py" ] || { echo "Unexpected archive layout - aborting"; exit 1; }
B="$HOME/filed-backup-$(date +%Y%m%d-%H%M%S).tar.gz"
tar -czf "$B" -C "$D" filed; echo "Backup: $B"
cp -a "$SRC/." "$D/filed/"
python3 -m compileall -q "$D/filed"
sudo systemctl restart filed; sleep 3
STATUS=$(systemctl is-active filed); test "$STATUS" = active
echo "Service: $STATUS"; grep -n "ASSET_VERSION =" "$D/filed/server.py"
'
}

deploy_one "$HP"
deploy_one "$MAIN"
printf '\nFiled %s is installed on both servers.\n' "$VERSION"
printf 'Cluster settings, credentials, media files and chat data were left untouched.\n'
