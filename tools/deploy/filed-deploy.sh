#!/usr/bin/env bash
# Filed auto-deploy: poll origin/main; when it moves, pull, restart prod,
# health-check, and revert to the previous good commit if the new code
# does not come up. Run by filed-deploy.timer (every 5 minutes).
#
# This script lives in the repo at tools/deploy/filed-deploy.sh and is copied
# to /usr/local/libexec/ by install-servernas.sh; it keeps that copy current
# after every successful pull (atomic replace, so the running copy is never
# clobbered mid-read).
set -u

REPO=/home/server/filed-src
SERVICE=filed.service
HEALTH_URL=http://127.0.0.1:8080/health
LIBEXEC=/usr/local/libexec/filed-deploy.sh

log()   { echo "[$(date -Is)] $*"; }
alert() { log "$*"; printf 'FILED AUTO-UPDATE: %s\n' "$*" | wall 2>/dev/null || true; }

# The service runs as root but the checkout is owned by "server"; run all git
# as that user so we never fight git's dubious-ownership check.
GIT="sudo -u server git"

healthy() {
    local i
    for i in 1 2 3 4 5 6; do
        sleep 2
        curl -fsS --max-time 5 "$HEALTH_URL" >/dev/null && return 0
    done
    return 1
}

cd "$REPO" || { alert "cannot cd into $REPO"; exit 1; }

$GIT fetch --quiet origin || { alert "git fetch failed (network?)"; exit 1; }

old=$($GIT rev-parse HEAD) || exit 1
new=$($GIT rev-parse origin/main) || exit 1
if [ "$old" = "$new" ]; then
    exit 0
fi
log "origin/main moved: ${old:0:8} -> ${new:0:8}"

# Keep the libexec copy current (next run executes the updated script).
if [ -f tools/deploy/filed-deploy.sh ] \
   && ! cmp -s tools/deploy/filed-deploy.sh "$LIBEXEC" 2>/dev/null; then
    cp tools/deploy/filed-deploy.sh "$LIBEXEC.new" \
        && mv "$LIBEXEC.new" "$LIBEXEC" \
        && log "refreshed $LIBEXEC from the repo"
fi

if ! $GIT pull --ff-only --quiet origin main; then
    alert "git pull failed in $REPO — manual fix needed (local changes?)"
    exit 1
fi

systemctl restart "$SERVICE" || { alert "systemctl restart $SERVICE failed"; exit 1; }

if healthy; then
    log "OK: $SERVICE healthy at $($GIT rev-parse --short HEAD)"
    exit 0
fi

alert "health check FAILED after update to $($GIT rev-parse --short HEAD); reverting to ${old:0:8}"
$GIT reset --hard --quiet "$old"
systemctl restart "$SERVICE"
if healthy; then
    alert "reverted to ${old:0:8} and healthy — investigate the failed commit before pushing it again"
    exit 1
fi
alert "STILL BROKEN after revert — Filed is DOWN at $REPO ($($GIT rev-parse --short HEAD)). INTERVENE NOW."
exit 1