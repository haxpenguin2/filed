#!/usr/bin/env bash
# One-time setup of the GitHub-driven update workflow on servernas.
# Run as root ON servernas. Idempotent-ish: refuses to clobber existing
# checkouts. Nothing here restarts prod; the prod unit is only patched
# (WorkingDirectory), and prod picks the change up on its next restart.
set -euo pipefail

REPO_URL=https://github.com/haxpenguin2/filed.git
SRC=/home/server/filed-src
PREVIEW=/home/server/filed-preview
UNITS=/etc/systemd/system
REPO_TOOLS="$(dirname "$0")"

command -v git >/dev/null || {
    echo "git is not installed; run: apt-get install -y git curl" >&2
    exit 1
}

# 1. Persistent checkouts (owned by the service user).
for dir in "$SRC" "$PREVIEW"; do
    if [ ! -d "$dir/.git" ]; then
        git clone "$REPO_URL" "$dir"
        chown -R server:server "$dir"
    fi
done
# Prod checkout tracks main; preview checkout is reset by preview.sh.
git -C "$SRC" branch --set-upstream-to=origin/main main 2>/dev/null || true

# 2. Deploy script + timer units.
install -m 755 "$REPO_TOOLS/filed-deploy.sh" /usr/local/libexec/filed-deploy.sh
install -m 644 "$REPO_TOOLS/filed-preview.service" "$UNITS/filed-preview.service"
install -m 644 "$REPO_TOOLS/filed-deploy.service" "$UNITS/filed-deploy.service"
install -m 644 "$REPO_TOOLS/filed-deploy.timer" "$UNITS/filed-deploy.timer"
systemctl daemon-reload
systemctl enable --now filed-preview.service
systemctl enable --now filed-deploy.timer

# 3. Point prod at the git checkout (backup first; no restart).
UNIT="$UNITS/filed.service"
if [ -f "$UNIT" ] && ! grep -q "^WorkingDirectory=$SRC\$" "$UNIT"; then
    cp -a "$UNIT" "$UNIT.bak-$(date +%Y%m%d-%H%M%S)"
    sed -i "s|^WorkingDirectory=.*|WorkingDirectory=$SRC|" "$UNIT"
    systemctl daemon-reload
    echo "patched $UNIT WorkingDirectory -> $SRC (prod unchanged until its next restart)"
fi

# 4. Tailnet-only HTTPS handler for the preview instance. The existing
#    funnel on :443 (prod) must survive; snapshot, apply, verify, and warn
#    loudly (with a restore path) if it does not.
SERVE_BEFORE=/var/backups/filed-serve-before.json
SERVE_AFTER=/var/backups/filed-serve-after.json
mkdir -p /var/backups
tailscale serve status --json > "$SERVE_BEFORE" 2>/dev/null || true
if tailscale serve --bg --yes --https=8443 http://127.0.0.1:8081; then
    tailscale serve status --json > "$SERVE_AFTER" 2>/dev/null || true
    if ! python3 - "$SERVE_BEFORE" "$SERVE_AFTER" <<'PY'
import json, sys
before = json.load(open(sys.argv[1]))
after = json.load(open(sys.argv[2]))
missing = []
if not after.get("TCP", {}).get("443"):
    missing.append("TCP/443")
if not after.get("AllowFunnel"):
    missing.append("AllowFunnel")
web443 = [k for k in after.get("Web", {}) if k.endswith(":443")]
if not web443:
    missing.append("Web/:443 handler")
if missing:
    print("SERVE REGRESSION: lost " + ", ".join(missing), file=sys.stderr)
    print("Restore with: cp %s /tmp/serve.json && tailscale serve set-config /tmp/serve.json" % sys.argv[1], file=sys.stderr)
    sys.exit(1)
PY
    then
        echo "WARNING: the :443 prod handler may have been altered — check 'tailscale serve status' NOW" >&2
    fi
else
    echo "tailscale serve failed — rerun manually: tailscale serve --bg --yes --https=8443 http://127.0.0.1:8081" >&2
fi

echo
echo "Done."
echo "  preview:  https://servernas-optiplex-9020.tail20324c.ts.net:8443"
echo "  prod:     unchanged (still :8080, still running the old process)"
echo "  timer:    systemctl list-timers filed-deploy.timer"