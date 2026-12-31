#!/usr/bin/env bash
set -Eeuo pipefail

# Deploy the local events/ folder to the Filed main node.
#   tools/events-push.sh            copy events and restart Filed (needed when any event.py changed)
#   tools/events-push.sh --live     copy only; skip the restart (fine for files.txt / config.json edits,
#                                   which Filed re-reads without a restart)
# Run it from the unzipped release folder (the one containing events/).
# Events run on the main node only (the HP is just the GPU video worker).
# Event data (scores, leaderboards) lives outside events/ and is never touched by this script.
# Server addresses live in a private file on YOUR machine, never in this bundle.
# Copy deploy.env.example to ~/.config/filed-deploy.env and fill it in.
FILED_DEPLOY_CONFIG="${FILED_DEPLOY_CONFIG:-$HOME/.config/filed-deploy.env}"
if [[ -f "$FILED_DEPLOY_CONFIG" ]]; then
    # shellcheck disable=SC1090
    source "$FILED_DEPLOY_CONFIG"
fi
MAIN="${FILED_MAIN:-${FILED_HOST_MAIN:?Set FILED_HOST_MAIN (user@host) in $FILED_DEPLOY_CONFIG - see deploy.env.example}}"
RESTART=1
[[ "${1:-}" == "--live" ]] && RESTART=0

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[[ -d "$HERE/events" ]] || { echo "No events/ folder in $HERE" >&2; exit 1; }
for tool in ssh tar; do command -v "$tool" >/dev/null || { echo "Missing: $tool" >&2; exit 1; }; done

echo "Copying events to $MAIN ..."
# Skip folders starting with _ (templates) and caches; never deletes anything on the server.
tar -C "$HERE" --exclude='__pycache__' --exclude='_*' -czf - events \
  | ssh "$MAIN" 'set -euo pipefail; D="$HOME/.local/opt"; mkdir -p "$D"; tar -xzf - -C "$D"; ls "$D/events"'

if [[ $RESTART -eq 1 ]]; then
  ssh -tt "$MAIN" 'sudo systemctl restart filed; sleep 3; systemctl is-active filed; journalctl -u filed -n 20 --no-pager | grep -i "events" || true'
else
  echo "Skipped restart (--live). Python changes in event.py need a restart."
fi
echo "Done. Open https://<your-filed>/events"
