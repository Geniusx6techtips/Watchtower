#!/usr/bin/env bash
# Created by GeniusX6 (Adhip Pandey). MIT licence — see LICENSE.
# GX6 Sentinel — manager-agent installer (one LXC per agent).
# Run as root ON a Proxmox host (not inside an LXC):
#   bash scripts/install-agents.sh --agent service-manager [--wt-url http://<watchtower-ip>:8123]
#   bash scripts/install-agents.sh --all --wt-url http://<watchtower-ip>:8123
#
# Agents (each its own Debian 12 LXC, 1 CPU / 512 MB / 4 GB, reporting to
# GX6 Sentinel every 60 s; read-only — they never reboot, upgrade or delete):
#   service-manager  (VMID 121) system health: load, memory, disk, updates, failed units
#   network-manager  (VMID 122) network + VPN: gateway, DNS, internet, LAN sweep, VPN healing
#   service-watcher  (VMID 123) service checks: HTTP checks for discovered services
#
# Each agent asks for confirmation before its LXC is created, unless --yes.
# Use --force to destroy and recreate an agent LXC that already exists.
# WT_URL can also come from the WT_URL env var; HA_URL / NODE_EXPORTER /
# MEDIA_DOCKER are picked up from the environment when set.
set -euo pipefail

WT_URL="${WT_URL:-}"; STORAGE="${STORAGE:-local-lvm}"; TEMPLATE_STORAGE="${TEMPLATE_STORAGE:-local}"
YES=0; FORCE=0; ALL=0; AGENTS=()
while [ $# -gt 0 ]; do case "$1" in
  --agent) AGENTS+=("$2"); shift 2;;
  --all) ALL=1; shift;;
  --wt-url) WT_URL="$2"; shift 2;;
  --storage) STORAGE="$2"; shift 2;;
  --template-storage) TEMPLATE_STORAGE="$2"; shift 2;;
  --yes) YES=1; shift;;
  --force) FORCE=1; shift;;
  --help|-h) sed -n '2,17p' "$0"; exit 0;;
  *) echo "Unknown option: $1" >&2; exit 1;; esac; done
[ "$ALL" -eq 1 ] && AGENTS=(service-manager network-manager service-watcher)
[ "${#AGENTS[@]}" -gt 0 ] || { echo "Nothing to do. Use --agent <name> (repeatable) or --all." >&2; exit 1; }
[ -n "$WT_URL" ] || { echo "Missing --wt-url (e.g. http://192.168.1.40:8123). The agents report to GX6 Sentinel at this URL." >&2; exit 1; }

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }
ask_yn() { local ans; printf '%s [y/N] ' "$1"; read -r ans || return 1
  case "$ans" in [Yy]|[Yy][Ee][Ss]) return 0;; *) return 1;; esac; }

[ "$(id -u)" -eq 0 ] || die "Run this as root on a Proxmox host."
command -v pct >/dev/null || die "pct not found — run this on a Proxmox host, not inside an LXC."
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
for f in manager-agents/common.py manager-agents/service-manager.py manager-agents/network-manager.py manager-agents/service-watcher.py; do
  [ -f "$ROOT/$f" ] || die "Missing $f — run this script from the watch-tower repo."
done

agent_vmid() { case "$1" in service-manager) echo 121;; network-manager) echo 122;; service-watcher) echo 123;; esac; }
agent_desc() { case "$1" in
  service-manager) echo "system health (load, memory, disk, updates)";;
  network-manager) echo "network + VPN (gateway, DNS, internet, VPN healing)";;
  service-watcher) echo "service checks (HTTP checks for every discovered service)";; esac; }

say "Finding a Debian 12 template"
TPL="$(pveam list "$TEMPLATE_STORAGE" 2>/dev/null | awk '/debian-12-standard/ {print $1}' | tail -1 || true)"
if [ -z "$TPL" ]; then pveam update; TPL="$(pveam available --section system | awk '/debian-12-standard/ {print $2}' | tail -1)"
  [ -n "$TPL" ] || die "Could not find a debian-12-standard template."
  pveam download "$TEMPLATE_STORAGE" "$TPL"; fi
echo "Template: $TPL"

for AGENT in "${AGENTS[@]}"; do
  case "$AGENT" in service-manager|network-manager|service-watcher) ;;
    *) echo "WARNING: unknown agent '$AGENT' — skipping."; continue;; esac
  VMID="$(agent_vmid "$AGENT")"
  if pct status "$VMID" >/dev/null 2>&1; then
    if [ "$FORCE" -eq 0 ]; then
      echo "Skipping $AGENT: VMID $VMID already exists. Re-run with --force to recreate it."
      continue
    fi
    if [ "$YES" -eq 0 ]; then
      ask_yn "Destroy the existing $AGENT LXC ($VMID) and recreate it?" || { echo "Skipped $AGENT."; continue; }
    fi
    pct stop "$VMID" 2>/dev/null || true
    pct destroy "$VMID" --purge 1
  fi
  if [ "$YES" -eq 0 ]; then
    ask_yn "Install $AGENT ($(agent_desc "$AGENT")) as a new LXC ($VMID, 1 CPU / 512 MB / 4 GB)?" \
      || { echo "Skipped $AGENT — nothing installed."; continue; }
  fi
  say "Creating $AGENT (LXC $VMID)"
  pct create "$VMID" "${TEMPLATE_STORAGE}:vztmpl/${TPL}" --hostname "$AGENT" --cores 1 --memory 512 --rootfs "${STORAGE}:4" --net0 name=eth0,bridge=vmbr0,ip=dhcp --unprivileged 1 --features nesting=1 --onboot 1 --start 1
  LXC_IP=""; for _ in $(seq 1 24); do sleep 5; LXC_IP="$(pct exec "$VMID" -- ip -4 -o addr show eth0 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | head -1 || true)"; [ -n "$LXC_IP" ] && break; done
  [ -n "$LXC_IP" ] || die "$AGENT started but got no IP. Check it in the Proxmox UI (VMID $VMID)."
  echo "$AGENT IP: $LXC_IP"
  WORK="$(mktemp -d)"
  cp "$ROOT/manager-agents/common.py" "$ROOT/manager-agents/$AGENT.py" "$WORK/"
  cp "$ROOT/manager-agents/$AGENT.service" "$WORK/agent.service"
  {
    echo "# Manager agent config - root only (0600)."
    echo "WT_URL=$WT_URL"
    echo "HA_URL=${HA_URL:-}"
    echo "MEDIA_DOCKER=${MEDIA_DOCKER:-}"
    echo "NODE_EXPORTER=${NODE_EXPORTER:-}"
    echo "NODE_NAME=${NODE_NAME:-primary-node}"
    echo "SUBNET=${SUBNET:-192.168.0.0/24}"
    echo "INTERVAL=60"
  } > "$WORK/config.env"; chmod 600 "$WORK/config.env"
  pct exec "$VMID" -- mkdir -p /opt/managers /var/lib/managers /etc/managers
  pct push "$VMID" "$WORK/common.py" /opt/managers/common.py
  pct push "$VMID" "$WORK/$AGENT.py" "/opt/managers/$AGENT.py"
  pct push "$VMID" "$WORK/agent.service" "/etc/systemd/system/$AGENT.service"
  pct push "$VMID" "$WORK/config.env" /etc/managers/config.env
  pct exec "$VMID" -- chmod 600 /etc/managers/config.env
  pct exec "$VMID" -- bash -c "apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3 curl iproute2 >/dev/null; systemctl daemon-reload; systemctl enable --now $AGENT"
  sleep 3
  if pct exec "$VMID" -- systemctl is-active --quiet "$AGENT"; then
    echo "Done: $AGENT is running in LXC $VMID ($LXC_IP) and reports to $WT_URL."
  else
    echo "WARNING: $AGENT service is not active in LXC $VMID — check: pct exec $VMID -- systemctl status $AGENT"
  fi
  rm -rf "$WORK"
done
echo ""
echo "Manager agents done. They appear on the GX6 Sentinel dashboard once they"
echo "post their first report (about a minute after starting)."
