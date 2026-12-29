# GX6 Sentinel

A self-hosted health dashboard and auto-fix manager for a Proxmox VE homelab,
with Home Assistant and a Docker media stack (Gluetun VPN + *arr apps).
Android app: **GX6 Sentinel 2.4.0** (see [`CHANGELOG.md`](CHANGELOG.md)).

Created by GeniusX6 (Adhip Pandey). Free and unlimited.

> **Not affiliated:** GX6 Sentinel by GeniusX6 (Adhip Pandey) is an
> independent, unofficial app. It is **not** containrrr/watchtower (the
> Docker image updater), **not** 1Password Watchtower, and not any other
> product named Watchtower, and it is not affiliated with, endorsed by, or
> sponsored by their makers, or by Apple, Google, Samsung, or the Home
> Assistant project. All product and company names are trademarks of their
> respective owners and are used only to describe compatibility. (The
> repository, package and update-asset names still say "watchtower" so
> existing installs keep updating — the app itself is GX6 Sentinel.)

![License: MIT](https://img.shields.io/badge/license-MIT-green)

![Summary dashboard — placeholder: add a screenshot of the Summary tab here](docs/screenshot-summary.png)

## What it does

- **Summary** — one-glance infographic dashboard: UP / DOWN / FIXED counts,
  health donut, manager-agent cards, VPN card, node health bars, grouped
  "what's up" chips and compact red "what's down" cards. Discovery lives
  here too (see below).
- **Systems** — Proxmox nodes, guests (VMs/LXCs), storage, backups, LAN
  sweep, activity and analysis.
- **Media** — VPN status and profiles, media services, and the
  **Fix all connections** button.
- **Discovery (inside Summary)** — auto-discovery probes every running
  guest's web ports every 10 minutes and lists every service it finds.
  Only services **not added yet** are shown; tap **Add** and a service
  disappears from Discovery and is tracked on Systems (★). **Scan now**
  forces a re-probe.
- **Auto-fix / auto-heal** — the rule is **Gluetun first, always**: if the
  VPN is down, GX6 Sentinel restarts Gluetun, waits for a healthy tunnel and
  a VPN exit IP, *then* restarts the media apps that share Gluetun's
  network, then verifies internet from inside qBittorrent. Auto-fix runs
  after 2 consecutive bad checks, at most once per hour. The same sequence
  runs from the manual **Fix all connections** button.
- **Manager agents (optional)** — three tiny LXCs that report into Watch
  Tower every 60 s: `service-manager` (system health), `network-manager`
  (network + VPN), `service-watcher` (are services answering?). They only
  read health and post a report; they never reboot, upgrade or delete
  anything.
- **Home / Cameras** — Home Assistant controls, cameras and a 3D-printer
  panel, served through the same nginx front door so the HA login persists.

## Architecture

```
Proxmox host
 └─ watchtower LXC (Debian 12, 2 CPU / 2 GB RAM / 8 GB)
    ├─ nginx :8123 ── /          → Home Assistant
    │               └─ /wt/      → dashboard (frontend/index.html, static)
    │               └─ /wt/api/  → backend (backend/app.py, :8081)
    ├─ backend polls Proxmox API, Home Assistant, Docker + LAN every 10 s
    └─ media-agent (on the media-stack host) talks to Docker + Gluetun
```

Pure Python stdlib on the backend — no pip packages, no database.
The frontend is a single self-contained HTML file: no external fonts,
no CDNs, no analytics, and it works offline on the LAN.

### What phones home (disclosed)

- The media agent checks the VPN exit IP via `https://ipinfo.io` and
  tests internet from inside a media container with `https://example.com`.
  Those are the only outbound calls to third parties from the server,
  and only for "are we on the VPN / do we have internet" checks.
- The Android app (v2.4.0+) checks
  `https://api.github.com/repos/Geniusx6techtips/Watchtower/releases/latest`
  for app updates — at most once every 6 hours in the background, or
  when you tap **Check for updates**. It sends no personal data (just
  a `GX6 Sentinel/<version>` user-agent GitHub requires).
- No telemetry, no analytics, no crash reporting.

## Install

One command, run **as root on a Proxmox host** (not inside an LXC):

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/Geniusx6techtips/Watchtower/main/scripts/install.sh)"
```

Or, from a local copy of this repo:

```bash
bash scripts/install.sh
```


## Android app — GX6 Sentinel (all-in-one)

Native Android app in [`android/`](android/): Overview health, Fleet
(nodes/guests/storage/backups), Media & VPN with **Fix all connections**,
Home Assistant controls, Discovery, Insights, alerts and settings — one app
for the whole homelab. First launch prompts you to connect: enter your
GX6 Sentinel address (home Wi-Fi `http://<lxc-ip>:8123`, or your Tailscale
address away from home), tap **Test & connect**, done. No account, no cloud.

Get the APK from the latest versioned release (release-signed
`watchtower-vX.Y.Z-release.apk`):
**https://github.com/Geniusx6techtips/Watchtower/releases/latest**
or build it yourself: `cd android && ./build-apk.sh`
(see [`android/README.md`](android/README.md)). Install it on your phone
(allow "install unknown apps" for your browser/files app once).
The `apk-latest` / `WatchTower.apk` download is a CI **debug** build
for testing only — Android will not update a debug-signed install
with a release-signed one, so normal users should stay on the
versioned releases.

### Android app updates (v2.4.0+)

From v2.4.0 the app updates itself from GitHub Releases, the same
way as every GX6 app:

- In the background it checks for a newer version at most once every
  6 hours, after the dashboard is already up. It never blocks the
  dashboard, shell or power actions, and stays silent unless an
  update is found. Tapping **Later** on an update prompt stops that
  version prompting again.
- Any time, **More → Settings → App updates → Check for updates**
  checks straight away, shows your current version and the result,
  and **What's new / Changelog** shows the bundled changelog
  (also in [`CHANGELOG.md`](CHANGELOG.md)).
- When an update is found you see the new version and a short
  summary of the release notes. **Download & install** downloads
  the APK inside the app (with progress), then Android asks you to
  tap **Install** once — sideloaded apps cannot install silently.
  The first time, Android may also ask you to allow GX6 Sentinel to
  install apps ("Allow from this source"); allow it once and the
  install continues where it left off. Updates keep your server
  address, PIN and settings — no need to uninstall.
- This updates the **Android app only**. Your GX6 Sentinel
  server/backend on Proxmox is updated separately, exactly as
  before. Publishing a new app version is documented in
  [`RELEASING.md`](RELEASING.md).

One command installs **everything**: the GX6 Sentinel LXC **plus all three
manager agents** (service-manager, network-manager, service-watcher), and it
**auto-creates the Proxmox API token** (`root@pam!watchtower`) — you make
nothing by hand. It checks preflight first (root, `pct`, Proxmox 9.x, free
RAM + disk), asks only for optional Home Assistant / media details and a
Media PIN (Enter skips; env vars work too), shows a summary, then creates a dedicated
Debian 12 LXC called `watchtower`, installs python3 + nginx, deploys the
dashboard + backend, and prints the new URL (`http://<lxc-ip>:8123/wt/`).
**It evolves by itself:** GX6 Sentinel polls Proxmox every 10 seconds, so
every new LXC/VM you create appears automatically, and service
auto-discovery re-scans every 10 minutes (new guests at once; **Scan now**
forces it). The Android app refreshes every 10 seconds to match.
It refuses to overwrite an existing GX6 Sentinel LXC unless `--force` is
given. Options: `--vmid 121 --hostname watchtower --storage local-lvm
--cores 2 --memory 2048 --disk 8 --non-interactive --no-agents`. Secrets go only to `/etc/watchtower/config.env` (0600)
inside the new LXC — never into the repo or `config.json`.

> `pct create` in the installer was tested end-to-end against stubbed
> Proxmox CLIs (a dry-run harness), not yet on a live Proxmox host — if
> it fails on real hardware, paste the error into an issue. The backend
> and frontend were tested live against Proxmox VE 9.2.

### First-run setup guide

On first visit the dashboard opens a setup guide (until you finish it;
reopen any time from **Insights → Setup**):

1. **Welcome** — confirms the GX6 Sentinel URL and the Media PIN (set one
   here if the installer did not set it; 4–8 digits, protects VPN changes).
2. **Connect** — Proxmox, Home Assistant and media Docker: host + token
   for each, with a **Test connection** button per integration before
   anything is saved. Saving asks first and writes only to
   `/etc/watchtower/config.env` on the host (0600, never in code).
3. **Agents** — the three manager agents as checkboxes, **on by default**,
   one line each. Installing asks permission **per agent**
   ("Install service-manager?") — nothing is installed without an
   explicit yes. Each agent is a small LXC on your Proxmox host, so the
   guide hands you the exact host command to run; the agent reports back
   here once it is up.
4. **Done** — a summary: what was installed, the GX6 Sentinel URL, and
   what still needs a token.

Every step has **Skip for now**; skipping dismisses the guide for that
session and it reappears on next visit until setup is finished.

### Uninstall

```bash
bash scripts/uninstall.sh [--vmid 120] [--with-agents] [--yes]
```

Asks before destroying anything; `--with-agents` also removes the three
manager-agent LXCs. LXC backups are kept.

### Tokens — how to make them

- **Home Assistant long-lived token**: HA → Profile → Long-Lived Access
  Tokens → Create Token.
- **Proxmox API token**: Datacenter → Permissions → API Tokens → Add
  (user `root@pam`, privilege separation off), then give it `PVEAuditor`
  + `PVEVMAdmin` on `/`.
- **Media-agent shared token**: any long random string you invent; it
  must match in `config.json` (`media_agent.token`) and in the media
  agent's `agent.json`.

All tokens live in `/etc/watchtower/config.env` (0600, root only) — **never
in this repo**. See `config/config.env.example`, `config/config.json.example`,
`media-agent/agent.json.example` and `config/managers-config.env.example`.
The installer writes `config.env` for you; the setup guide in the dashboard
can add or change tokens later (with a Test button first).

### Manual install (no Proxmox)

1. Copy `backend/app.py` to `/opt/overwatch/app.py` and
   `frontend/*` to `/opt/overwatch/static/` on any Debian host.
2. Copy `config/config.json.example` to `/etc/overwatch/config.json`
   (0600) and fill in your nodes, HA URL + token, and media-agent
   URL + token.
3. Copy `systemd/overwatch.service` to `/etc/systemd/system/`,
   `nginx/ha-proxy.conf` to `/etc/nginx/conf.d/` (replace `__HA_HOST__`
   with your Home Assistant host), then
   `systemctl enable --now overwatch && nginx -t && systemctl reload nginx`.
4. Open `http://<host>:8123/wt/`.

## Configuration

| File | What it holds |
| --- | --- |
| `/etc/watchtower/config.env` | All secrets: HA + Proxmox + media tokens, PIN hash (0600) |
| `/etc/overwatch/config.json` | Structure only (nodes, subnet, thresholds, owner); secrets empty |
| `/etc/gx6-agent/agent.json` | Media-agent shared token, allowed GX6 Sentinel IPs, Docker stack dir, VPN container name |
| `/etc/managers/config.env` | Manager-agent endpoints (GX6 Sentinel, HA, Docker, Node Exporter) |

Set a PIN for VPN changes at install time (`WT_PIN`), in the setup guide
(step 1), or in the Media tab (first run) — without one, anyone on your
LAN can switch VPN profiles and restart containers.

## Manager agents

Optional, one LXC each (Debian 12, 1 CPU / 512 MB / 4 GB):

| LXC | Agent | Checks |
| --- | --- | --- |
| 121 | `service-manager` | Node Exporter load/memory/disk, apt pending, failed units, stopped guests, HA memory |
| 122 | `network-manager` | Gateway, DNS, router, internet, LAN sweep, VPN — heals the VPN after 2 bad checks |
| 123 | `service-watcher` | HTTP checks for every discovered service + Docker container states |

They build their check lists from GX6 Sentinel's own state (guests and
discovered services) — nothing about your LAN is hard-coded. Deploy with
`bash scripts/install-agents.sh --agent service-manager --wt-url http://<watchtower-ip>:8123`
(or `--all`), or pick them in the installer's per-agent prompts / the
dashboard setup guide (step 3, one yes per agent), or copy
`manager-agents/*` + the systemd units into each LXC by hand.

## Development / tests

```bash
python3 -m py_compile backend/app.py media-agent/gx6_agent.py manager-agents/*.py
# frontend JS check: extract the <script> block and run
node --check <(python3 -c "import re;print(re.search(r'<script>(.*?)</script>',open('frontend/index.html').read(),re.S).group(1))")
# installer scripts: syntax + dry-run against stubbed Proxmox CLIs
bash -n scripts/install.sh scripts/install-agents.sh scripts/uninstall.sh
# backend setup-guide endpoints: run with test paths, then
#   GET /api/setup, POST /api/setup/test|save|install-agents|complete
#   (see OVERWATCH_CONFIG / OVERWATCH_CONFIG_ENV / OVERWATCH_SETUP env vars)
```

## Security

- No secrets in this repo — `.gitignore` blocks `config.json`,
  `config.env`, `agent.json`, `*.env`, `*.pem` and `*.key`. If you find one,
  it is a bug: please report it.
- The backend never returns tokens over its API (setup status reports only
  "configured: true/false", never the value) and never echoes a PIN.
- The backend never returns tokens or VPN credentials over its API
  (the media agent strips secret fields from every profile it returns).
- The media agent only answers GX6 Sentinel (source-IP allow-list +
  shared token) and stores VPN credentials 0600 on its own host.
- GX6 Sentinel has no login of its own — put it behind your LAN / VPN
  (Tailscale works well) and set the Media PIN.

## Trademarks and third-party licences

GX6 Sentinel by GeniusX6 (Adhip Pandey) is an independent, unofficial app.
It is not containrrr/watchtower (the Docker image updater), not 1Password
Watchtower, or any other product named Watchtower, and is not affiliated
with, endorsed by, or sponsored by them, or by Apple, Google, Samsung, or
the Home Assistant project. Android is a trademark of Google LLC. All other
product and company names are trademarks of their respective owners and are
used only to describe compatibility. The GX6 Sentinel name and icon may not
be used in a way that implies endorsement of another product.

The Android app bundles the Kotlin standard library (Apache License 2.0) —
see [`THIRD-PARTY-LICENSES.md`](THIRD-PARTY-LICENSES.md). The app itself has
no other third-party dependencies.

## License

MIT — see [LICENSE](LICENSE). Copyright (c) 2026 GeniusX6 (Adhip Pandey).

## Screenshots

Add `docs/screenshot-summary.png`, `docs/screenshot-systems.png` and
`docs/screenshot-media.png` before publishing — the placeholders above
are intentional, not missing files.
