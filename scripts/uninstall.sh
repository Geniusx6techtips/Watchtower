#!/usr/bin/env bash
# Created by GeniusX6 (Adhip Pandey). MIT licence — see LICENSE.
# GX6 Sentinel — uninstall.
# Run as root ON a Proxmox host (not inside an LXC):
#   bash scripts/uninstall.sh [--vmid 120] [--with-agents] [--yes]
#
# Destroys the GX6 Sentinel LXC (found by hostname "watchtower" unless
# --vmid is given). With --with-agents it also destroys the three manager
# agent LXCs (service-manager 121, network-manager 122, service-watcher 123).
# Asks for confirmation before destroying anything, unless --yes.
# Nothing else on the host is touched. Backups of the LXC are NOT deleted.
set -euo pipefail

VMID="${VMID:-}"; WT_HOSTNAME="${WT_HOSTNAME:-watchtower}"; WITH_AGENTS=0; YES=0
while [ $# -gt 0 ]; do case "$1" in
  --vmid) VMID="$2"; shift 2;;
  --hostname) WT_HOSTNAME="$2"; shift 2;;
  --with-agents) WITH_AGENTS=1; shift;;
  --yes) YES=1; shift;;
  --help|-h) sed -n '2,11p' "$0"; exit 0;;
  *) echo "Unknown option: $1" >&2; exit 1;; esac; done

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }
ask_yn() { local ans; printf '%s [y/N] ' "$1"; read -r ans || return 1
  case "$ans" in [Yy]|[Yy][Ee][Ss]) return 0;; *) return 1;; esac; }

[ "$(id -u)" -eq 0 ] || die "Run this as root on a Proxmox host."
command -v pct >/dev/null || die "pct not found — run this on a Proxmox host, not inside an LXC."

if [ -z "$VMID" ]; then
  VMID="$(pct list 2>/dev/null | awk -v h="$WT_HOSTNAME" '$3==h {print $1}' | head -1 || true)"
  [ -n "$VMID" ] || die "No LXC named '$WT_HOSTNAME' found. Pass --vmid <id> to remove a differently-named one."
fi
pct status "$VMID" >/dev/null 2>&1 || die "No LXC with VMID $VMID."
NAME="$(pct list 2>/dev/null | awk -v v="$VMID" '$1==v {print $3}' || true)"

TARGETS=("$VMID")
if [ "$WITH_AGENTS" -eq 1 ]; then
  for AVMID in 121 122 123; do
    if pct status "$AVMID" >/dev/null 2>&1; then TARGETS+=("$AVMID"); fi
  done
fi

echo ""
echo "About to destroy:"
for T in "${TARGETS[@]}"; do
  TNAME="$(pct list 2>/dev/null | awk -v v="$T" '$1==v {print $3}' || true)"
  echo "  LXC $T (${TNAME:-unknown})"
done
echo "This deletes the dashboard and its data. LXC backups are kept."
if [ "$YES" -eq 0 ]; then
  ask_yn "Destroy ${#TARGETS[@]} LXC(s)?" || die "Aborted — nothing was destroyed."
fi

for T in "${TARGETS[@]}"; do
  say "Destroying LXC $T"
  pct stop "$T" 2>/dev/null || true
  pct destroy "$T" --purge 1
  echo "Destroyed LXC $T."
done
echo ""
echo "Uninstalled. GX6 Sentinel is gone from this host."
