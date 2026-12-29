#!/usr/bin/env python3
# Created by GeniusX6 (Adhip Pandey). MIT licence — see LICENSE.
"""network-manager (LXC 122) — network status + VPN auto-fix.

Polls every 60s:
  - Gateway (first address of SUBNET, default 192.168.0.0/24), DNS /
    Pi-hole (PIHOLE_IP, if set), router (OPNSENSE_IP, if set), internet,
    LAN sweep of every guest + node GX6 Sentinel reports.
  - VPN: gluetun health + public exit via GX6 Sentinel state, and whether
    the media containers are actually routed via the VPN.

AUTO-FIX (the only auto-fix this agent does, and only when confirmed):
  - VPN down for 2 consecutive checks (not a single blip) -> call
    GX6 Sentinel POST /wt/api/media/heal, wait 60s, re-check.
  - On success, record the fix with timestamp in the report + fixes log.
  - If heal fails twice in the same hour, stop retrying that hour and
    report VPN DOWN. No other restarts, no upgrades, no reboots.
"""
import socket
import subprocess
import sys
import time

sys.path.insert(0, "/opt/managers")
from common import (CFG, append_fix, http_get_json, http_json, iso, load_fixes,
                    load_state, post_to_watchtower, save_state, write_report,
                    wt_state)

NAME = "network-manager"
STATE_FILE = "network-state.json"


def gateway_ip():
    """First usable address of the configured subnet (e.g. 192.168.0.1)."""
    import ipaddress
    try:
        net = ipaddress.ip_network(CFG.get("SUBNET", "192.168.0.0/24"), strict=False)
        return str(next(net.hosts()))
    except Exception:  # noqa: BLE001
        return ""


def ping(ip):
    try:
        r = subprocess.run(["ping", "-c", "1", "-W", "1", ip],
                           capture_output=True, timeout=5)
        return r.returncode == 0
    except Exception:  # noqa: BLE001
        return False


def tcp_ok(ip, port, timeout=3):
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except Exception:  # noqa: BLE001
        return False


def vpn_status(state):
    """Return (is_down, detail) from GX6 Sentinel media state."""
    media = state.get("media", {}) or {}
    vpn = media.get("vpn", {}) or {}
    if not vpn:
        return True, "no VPN data in GX6 Sentinel state"
    # connected=False + tunnel_up=True is the state seen 24 Nov 2026:
    # gluetun running but not connected to NordVPN.
    if vpn.get("connected") is False:
        return True, "VPN not connected (%s %s)" % (vpn.get("provider", "?"),
                                                    vpn.get("countries", ""))
    if not vpn.get("tunnel_up"):
        return True, "VPN tunnel down"
    if vpn.get("health") not in (None, "healthy"):
        return True, "VPN health: %s" % vpn.get("health")
    return False, "VPN connected (%s %s)" % (vpn.get("provider", "?"),
                                             vpn.get("countries", ""))


def heal_vpn():
    url = CFG["WT_URL"].rstrip("/") + "/wt/api/media/heal"
    body = {}
    if CFG.get("WT_PIN"):
        body["pin"] = CFG["WT_PIN"]
    return http_json("POST", url, body=body, timeout=30)


def check():
    up, down, checks = [], [], {}
    st = load_state(STATE_FILE, {"vpn_down_streak": 0, "heal_failures_hour": 0,
                                 "heal_failures_hour_start": 0})
    # --- gateway / DNS / router (optional hosts are skipped when unset) ---
    gw = gateway_ip()
    checks["gateway"] = ping(gw) if gw else False
    (up if checks["gateway"] else down).append(
        "Gateway %s " % gw + ("reachable" if checks["gateway"] else "UNREACHABLE"))
    ph = CFG.get("PIHOLE_IP", "")
    if ph:
        checks["pihole_dns_53"] = tcp_ok(ph, 53)
        checks["pihole_web_80"] = tcp_ok(ph, 80)
        if checks["pihole_dns_53"]:
            up.append("Pi-hole DNS (%s:53) answering" % ph)
        else:
            down.append("Pi-hole DNS (%s:53) not answering" % ph)
    op = CFG.get("OPNSENSE_IP", "")
    if op:
        checks["opnsense_443"] = tcp_ok(op, 443) or tcp_ok(op, 80)
        if checks["opnsense_443"]:
            up.append("Router (%s) reachable" % op)
        else:
            down.append("Router (%s) unreachable" % op)
    # internet: 1.1.1.1 HTTPS + a DNS name
    try:
        socket.getaddrinfo("one.one.one.one", 443)
        checks["dns_resolves"] = True
    except Exception:  # noqa: BLE001
        checks["dns_resolves"] = False
    checks["internet_1.1.1.1"] = tcp_ok("1.1.1.1", 443)
    if checks["internet_1.1.1.1"]:
        up.append("Internet reachable (1.1.1.1:443)")
    else:
        down.append("Internet unreachable (1.1.1.1:443)")
    # Primary node reachability (Node Exporter host, if configured)
    import urllib.parse as _up
    _ne = CFG.get("NODE_EXPORTER", "")
    _neh = _up.urlparse(_ne).hostname if _ne else ""
    if _neh:
        checks["node_host"] = tcp_ok(_neh, 9100) or ping(_neh)
        if checks["node_host"]:
            up.append("Primary node (%s) reachable" % _neh)
        else:
            down.append("Primary node (%s) unreachable" % _neh)

    # --- LAN sweep: every guest + node GX6 Sentinel reports ---
    _s, _st = wt_state()
    _hosts = {}
    if _s == 200 and isinstance(_st, dict):
        for g in _st.get("guests", []) or []:
            if g.get("primary_ip"):
                _hosts[g.get("name") or g.get("key")] = g["primary_ip"]
        for n in _st.get("nodes", []) or []:
            if n.get("ip"):
                _hosts[n.get("name")] = n["ip"]
    lan_up, lan_down = [], []
    for name, ip in _hosts.items():
        if ping(ip):
            lan_up.append(name)
        else:
            lan_down.append("%s (%s)" % (name, ip))
    checks["lan"] = {"up": lan_up, "down": lan_down}
    up.extend("LAN %s up" % n for n in lan_up)
    down.extend("LAN %s down" % n for n in lan_down)

    # --- VPN (from GX6 Sentinel state, re-fetched for freshness) ---
    status, state = wt_state()
    fixed_this_run = []
    if status != 200:
        down.append("GX6 Sentinel state unreachable — cannot check VPN")
        checks["vpn"] = {"ok": False, "error": "watchtower unreachable"}
    else:
        is_down, detail = vpn_status(state)
        checks["vpn"] = {"down": is_down, "detail": detail,
                         "raw": state.get("media", {}).get("vpn", {})}
        media = state.get("media", {}) or {}
        routed = [c["name"] for c in media.get("containers", [])
                  if c.get("via_vpn")]
        checks["vpn"]["media_routed_via_vpn"] = routed
        if is_down:
            st["vpn_down_streak"] = st.get("vpn_down_streak", 0) + 1
            down.append("VPN DOWN: %s (streak %d)" % (detail, st["vpn_down_streak"]))
            # --- auto-fix: only after 2 consecutive down checks ---
            if st["vpn_down_streak"] >= 2:
                hour = int(time.time() // 3600)
                if st.get("heal_failures_hour_start") != hour:
                    st["heal_failures_hour"] = 0
                    st["heal_failures_hour_start"] = hour
                if st.get("heal_failures_hour", 0) >= 2:
                    checks["vpn"]["heal"] = "stopped — heal failed twice this hour, waiting"
                    down.append("VPN heal stopped after 2 failures this hour — needs a person")
                else:
                    print("[%s] VPN down %d checks — calling GX6 Sentinel media heal" % (iso(), st["vpn_down_streak"]), flush=True)
                    code, resp = heal_vpn()
                    checks["vpn"]["heal"] = {"http": code, "resp": resp}
                    time.sleep(60)  # let gluetun + containers come back
                    _, state2 = wt_state()
                    is_down2, detail2 = vpn_status(state2) if state2 else (True, "no state")
                    if not is_down2:
                        entry = append_fix("Media VPN reconnected",
                                           "GX6 Sentinel media heal (restart gluetun + media containers)")
                        fixed_this_run.append(entry)
                        st["vpn_down_streak"] = 0
                        st["heal_failures_hour"] = 0
                        down = [d for d in down if not d.startswith("VPN DOWN")]
                        up.append("VPN fixed by media heal — now connected")
                        checks["vpn"]["down"] = False
                        checks["vpn"]["after_heal"] = detail2
                    else:
                        st["heal_failures_hour"] = st.get("heal_failures_hour", 0) + 1
                        down.append("VPN heal tried (HTTP %s) but VPN still down" % code)
        else:
            st["vpn_down_streak"] = 0
            up.append(detail)

    save_state(STATE_FILE, st)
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
        except Exception as e:  # noqa: BLE001
            print("[%s] ERROR %s" % (iso(), e), flush=True)
        time.sleep(interval)


if __name__ == "__main__":
    if "--once" in sys.argv:
        import json
        r = check()
        write_report(NAME, r)
        print(json.dumps(r, indent=2))
    else:
        main()
