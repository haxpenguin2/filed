# GitHub-driven update workflow

Filed's production install on servernas updates itself from this repo.
Feature work flows through a private preview instance first.

## The flow

1. Alice proposes an update.
2. It gets implemented and committed on the `preview` branch, and `preview`
   is pushed to GitHub.
3. On servernas: `tools/deploy/preview.sh` resets the preview checkout to
   `origin/preview` and restarts the preview instance. Alice tests at
   `https://servernas-optiplex-9020.tail20324c.ts.net:8443` (tailnet only).
4. Alice approves. `preview` is merged/pushed to `main` on GitHub.
5. Within 5 minutes, `filed-deploy.timer` on servernas notices `origin/main`
   moved, pulls, restarts prod, health-checks `/health`, and on failure
   reverts to the previous good commit, restarts, and shouts (`wall` +
   journal). Prod never runs a commit that fails its health check.

## Layout on servernas

| Path | What |
| --- | --- |
| `/home/server/filed-src` | persistent git checkout of `main`; prod runs from it |
| `/home/server/filed-preview` | persistent checkout, always reset to `origin/preview` |
| `/usr/local/libexec/filed-deploy.sh` | copy of `tools/deploy/filed-deploy.sh` the timer runs (self-refreshes after each pull) |
| `filed-preview.service` | preview instance: `FILED_PORT=8081`, loopback bind |
| `filed-deploy.timer` | every 5 min, runs the deploy script |

Preview is exposed only through a `tailscale serve` handler on `:8443`;
the existing funnel on `:443` (prod) is untouched.

## Known trade-offs (accepted)

- **The preview instance uses real prod data.** `FILED_ROOT=/mnt/nas/public`
  and the same `~/.config/nasdrive/` config, so preview and prod see and
  write the same files, chat, and accounts. Two server versions run against
  one data dir while preview is up — a bad preview can corrupt state that
  prod then reads. This is intentional: test with the real site's activity.
- `preview.sh` does `git reset --hard` on the preview checkout; local
  commits there are discarded by design.
- The timer runs as root (it restarts a system service). It only ever acts
  on `origin/main` of this repo.

## One-time install (after review)

    sudo bash tools/deploy/install-servernas.sh

It installs git, clones both checkouts, installs the units and timer,
patches prod's `WorkingDirectory` (backup kept; prod keeps running the old
process until its next restart), and adds the `:8443` serve handler.

## Operated by

    systemctl list-timers filed-deploy.timer     # poll status
    journalctl -u filed-deploy.service -n 50     # what the last polls did
    tools/deploy/preview.sh                      # sync + restart preview

To pause auto-deploy: `systemctl disable --now filed-deploy.timer`.