#!/usr/bin/env bash
# Sync the preview checkout to origin/preview and restart the preview
# instance. Run ON servernas (as root or server). The checkout is reset
# hard to origin/preview — local commits there are discarded by design.
set -euo pipefail

REPO=/home/server/filed-preview
SERVICE=filed-preview.service
HEALTH_URL=http://127.0.0.1:8081/health

cd "$REPO"
git fetch --quiet origin
git reset --hard --quiet origin/preview
echo "preview checkout now at $(git rev-parse --short HEAD) ($(git log -1 --format=%s))"

systemctl restart "$SERVICE"

for i in 1 2 3 4 5 6; do
    sleep 2
    if curl -fsS --max-time 5 "$HEALTH_URL" >/dev/null; then
        echo "preview healthy: https://servernas-optiplex-9020.tail20324c.ts.net:8443"
        exit 0
    fi
done

echo "preview FAILED to come up — check: journalctl -u $SERVICE -n 50" >&2
exit 1