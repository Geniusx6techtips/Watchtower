#!/usr/bin/env python3
# Created by GeniusX6 (Adhip Pandey). MIT licence — see LICENSE.
"""service-watcher (LXC 123) — are the services actually answering?

Polls every 60s:
  - HTTP check (expect 200, retry once) for every service GX6 Sentinel
    lists, plus the full list below.
  - Docker container states on media-stack, from GX6 Sentinel state
    (fallback: Docker API at MEDIA_DOCKER, if set).
Writes /var/lib/managers/services.json and POSTs it to GX6 Sentinel.

AUTO-FIX (bounded):
  - If a *media* container is stopped/failed, call GX6 Sentinel
    POST /wt/api/media/restart for that container ONCE per container
    per hour, wait 30s, re-check. Record the fix.
  - Nothing else is auto-restarted. A down web service is reported,
    not restarted — it may be a config problem, not a crash.
"""
import sys
import time

sys.path.insert(0, "/opt/managers")
from common import (CFG, append_fix, http_get_json, http_json, iso, load_fixes,
                    load_state, post_to_watchtower, save_state, write_report,
                    wt_state)

NAME = "service-watcher"
# Services to check are built at runtime from GX6 Sentinel state
# (its auto-discovery list) plus HA_URL and WT_URL themselves.
# EXTRA_SERVICES (env, "Name=url,Name=url") adds any extras.
def build_services(state):
    out = []
    for s in (state or {}).get("discovered", []) or []:
        if s.get("url"):
            out.append((s.get("name") or s["url"], s["url"]))
    if CFG.get("HA_URL"):
        out.append(("Home Assistant", CFG["HA_URL"].rstrip("/") + "/"))
    if CFG.get("WT_URL"):
        out.append(("GX6 Sentinel", CFG["WT_URL"].rstrip("/") + "/wt/"))
    for item in (CFG.get("EXTRA_SERVICES") or "").split(","):
        if "=" in item:
            n, u = item.split("=", 1)
            out.append((n.strip(), u.strip()))
    seen = set(); uniq = []
    for n, u in out:
        if u not in seen:
            seen.add(u); uniq.append((n, u))
    return uniq
MEDIA_CONTAINERS = {"qbittorrent", "sonarr", "radarr", "bazarr", "prowlarr",
                    "flaresolverr", "seerr", "gluetun", "portainer"}
STATE_FILE = "watcher-state.json"


def check_service(name, url):
    # HTTP services return HTML, not JSON — use a plain GET and look at status.
    import urllib.request, urllib.error, ssl
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    for attempt in (1, 2):
        try:
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=5, context=ctx) as r:
                return r.status, ""
        except urllib.error.HTTPError as e:
            return e.code, ""
        except Exception as e:  # noqa: BLE001
            if attempt == 2:
                return 0, str(e)
            time.sleep(2)
    return 0, ""


def restart_container(name):
    url = CFG["WT_URL"].rstrip("/") + "/wt/api/media/restart"
    body = {"name": name}
    if CFG.get("WT_PIN"):
        body["pin"] = CFG["WT_PIN"]
    return http_json("POST", url, body=body, timeout=30)


def check():
    up, down, checks = [], [], {}
    st = load_state(STATE_FILE, {"restarted_hour": {}, "restart_hour_start": 0})
    hour = int(time.time() // 3600)
    if st.get("restart_hour_start") != hour:
        st["restarted_hour"] = {}
        st["restart_hour_start"] = hour

    _, _st = wt_state()
    SERVICES = build_services(_st if isinstance(_st, dict) else {})
    svc_results = {}
    for name, url in SERVICES:
        status, _err = check_service(name, url)
        svc_results[name] = status
        if status == 200:
            up.append("%s answering (HTTP 200)" % name)
        else:
            down.append("%s down (HTTP %s)" % (name, status or "unreachable"))
    checks["services"] = svc_results

    # --- Docker containers on media-stack (via GX6 Sentinel state) ---
    status, state = wt_state()
    containers = {}
    if status == 200:
        for c in state.get("media", {}).get("containers", []):
            containers[c["name"]] = c.get("state")
    elif CFG.get("MEDIA_DOCKER"):
        # Fallback: Docker API directly (only when MEDIA_DOCKER is configured)
        code, lst = http_get_json(CFG["MEDIA_DOCKER"] + "/containers/json?all=1", timeout=5)
        if code == 200 and isinstance(lst, list):
            for c in lst:
                nm = (c.get("Names") or [""])[0].lstrip("/")
                containers[nm] = c.get("State")
    checks["containers"] = containers
    for name, cstate in containers.items():
        if cstate == "running":
            up.append("Container %s running" % name)
        else:
            down.append("Container %s %s" % (name, cstate or "unknown"))
            # --- auto-fix: media containers only, once per hour each ---
            if name in MEDIA_CONTAINERS and name not in st["restarted_hour"]:
                print("[%s] Container %s %s — restarting once via GX6 Sentinel" % (iso(), name, cstate), flush=True)
                code, resp = restart_container(name)
                st["restarted_hour"][name] = int(time.time())
                checks.setdefault("restarts", {})[name] = {"http": code, "resp": resp}
                time.sleep(30)
                _, state2 = wt_state()
                after = {c["name"]: c.get("state") for c in state2.get("media", {}).get("containers", [])} if state2 else {}
                if after.get(name) == "running":
                    entry = append_fix("Container %s restarted" % name,
                                       "GX6 Sentinel media restart (once, after it was %s)" % cstate)
                    down = [d for d in down if not d.startswith("Container %s " % name)]
                    up.append("Container %s fixed by restart" % name)
                else:
                    down.append("Container %s restart tried (HTTP %s) but still not running" % (name, code))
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
