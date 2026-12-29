#!/usr/bin/env python3
# Created by GeniusX6 (Adhip Pandey). MIT licence — see LICENSE.
"""service-manager (LXC 121) — system health.

Polls every 60s:
  - Node Exporter on the primary node (NODE_EXPORTER): load, memory,
    disk, apt pending, failed systemd units.
  - GX6 Sentinel state: both nodes online, stopped guests, HA memory,
    HA online, backups.
Writes /var/lib/managers/service.json and POSTs it to GX6 Sentinel.
Read-only: it never reboots, upgrades, restarts, or deletes anything.
"""
import re
import sys
import time

sys.path.insert(0, "/opt/managers")
from common import (CFG, append_fix, http_get_text, iso, load_fixes,
                    post_to_watchtower, write_report, wt_state)

NAME = "service-manager"
NODE = CFG.get("NODE_NAME", "primary-node")


def parse_metrics(text):
    """Parse the few Node Exporter metrics we need."""
    out = {}
    apt = 0
    for line in text.splitlines():
        if line.startswith("#"):
            continue
        m = re.match(r"^([a-z_0-9]+)(?:\{[^}]*\})?\s+([0-9.e+-]+)$", line)
        if not m:
            continue
        key, val = m.group(1), float(m.group(2))
        if key == "apt_upgrades_pending":
            apt += int(val)
        elif key == "apt_autoremove_pending":
            out["apt_autoremove"] = int(val)
        elif key in ("node_load1", "node_load5", "node_load15",
                     "node_memory_MemTotal_bytes", "node_memory_MemAvailable_bytes"):
            out[key] = val
        elif key.startswith("node_filesystem_"):
            # keep per-mountpoint size/avail
            mp = re.search(r'mountpoint="([^"]+)"', line)
            if mp:
                out.setdefault("fs", {})[mp.group(1)] = out.setdefault("fs", {}).get(mp.group(1), {})
                out["fs"][mp.group(1)][key] = val
        elif key == "node_systemd_unit_state" and 'state="failed"' in line:
            # node_systemd_unit_state{name="x",state="failed"} 1
            nm = re.search(r'name="([^"]+)"', line)
            if nm and val == 1:
                out.setdefault("failed_units", []).append(nm.group(1))
    out["apt_pending"] = apt
    return out


def check():
    up, down, checks = [], [], {}
    # --- Node Exporter (primary for HP node health) ---
    status, text = http_get_text(CFG["NODE_EXPORTER"], timeout=8)
    if status != 200:
        down.append("Node Exporter on %s unreachable" % NODE)
        checks["node_exporter"] = {"ok": False, "error": text[:120]}
    else:
        m = parse_metrics(text)
        checks["node_exporter"] = {"ok": True}
        load1 = m.get("node_load1", 0)
        checks["load"] = {"load1": load1, "load5": m.get("node_load5"),
                          "load15": m.get("node_load15"), "cpus": 4}
        if load1 > 3.5:
            down.append("%s load %.2f" % (NODE, load1))
        else:
            up.append("%s load %.2f" % (NODE, load1))
        total = m.get("node_memory_MemTotal_bytes", 0)
        avail = m.get("node_memory_MemAvailable_bytes", 0)
        if total:
            used_gb = (total - avail) / 1e9
            checks["memory"] = {"total_gb": round(total / 1e9, 1),
                                "used_gb": round(used_gb, 1),
                                "avail_gb": round(avail / 1e9, 1),
                                "used_pct": round(100 * (total - avail) / total)}
            if avail < 2e9:
                down.append("%s memory only %.1f GB free" % (NODE, avail / 1e9))
            else:
                up.append("%s memory %.1f GB free" % (NODE, avail / 1e9))
        fs = m.get("fs", {})
        for mp in ("/", "/media-storage"):
            d = fs.get(mp, {})
            size = d.get("node_filesystem_size_bytes", 0)
            avail_b = d.get("node_filesystem_avail_bytes", 0)
            if size:
                checks["disk_" + mp] = {"total_gb": round(size / 1e9, 1),
                                        "avail_gb": round(avail_b / 1e9, 1),
                                        "used_pct": round(100 * (size - avail_b) / size)}
                if mp == "/" and avail_b < 5e9:
                    down.append("%s root disk only %.1f GB free" % (NODE, avail_b / 1e9))
                elif mp == "/media-storage" and avail_b < 100e9:
                    down.append("media-storage only %.1f GB free" % (avail_b / 1e9))
                else:
                    up.append("%s disk %.1f GB free" % (mp, avail_b / 1e9))
        checks["apt"] = {"pending": m.get("apt_pending", 0),
                         "autoremove": m.get("apt_autoremove", 0)}
        if m.get("apt_pending", 0) >= 150:
            down.append("apt updates pending: %d (needs SSH to fix)" % m["apt_pending"])
        failed = m.get("failed_units", [])
        checks["failed_systemd_units"] = failed
        if failed:
            down.append("Failed systemd units on %s: %s" % (NODE, ", ".join(failed[:5])))

    # --- GX6 Sentinel state (nodes, guests, HA) ---
    status, state = wt_state()
    if status != 200:
        down.append("GX6 Sentinel state unreachable")
        checks["watchtower"] = {"ok": False}
    else:
        checks["watchtower"] = {"ok": True}
        for n in state.get("nodes", []):
            if n.get("online"):
                up.append("Node %s online" % n["name"])
            else:
                down.append("Node %s offline" % n["name"])
        for g in state.get("guests", []):
            if g.get("status") != "running":
                down.append("Guest %s (%s) is %s" % (g["name"], g["vmid"], g.get("status")))
        ha_guest = next((g for g in state.get("guests", []) if g["name"] == "haos-18.2"), None)
        if ha_guest and ha_guest.get("maxmem"):
            pct = ha_guest["mem"] / ha_guest["maxmem"]
            checks["ha_memory_pct"] = round(pct * 100)
            if pct >= 0.9:
                down.append("Home Assistant memory %.0f%% — needs attention" % (pct * 100))
            else:
                up.append("Home Assistant memory %.0f%%" % (pct * 100))
        ha = state.get("ha", {})
        if ha.get("online"):
            up.append("Home Assistant online (%d entities)" % ha.get("entities", 0))
        elif ha:
            down.append("Home Assistant offline")
        checks["ha_unavailable_entities"] = len(ha.get("unavailable", []))

    report = {"agent": NAME, "ts": int(time.time()), "ts_human": iso(),
              "up": sorted(set(up)), "down": sorted(set(down)),
              "fixed": load_fixes(), "checks": checks}
    return report


def main():
    interval = int(CFG.get("INTERVAL", "60"))
    while True:
        try:
            report = check()
            write_report(NAME, report)
            status, _ = post_to_watchtower(report)
            print("[%s] up=%d down=%d posted=%s" % (iso(), len(report["up"]),
                  len(report["down"]), status), flush=True)
        except Exception as e:  # noqa: BLE001 - never crash the loop
            print("[%s] ERROR %s" % (iso(), e), flush=True)
        time.sleep(interval)


if __name__ == "__main__":
    if "--once" in sys.argv:
        r = check()
        write_report(NAME, r)
        print(__import__("json").dumps(r, indent=2))
    else:
        main()
