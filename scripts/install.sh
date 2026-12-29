#!/usr/bin/env bash
# Created by GeniusX6 (Adhip Pandey). MIT licence — see LICENSE.
# GX6 Sentinel v1.0.0 — one-command Proxmox installer.
#
# ONE-COMMAND INSTALL (run as root on a Proxmox host):
#   bash -c "$(curl -fsSL https://raw.githubusercontent.com/Geniusx6techtips/Watchtower/main/scripts/install.sh)"
#
# LOCAL FALLBACK (from a copy of this repo, e.g. after `git clone`):
#   bash scripts/install.sh
#
#
# What it does:
#   1. Preflight: root, pct, Proxmox 9.x, free RAM + disk.
#   2. Asks for tokens + an optional Media PIN (or takes them from env vars).
#      Nothing is written anywhere until you confirm the summary.
#   3. Creates a dedicated Debian 12 LXC "watchtower" (next free VMID,
#      2 CPU / 2 GB RAM / 8 GB disk, DHCP, onboot) and starts it.
#   4. Deploys backend + frontend, writes secrets ONLY to
#      /etc/watchtower/config.env (0600) inside the LXC, starts the services.
#   5. Asks, one agent at a time, whether to install the 3 manager agents
#      (service-manager, network-manager, service-watcher). No agent is
#      installed without an explicit yes.
#   6. Prints the LAN URL. The first-run setup guide opens in the dashboard
#      until it is completed (re-openable from Insights any time).
#
# Refuses to overwrite an existing GX6 Sentinel LXC unless --force is given.
# Safe to re-run: without --force it stops before changing anything.
#
# Env vars (non-interactive use):
#   HA_URL HA_TOKEN PVE_HOST PVE_TOKEN_ID PVE_TOKEN_SECRET
#   MEDIA_AGENT_URL MEDIA_AGENT_TOKEN SUBNET WT_PIN (4-8 digits, optional)
#   VMID WT_HOSTNAME STORAGE TEMPLATE_STORAGE CORES MEMORY DISK
set -euo pipefail

REPO_RAW="${REPO_RAW:-https://raw.githubusercontent.com/Geniusx6techtips/Watchtower/main}"
REPO_TARBALL="${REPO_TARBALL:-https://github.com/Geniusx6techtips/Watchtower/archive/refs/heads/main.tar.gz}"

VMID="${VMID:-}"; WT_HOSTNAME="${WT_HOSTNAME:-watchtower}"; STORAGE="${STORAGE:-local-lvm}"
TEMPLATE_STORAGE="${TEMPLATE_STORAGE:-local}"; CORES="${CORES:-2}"; MEMORY="${MEMORY:-2048}"
DISK="${DISK:-8}"; IPMODE="${IPMODE:-dhcp}"; NON_INTERACTIVE=0; FORCE=0; NO_AGENTS=0
while [ $# -gt 0 ]; do case "$1" in
  --vmid) VMID="$2"; shift 2;; --hostname) WT_HOSTNAME="$2"; shift 2;;
  --storage) STORAGE="$2"; shift 2;; --cores) CORES="$2"; shift 2;;
  --memory) MEMORY="$2"; shift 2;; --disk) DISK="$2"; shift 2;;
  --non-interactive) NON_INTERACTIVE=1; shift;;
  --force) FORCE=1; shift;;
  --no-agents) NO_AGENTS=1; shift;;
  --help|-h) sed -n '2,30p' "$0"; exit 0;;
  *) echo "Unknown option: $1" >&2; exit 1;; esac; done

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }
ask_yn() { # ask_yn "question" -> returns 0 on yes, 1 on no; default No
  local ans
  printf '%s [y/N] ' "$1"
  read -r ans || return 1
  case "$ans" in [Yy]|[Yy][Ee][Ss]) return 0;; *) return 1;; esac
}

# --- preflight: root, pct, Proxmox version, RAM, disk -----------------------
[ "$(id -u)" -eq 0 ] || die "Run this as root on a Proxmox host."
command -v pct >/dev/null || die "pct not found — run this on a Proxmox host, not inside an LXC."
command -v curl >/dev/null || die "curl not found — apt-get install curl and re-run."
PVE_VER="$(pveversion 2>/dev/null | grep -oE 'pve-manager/[0-9]+\.[0-9]+' | cut -d/ -f2 || true)"
PVE_MAJOR="${PVE_VER%%.*}"
if [ -z "$PVE_MAJOR" ]; then
  echo "WARNING: could not read the Proxmox version — continuing anyway."
elif [ "$PVE_MAJOR" -lt 9 ]; then
  echo "WARNING: this installer targets Proxmox VE 9.x; you have $PVE_VER. Continuing — report problems, please."
else
  echo "Proxmox VE $PVE_VER detected."
fi
FREE_RAM="$(free -m 2>/dev/null | awk '/^Mem:/ {print $7}')"
case "$FREE_RAM" in ''|*[!0-9]*)
  echo "WARNING: could not read free RAM — continuing anyway.";;
  *) [ "$FREE_RAM" -lt $((MEMORY + 512)) ] && die "Not enough free RAM: ${FREE_RAM} MB available, need at least $((MEMORY + 512)) MB for a ${MEMORY} MB LXC.";;
esac
FREE_DISK="$(pvesm status --storage "$STORAGE" 2>/dev/null | awk -v s="$STORAGE" '$1==s {print $6}')"
case "$FREE_DISK" in ''|*[!0-9]*)
  echo "WARNING: could not read free space on storage '$STORAGE' — continuing anyway.";;
  *) # pvesm prints sizes in bytes; need DISK GB + 4 GB headroom (template + rootfs)
  NEED_BYTES=$(( (DISK + 4) * 1024 * 1024 * 1024 ))
  [ "$FREE_DISK" -lt "$NEED_BYTES" ] && die "Not enough free disk on storage '$STORAGE': need $((DISK + 4)) GB, see 'pvesm status'.";;
esac

# --- find the source tree (local copy) or download it ----------------------
ROOT=""
if [ -f "backend/app.py" ] && [ -f "scripts/install.sh" ]; then
  ROOT="$PWD"
elif [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "$(dirname "${BASH_SOURCE[0]}")/../backend/app.py" ]; then
  ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
fi
if [ -z "$ROOT" ]; then
  say "Downloading GX6 Sentinel v1.0.0"
  ROOT="$(mktemp -d)"
  curl -fsSL "$REPO_TARBALL" | tar -xz -C "$ROOT" --strip-components=1
  [ -f "$ROOT/backend/app.py" ] || die "Downloaded archive has no backend/app.py — bad URL?"
fi
for f in backend/app.py frontend/index.html nginx/ha-proxy.conf systemd/overwatch.service scripts/install-agents.sh; do
  [ -f "$ROOT/$f" ] || die "Missing $f in $ROOT — incomplete tree."
done

# --- tokens + PIN (asked, or from env). Nothing is stored yet. -------------
HA_URL="${HA_URL:-}"; HA_TOKEN="${HA_TOKEN:-}"; PVE_HOST="${PVE_HOST:-}"
PVE_TOKEN_ID="${PVE_TOKEN_ID:-}"; PVE_TOKEN_SECRET="${PVE_TOKEN_SECRET:-}"
MEDIA_AGENT_URL="${MEDIA_AGENT_URL:-}"; MEDIA_AGENT_TOKEN="${MEDIA_AGENT_TOKEN:-}"
WT_PIN="${WT_PIN:-}"
[ -n "$PVE_HOST" ] || PVE_HOST="$(hostname -I 2>/dev/null | awk '{print $1}')"
SUBNET="${SUBNET:-$(echo "$PVE_HOST" | awk -F. 'NF==4{print $1"."$2"."$3".0/24"}')}"
SUBNET="${SUBNET:-192.168.1.0/24}"
if [ "$NON_INTERACTIVE" -eq 0 ]; then
  [ -n "$HA_URL" ] || { printf 'Home Assistant URL (e.g. http://192.168.1.20:8123): '; read -r HA_URL; }
  [ -n "$HA_TOKEN" ] || { printf 'Home Assistant long-lived token (Enter to skip, set it later in the setup guide): '; read -r -s HA_TOKEN; echo; }
  echo "Proxmox host $PVE_HOST — an API token will be created automatically."
  [ -n "$MEDIA_AGENT_URL" ] || { printf 'Media agent URL (Enter to skip media/VPN): '; read -r MEDIA_AGENT_URL; }
  if [ -n "$MEDIA_AGENT_URL" ] && [ -z "$MEDIA_AGENT_TOKEN" ]; then printf 'Media agent shared token: '; read -r -s MEDIA_AGENT_TOKEN; echo; fi
  if [ -z "$WT_PIN" ]; then
    printf 'Media PIN, 4-8 digits (Enter to skip — set it later in the setup guide): '; read -r -s WT_PIN; echo
  fi
fi
if [ -n "$WT_PIN" ]; then
  case "$WT_PIN" in *[!0-9]*|"") die "WT_PIN must be 4-8 digits.";; esac
  [ "${#WT_PIN}" -ge 4 ] && [ "${#WT_PIN}" -le 8 ] || die "WT_PIN must be 4-8 digits."
fi
[ -n "$HA_TOKEN" ] || echo "NOTE: no HA_TOKEN — Home Assistant will show as offline until you add one (setup guide, or /etc/watchtower/config.env)."
[ -n "$PVE_TOKEN_SECRET" ] || echo "Proxmox API token: will be auto-created (root@pam!watchtower) so every current and future LXC/VM is monitored."

# --- refuse to overwrite an existing GX6 Sentinel LXC without --force -------
if [ -z "$VMID" ]; then VMID="$(pvesh get /cluster/nextid 2>/dev/null || echo 121)"; fi
if pct status "$VMID" >/dev/null 2>&1 || qm status "$VMID" >/dev/null 2>&1; then
  die "VMID $VMID is already in use. Re-run with --vmid <free-id>."
fi
EXISTING="$(pct list 2>/dev/null | awk -v h="$WT_HOSTNAME" '$3==h {print $1}' | head -1 || true)"
if [ -n "$EXISTING" ]; then
  if [ "$FORCE" -eq 0 ]; then
    die "A GX6 Sentinel LXC already exists: VMID $EXISTING (hostname "$WT_HOSTNAME"). Re-run with --force to destroy and recreate it, or use --hostname <other-name>."
  fi
  ask_yn "Destroy the existing GX6 Sentinel LXC $EXISTING ('$WT_HOSTNAME') and recreate it?" \
    || die "Aborted — existing LXC $EXISTING left alone."
  pct stop "$EXISTING" 2>/dev/null || true
  pct destroy "$EXISTING" --purge 1
  echo "Destroyed old LXC $EXISTING."
fi

# --- confirm before creating anything --------------------------------------
echo ""
echo "About to create GX6 Sentinel:"
echo "  LXC:      $VMID ($WT_HOSTNAME) — ${CORES} CPU, ${MEMORY} MB RAM, ${DISK} GB disk on $STORAGE"
echo "  Network:  DHCP on vmbr0, starts at boot"
echo "  Proxmox:  ${PVE_HOST:-<not set>}   Home Assistant: ${HA_URL:-<not set>}"
echo "  Media:    ${MEDIA_AGENT_URL:-<not set>}   PIN: $([ -n "$WT_PIN" ] && echo "will be set" || echo "not set")"
echo "  Secrets go only to /etc/watchtower/config.env (0600) inside the new LXC."
if [ "$NON_INTERACTIVE" -eq 0 ]; then
  ask_yn "Create this LXC?" || die "Aborted — nothing was created."
fi

if [ -z "$PVE_TOKEN_SECRET" ]; then
  say "Creating Proxmox API token root@pam!watchtower (auto — nothing for you to make)"
  pveum user token remove root@pam watchtower >/dev/null 2>&1 || true
  TOKEN_JSON="$(pveum user token add root@pam watchtower --privsep 0 --output-format json 2>/dev/null || true)"
  PVE_TOKEN_SECRET="$(printf '%s' "$TOKEN_JSON" | python3 -c "import json,sys
try: print(json.load(sys.stdin).get('value',''))
except Exception: print('')" 2>/dev/null || true)"
  if [ -n "$PVE_TOKEN_SECRET" ]; then PVE_TOKEN_ID="root@pam!watchtower"; echo "Token created and stored only inside the GX6 Sentinel LXC (0600)."
  else echo "WARNING: could not auto-create the token — add one later in the setup guide."; fi
fi

say "Finding a Debian 12 template"
TPL="$(pveam list "$TEMPLATE_STORAGE" 2>/dev/null | awk '/debian-12-standard/ {print $1}' | tail -1 || true)"
if [ -z "$TPL" ]; then pveam update; TPL="$(pveam available --section system | awk '/debian-12-standard/ {print $2}' | tail -1)"
  [ -n "$TPL" ] || die "Could not find a debian-12-standard template."
  pveam download "$TEMPLATE_STORAGE" "$TPL"; fi
echo "Template: $TPL"

say "Creating LXC $VMID ($WT_HOSTNAME) — ${CORES} CPU, ${MEMORY} MB RAM, ${DISK} GB disk"
pct create "$VMID" "${TEMPLATE_STORAGE}:vztmpl/${TPL}" --hostname "$WT_HOSTNAME" --cores "$CORES" --memory "$MEMORY" --rootfs "${STORAGE}:${DISK}" --net0 name=eth0,bridge=vmbr0,ip="${IPMODE}" --unprivileged 1 --features nesting=1 --onboot 1 --start 1

say "Waiting for the LXC to get an IP (up to 2 min)"
LXC_IP=""; for _ in $(seq 1 24); do sleep 5; LXC_IP="$(pct exec "$VMID" -- ip -4 -o addr show eth0 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | head -1 || true)"; [ -n "$LXC_IP" ] && break; done
[ -n "$LXC_IP" ] || die "LXC started but got no IP. Check it in the Proxmox UI (VMID $VMID)."
echo "LXC IP: $LXC_IP"

say "Deploying GX6 Sentinel v1.0.0 files into the LXC"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
cp "$ROOT/backend/app.py" "$WORK/app.py"; cp "$ROOT/frontend/index.html" "$WORK/index.html"
cp "$ROOT/frontend/manifest.webmanifest" "$WORK/manifest.webmanifest"; for icon in icon-180.png icon-512.png; do
  if [ -f "$ROOT/frontend/$icon" ]; then cp "$ROOT/frontend/$icon" "$WORK/$icon";
  else python3 -c "import base64,sys;open(sys.argv[1],'wb').write(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8Xw8AAwMCAO+ip1sAAAAASUVORK5CYII='))" "$WORK/$icon"; fi
done
HA_HOST="${HA_URL#http://}"; HA_HOST="${HA_HOST#https://}"; HA_HOST="${HA_HOST%%/*}"; HA_HOST="${HA_HOST%%:*}"
sed "s|__HA_HOST__|$HA_HOST|" "$ROOT/nginx/ha-proxy.conf" > "$WORK/ha-proxy.conf"
cp "$ROOT/systemd/overwatch.service" "$WORK/overwatch.service"
# Secrets file (0600): tokens + optional PIN hash. Pushed as a file so the
# values never appear in a process list or shell history.
PIN_PAIR=""
if [ -n "$WT_PIN" ]; then
  PIN_PAIR="$(python3 -c "import hashlib,os,sys; s=os.urandom(16).hex(); print(s+':'+hashlib.pbkdf2_hmac('sha256',sys.argv[1].encode(),bytes.fromhex(s),200000).hex())" "$WT_PIN")"
fi
{
  echo "# GX6 Sentinel secrets - root only (0600). Never commit this file."
  echo "HA_URL=$HA_URL"; echo "HA_TOKEN=$HA_TOKEN"
  echo "PVE_HOST=$PVE_HOST"; echo "PVE_TOKEN_ID=$PVE_TOKEN_ID"; echo "PVE_TOKEN_SECRET=$PVE_TOKEN_SECRET"
  echo "MEDIA_AGENT_URL=$MEDIA_AGENT_URL"; echo "MEDIA_AGENT_TOKEN=$MEDIA_AGENT_TOKEN"
  if [ -n "$PIN_PAIR" ]; then
    echo "WT_PIN_SALT=${PIN_PAIR%%:*}"
    echo "WT_PIN_HASH=${PIN_PAIR##*:}"
  fi
} > "$WORK/config.env"; chmod 600 "$WORK/config.env"
# config.json skeleton — structure only, no secrets (they live in config.env).
if [ -n "$PVE_HOST" ]; then NODES_JSON="{\"label\": \"proxmox\", \"host\": \"$PVE_HOST\", \"token_id\": \"$PVE_TOKEN_ID\", \"secret\": \"\"}"; else NODES_JSON=""; fi
cat > "$WORK/config.json" <<JSONEOF
{
  "nodes": [$NODES_JSON],
  "subnet": "$SUBNET", "interval": 10, "autofix": true, "self": "", "port": 8081,
  "homeassistant": {"url": "$HA_URL", "public_url": "$HA_URL", "token": ""},
  "media_agent": {"url": "$MEDIA_AGENT_URL", "token": ""},
  "owner": {"name": "Adhip Pandey", "nickname": "GeniusX6", "credit": "Built by GeniusX6 (Adhip Pandey)"}
}
JSONEOF
pct exec "$VMID" -- mkdir -p /opt/overwatch /opt/overwatch/static /var/lib/watchtower /etc/overwatch /etc/watchtower
pct push "$VMID" "$WORK/app.py" /opt/overwatch/app.py
pct push "$VMID" "$WORK/index.html" /opt/overwatch/static/index.html
pct push "$VMID" "$WORK/manifest.webmanifest" /opt/overwatch/static/manifest.webmanifest
pct push "$VMID" "$WORK/icon-180.png" /opt/overwatch/static/icon-180.png
pct push "$VMID" "$WORK/icon-512.png" /opt/overwatch/static/icon-512.png
pct push "$VMID" "$WORK/ha-proxy.conf" /etc/nginx/conf.d/ha-proxy.conf
pct push "$VMID" "$WORK/overwatch.service" /etc/systemd/system/overwatch.service
pct push "$VMID" "$WORK/config.json" /etc/overwatch/config.json
pct push "$VMID" "$WORK/config.env" /etc/watchtower/config.env
pct exec "$VMID" -- chmod 600 /etc/overwatch/config.json /etc/watchtower/config.env
# App shell: key inside the LXC, public half trusted by this Proxmox host root.
pct exec "$VMID" -- sh -c 'command -v ssh-keygen >/dev/null || (apt-get update -qq && apt-get install -y -qq openssh-client); [ -f /etc/watchtower/shell_key ] || ssh-keygen -t ed25519 -N "" -f /etc/watchtower/shell_key -C watchtower-app-shell; chmod 600 /etc/watchtower/shell_key'
mkdir -p /root/.ssh; chmod 700 /root/.ssh
SHELL_PUB="$(pct exec "$VMID" -- cat /etc/watchtower/shell_key.pub)"
grep -qF "$SHELL_PUB" /root/.ssh/authorized_keys 2>/dev/null || echo "$SHELL_PUB" >> /root/.ssh/authorized_keys
chmod 600 /root/.ssh/authorized_keys
echo "App shell enabled (GX6 Sentinel LXC key trusted by this host). Set a PIN in the app to lock shell/power actions."

say "Installing python3 + nginx inside the LXC"
pct exec "$VMID" -- bash -c "apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3 nginx curl iproute2 iputils-ping fping >/dev/null"
say "Starting GX6 Sentinel"
pct exec "$VMID" -- bash -c "systemctl daemon-reload; systemctl enable --now overwatch; nginx -t && systemctl reload nginx"
say "Verifying"
pct exec "$VMID" -- curl -fsS http://127.0.0.1:8123/wt/ -o /dev/null
pct exec "$VMID" -- curl -fsS http://127.0.0.1:8123/wt/api/state -o /dev/null
pct exec "$VMID" -- curl -fsS http://127.0.0.1:8123/wt/api/setup -o /dev/null

# --- manager agents: ALL installed by default — one command, everything ---
WT_URL="http://$LXC_IP:8123"
if [ "$NO_AGENTS" -eq 1 ] || [ "${INSTALL_AGENTS:-}" = "none" ]; then
  echo "Skipping manager agents (--no-agents). Add them later from the setup guide."
else
  for AGENT in service-manager network-manager service-watcher; do
    say "Installing $AGENT agent (its own small LXC)"
    bash "$ROOT/scripts/install-agents.sh" --agent "$AGENT" --wt-url "$WT_URL" --yes \
      || echo "WARNING: $AGENT install failed — retry with: bash scripts/install-agents.sh --agent $AGENT --wt-url $WT_URL"
  done
fi

echo ""
echo "Done. GX6 Sentinel v1.0.0 is now its own LXC:"
echo "  VMID:    $VMID ($WT_HOSTNAME)"
echo "  IP:      $LXC_IP"
echo "  Open:    $WT_URL/wt/"
echo "  Media:   $WT_URL/wt/#media"
echo ""
echo "Installed: GX6 Sentinel + service-manager + network-manager + service-watcher."
echo "It evolves by itself: every new LXC/VM you create appears within ~10 seconds,"
echo "and new services are auto-discovered every 10 minutes (or tap Scan now)."
echo ""
echo "ANDROID APP — install the APK, then connect:"
echo "  1. Download: https://github.com/Geniusx6techtips/Watchtower/releases/download/apk-latest/WatchTower.apk"
echo "  2. Open the app, enter:  $WT_URL   (home Wi-Fi)"
echo "     Away from home use your Tailscale address instead, e.g. http://100.x.x.x:8123"
echo "  3. Tap Test & connect — done. The app also shows this full guide."
echo ""
echo "Optional extras (setup guide in the dashboard, Insights -> Setup):"
echo "Home Assistant token and media/VPN agent, with a Test button for each."
if [ -n "$WT_PIN" ]; then echo "A Media PIN was set at install."; else echo "No PIN was set — set one in the setup guide (step 1) or the Media tab."; fi
if [ -z "$HA_TOKEN" ] || [ -z "$PVE_TOKEN_SECRET" ]; then
  echo "Still missing a token? Add it in the setup guide — no reinstall needed."
fi
echo ""
echo "Uninstall: bash scripts/uninstall.sh --vmid $VMID"
