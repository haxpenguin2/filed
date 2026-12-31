#!/usr/bin/env bash
set -Eeuo pipefail

# Deploy the newest Filed release zip in ~/Downloads to both nodes.
# Optional argument: an explicit zip path.
DOWNLOADS="${HOME}/Downloads"
ZIP="${1:-}"

if [[ -z "$ZIP" ]]; then
    ZIP="$(find "$DOWNLOADS" -maxdepth 1 -type f -regextype posix-extended \
        -regex '.*/filed-[0-9]+\.[0-9]+\.[0-9]+\.zip' -printf '%p\n' 2>/dev/null | sort -V | tail -n 1)"
fi

if [[ -z "$ZIP" || ! -f "$ZIP" ]]; then
    echo "No Filed release zip found in $DOWNLOADS. Download filed-X.Y.Z.zip first." >&2
    exit 1
fi

ZIP="$(realpath "$ZIP")"
BASE="$(basename "$ZIP")"
if [[ ! "$BASE" =~ ^filed-([0-9]+\.[0-9]+\.[0-9]+)\.zip$ ]]; then
    echo "Expected a filename like filed-1.2.138.zip; got: $BASE" >&2
    exit 1
fi
VERSION="${BASH_REMATCH[1]}"
PACKAGE_ROOT="filed-${VERSION}"

for tool in scp ssh unzip; do
    command -v "$tool" >/dev/null 2>&1 || { echo "Missing local command: $tool" >&2; exit 1; }
done
# List first, then grep: "unzip | grep -q" under pipefail fails when grep exits early.
ZIP_LISTING="$(unzip -Z1 "$ZIP")"
grep -Fxq "$PACKAGE_ROOT/filed/server.py" <<<"$ZIP_LISTING" || {
    echo "Archive does not contain $PACKAGE_ROOT/filed/server.py" >&2
    exit 1
}

REMOTE_ZIP="/tmp/$BASE"

deploy_one() {
    local host="$1"
    echo
    echo "===== Deploying Filed $VERSION to $host ====="
    scp "$ZIP" "$host:$REMOTE_ZIP"

    # Version is validated above as digits and dots, so it is safe to embed.
    local remote_command
    remote_command="set -euo pipefail; V='$VERSION'; Z='$REMOTE_ZIP'; D=\"\$HOME/.local/opt\"; W=\"\$HOME/.cache/filed-deploy-\$V\"; P=\"\$W/$PACKAGE_ROOT\"; test -f \"\$D/filed/server.py\" || { echo 'No existing Filed install in ~/.local/opt'; exit 1; }; rm -rf \"\$W\"; mkdir -p \"\$W\"; unzip -q \"\$Z\" -d \"\$W\"; test -f \"\$P/filed/server.py\" || { echo 'Release package layout is unexpected'; exit 1; }; B=\"\$HOME/filed-backup-\$V-\$(date +%Y%m%d-%H%M%S).tar.gz\"; tar -czf \"\$B\" -C \"\$D\" filed; echo \"Backup: \$B\"; cp -a \"\$P/filed/.\" \"\$D/filed/\"; python3 -m compileall -q \"\$D/filed\"; sudo systemctl restart filed; sleep 3; systemctl is-active filed; grep -F \"ASSET_VERSION = \\\"\$V\\\"\" \"\$D/filed/server.py\"; echo 'Deployment successful.'"
    ssh -tt "$host" "$remote_command"
}

# The HP is updated first so it is ready as the GPU worker before Main restarts.
# Server addresses live in a private file on YOUR machine, never in this bundle.
# Copy deploy.env.example to ~/.config/filed-deploy.env and fill it in.
FILED_DEPLOY_CONFIG="${FILED_DEPLOY_CONFIG:-$HOME/.config/filed-deploy.env}"
if [[ -f "$FILED_DEPLOY_CONFIG" ]]; then
    # shellcheck disable=SC1090
    source "$FILED_DEPLOY_CONFIG"
fi
deploy_one "${FILED_HOST_HP:?Set FILED_HOST_HP (user@host) in $FILED_DEPLOY_CONFIG - see deploy.env.example}"
deploy_one "${FILED_HOST_MAIN:?Set FILED_HOST_MAIN (user@host) in $FILED_DEPLOY_CONFIG - see deploy.env.example}"

echo
echo "Filed $VERSION is deployed on both servers."
