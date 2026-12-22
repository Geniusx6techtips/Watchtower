#!/usr/bin/env python3
"""GX6 Watch Tower (overwatch) - health manager and live dashboard for Proxmox VE guests.

Owner: Adhip Pandey — nickname GeniusX6.
Built by Adhip Pandey (GeniusX6) for his Harrington homelab. See also
config.json "owner" and the dashboard footer.

Watches every VM and container on every configured node (new guests are picked
up automatically), discovers their IP addresses, scores their health, detects
anomalies and applies safe automatic fixes. Pure Python stdlib + fping.

All environment-specific settings (Proxmox nodes + API tokens, Home Assistant URL +
token, media-agent URL + token, subnet) live in the config file named by
OVERWATCH_CONFIG (default /etc/overwatch/config.json) — see config.json.example.
No tokens, passwords, addresses or personal data are hard-coded in this file.
Secrets may also live in /etc/watchtower/config.env (see load_config_env)
— same values, host-only file, written by the installer / setup guide.
"""
import ipaddress
import json
import logging
import os
import re
import socket
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CFG_PATH = os.environ.get("OVERWATCH_CONFIG", "/etc/overwatch/config.json")
STATE_PATH = os.environ.get("OVERWATCH_STATE", "/var/lib/overwatch/state.json")
STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

CFG = json.load(open(CFG_PATH))

# Secrets live in /etc/watchtower/config.env (0600, root only) — never in code
# or in config.json. Written by scripts/install.sh and by the first-run setup
# guide (POST /api/setup/save). Keys: HA_URL, HA_TOKEN, PVE_HOST,
# PVE_TOKEN_ID, PVE_TOKEN_SECRET, MEDIA_AGENT_URL, MEDIA_AGENT_TOKEN,
# WT_PIN_SALT, WT_PIN_HASH. Values here override config.json at startup.
ENV_PATH = os.environ.get("OVERWATCH_CONFIG_ENV", "/etc/watchtower/config.env")
SETUP_PATH = os.environ.get("OVERWATCH_SETUP", "/var/lib/watchtower/setup.json")
ENV_PIN = {}
SETUP = {"done": False, "agents_requested": [], "agents_confirmed": [], "completed_at": None}
TH = {"cpu": 0.90, "mem": 0.92, "disk": 0.90, "storage": 0.90, **CFG.get("thresholds", {})}
INTERVAL = CFG.get("interval", 10)
HANG_SEC = CFG.get("hang_minutes", 5) * 60
CPU_SUSTAIN_SEC = CFG.get("cpu_sustain_minutes", 5) * 60
LOCK_STALE_SEC = CFG.get("lock_stale_minutes", 90) * 60
MAX_FIX = CFG.get("max_fixes_per_hour", 3)
AUTOFIX = CFG.get("autofix", True)
SUBNET = CFG.get("subnet", "192.168.0.0/24")
SELF_KEY = CFG.get("self", "")
PORT = CFG.get("port", 8080)

# Owner identity — Adhip Pandey, nickname GeniusX6. Shown in the dashboard
# footer, in /api/state (summary.owner) and on the shareable /status page.
VERSION = "1.0.0"
VERSION_DATE = "25 November 2026"
CREDIT = "Built by Adhip Pandey \u00b7 GeniusX6"
OWNER = {"name": "Adhip Pandey", "nickname": "GeniusX6", "credit": CREDIT}
OWNER.update(CFG.get("owner") or {})

TAG_NOFIX = "overwatch-nofix"        # monitor only, never touch
TAG_KEEP = "overwatch-keepalive"     # keep running even without "start at boot"
TAG_IGNORE = "overwatch-ignore"      # do not monitor at all

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("overwatch")


def _parse_env_file(path):
    vals = {}
    try:
        for line in open(path):
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return vals


def _apply_env_values(vals):
    """Apply config.env values onto CFG in place (no restart needed)."""
    ha = CFG.setdefault("homeassistant", {})
    if vals.get("HA_URL"):
        ha["url"] = ha["public_url"] = vals["HA_URL"]
    if vals.get("HA_TOKEN"):
        ha["token"] = vals["HA_TOKEN"]
    if vals.get("PVE_HOST"):
        nodes = CFG.setdefault("nodes", [])
        node = nodes[0] if nodes else {}
        if not nodes:
            nodes.append(node)
        node["host"] = vals["PVE_HOST"]
        if vals.get("PVE_TOKEN_ID"):
            node["token_id"] = vals["PVE_TOKEN_ID"]
        if vals.get("PVE_TOKEN_SECRET"):
            node["secret"] = vals["PVE_TOKEN_SECRET"]
    ma = CFG.setdefault("media_agent", {})
    if vals.get("MEDIA_AGENT_URL"):
        ma["url"] = vals["MEDIA_AGENT_URL"]
    if vals.get("MEDIA_AGENT_TOKEN"):
        ma["token"] = vals["MEDIA_AGENT_TOKEN"]
    if vals.get("WT_PIN_SALT") and vals.get("WT_PIN_HASH"):
        ENV_PIN.update({"salt": vals["WT_PIN_SALT"], "hash": vals["WT_PIN_HASH"]})


def load_config_env():
    try:
        _apply_env_values(_parse_env_file(ENV_PATH))
    except Exception as e:
        log.warning("load_config_env failed: %s", e)


def save_config_env(updates):
    """Merge KEY=VALUE updates into config.env (0600, root only)."""
    vals = _parse_env_file(ENV_PATH)
    vals.update({k: v for k, v in updates.items() if v})
    os.makedirs(os.path.dirname(ENV_PATH), exist_ok=True)
    tmp = ENV_PATH + ".tmp"
    with open(tmp, "w") as f:
        f.write("# Watch Tower secrets - root only (0600). Never commit this file.\n")
        for k in sorted(vals):
            f.write(f"{k}={vals[k]}\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, ENV_PATH)


def load_setup():
    try:
        SETUP.update(json.load(open(SETUP_PATH)))
    except Exception:
        pass


def save_setup():
    try:
        os.makedirs(os.path.dirname(SETUP_PATH), exist_ok=True)
        tmp = SETUP_PATH + ".tmp"
        with open(tmp, "w") as f:
            json.dump(SETUP, f)
        os.replace(tmp, SETUP_PATH)
    except Exception as e:
        log.warning("save_setup failed: %s", e)


def setup_status():
    """What the first-run guide shows: what is configured, what is missing."""
    ha = CFG.get("homeassistant") or {}
    nodes = CFG.get("nodes") or []
    ma = CFG.get("media_agent") or {}
    missing = []
    if not ha.get("token"):
        missing.append("homeassistant")
    if not (nodes and nodes[0].get("secret")):
        missing.append("proxmox")
    if not ma.get("token"):
        missing.append("media")
    return {
        "done": bool(SETUP.get("done")),
        "version": VERSION, "version_date": VERSION_DATE, "credit": CREDIT,
        "pin_set": pin_set(),
        "integrations": {
            "homeassistant": {"configured": bool(ha.get("token")), "url": ha.get("url", "")},
            "proxmox": {"configured": bool(nodes and nodes[0].get("secret")),
                        "host": (nodes[0].get("host", "") if nodes else "")},
            "media": {"configured": bool(ma.get("token")), "url": ma.get("url", "")},
        },
        "agents": {name: {"installed": name in AGENTS,
                          "requested": name in (SETUP.get("agents_requested") or [])}
                   for name in sorted(KNOWN_AGENTS)},
        "still_needs_token": missing,
    }


def test_integration(kind, url, token, token_id=""):
    """Probe one integration with supplied values. Nothing is saved.
    Returns (ok, detail). Never echoes the token."""
    try:
        if kind == "homeassistant":
            req = urllib.request.Request(url.rstrip("/") + "/api/",
                                         headers={"Authorization": f"Bearer {token}"})
            with urllib.request.urlopen(req, timeout=8) as r:
                d = json.loads(r.read() or b"{}")
            return True, "Home Assistant is up: " + str(d.get("message", "ok"))[:80]
        if kind == "proxmox":
            host = url.replace("https://", "").replace("http://", "").split("/")[0].split(":")[0]
            hdr = f"PVEAPIToken={token_id}={token}" if token_id else f"PVEAPIToken={token}"
            req = urllib.request.Request(f"https://{host}:8006/api2/json/version",
                                         headers={"Authorization": hdr})
            with urllib.request.urlopen(req, context=CTX, timeout=8) as r:
                d = json.loads(r.read() or b"{}").get("data") or {}
            return True, "Proxmox " + str(d.get("version", "")) + " (" + str(d.get("release", "")) + ")"
        req = urllib.request.Request(url.rstrip("/") + "/status",
                                     headers={"X-GX6-Token": token})
        with urllib.request.urlopen(req, timeout=8) as r:
            return (True, "Media agent answered (HTTP 200)") if r.status == 200 else (False, f"HTTP {r.status}")
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code} - check the host and token"
    except Exception as e:
        return False, str(e)[:150]
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE
POOL = ThreadPoolExecutor(max_workers=16)


class PVE:
    def __init__(self, n):
        self.n = n
        self.base = f"https://{n['host']}:8006/api2/json"
        self.hdr = {"Authorization": f"PVEAPIToken={n['token_id']}={n['secret']}"}
        self.user = n["token_id"].split("!")[0]

    def req(self, method, path, data=None, timeout=8):
        body = urllib.parse.urlencode(data or {}).encode() if method != "GET" else None
        r = urllib.request.Request(self.base + path, data=body, method=method, headers=self.hdr)
        with urllib.request.urlopen(r, context=CTX, timeout=timeout) as resp:
            return json.loads(resp.read()).get("data")

    def get(self, path, timeout=8):
        return self.req("GET", path, timeout=timeout)

    def post(self, path, data=None, timeout=15):
        return self.req("POST", path, data, timeout=timeout)


load_config_env()
load_setup()

APIS = [PVE(n) for n in CFG["nodes"]]


def rebuild_apis():
    """Rebuild Proxmox clients after credentials change (setup guide save)."""
    global APIS
    APIS = [PVE(n) for n in CFG.get("nodes", []) if n.get("host")]


# ---------------------------------------------------------------- Proxmox deep integration
# Discs/SMART, storage, tasks, updates, services, network, guest power +
# snapshots, and a real shell (SSH key the installer creates; the public key
# is added to the Proxmox host root account during install). Write actions
# and shell require the Watch Tower PIN when one is set.
import shlex as _shlex

def _pve_for(node_name):
    for api in APIS:
        if api.n.get("name") == node_name or not node_name:
            return api
    return APIS[0] if APIS else None

def _safe(fn, default=None):
    try:
        return fn()
    except Exception as e:
        return default if default is not None else {"error": str(e)[:160]}

def proxmox_node(node_name):
    api = _pve_for(node_name)
    if not api:
        return {"error": "Proxmox not configured"}
    n = node_name or api.n.get("name", "")
    disks = _safe(lambda: api.get(f"/nodes/{n}/disks/list"), [])
    for d in disks if isinstance(disks, list) else []:
        dev = d.get("devpath") or d.get("name") or ""
        if dev:
            d["smart"] = _safe(lambda dev=dev: api.get(
                f"/nodes/{n}/disks/smart?disk={urllib.parse.quote(dev)}"), {})
    return {
        "node": n,
        "version": _safe(lambda: api.get("/version"), {}),
        "status": _safe(lambda: api.get(f"/nodes/{n}/status"), {}),
        "disks": disks,
        "storage": _safe(lambda: api.get(f"/nodes/{n}/storage"), []),
        "tasks": (_safe(lambda: api.get(f"/nodes/{n}/tasks?limit=25"), []) or [])[:25],
        "services": _safe(lambda: api.get(f"/nodes/{n}/services"), []),
        "network": _safe(lambda: api.get(f"/nodes/{n}/network"), []),
        "updates": _safe(lambda: api.get(f"/nodes/{n}/apt/update"), []),
        "certificates": _safe(lambda: api.get(f"/nodes/{n}/certificates/info"), []),
        "dns": _safe(lambda: api.get(f"/nodes/{n}/dns"), {}),
        "time": _safe(lambda: api.get(f"/nodes/{n}/time"), {}),
        "shell_ready": os.path.exists("/etc/watchtower/shell_key"),
    }

def proxmox_guest(node_name, gtype, vmid):
    api = _pve_for(node_name)
    if not api:
        return {"error": "Proxmox not configured"}
    base = f"/nodes/{node_name}/{gtype}/{vmid}"
    return {
        "status": _safe(lambda: api.get(base + "/status/current"), {}),
        "config": _safe(lambda: api.get(base + "/config"), {}),
        "snapshots": _safe(lambda: api.get(base + "/snapshot"), []),
        "rrd": _safe(lambda: api.get(base + "/rrddata?timeframe=day"), []),
    }

def proxmox_shell(node_name, cmd):
    api = _pve_for(node_name)
    if not api:
        return {"error": "Proxmox not configured"}
    key = "/etc/watchtower/shell_key"
    if not os.path.exists(key):
        return {"error": "Shell not set up on this server yet - re-run the installer or add the Watch Tower shell key to the Proxmox host."}
    host = api.n.get("host", "")
    try:
        r = subprocess.run(
            ["ssh", "-i", key, "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new",
             "-o", "ConnectTimeout=8", f"root@{host}", cmd],
            capture_output=True, text=True, timeout=35)
        out = (r.stdout or "") + (("\n" + r.stderr) if r.stderr else "")
        return {"ok": r.returncode == 0, "code": r.returncode, "output": out[-12000:]}
    except subprocess.TimeoutExpired:
        return {"error": "Command timed out after 35s"}
    except Exception as e:
        return {"error": str(e)[:200]}

# ---------------------------------------------------------------- persistence
P = {"seen_running": [], "ever_reachable": [], "events": [], "fixes": {}, "known": [],
     "installed": time.time(), "fix_total": 0}
try:
    P.update(json.load(open(STATE_PATH)))
except Exception:
    pass
seen_running = set(P["seen_running"])
ever_reachable = set(P["ever_reachable"])
known_guests = set(P["known"])


def save_state():
    P["seen_running"] = sorted(seen_running)
    P["ever_reachable"] = sorted(ever_reachable)
    P["known"] = sorted(known_guests)
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(P, f)
    os.replace(tmp, STATE_PATH)


# ---------------------------------------------------------------- manager agents (121/122/123)
# The three manager LXCs POST a report every 60s to /api/agents/report.
# Reports are kept in memory, persisted to /var/lib/watchtower/agents.json,
# and merged into GET /api/state as state["agents"] and
# state["summary_page"] (up / down / fixed). This is additive only: it
# does not touch the collector, fix-all, media agent or auto-discovery.
AGENTS_PATH = "/var/lib/watchtower/agents.json"
KNOWN_AGENTS = {"service-manager", "network-manager", "service-watcher"}
AGENTS = {}
AGENT_FIXES = []


def load_agents():
    try:
        data = json.load(open(AGENTS_PATH))
        AGENTS.update(data.get("agents", {}) or {})
        AGENT_FIXES.extend((data.get("fixes", []) or [])[:50])
    except Exception:
        pass


def save_agents():
    try:
        os.makedirs(os.path.dirname(AGENTS_PATH), exist_ok=True)
        tmp = AGENTS_PATH + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"agents": AGENTS, "fixes": AGENT_FIXES}, f)
        os.replace(tmp, AGENTS_PATH)
    except Exception as e:
        log.warning("save_agents failed: %s", e)


def build_summary_page(state):
    """Up / down / fixed, from agent reports plus live state. Down wins over up."""
    up, down, fixed = [], [], list(AGENT_FIXES)
    agents = state.get("agents") or AGENTS
    for rep in (agents or {}).values():
        up.extend(rep.get("up") or [])
        down.extend(rep.get("down") or [])
        fixed.extend(rep.get("fixed") or [])
    for g in state.get("guests") or []:
        if g.get("status") != "running":
            down.append(f"Guest {g.get('name')} ({g.get('vmid')}) is {g.get('status')}")
    vpn = (state.get("media") or {}).get("vpn") or {}
    if vpn and vpn.get("connected") is False:
        down.append("Media VPN down")
    for n in state.get("nodes") or []:
        if not n.get("online"):
            down.append(f"Node {n.get('name')} offline")

    def dedupe(items):
        out = []
        for x in items:
            s = x if isinstance(x, str) else str(x)
            if s not in out:
                out.append(s)
        return out

    down = dedupe(down)
    snoozed = []
    now = time.time()
    for s in list(down):
        sn = SNOOZED.get(s)
        if sn and sn.get("until", 0) > now:
            snoozed.append({"key": s, "until": sn["until"]})
            down.remove(s)
    up = dedupe([u for u in up if u not in down])
    fixed_out = []
    for f in fixed[:50]:
        fixed_out.append(f if isinstance(f, dict) else
                         {"what": str(f), "when": None, "how": ""})
    return {
        "up_count": len(up), "down_count": len(down), "fixed_count": len(fixed_out),
        "up": up, "down": down, "fixed": fixed_out,
        "snoozed": snoozed, "snoozed_count": len(snoozed),
        "agents": {k: {"ts": v.get("ts"), "up": len(v.get("up") or []),
                       "down": len(v.get("down") or [])}
                   for k, v in (agents or {}).items()},
    }


load_agents()

# ---------------------------------------------------------------- snoozed down items
# Adhip can snooze a known-down item (e.g. invoiceninjaDOCKER stopped,
# openipmi.service) for 24 h so red means broken, not known-off.
# Persisted to /var/lib/watchtower/snoozed.json; key is the exact down string.
SNOOZED_PATH = "/var/lib/watchtower/snoozed.json"
SNOOZED = {}


def load_snoozed():
    try:
        data = json.load(open(SNOOZED_PATH))
        now = time.time()
        for k, v in (data or {}).items():
            if isinstance(v, dict) and v.get("until", 0) > now:
                SNOOZED[k] = v
    except Exception:
        pass


def save_snoozed():
    try:
        os.makedirs(os.path.dirname(SNOOZED_PATH), exist_ok=True)
        tmp = SNOOZED_PATH + ".tmp"
        with open(tmp, "w") as f:
            json.dump(SNOOZED, f)
        os.replace(tmp, SNOOZED_PATH)
    except Exception as e:
        log.warning("save_snoozed failed: %s", e)


load_snoozed()

def event(sev, title, detail="", key=None, kind="detect"):
    P["events"].insert(0, {"t": time.time(), "sev": sev, "title": title, "detail": detail,
                           "key": key, "kind": kind})
    del P["events"][300:]
    log.info("[%s/%s] %s %s", kind, sev, title, detail)


# ---------------------------------------------------------------- runtime state
LOCK = threading.Lock()
SNAP = {"ts": 0, "booting": True}
hist_cpu = defaultdict(lambda: deque(maxlen=60))
hist_mem = defaultdict(lambda: deque(maxlen=720))
hist_store = defaultdict(lambda: deque(maxlen=1440))
hist_node = defaultdict(lambda: deque(maxlen=60))
prev_net = {}
unreach_since, cpu_high_since, lock_since = {}, {}, {}
active_issues = defaultdict(dict)
cfg_cache, ip_cache, node_status_cache = {}, {}, {}
neigh = {}            # mac -> ip
lan = {"devices": [], "ts": 0}
rdns_cache = {}
last_store_sample = {}
first_cycle = True


def mac_list(cfg):
    out = []
    for k, v in cfg.items():
        if re.fullmatch(r"net\d+", k):
            m = re.search(r"([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})", str(v))
            if m:
                out.append(m.group(1).lower())
    return out


def agent_enabled(cfg):
    return bool(re.match(r"^(1|enabled=1)", str(cfg.get("agent", "0"))))


def in_subnet(ip):
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network(SUBNET, strict=False)
    except ValueError:
        return False


def rdns(ip):
    if ip in rdns_cache:
        return rdns_cache[ip]
    try:
        name = socket.gethostbyaddr(ip)[0]
    except Exception:
        name = ""
    rdns_cache[ip] = name
    return name


# ---------------------------------------------------------------- network sweep
def sweep_loop():
    while True:
        try:
            r = subprocess.run(["fping", "-a", "-q", "-r", "0", "-t", "300", "-g", SUBNET],
                               capture_output=True, text=True, timeout=90)
            alive = set(r.stdout.split())
            n = {}
            raw = subprocess.run(["ip", "-j", "neigh"], capture_output=True, text=True).stdout
            for e in json.loads(raw or "[]"):
                if e.get("lladdr") and "." in e.get("dst", "") and "FAILED" not in e.get("state", []):
                    n[e["lladdr"].lower()] = e["dst"]
            neigh.clear()
            neigh.update(n)
            ip2mac = {v: k for k, v in n.items()}
            devs = []
            ips = sorted(alive, key=lambda x: ipaddress.ip_address(x))
            names = list(POOL.map(rdns, ips))
            for ip, name in zip(ips, names):
                devs.append({"ip": ip, "mac": ip2mac.get(ip, ""), "name": name})
            lan["devices"], lan["ts"] = devs, time.time()
            lan_new_devices()
        except Exception as e:
            log.warning("sweep failed: %s", e)
        time.sleep(60)


def ping_many(ips):
    res = {}
    if not ips:
        return res
    r = subprocess.run(["fping", "-e", "-r", "1", "-t", "600"] + sorted(set(ips)),
                       capture_output=True, text=True, timeout=30)
    for line in (r.stdout + r.stderr).splitlines():
        m = re.match(r"^(\S+) is alive(?: \(([\d.]+) ms\))?", line)
        if m:
            res[m.group(1)] = float(m.group(2) or 0)
        else:
            m = re.match(r"^(\S+) is unreachable", line)
            if m:
                res[m.group(1)] = None
    return res


# ---------------------------------------------------------------- web service discovery
WEB_PORTS = [80, 443, 81, 1880, 2283, 2342, 3000, 3001, 3579, 4533, 5000, 5001, 5005, 5006, 5050, 5055,
             5173, 5601, 6767, 6789, 7474, 7878, 8000, 8001, 8006, 8080, 8081, 8082, 8083, 8085, 8086,
             8088, 8090, 8096, 8112, 8123, 8181, 8191, 8200, 8384, 8443, 8686, 8787, 8800, 8888, 8920,
             8971, 8989, 9000, 9090, 9091, 9117, 9443, 9696, 9925, 10000, 19999, 32400, 61208]
TLS_FIRST = {443, 8006, 8443, 8920, 9443, 5001, 10000}
KNOWN = {81: "NPM admin", 1880: "Node-RED", 2283: "Immich", 3001: "Uptime Kuma", 4533: "Navidrome",
         5055: "Seerr", 6767: "Bazarr", 7878: "Radarr", 8006: "Proxmox", 8096: "Jellyfin", 8112: "Deluge",
         8123: "Home Assistant", 8191: "FlareSolverr", 8384: "Syncthing", 8686: "Lidarr", 8787: "Readarr",
         8920: "Jellyfin", 8971: "Frigate", 8989: "Sonarr", 9000: "Portainer", 9117: "Jackett",
         9443: "Portainer", 9696: "Prowlarr", 19999: "Netdata", 32400: "Plex", 61208: "Glances"}
svc_cache = {}   # key -> {"ip", "t", "services", "url"}

# --- persistent service auto-discovery (added 2026-11-24) ---
# Every service scan_services() finds is recorded here with its first-seen
# time, so a new VM/LXC/service shows up in /wt/api/state and survives a
# Watch Tower restart. File lives in the LXC at /var/lib/watchtower/.
DISCOVERED_PATH = "/var/lib/watchtower/discovered.json"
DISCOVERED = {}  # "guest_key|port" -> {guest, name, port, url, scheme, first_seen, last_seen}


def load_discovered():
    try:
        with open(DISCOVERED_PATH) as f:
            data = json.load(f)
        if isinstance(data, dict):
            DISCOVERED.update(data)
    except Exception:
        pass


def save_discovered():
    try:
        os.makedirs(os.path.dirname(DISCOVERED_PATH), exist_ok=True)
        tmp = DISCOVERED_PATH + ".tmp"
        with open(tmp, "w") as f:
            json.dump(DISCOVERED, f)
        os.replace(tmp, DISCOVERED_PATH)
    except Exception as e:
        log.warning("save discovered failed: %s", e)


load_discovered()


# --- "added" services: the user pins a discovered service as tracked ---
# Persisted separately so a restart never loses the choice.
ADDED_PATH = "/var/lib/watchtower/added.json"
ADDED = set()


def load_added():
    try:
        data = json.load(open(ADDED_PATH))
        if isinstance(data, list):
            ADDED.update(str(k) for k in data)
    except Exception:
        pass


def save_added():
    try:
        os.makedirs(os.path.dirname(ADDED_PATH), exist_ok=True)
        tmp = ADDED_PATH + ".tmp"
        with open(tmp, "w") as f:
            json.dump(sorted(ADDED), f)
        os.replace(tmp, ADDED_PATH)
    except Exception as e:
        log.warning("save added failed: %s", e)


load_added()


def port_open(ip, port):
    try:
        with socket.create_connection((ip, port), timeout=0.6):
            return True
    except OSError:
        return False


def http_probe(ip, port):
    schemes = ["https", "http"] if port in TLS_FIRST else ["http", "https"]
    for sch in schemes:
        url = f"{sch}://{ip}:{port}/"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "GX6-WatchTower/1.0"})
            with urllib.request.urlopen(req, context=CTX, timeout=3) as r:
                body, final, code = r.read(65536), r.geturl(), r.status
        except urllib.error.HTTPError as e:
            body, final, code = (e.read(65536) if e.fp else b""), url, e.code
        except Exception:
            continue
        m = re.search(rb"<title[^>]*>\s*([^<]{1,80})", body, re.I)
        title = m.group(1).decode("utf-8", "replace").strip() if m else ""
        title = re.sub(r"\s+", " ", title)
        if final.startswith(("http://", "https://")) and f"//{ip}" not in final:
            final = url        # redirected off-box (e.g. to a domain) - keep the direct link
        return {"port": port, "scheme": sch, "url": final, "title": title, "code": code,
                "name": KNOWN.get(port) or title or f":{port}"}
    return None


def probe_best(ip, port):
    s = http_probe(ip, port)
    if s and s["code"] >= 400:
        base = s["url"].split("/", 3)
        alt = http_probe_path(f"{base[0]}//{base[2]}/admin/")
        if alt and alt["code"] < 400:
            s.update(url=alt["url"], code=alt["code"], title=alt["title"] or s["title"])
            if s["name"] == f":{port}" or s["name"].startswith(("403", "404")):
                s["name"] = s["title"] or s["name"]
    if not s or s["code"] in (400, 404, 405) or s["code"] >= 500:
        return None
    if re.match(r"^(4\d\d|5\d\d)\b", s["name"]):
        s["name"] = f":{port}"
    return s


def http_probe_path(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "GX6-WatchTower/1.0"})
        with urllib.request.urlopen(req, context=CTX, timeout=3) as r:
            body, final, code = r.read(65536), r.geturl(), r.status
    except urllib.error.HTTPError as e:
        return {"url": url, "code": e.code, "title": ""}
    except Exception:
        return None
    m = re.search(rb"<title[^>]*>\s*([^<]{1,80})", body, re.I)
    return {"url": final, "code": code, "title": m.group(1).decode("utf-8", "replace").strip() if m else ""}


def scan_services(ip, extra):
    ports = sorted(set(WEB_PORTS) | set(extra))
    with ThreadPoolExecutor(max_workers=32) as ex:
        open_ports = [p for p, ok in zip(ports, ex.map(lambda p: port_open(ip, p), ports)) if ok]
        found = [s for s in ex.map(lambda p: probe_best(ip, p), open_ports) if s]
    out, seen = [], set()
    for s in found:              # same app on several ports (http+https) -> keep the first
        if s["name"] in seen and not s["name"].startswith(":"):
            continue
        seen.add(s["name"])
        out.append(s)
    return out


def pick_main(services, hint_ports, gname=""):
    for p in hint_ports:
        for s in services:
            if s["port"] == p:
                return s["url"]
    words = [w for w in re.split(r"[^a-z0-9]+", gname.lower()) if len(w) > 3]
    for s in services:
        if any(w in s["name"].lower().replace(" ", "") for w in words):
            return s["url"]
    for s in services:
        if s["name"] == "Portainer":
            return s["url"]
    for p in (443, 80):
        for s in services:
            if s["port"] == p:
                return s["url"]
    return services[0]["url"] if services else None


def services_loop():
    time.sleep(15)
    while True:
        with LOCK:
            todo = [(g["key"], g["primary_ip"], g.get("desc_ports", []), g["name"]) for g in SNAP.get("guests", [])
                    if g.get("status") == "running" and g.get("primary_ip")]
        for key, ip, hint, gname in todo:
            c = svc_cache.get(key)
            # Do not re-probe a known guest more than once every 10 minutes;
            # a new guest, or a guest with a new IP, is scanned at once.
            if c and c["ip"] == ip and time.time() - c["t"] < 600:
                continue
            try:
                found = scan_services(ip, hint)
                now = time.time()
                changed = False
                for s in found:
                    dkey = f"{key}|{s['port']}"
                    prev = DISCOVERED.get(dkey)
                    if prev is None:
                        DISCOVERED[dkey] = {"guest": gname, "guest_key": key, "name": s["name"],
                                            "port": s["port"], "url": s["url"], "scheme": s["scheme"],
                                            "first_seen": now, "last_seen": now}
                        changed = True
                        log.info("New service discovered: %s on %s (:%s)", s["name"], gname, s["port"])
                    else:
                        prev["last_seen"] = now
                        prev["url"] = s["url"]
                        prev["name"] = s["name"]
                    s["discovered"] = True
                    s["first_seen"] = DISCOVERED[dkey]["first_seen"]
                if changed:
                    save_discovered()
                svc_cache[key] = {"ip": ip, "t": now, "services": found, "url": pick_main(found, hint, gname)}
            except Exception as e:
                log.warning("service scan %s failed: %s", ip, e)
        time.sleep(30)


# ---------------------------------------------------------------- home assistant
HA_CFG = CFG.get("homeassistant", {})
HA = {"configured": bool(HA_CFG.get("token")), "online": None, "ts": 0}
HA_CAMS = set()
HA_REG = {"platform": {}, "ts": 0}
CAM_CACHE, CAM_LOCK = {}, threading.Lock()
STREAM_CACHE = {}
HA_CALL_OK = {"light": {"toggle", "turn_on", "turn_off"}, "switch": {"toggle", "turn_on", "turn_off"},
              "fan": {"toggle", "turn_on", "turn_off"}, "cover": {"open_cover", "close_cover", "stop_cover", "toggle"},
              "vacuum": {"start", "pause", "stop", "return_to_base", "locate"}, "button": {"press"},
              "script": {"turn_on"}, "scene": {"turn_on"}}
QUIET_DOMAINS = ("button", "event", "scene", "script", "automation", "tts", "stt", "conversation",
                 "notify", "todo", "zone", "sun", "input_button", "image", "update", "device_tracker")
PRINTER_KEYS = {  # ha-bambulab entity suffixes -> field
    "print_progress": "progress", "print_status": "status", "stage": "stage", "current_stage": "stage",
    "current_layer": "layer", "total_layer_count": "layers", "remaining_time": "remaining",
    "start_time": "start", "end_time": "end", "task_name": "task", "gcode_filename": "file",
    "subtask_name": "subtask", "nozzle_temperature": "nozzle", "target_nozzle_temperature": "nozzle_target",
    "bed_temperature": "bed", "target_bed_temperature": "bed_target", "chamber_temperature": "chamber",
    "print_weight": "weight", "print_length": "length", "speed_profile": "speed", "active_tray": "tray",
    "printable_objects": "objects", "skipped_objects": "skipped", "print_type": "print_type",
    "hms_errors": "hms", "online": "online", "cover_image": "cover", "camera": "camera", "p1p_camera": "camera"}


def ha_req(path, raw=False, timeout=8):
    req = urllib.request.Request(HA_CFG["url"].rstrip("/") + path,
                                 headers={"Authorization": f"Bearer {HA_CFG['token']}"})
    with urllib.request.urlopen(req, context=CTX, timeout=timeout) as r:
        return (r.read(), r.headers.get("Content-Type", "image/jpeg")) if raw else json.loads(r.read())


def ha_collect():
    cfg = ha_req("/api/config")
    states = ha_req("/api/states")
    by_id = {s["entity_id"]: s for s in states}
    name = lambda s: s.get("attributes", {}).get("friendly_name") or s["entity_id"]
    unavailable = [{"id": s["entity_id"], "name": name(s)} for s in states
                   if s["state"] in ("unavailable",) and not s["entity_id"].startswith(QUIET_DOMAINS)]
    names = sorted({u["name"] for u in unavailable}, key=len)
    devices_off = []
    for n in names:
        if not any(n.lower().startswith(d.lower() + " ") or n.lower() == d.lower() for d in devices_off):
            devices_off.append(n)
    updates = [{"id": s["entity_id"], "name": s["attributes"].get("title") or name(s),
                "from": s["attributes"].get("installed_version"), "to": s["attributes"].get("latest_version")}
               for s in states if s["entity_id"].startswith("update.") and s["state"] == "on"]
    cams = [{"id": s["entity_id"], "name": name(s), "state": s["state"]} for s in states
            if s["entity_id"].startswith("camera.") and s["state"] != "unavailable"]
    HA_CAMS.clear()
    HA_CAMS.update(c["id"] for c in cams)
    HA_CAMS.update(s["entity_id"] for s in states if s["entity_id"].startswith("image."))
    # printers: any entity ending in _print_progress marks a printer prefix
    printers = []
    for pid in [e for e in by_id if e.startswith("sensor.") and e.endswith("_print_progress")]:
        prefix = pid[len("sensor."):-len("_print_progress")]
        pr = {"prefix": prefix, "name": name(by_id[pid]).replace(" Print progress", "").replace(" print progress", "")}
        for eid, st in by_id.items():
            obj = eid.split(".", 1)[1]
            if not obj.startswith(prefix + "_"):
                continue
            suffix = obj[len(prefix) + 1:]
            field = PRINTER_KEYS.get(suffix)
            if not field:
                continue
            if eid.startswith(("camera.", "image.")):
                pr[field] = eid
                HA_CAMS.add(eid)
            else:
                v = st["state"]
                pr[field] = v
                if field in ("nozzle", "bed", "chamber", "weight", "length"):
                    pr[field + "_unit"] = st["attributes"].get("unit_of_measurement", "")
                if field == "remaining":
                    pr["remaining_unit"] = st["attributes"].get("unit_of_measurement", "")
        trays = [{"name": name(st), "color": st["attributes"].get("color"), "type": st["attributes"].get("type") or st["state"],
                  "remain": st["attributes"].get("remain"), "active": st["attributes"].get("active")}
                 for eid, st in by_id.items() if eid.startswith("sensor.") and "_tray_" in eid and prefix.split("_")[0] in eid]
        pr["trays"] = trays[:8]
        printers.append(pr)
    people = [{"name": name(s), "state": s["state"], "picture": s["attributes"].get("entity_picture")}
              for s in states if s["entity_id"].startswith("person.")]
    # controls shown on the tablet home screen
    reg = HA_REG.get("platform", {})
    def ctl(s):
        a = s["attributes"]
        return {"id": s["entity_id"], "name": name(s), "state": s["state"], "icon": a.get("icon"),
                "brightness": a.get("brightness"), "battery": a.get("battery_level"), "device_class": a.get("device_class")}
    controls = [ctl(s) for s in states if (
        (s["entity_id"].startswith("light.") and not s["entity_id"].endswith("_dnd")) or
        (s["entity_id"].startswith("switch.") and s["entity_id"].endswith("_outlet")) or
        s["entity_id"].startswith(("fan.", "cover.", "vacuum.")))]
    for c in controls:   # attach power reading to plugs
        if c["id"].endswith("_outlet"):
            pw = by_id.get(c["id"].replace("switch.", "sensor.").replace("_outlet", "_power"))
            c["power"] = pw["state"] if pw else None
        if c["id"].startswith("vacuum."):
            base = c["id"].split(".", 1)[1]
            for suf, k in (("_battery", "battery"), ("_status", "status")):
                e = by_id.get(f"sensor.{base}{suf}")
                if e:
                    c[k] = e["state"]
    cam_ctl = {}
    for c in cams:
        base = c["id"].split(".", 1)[1].replace("_live_view", "")
        cam_ctl[c["id"]] = {
            "switches": [ctl(by_id[e]) for e in (f"switch.{base}", f"switch.{base}_led", f"switch.{base}_motion_detection",
                         f"switch.{base}_person_detection", f"switch.{base}_detect", f"switch.{base}_recordings") if e in by_id],
            "ptz": [d for d in ("tilt_up", "pan_left", "pan_right", "tilt_down") if f"button.{base}_{d}" in by_id],
            "counts": {o: by_id[f"sensor.{base}_{o}_count"]["state"] for o in ("person", "car", "dog", "cat", "bird")
                       if f"sensor.{base}_{o}_count" in by_id},
            "person_now": (by_id.get(f"binary_sensor.{base}_person_occupancy") or {}).get("state"),
            "motion_now": (by_id.get(f"binary_sensor.{base}_motion") or {}).get("state"),
            "last_person": f"image.{base}_person" if f"image.{base}_person" in by_id else None}
    w = next((s for s in states if s["entity_id"].startswith("weather.")), None)
    weather = {"state": w["state"], "temp": w["attributes"].get("temperature"), "unit": w["attributes"].get("temperature_unit"),
               "humidity": w["attributes"].get("humidity"), "wind": w["attributes"].get("wind_speed")} if w else None
    syno = [{"id": s["entity_id"], "name": name(s), "state": s["state"], "unit": s["attributes"].get("unit_of_measurement"),
             "device_class": s["attributes"].get("device_class")}
            for s in states if reg.get(s["entity_id"]) == "synology_dsm"]
    scripts = [{"id": s["entity_id"], "name": name(s)} for s in states if s["entity_id"].startswith("script.gx6_")]
    domains = defaultdict(int)
    for s in states:
        domains[s["entity_id"].split(".")[0]] += 1
    return {"configured": True, "online": True, "ts": time.time(), "url": HA_CFG.get("public_url", HA_CFG["url"]),
            "version": cfg.get("version"), "location": cfg.get("location_name"), "entities": len(states),
            "lights_on": sum(1 for s in states if s["entity_id"].startswith("light.") and s["state"] == "on"),
            "switches_on": sum(1 for s in states if s["entity_id"].startswith("switch.") and s["state"] == "on"),
            "unavailable": unavailable, "offline_devices": devices_off, "updates": updates, "cameras": cams, "printers": printers,
            "people": people, "domains": dict(domains), "controls": controls, "camera_controls": cam_ctl,
            "weather": weather, "synology": syno, "scripts": scripts}


# ---------------------------------------------------------------- HA websocket + auto-add
import base64 as _b64
import hashlib as _hl


class HAWS:
    """Minimal stdlib WebSocket client for the HA API (text frames only)."""
    def __init__(self):
        u = urllib.parse.urlparse(HA_CFG["url"])
        self.sock = socket.create_connection((u.hostname, u.port or 80), timeout=15)
        key = _b64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET /api/websocket HTTP/1.1\r\nHost: {u.hostname}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.sock.recv(4096)
        self.rest = buf.split(b"\r\n\r\n", 1)[1]
        self.n = 0
        self.recv()
        self.send({"type": "auth", "access_token": HA_CFG["token"]})
        if self.recv().get("type") != "auth_ok":
            raise RuntimeError("HA websocket auth failed")

    def _read(self, n):
        while len(self.rest) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("closed")
            self.rest += chunk
        out, self.rest = self.rest[:n], self.rest[n:]
        return out

    def send(self, obj):
        self._frame(0x1, json.dumps(obj).encode())

    def _frame(self, opcode, data):
        hdr = bytearray([0x80 | opcode])
        ln = len(data)
        if ln < 126:
            hdr.append(0x80 | ln)
        elif ln < 65536:
            hdr += bytes([0x80 | 126]) + ln.to_bytes(2, "big")
        else:
            hdr += bytes([0x80 | 127]) + ln.to_bytes(8, "big")
        mask = os.urandom(4)
        self.sock.sendall(bytes(hdr) + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def recv(self):
        msg = b""
        while True:
            b1, b2 = self._read(2)
            ln = b2 & 0x7F
            if ln == 126:
                ln = int.from_bytes(self._read(2), "big")
            elif ln == 127:
                ln = int.from_bytes(self._read(8), "big")
            payload = self._read(ln)
            op = b1 & 0x0F
            if op == 0x8:
                raise ConnectionError("closed")
            if op == 0x9:          # ping -> pong
                self._frame(0xA, payload)
                continue
            if op in (0x1, 0x0):
                msg += payload
                if b1 & 0x80:
                    return json.loads(msg)

    def call(self, obj):
        self.n += 1
        self.send(dict(obj, id=self.n))
        while True:
            r = self.recv()
            if r.get("id") == self.n and r.get("type") == "result":
                return r

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


AUTOADD = CFG.get("ha_autoadd", True)
DISCOVERY_SOURCES = {"zeroconf", "ssdp", "dhcp", "homekit", "hassio", "bluetooth", "usb", "mqtt",
                     "integration_discovery", "discovery"}
AUTOADD_DENY = set(CFG.get("ha_autoadd_deny", []))
HA_PENDING = []          # discoveries that need the user (login etc.)


def ha_post(path, data):
    req = urllib.request.Request(HA_CFG["url"].rstrip("/") + path, data=json.dumps(data).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {HA_CFG['token']}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, context=CTX, timeout=30) as r:
        return json.loads(r.read() or b"null")


def ha_notify(title, message):
    try:
        services = ha_req("/api/services")
        targets = [svc for d in services if d["domain"] == "notify" for svc in d["services"] if svc.startswith("mobile_app_")]
        for t in targets:
            ha_post(f"/api/services/notify/{t}", {"title": title, "message": message,
                                                  "data": {"url": "/config/integrations/dashboard", "group": "gx6-watchtower"}})
        ha_post("/api/services/persistent_notification/create",
                {"title": title, "message": message, "notification_id": "gx6_" + re.sub(r"\W+", "_", title.lower())[:40]})
    except Exception as e:
        log.warning("notify failed: %s", e)


def ha_autoadd():
    ws = HAWS()
    try:
        flows = ws.call({"type": "config_entries/flow/progress"}).get("result", [])
    finally:
        ws.close()
    pending, seen = [], set(P.setdefault("ha_flows_notified", []))
    for f in flows:
        src, handler, fid = f.get("context", {}).get("source"), f.get("handler"), f.get("flow_id")
        if src not in DISCOVERY_SOURCES:
            continue
        try:
            step = ha_req(f"/api/config/config_entries/flow/{fid}")
        except Exception:
            continue
        fields = step.get("data_schema") or []
        ph = step.get("description_placeholders") or {}
        label = ph.get("name") or ph.get("addon") or f.get("context", {}).get("title_placeholders", {}).get("name") or handler
        host = ph.get("host") or f.get("context", {}).get("title_placeholders", {}).get("host", "")
        required = [x.get("name") for x in fields if x.get("required") or x.get("name") in ("username", "password", "pin", "access_code", "code", "api_key")]
        if AUTOADD and step.get("type") == "form" and not required and handler not in AUTOADD_DENY:
            try:
                res = ha_post(f"/api/config/config_entries/flow/{fid}", {})
                if res.get("type") == "create_entry":
                    event("fix", f"Auto-added to Home Assistant: {res.get('title') or label}",
                          f"{handler} via {src}{(' - ' + host) if host else ''}", "ha", kind="discover")
                    ha_notify("New device added", f"GX6 Watch Tower added {res.get('title') or label} ({handler}) to Home Assistant.")
                elif res.get("type") == "abort":
                    log.info("auto-add %s aborted: %s", handler, res.get("reason"))
                continue
            except Exception as e:
                log.warning("auto-add %s failed: %s", handler, e)
        pending.append({"handler": handler, "name": label, "host": host, "needs": required or [x.get("name") for x in fields],
                        "source": src})
        if fid not in seen:
            seen.add(fid)
            event("warn", f"New device needs you: {label}", f"{handler}{(' at ' + host) if host else ''} wants {', '.join(required) or 'input'} - add it in HA > Settings > Devices", "ha", kind="discover")
            ha_notify("New device found", f"{label} ({handler}{', ' + host if host else ''}) needs a login to add. Open Settings > Devices & services in Home Assistant.")
    P["ha_flows_notified"] = sorted(seen)[-200:]
    HA_PENDING[:] = pending


def lan_new_devices():
    """Tell the user about devices that appear on the LAN for the first time."""
    seen = P.setdefault("lan_seen", {})
    first = not P.get("lan_seen_init")
    for d in lan["devices"]:
        mac = d.get("mac")
        if not mac or mac in seen:
            continue
        seen[mac] = {"ip": d["ip"], "name": d.get("name", ""), "t": time.time()}
        if not first:
            nm = d.get("name") or mac
            event("info", f"New device on network: {nm}", f"{d['ip']} - {mac}", "lan", kind="discover")
            if HA_CFG.get("token"):
                ha_notify("New device on your network", f"{nm} joined at {d['ip']} (MAC {mac}).")
    if lan["devices"]:
        P["lan_seen_init"] = True


def ha_loop():
    was_online = None
    while True:
        if HA_CFG.get("token"):
            try:
                if time.time() - HA_REG["ts"] > 300:
                    try:
                        w = HAWS()
                        try:
                            reg = w.call({"type": "config/entity_registry/list"}).get("result", [])
                        finally:
                            w.close()
                        HA_REG.update(platform={r["entity_id"]: r.get("platform") for r in reg}, ts=time.time())
                    except Exception as e:
                        log.warning("entity registry: %s", e)
                data = ha_collect()
                try:
                    if time.time() - HA.get("_aa", 0) > 30:
                        ha_autoadd()
                        data["_aa"] = time.time()
                    else:
                        data["_aa"] = HA.get("_aa", 0)
                except Exception as e:
                    log.warning("auto-add check failed: %s", e)
                data["pending"] = list(HA_PENDING)
                HA.clear()
                HA.update(data)
                if was_online is False:
                    event("ok", "Home Assistant back online", "", "ha", kind="resolve")
                was_online = True
            except Exception as e:
                HA.update(online=False, error=str(e)[:120], ts=time.time())
                if was_online is not False:
                    event("crit", "Home Assistant unreachable", str(e)[:120], "ha")
                was_online = False
        time.sleep(CFG.get("ha_interval", 10))


# ---------------------------------------------------------------- collection
def get_cfg(api, g):
    key, now = g["key"], time.time()
    c = cfg_cache.get(key)
    if c and now - c[0] < 120:
        return c[1]
    try:
        cfg = api.get(f"/nodes/{g['node']}/{g['type']}/{g['vmid']}/config")
    except Exception:
        cfg = c[1] if c else {}
    cfg_cache[key] = (now, cfg)
    return cfg


def get_ips(api, g, cfg):
    key, now = g["key"], time.time()
    c = ip_cache.get(key)
    if c and now - c[0] < 45 and c[3] == g["status"]:
        return c[1], c[2], c[4]
    ips, src, agent_ok = [], None, None
    if g["status"] == "running":
        try:
            if g["type"] == "lxc":
                for i in api.get(f"/nodes/{g['node']}/lxc/{g['vmid']}/interfaces") or []:
                    if i.get("name") == "lo":
                        continue
                    for a in i.get("ip-addresses", []) or []:
                        ips.append(a.get("ip-address"))
                    for k in ("inet",):
                        if i.get(k):
                            ips += [x.split("/")[0] for x in str(i[k]).split(",")]
                src = "lxc"
            elif agent_enabled(cfg):
                data = api.get(f"/nodes/{g['node']}/qemu/{g['vmid']}/agent/network-get-interfaces",
                               timeout=5)
                for i in (data or {}).get("result", []):
                    if i.get("name") == "lo":
                        continue
                    for a in i.get("ip-addresses", []):
                        ips.append(a.get("ip-address"))
                src, agent_ok = "agent", True
        except Exception:
            if g["type"] == "qemu" and agent_enabled(cfg):
                agent_ok = False
    v4 = []
    for ip in ips:
        if ip and "." in ip and not ip.startswith("127.") and ip not in v4:
            v4.append(ip)
    if not v4:
        for mac in mac_list(cfg):
            if mac in neigh:
                v4.append(neigh[mac])
                src = "arp"
    if not v4:
        src = None
    v4.sort(key=lambda ip: (not in_subnet(ip), ip.startswith("172.")))
    ip_cache[key] = (now, v4, src, g["status"], agent_ok)
    return v4, src, agent_ok


def node_status(api, node):
    c = node_status_cache.get(node)
    if c and time.time() - c[0] < 30:
        return c[1]
    try:
        s = api.get(f"/nodes/{node}/status")
    except Exception:
        s = c[1] if c else {}
    node_status_cache[node] = (time.time(), s)
    return s


def last_power_task(api, node, vmid):
    try:
        tasks = api.get(f"/nodes/{node}/tasks?vmid={vmid}&limit=15&source=all") or []
    except Exception:
        return None
    for t in sorted(tasks, key=lambda t: t.get("starttime", 0), reverse=True):
        if re.match(r"^(qm|vz)(start|stop|shutdown|reboot|reset|destroy)$", t.get("type", "")):
            return t
    return None


def collect_endpoint(api):
    res = api.get("/cluster/resources")
    try:
        cname = next((x.get("name") for x in api.get("/cluster/status") if x.get("type") == "cluster"), None)
    except Exception:
        cname = None
    return res, cname


# ---------------------------------------------------------------- backups (change-driven, off-box)
BK_TARGET = CFG.get("backup_storage", "Synology-Data")
BK_MAX_AGE = CFG.get("backup_max_age_days", 30) * 86400
BK_PREFIX_MAX_WAIT = CFG.get("backup_before_fix_max_wait_min", 10) * 60
BK_KEEP = CFG.get("backup_keep_last", 5)
BK = {"list": {}, "ts": 0, "running": None, "queue": [], "error": None}
NODE_API = {}
FIX_AFTER = {}     # key -> {"action", "reason", "deadline", "api", "g"}
P.setdefault("bk", {})
P.setdefault("bk_fail", {})


def bk_scan():
    out = defaultdict(list)
    seen = set()
    for node, api in list(NODE_API.items()):
        try:
            stores = api.get(f"/nodes/{node}/storage?content=backup&enabled=1") or []
        except Exception:
            continue
        for st in stores:
            if not st.get("active"):
                continue
            try:
                items = api.get(f"/nodes/{node}/storage/{st['storage']}/content?content=backup") or []
            except Exception:
                continue
            for it in items:
                if it["volid"] in seen or not it.get("vmid"):
                    continue
                seen.add(it["volid"])
                out[f"{node}/{it['vmid']}"].append({"volid": it["volid"], "t": it.get("ctime", 0), "size": it.get("size", 0),
                                                    "storage": st["storage"], "notes": it.get("notes", ""),
                                                    "offbox": st["storage"] == BK_TARGET})
    for k in out:
        out[k].sort(key=lambda b: b["t"], reverse=True)
    BK["list"], BK["ts"] = dict(out), time.time()


def bk_enqueue(key, reason, front=False):
    if (BK["running"] or {}).get("key") == key or any(q["key"] == key for q in BK["queue"]):
        return False
    item = {"key": key, "reason": reason, "t": time.time()}
    BK["queue"].insert(0, item) if front else BK["queue"].append(item)
    return True


def bk_guest_info(g):
    lst = BK["list"].get(g["key"], [])
    last = lst[0] if lst else None
    off = next((b for b in lst if b["offbox"]), None)
    running = (BK["running"] or {}).get("key") == g["key"]
    queued = next((q for q in BK["queue"] if q["key"] == g["key"]), None)
    age = (time.time() - off["t"]) if off else None
    state = "running" if running else "queued" if queued else "none" if not off else "stale" if age > BK_MAX_AGE else "ok"
    return {"last": last["t"] if last else None, "where": last["storage"] if last else None,
            "size": last["size"] if last else 0, "offbox_last": off["t"] if off else None,
            "count": len(lst), "state": state, "reason": (queued or BK["running"] or {}).get("reason") if (queued or running) else None}


def bk_policy():
    """Back up only what needs it: no off-box copy, copy too old, or config changed since the last one."""
    with LOCK:
        guests = list(SNAP.get("guests", []))
        stores = {s["key"]: s for s in SNAP.get("storage", [])}
    now = time.time()
    for g in guests:
        key = g["key"]
        if g.get("mode") == "ignore" or g["node"] not in NODE_API:
            continue
        if (stores.get(f"{g['node']}/{BK_TARGET}") or {}).get("status") != "available":
            continue
        if now - P["bk_fail"].get(key, 0) < 3600:
            continue
        api = NODE_API[g["node"]]
        cfg = get_cfg(api, g)
        if cfg.get("lock"):
            continue
        digest = cfg.get("digest")
        off = next((b for b in BK["list"].get(key, []) if b["offbox"]), None)
        st = P["bk"].get(key)
        if off is None:
            bk_enqueue(key, "no off-box backup yet")
        elif now - off["t"] > BK_MAX_AGE:
            bk_enqueue(key, f"last backup {int((now - off['t']) / 86400)} days old")
        elif st is None:
            P["bk"][key] = {"digest": digest, "t": off["t"]}
        elif digest and st.get("digest") != digest:
            bk_enqueue(key, "configuration changed")


def bk_start(item):
    key = item["key"]
    node, vmid = key.split("/")
    api = NODE_API.get(node)
    with LOCK:
        g = next((x for x in SNAP.get("guests", []) if x["key"] == key), None)
    if not api or not g:
        return
    try:   # never overlap with a backup already running on the node (e.g. one that survived a Watch Tower restart)
        active = [t for t in (api.get(f"/nodes/{node}/tasks?typefilter=vzdump&source=active") or []) if not t.get("endtime")]
        if active:
            BK["queue"].insert(0, item)
            return
    except Exception:
        pass
    if item["reason"] != "manual backup (Back up now)":   # skip if a backup landed while this item waited
        bk_scan()
        off = next((b for b in BK["list"].get(key, []) if b["offbox"]), None)
        if off and off["t"] >= item["t"] - 60:
            P["bk"][key] = {"digest": (get_cfg(api, g) or {}).get("digest"), "t": off["t"]}
            return
    try:
        upid = api.post(f"/nodes/{node}/vzdump", {
            "vmid": vmid, "storage": BK_TARGET, "mode": "snapshot", "compress": "zstd",
            "notes-template": "{{guestname}} - GX6 Watch Tower: " + item["reason"]}, timeout=30)
        # retention (keep-last) is set on the storage itself, so Watch Tower needs no delete rights
        BK["running"] = {"key": key, "name": g["name"], "upid": upid, "node": node, "start": time.time(),
                         "reason": item["reason"]}
        event("info", f"Backup started: {g['name']}", f"{item['reason']} -> {BK_TARGET}", key, kind="backup")
    except Exception as e:
        P["bk_fail"][key] = time.time()
        event("crit", f"Backup could not start: {g['name']}", str(e)[:140], key, kind="backup")


def bk_check_running():
    r = BK["running"]
    api = NODE_API.get(r["node"])
    try:
        st = api.get(f"/nodes/{r['node']}/tasks/{urllib.parse.quote(r['upid'], safe='')}/status")
    except Exception:
        return
    if st.get("status") != "stopped":
        return
    key, dur = r["key"], int(time.time() - r["start"])
    ok = str(st.get("exitstatus", "")).startswith(("OK", "WARNINGS"))
    BK["running"] = None
    if ok:
        cfg_cache.pop(key, None)
        with LOCK:
            g = next((x for x in SNAP.get("guests", []) if x["key"] == key), None)
        cfg = get_cfg(api, g) if g else {}
        P["bk"][key] = {"digest": cfg.get("digest"), "t": time.time()}
        P["bk_fail"].pop(key, None)
        bk_scan()
        size = (BK["list"].get(key) or [{}])[0].get("size", 0)
        event("ok", f"Backup done: {r['name']}", f"{size/1e9:.1f} GB to {BK_TARGET} in {dur//60}m{dur%60:02d}s", key, kind="backup")
    else:
        P["bk_fail"][key] = time.time()
        event("crit", f"Backup failed: {r['name']}", str(st.get("exitstatus"))[:140], key, kind="backup")
    fa = FIX_AFTER.pop(key, None)
    if fa:
        do_fix(fa["api"], fa["g"], fa["action"], fa["reason"] + (" (backed up first)" if ok else " (backup failed - fixing anyway)"))


def bk_loop():
    time.sleep(25)
    last_scan = last_policy = 0
    while True:
        try:
            if time.time() - last_scan > 300:
                bk_scan()
                last_scan = time.time()
            if time.time() - last_policy > 60 and BK["ts"]:
                bk_policy()
                last_policy = time.time()
            # pre-fix backups that waited too long: fix now, don't keep a guest down
            for key, fa in list(FIX_AFTER.items()):
                if (BK["running"] or {}).get("key") != key and time.time() > fa["deadline"]:
                    FIX_AFTER.pop(key, None)
                    BK["queue"] = [q for q in BK["queue"] if q["key"] != key]
                    do_fix(fa["api"], fa["g"], fa["action"], fa["reason"] + " (backup queue busy - fixed without waiting)")
            if BK["running"]:
                bk_check_running()
            elif BK["queue"]:
                bk_start(BK["queue"].pop(0))
            BK["error"] = None
        except Exception as e:
            BK["error"] = str(e)[:120]
            log.warning("backup loop: %s", e)
        time.sleep(15)


# ---------------------------------------------------------------- live frames (one shared ffmpeg per camera, on demand)
GRAB = {}   # eid -> {"proc", "file", "last_req", "started"}
GRAB_LOCK = threading.Lock()


def _stream_url(eid):
    w = HAWS()
    try:
        r = w.call({"type": "camera/stream", "entity_id": eid, "format": "hls"})
    finally:
        w.close()
    url = (r.get("result") or {}).get("url")
    if not url:
        raise RuntimeError("no stream")
    return HA_CFG["url"].rstrip("/") + url


def grab_frame(eid):
    """Return a fresh JPEG for a camera, or None. Starts/keeps a keyframe-only ffmpeg reader of HA's HLS stream."""
    now = time.time()
    fn = f"/dev/shm/wt-{re.sub(r'[^a-z0-9_.]', '_', eid)}.jpg"
    with GRAB_LOCK:
        g = GRAB.get(eid)
        if g:
            g["last_req"] = now
        alive = g and g["proc"].poll() is None
        if not alive and (not g or now - g.get("started", 0) > 8):
            try:
                url = _stream_url(eid)
                proc = subprocess.Popen(["ffmpeg", "-nostdin", "-loglevel", "error", "-skip_frame", "nokey",
                                         "-live_start_index", "-1", "-i", url, "-an", "-vf", "scale=1280:-2", "-fps_mode", "vfr", "-q:v", "6",
                                         "-update", "1", "-y", fn], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                GRAB[eid] = {"proc": proc, "file": fn, "last_req": now, "started": now}
            except Exception as e:
                log.warning("frame grabber %s: %s", eid, e)
    try:
        if now - os.path.getmtime(fn) < 15:
            with open(fn, "rb") as f:
                return f.read()
    except OSError:
        pass
    return None


def grab_reaper():
    while True:
        time.sleep(15)
        with GRAB_LOCK:
            for eid, g in list(GRAB.items()):
                if time.time() - g["last_req"] > 45:
                    if g["proc"].poll() is None:
                        g["proc"].terminate()
                    GRAB.pop(eid, None)


# ---------------------------------------------------------------- WebRTC signaling relay (browser <-> HA go2rtc)
RTC = {}          # sid -> {"ws", "last", "eid", "events": [], "thread"}
RTC_LOCK = threading.Lock()


def _rtc_reader(sid):
    sess = RTC.get(sid)
    while sess and not sess.get("closed"):
        try:
            msg = sess["ws"].recv()
            ev = msg.get("event")
            if ev:
                sess["events"].append(ev)
        except Exception:
            break
    rtc_close(sid)


def rtc_close(sid):
    with RTC_LOCK:
        sess = RTC.pop(sid, None)
    if sess:
        sess["closed"] = True
        sess["ws"].close()


def rtc_offer(eid, sdp):
    """Send the browser's SDP offer to HA and return {sid, answer, candidates}. Keeps the HA websocket open
    for the life of the session (closing it would end the stream)."""
    ws = HAWS()
    ws.n += 1
    sub_id = ws.n
    ws.send({"id": sub_id, "type": "camera/webrtc/offer", "entity_id": eid, "offer": sdp})
    answer, cands, session_id, deadline = None, [], None, time.time() + 12
    while time.time() < deadline:
        ws.sock.settimeout(max(0.05, deadline - time.time()))
        try:
            msg = ws.recv()
        except (socket.timeout, TimeoutError):
            break               # nothing more within the window - use what we have
        if msg.get("id") != sub_id:
            continue
        if msg.get("type") == "result" and not msg.get("success"):
            ws.close()
            raise RuntimeError((msg.get("error") or {}).get("message", "offer rejected"))
        ev = msg.get("event") or {}
        if ev.get("type") == "session":
            session_id = ev.get("session_id")
        elif ev.get("type") == "answer":
            answer = ev.get("answer")
            deadline = min(deadline, time.time() + 0.4)   # collect trailing candidates briefly (rest arrive via /poll)
        elif ev.get("type") == "candidate":
            cands.append(ev.get("candidate"))
        elif ev.get("type") == "error":
            ws.close()
            raise RuntimeError(ev.get("message", "webrtc error"))
        if answer and time.time() >= deadline:
            break
    if not answer:
        ws.close()
        raise RuntimeError("no answer from Home Assistant")
    ws.sock.settimeout(None)
    sid = os.urandom(8).hex()
    with RTC_LOCK:
        RTC[sid] = {"ws": ws, "last": time.time(), "eid": eid, "events": [], "session_id": session_id, "sub": sub_id}
    threading.Thread(target=_rtc_reader, args=(sid,), daemon=True).start()
    return {"sid": sid, "answer": answer, "candidates": cands}


def rtc_candidate(sid, cand):
    sess = RTC.get(sid)
    if not sess or not sess.get("session_id"):
        return False
    sess["ws"].n += 1
    sess["ws"].send({"id": sess["ws"].n, "type": "camera/webrtc/candidate", "entity_id": sess["eid"],
                     "session_id": sess["session_id"], "candidate": cand})
    return True


def rtc_reaper():
    while True:
        time.sleep(10)
        for sid, sess in list(RTC.items()):
            if time.time() - sess["last"] > 35:      # browser stopped sending keep-alives
                rtc_close(sid)


# ---------------------------------------------------------------- media stack (via GX6 agent in CT 100) + PIN for VPN changes
import hashlib as _hashlib
MA = CFG.get("media_agent") or {}
MEDIA = {"ok": None, "ts": 0}
PIN_FAILS = []


def agent(method, path, body=None, timeout=15):
    req = urllib.request.Request(MA["url"].rstrip("/") + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"X-GX6-Token": MA["token"], "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def media_loop():
    was_ok, was_vpn = None, None
    while True:
        if MA.get("url"):
            try:
                code, d = agent("GET", "/status")
                if code != 200:
                    raise RuntimeError(d.get("error", code))
                d["ok"], d["host"] = True, urllib.parse.urlparse(MA["url"]).hostname
                MEDIA.clear(); MEDIA.update(d)
                v = d.get("vpn") or {}
                conn = bool(v.get("connected"))
                if was_vpn is not None and conn != was_vpn:
                    event("ok" if conn else "crit", "VPN " + ("connected" if conn else "DOWN"),
                          f"{v.get('provider')} {v.get('countries') or ''} - exit {(v.get('exit') or {}).get('ip', '-')}", "media")
                bad = [c["name"] for c in d.get("containers", []) if c.get("via_vpn") and c.get("egress") in ("offline", "leak", "other")]
                key = ",".join(sorted(bad))
                if key and key != MEDIA_FLAG.get("bad"):
                    event("crit", "Media apps lost the VPN", ", ".join(bad) + " - tap Fix all connections on the Media tab", "media")
                MEDIA_FLAG["bad"] = key
                # --- auto-fix: Gluetun first, then apps, 2 bad polls, max once/hour ---
                if (not conn) or bad:
                    MEDIA_AUTO["bad_streak"] = MEDIA_AUTO.get("bad_streak", 0) + 1
                else:
                    MEDIA_AUTO["bad_streak"] = 0
                # Guard: right after the media agent restarts it reports no
                # containers / empty VPN yet - that is "still collecting",
                # not a real outage. Never auto-fix on empty data.
                if AUTOFIX and d.get("containers") and MEDIA_AUTO["bad_streak"] >= 2 and time.time() - MEDIA_AUTO.get("last_fix", 0) >= 3600:
                    MEDIA_AUTO["last_fix"] = time.time()
                    MEDIA_AUTO["bad_streak"] = 0
                    try:
                        fcode, fd = agent("POST", "/fix-all", {}, timeout=20)
                        if fcode in (200, 202):
                            event("fix", "Auto-fix: Fix all connections started",
                                  "Gluetun first, then media apps - VPN down or apps offline", "media", kind="fix")
                        elif fcode == 409:
                            event("info", "Auto-fix: fix already in progress", "", "media")
                        else:
                            event("crit", "Auto-fix: Fix all connections failed to start", str(fd)[:120], "media")
                    except Exception as e:
                        event("crit", "Auto-fix: Fix all connections failed to start", str(e)[:120], "media")
                was_vpn, was_ok = conn, True
            except Exception as e:
                if was_ok is not False:
                    event("warn", "Media agent unreachable", str(e)[:120], "media")
                MEDIA.update(ok=False, error=str(e)[:150], ts=time.time())
                was_ok = False
        time.sleep(10)


MEDIA_FLAG = {}
# Auto-fix for media: 2 consecutive bad polls, at most once per hour.
# The media agent's /fix-all does the work - Gluetun first, then apps.
MEDIA_AUTO = {"bad_streak": 0, "last_fix": 0}


def pin_set():
    return bool(P.get("pin") or ENV_PIN)


def pin_hash(pin, salt):
    return _hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 200000).hex()


def pin_ok(pin):
    now = time.time()
    PIN_FAILS[:] = [t for t in PIN_FAILS if now - t < 300]
    if len(PIN_FAILS) >= 5:
        return None                      # locked for a few minutes
    p = P.get("pin") or ENV_PIN
    if not p:
        return True   # no PIN set: LAN/Tailscale-only actions allowed (set a PIN to lock them)
    if pin and hmac_eq(pin_hash(str(pin), p["salt"]), p["hash"]):
        return True
    PIN_FAILS.append(now)
    return False


def hmac_eq(a, b):
    import hmac as _h
    return _h.compare_digest(a, b)


# ---------------------------------------------------------------- rules
def slope_per_hour(samples, min_n=30, min_r2=0.0):
    """Least-squares slope (units/hour). Returns None unless there is enough history
    and the trend is steady (r^2 >= min_r2) - one-off jumps are not trends."""
    if len(samples) < min_n:
        return None
    t0 = samples[0][0]
    xs = [(t - t0) / 3600 for t, _ in samples]
    ys = [v for _, v in samples]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    den = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if den == 0 or syy == 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    r2 = sxy * sxy / (den * syy)
    return sxy / den if r2 >= min_r2 else None


def fix_allowed(key):
    now = time.time()
    lst = [t for t in P["fixes"].get(key, []) if now - t < 3600]
    P["fixes"][key] = lst
    return len(lst) < MAX_FIX


def do_fix(api, g, action, reason):
    key = g["key"]
    P["fixes"].setdefault(key, []).append(time.time())
    P["fix_total"] = P.get("fix_total", 0) + 1
    path = f"/nodes/{g['node']}/{g['type']}/{g['vmid']}/status/{action}"
    try:
        api.post(path)
        event("fix", f"Auto-fix: {action} {g['name']}", reason, key, kind="fix")
    except Exception as e:
        event("crit", f"Auto-fix failed: {action} {g['name']}", f"{reason} - {e}", key, kind="fix")
    ip_cache.pop(key, None)
    unreach_since.pop(key, None)


def evaluate_guest(api, g, cfg, network_outage):
    key, now, issues, fixes = g["key"], time.time(), [], []
    tags = set(filter(None, re.split(r"[;,\s]+", g.get("tags", "") or "")))
    onboot = str(cfg.get("onboot", "0")) == "1"
    should_run = onboot or TAG_KEEP in tags
    mode = "ignore" if TAG_IGNORE in tags else "self" if key == SELF_KEY else \
        "monitor" if (TAG_NOFIX in tags or not AUTOFIX) else "auto"
    g.update(onboot=onboot, mode=mode, tagset=sorted(tags))
    if mode == "ignore":
        return issues
    lock = cfg.get("lock") or g.get("lock")
    g["lock"] = lock

    if g["status"] == "running":
        seen_running.add(key)
        # CPU sustained
        if g["cpu_pct"] >= TH["cpu"]:
            cpu_high_since.setdefault(key, now)
            if now - cpu_high_since[key] >= CPU_SUSTAIN_SEC:
                issues.append(("warn", "cpu", f"CPU at {g['cpu_pct']*100:.0f}% for {int((now-cpu_high_since[key])/60)} min"))
        else:
            cpu_high_since.pop(key, None)
        mem_trust = g["type"] == "lxc" or g.get("agent_ok") is True
        if mem_trust and g["maxmem"] and g["mem"] / g["maxmem"] >= TH["mem"]:
            issues.append(("warn", "mem", f"Memory at {g['mem']/g['maxmem']*100:.0f}%"))
        if g["type"] == "lxc" and g["maxdisk"] and g["disk"] / g["maxdisk"] >= TH["disk"]:
            issues.append(("warn", "disk", f"Root disk {g['disk']/g['maxdisk']*100:.0f}% full"))
        # memory trend (leak prediction)
        sl = slope_per_hour(list(hist_mem[key]), min_n=540, min_r2=0.8) if g["uptime"] > 7200 else None
        if mem_trust and sl and sl > 0.03 and g["maxmem"]:
            cur = g["mem"] / g["maxmem"]
            eta = (0.98 - cur) / sl
            if 0 < eta < 12 and cur > 0.5:
                issues.append(("info", "memtrend", f"Memory climbing {sl*100:.0f}%/h - full in ~{eta:.1f} h"))
        # agent
        if g.get("agent_cfg") and g.get("agent_ok") is False and g["uptime"] > 300:
            issues.append(("info", "agent", "QEMU guest agent enabled but not answering"))
        # reachability / hang detection
        ip = g.get("primary_ip")
        if ip and g.get("reachable"):
            ever_reachable.add(key)
            unreach_since.pop(key, None)
        elif ip and g.get("reachable") is False and key in ever_reachable and g["uptime"] > 180:
            unreach_since.setdefault(key, now)
            dur = now - unreach_since[key]
            agent_alive = g.get("agent_ok") is True
            sev = "crit" if dur >= HANG_SEC and not agent_alive else "warn"
            issues.append((sev, "unreachable", f"No ping reply from {ip} for {int(dur/60)} min"
                           + (" (agent still alive)" if agent_alive else "")))
            if (sev == "crit" and mode == "auto" and not network_outage and not lock
                    and g["uptime"] > HANG_SEC):
                action = "reboot" if g["type"] == "lxc" else "reset"
                if fix_allowed(key):
                    fixes.append((action, f"Unresponsive for {int(dur/60)} min, no ping"
                                  + ("" if g["type"] == "lxc" else " and no guest agent")))
                else:
                    issues.append(("crit", "fixlimit", f"Auto-fix paused: {MAX_FIX} attempts in the last hour"))
        else:
            unreach_since.pop(key, None)
    elif g["status"] == "stopped":
        cpu_high_since.pop(key, None)
        unreach_since.pop(key, None)
        if should_run and not lock:
            if key in seen_running:
                t = last_power_task(api, g["node"], g["vmid"])
                user = (t or {}).get("user", "")
                intentional = t and re.search(r"(stop|shutdown|destroy)$", t["type"]) and \
                    not user.startswith(api.user)
                if intentional:
                    seen_running.discard(key)
                    event("info", f"{g['name']} stopped by {user}", "Respecting manual stop - will not restart", key)
                else:
                    issues.append(("crit", "down", "Stopped unexpectedly (autostart guest)"))
                    if mode == "auto":
                        if fix_allowed(key):
                            fixes.append(("start", "Autostart guest went down without a manual stop"))
                        else:
                            issues.append(("crit", "fixlimit", f"Auto-fix paused: {MAX_FIX} attempts in the last hour"))
            else:
                issues.append(("warn", "dormant", "Autostart is on but it hasn't run since Watch Tower started watching"))

    if lock:
        lock_since.setdefault(key, now)
        dur = now - lock_since[key]
        if dur >= LOCK_STALE_SEC:
            issues.append(("warn", "lock", f"Locked ({lock}) for {int(dur/60)} min - may be stale"))
    else:
        lock_since.pop(key, None)

    for action, reason in fixes:
        info = bk_guest_info(g)
        recent = info["last"] and time.time() - info["last"] < 86400
        if action == "start" and not recent and key not in FIX_AFTER:
            FIX_AFTER[key] = {"action": action, "reason": reason, "deadline": time.time() + BK_PREFIX_MAX_WAIT, "api": api, "g": dict(g)}
            bk_enqueue(key, "safety copy before auto-start", front=True)
            event("info", f"Backing up {g['name']} before restarting it", reason, key, kind="backup")
        elif key not in FIX_AFTER:
            do_fix(api, g, action, reason)
    return issues


def track_issues(key, name, issues):
    now_codes = {code: (sev, msg) for sev, code, msg in issues}
    prev = active_issues[key]
    for code, (sev, msg) in now_codes.items():
        if code not in prev and code not in ("dormant",) and not first_cycle:
            event(sev, f"{name}: {msg}", "", key)
    for code, (sev, msg) in prev.items():
        if code not in now_codes and code not in ("dormant", "fixlimit") and not first_cycle:
            event("ok", f"{name}: recovered", msg, key, kind="resolve")
    active_issues[key] = now_codes


def score(issues, g):
    if g["status"] != "running" and not any(s in ("crit", "warn") for s, _, _ in issues):
        return None
    s = 100
    for sev, _, _ in issues:
        s -= {"crit": 45, "warn": 15, "info": 4}.get(sev, 0)
    return max(0, s)


# ---------------------------------------------------------------- main cycle
def cycle():
    global first_cycle
    now = time.time()
    nodes, guests, storage, clusters = [], [], [], []
    results = list(POOL.map(lambda a: (a, *safe(collect_endpoint, a)), APIS))
    node_api = {}
    for api, ok, data in results:
        if not ok:
            nodes.append({"name": api.n.get("label", api.n["host"]), "host": api.n["host"], "online": False,
                          "issues": [("crit", "api", f"API unreachable: {data}")]})
            continue
        res, cname = data
        if cname:
            clusters.append(cname)
        own_nodes = {r["node"] for r in res if r["type"] == "node"}
        online_nodes = {r["node"] for r in res if r["type"] == "node" and r.get("status") == "online"}
        for r in res:
            # ignore stale configs of nodes this endpoint doesn't own (e.g. leftovers of an old cluster)
            if r["type"] != "node" and r.get("node") not in own_nodes:
                continue
            if r["type"] in ("qemu", "lxc") and r.get("node") not in online_nodes:
                continue
            if r["type"] != "node" and any(x["node"] == r["node"] and x.get("vmid") == r.get("vmid")
                                           and x.get("type") == r["type"] for x in guests):
                continue
            r["_api"] = api
            if r["type"] == "node":
                node_api[r["node"]] = api
                if r.get("status") == "online":
                    NODE_API[r["node"]] = api
                st = node_status(api, r["node"]) if r.get("status") == "online" else {}
                cpu, mem = r.get("cpu", 0), (r.get("mem", 0) / r["maxmem"]) if r.get("maxmem") else 0
                hist_node[r["node"]].append(round(cpu, 3))
                rootfs = st.get("rootfs", {})
                n = {"name": r["node"], "host": api.n["host"], "online": r.get("status") == "online",
                     "cpu": cpu, "maxcpu": r.get("maxcpu"), "mem": r.get("mem", 0), "maxmem": r.get("maxmem", 0),
                     "uptime": r.get("uptime", 0), "load": st.get("loadavg"), "pve": st.get("pveversion", ""),
                     "kernel": (st.get("current-kernel") or {}).get("release", st.get("kversion", "")),
                     "model": (st.get("cpuinfo") or {}).get("model", ""),
                     "rootfs": rootfs.get("used", 0) / rootfs["total"] if rootfs.get("total") else None,
                     "cluster": cname, "url": f"https://{api.n['host']}:8006/", "cpu_hist": list(hist_node[r["node"]]), "issues": []}
                if not n["online"]:
                    n["issues"].append(("crit", "offline", "Node offline"))
                if cpu >= TH["cpu"]:
                    n["issues"].append(("warn", "cpu", f"Host CPU {cpu*100:.0f}%"))
                if mem >= TH["mem"]:
                    n["issues"].append(("warn", "mem", f"Host memory {mem*100:.0f}%"))
                nodes.append(n)
            elif r["type"] == "storage":
                total, used = r.get("maxdisk", 0), r.get("disk", 0)
                pct = used / total if total else None
                skey = f"{r['node']}/{r['storage']}"
                if pct is not None and now - last_store_sample.get(skey, 0) >= 60:
                    hist_store[skey].append((now, pct))
                    last_store_sample[skey] = now
                sl = slope_per_hour(list(hist_store[skey]), min_n=360, min_r2=0.85)
                eta = ((0.98 - pct) / sl / 24) if (sl and sl > 0 and pct is not None) else None
                s = {"key": skey, "node": r["node"], "name": r["storage"], "type": r.get("plugintype"),
                     "status": r.get("status"), "used": used, "total": total, "pct": pct,
                     "shared": bool(r.get("shared")), "eta_days": eta if eta and eta < 30 else None, "issues": []}
                if r.get("status") != "available":
                    s["issues"].append(("crit", "inactive", f"Storage {r['storage']} on {r['node']} is not available"))
                elif pct is not None and pct >= TH["storage"]:
                    s["issues"].append(("warn", "full", f"Storage {r['storage']} {pct*100:.0f}% full"))
                elif s["eta_days"] is not None and s["eta_days"] < 7:
                    s["issues"].append(("warn", "filling", f"Storage {r['storage']} full in ~{s['eta_days']:.1f} days"))
                storage.append(s)
            elif r["type"] in ("qemu", "lxc") and not r.get("template"):
                guests.append(r)

    # per-guest enrichment in parallel
    def enrich(r):
        api = r["_api"]
        g = {"key": f"{r['node']}/{r['vmid']}", "node": r["node"], "vmid": r["vmid"],
             "name": r.get("name") or f"{r['type']}-{r['vmid']}", "type": r["type"], "status": r.get("status"),
             "cpu_pct": r.get("cpu", 0) or 0, "cores": r.get("maxcpu", 0), "mem": r.get("mem", 0) or 0,
             "maxmem": r.get("maxmem", 0) or 0, "disk": r.get("disk", 0) or 0, "maxdisk": r.get("maxdisk", 0) or 0,
             "netin": r.get("netin", 0) or 0, "netout": r.get("netout", 0) or 0, "uptime": r.get("uptime", 0) or 0,
             "tags": r.get("tags", ""), "lock": r.get("lock"), "hastate": r.get("hastate")}
        cfg = get_cfg(api, g)
        ips, src, agent_ok = get_ips(api, g, cfg)
        g.update(ips=ips, ip_source=src, primary_ip=ips[0] if ips else None, agent_cfg=agent_enabled(cfg),
                 agent_ok=agent_ok, ostype=cfg.get("ostype", ""), macs=mac_list(cfg),
                 desc_ports=[int(x) for x in re.findall(r"\d{2,5}", (re.search(r"Ports?:\s*([\d,\s]+)",
                             urllib.parse.unquote(str(cfg.get("description", "")))) or [None, ""])[1])
                             if 0 < int(x) < 65536])
        return g, api, cfg

    enriched = list(POOL.map(enrich, guests))
    pings = ping_many([g["primary_ip"] for g, _, _ in enriched if g["status"] == "running" and g["primary_ip"]])
    running_with_ip = [g for g, _, _ in enriched if g["status"] == "running" and g["primary_ip"]]
    down = [g for g in running_with_ip if pings.get(g["primary_ip"]) is None]
    network_outage = len(running_with_ip) >= 3 and len(down) / len(running_with_ip) > 0.5

    out_guests, all_issues = [], []
    current = set()
    for g, api, cfg in enriched:
        key = g["key"]
        current.add(key)
        if key not in known_guests:
            known_guests.add(key)
            if not first_cycle and P.get("known_init"):
                event("info", f"New {('VM' if g['type']=='qemu' else 'container')} discovered: {g['name']}",
                      f"{g['node']} - ID {g['vmid']}", key, kind="discover")
        g["backup"] = bk_guest_info(g)
        if g["status"] == "running" and g["primary_ip"]:
            rtt = pings.get(g["primary_ip"])
            g["reachable"], g["rtt"] = rtt is not None, rtt
        else:
            g["reachable"], g["rtt"] = None, None
        hist_cpu[key].append(round(g["cpu_pct"], 3) if g["status"] == "running" else 0)
        if g["maxmem"] and g["status"] == "running":
            hist_mem[key].append((now, g["mem"] / g["maxmem"]))
        pn = prev_net.get(key)
        if pn and g["status"] == "running" and now > pn[0]:
            dt = now - pn[0]
            g["rx"], g["tx"] = max(0, (g["netin"] - pn[1]) / dt), max(0, (g["netout"] - pn[2]) / dt)
        else:
            g["rx"] = g["tx"] = 0
        prev_net[key] = (now, g["netin"], g["netout"])
        issues = evaluate_guest(api, g, cfg, network_outage)
        if network_outage and g["status"] == "running":
            issues.append(("warn", "netwide", "Network-wide ping loss - hang fixes suspended"))
        track_issues(key, g["name"], issues)
        g["issues"] = [{"sev": s, "code": c, "msg": m} for s, c, m in issues]
        g["health"] = score(issues, g)
        g["cpu_hist"] = list(hist_cpu[key])
        all_issues += [(s, g["name"], m) for s, c, m in issues if c != "dormant"]
        out_guests.append(g)
    for key in list(known_guests - current):
        if P.get("known_init") and not first_cycle and any(n.get("online") for n in nodes):
            event("info", "Guest removed", key, key, kind="discover")
        known_guests.discard(key)
        seen_running.discard(key)
    P["known_init"] = True

    for n in nodes:
        track_issues("node/" + n["name"], n["name"], n["issues"])
        all_issues += [(s, n["name"], m) for s, c, m in n["issues"]]
        n["issues"] = [{"sev": s, "code": c, "msg": m} for s, c, m in n["issues"]]
    for s in storage:
        track_issues("store/" + s["key"], s["name"], s["issues"])
        all_issues += [(sv, s["name"], m) for sv, c, m in s["issues"]]
        s["issues"] = [{"sev": sv, "code": c, "msg": m} for sv, c, m in s["issues"]]

    known_macs = {m for g in out_guests for m in g["macs"]}
    guest_ips = {ip for g in out_guests for ip in g["ips"]}
    node_hosts = {n["host"] for n in nodes}
    devices = []
    for d in lan["devices"]:
        owner = next((g["name"] for g in out_guests if d["mac"] in g["macs"] or d["ip"] in g["ips"]), None)
        if not owner and d["ip"] in node_hosts:
            owner = next(n["name"] for n in nodes if n["host"] == d["ip"])
        devices.append({**d, "owner": owner,
                        "kind": "guest" if (d["mac"] in known_macs or d["ip"] in guest_ips) else
                        "node" if d["ip"] in node_hosts else "other"})

    insights = build_insights(nodes, out_guests, storage, devices, all_issues, network_outage)
    for g in out_guests:
        g.pop("macs", None)
        c = svc_cache.get(g["key"])
        if c and g["status"] == "running" and c["ip"] == g["primary_ip"]:
            g["services"], g["url"] = c["services"], c["url"]
            for _s in g["services"]:
                _s["added"] = f"{g['key']}|{_s['port']}" in ADDED
        else:
            g["services"], g["url"] = [], None
    snap = {
        "ts": now, "booting": False, "cluster": ", ".join(sorted(set(clusters))) or "Proxmox",
        "nodes": nodes, "storage": sorted(storage, key=lambda s: (s["node"], s["name"])),
        "guests": sorted(out_guests, key=lambda g: (g["node"], g["vmid"])),
        "events": P["events"][:60], "insights": insights,
        "lan": {"devices": devices, "ts": lan["ts"]},
        "discovered": sorted((dict(d, key=k, added=k in ADDED) for k, d in DISCOVERED.items()),
                             key=lambda d: (d.get("guest", ""), d.get("port", 0))),
        "added": sorted(ADDED),
        "discovery": {"ports": WEB_PORTS, "rescan_secs": 600, "count": len(DISCOVERED)},
        "ha": dict(HA),
        "media": dict(MEDIA, pin_set=pin_set()),
        "backups": {"target": BK_TARGET, "running": BK["running"], "queue": [
            {"key": q["key"], "reason": q["reason"]} for q in BK["queue"]], "scanned": BK["ts"], "error": BK["error"],
            "max_age_days": BK_MAX_AGE // 86400, "keep": BK_KEEP},
        "summary": {
            "guests": len(out_guests), "running": sum(g["status"] == "running" for g in out_guests),
            "vms": sum(g["type"] == "qemu" for g in out_guests), "cts": sum(g["type"] == "lxc" for g in out_guests),
            "crit": sum(s == "crit" for s, _, _ in all_issues), "warn": sum(s == "warn" for s, _, _ in all_issues),
            "fixes_24h": sum(1 for e in P["events"] if e["kind"] == "fix" and now - e["t"] < 86400),
            "fix_total": P.get("fix_total", 0),
            "nodes_online": sum(bool(n.get("online")) for n in nodes), "nodes": len(nodes),
            "lan": len(devices), "autofix": AUTOFIX, "interval": INTERVAL,
            "since": P["installed"],
        },
    }
    scores = [g["health"] for g in out_guests if g["health"] is not None]
    node_pen = sum(45 if i["sev"] == "crit" else 15 if i["sev"] == "warn" else 0
                   for x in nodes + storage for i in x["issues"])
    snap["summary"]["health"] = max(0, round((sum(scores) / len(scores) if scores else 100) - node_pen / 3))
    # health sparkline history: one sample a minute, last 2 h (120 samples)
    hist = P.setdefault("health_hist", [])
    if not hist or now - hist[-1][0] >= 60:
        hist.append([int(now), snap["summary"]["health"]])
        del hist[:-120]
    snap["health_hist"] = list(hist)
    snap["owner"] = dict(OWNER)
    snap["version"] = VERSION
    snap["version_date"] = VERSION_DATE
    snap["credit"] = CREDIT
    snap["setup_done"] = bool(SETUP.get("done"))
    snap["agents"] = dict(AGENTS)
    snap["summary_page"] = build_summary_page(snap)
    with LOCK:
        SNAP.clear()
        SNAP.update(snap)
    first_cycle = False
    save_state()


def fmt_dur(h):
    return f"{h*60:.0f} min" if h < 1 else f"{h:.1f} h" if h < 48 else f"{h/24:.1f} days"


def build_insights(nodes, guests, storage, devices, issues, outage):
    ins = []
    run = [g for g in guests if g["status"] == "running"]
    crit = [i for i in issues if i[0] == "crit"]
    warn = [i for i in issues if i[0] == "warn"]
    if outage:
        ins.append({"sev": "crit", "text": "Most guests stopped answering ping at the same moment - this looks like a network problem, not the guests. Hang auto-fixes are on hold."})
    if not crit and not warn:
        ins.append({"sev": "ok", "text": f"All clear. {len(run)} of {len(guests)} guests running across {sum(bool(n.get('online')) for n in nodes)} node(s), no anomalies detected."})
    else:
        ins.append({"sev": "crit" if crit else "warn",
                    "text": f"{len(crit)} critical and {len(warn)} warning signal(s). Most urgent: {(crit or warn)[0][1]} - {(crit or warn)[0][2]}."})
    dormant = [g["name"] for g in guests if any(i["code"] == "dormant" for i in g["issues"])]
    if dormant:
        ins.append({"sev": "warn", "text": f"{', '.join(dormant)} {'is' if len(dormant)==1 else 'are'} set to start at boot but {'has' if len(dormant)==1 else 'have'} been off since before Watch Tower started. Start {'it' if len(dormant)==1 else 'them'} once and Watch Tower will keep {'it' if len(dormant)==1 else 'them'} alive from then on."})
    noip = [g["name"] for g in run if not g["primary_ip"]]
    if noip:
        ins.append({"sev": "info", "text": f"No IP found yet for {', '.join(noip)} - install the QEMU guest agent or wait for the next network sweep."})
    arp = [g["name"] for g in run if g["ip_source"] == "arp"]
    if arp:
        ins.append({"sev": "info", "text": f"IPs for {', '.join(arp)} were worked out from the network's ARP table (no guest agent)."})
    if run:
        hot = max(run, key=lambda g: g["cpu_pct"])
        if hot["cpu_pct"] > 0.25:
            ins.append({"sev": "info", "text": f"Busiest guest: {hot['name']} at {hot['cpu_pct']*100:.0f}% CPU."})
        tight = [g for g in run if g["maxmem"] and g["mem"] / g["maxmem"] > 0.8 and (g["type"] == "lxc" or g.get("agent_ok"))]
        if tight:
            ins.append({"sev": "warn", "text": "Memory pressure on " + ", ".join(f"{g['name']} ({g['mem']/g['maxmem']*100:.0f}%)" for g in tight) + "."})
    for s in storage:
        if s["eta_days"] is not None and s["eta_days"] < 30:
            ins.append({"sev": "warn", "text": f"At the current rate {s['name']} on {s['node']} fills up in about {fmt_dur(s['eta_days']*24)}."})
    other = [d for d in devices if d["kind"] == "other"]
    ins.append({"sev": "info", "text": f"Network sweep: {len(devices)} devices alive on {SUBNET} - {sum(d['kind']=='guest' for d in devices)} guests, {sum(d['kind']=='node' for d in devices)} hosts, {len(other)} other devices."})
    return ins


def safe(fn, *a):
    try:
        return True, fn(*a)
    except Exception as e:
        return False, str(e)[:120]


def collector_loop():
    while True:
        t = time.time()
        try:
            cycle()
        except Exception as e:
            log.exception("cycle failed: %s", e)
        time.sleep(max(1, INTERVAL - (time.time() - t)))


# ---------------------------------------------------------------- http
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass   # viewer navigated away / a newer camera frame replaced this request

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/state":
            with LOCK:
                body = json.dumps(SNAP, default=str).encode()
            return self.send(200, body, "application/json")
        if path == "/api/agents":
            with LOCK:
                body = json.dumps({"agents": dict(AGENTS),
                                   "summary_page": SNAP.get("summary_page") or build_summary_page(SNAP)},
                                  default=str).encode()
            return self.send(200, body, "application/json")
        if path.startswith("/api/ha/img/"):
            eid = urllib.parse.unquote(path[len("/api/ha/img/"):])
            if eid not in HA_CAMS or not HA_CFG.get("token"):
                return self.send(404, b"unknown camera", "text/plain")
            kind = "camera_proxy" if eid.startswith("camera.") else "image_proxy"
            if kind == "camera_proxy" and "live=1" in self.path:   # only when the browser's live video has failed
                frame = grab_frame(eid)
                if frame:
                    return self.send(200, frame, "image/jpeg")
            with CAM_LOCK:
                c = CAM_CACHE.get(eid)
                if c and time.time() - c[0] < (0.9 if kind == "camera_proxy" else 20):
                    return self.send(200, c[1], c[2])
                try:
                    body, ctype = ha_req(f"/api/{kind}/{eid}", raw=True, timeout=6)
                    CAM_CACHE[eid] = (time.time(), body, ctype)
                    return self.send(200, body, ctype)
                except Exception as e:
                    if c:
                        return self.send(200, c[1], c[2])
                    return self.send(502, str(e)[:100].encode(), "text/plain")
        if path.startswith("/api/ha/stream/"):
            eid = urllib.parse.unquote(path[len("/api/ha/stream/"):])
            if not eid.startswith("camera.") or eid not in HA_CAMS:
                return self.send(404, b'{"error":"unknown camera"}', "application/json")
            fresh = self.path.endswith("?new=1")
            c = STREAM_CACHE.get(eid)
            if c and time.time() - c[0] < 45 and not fresh:
                return self.send(200, json.dumps({"url": c[1]}).encode(), "application/json")
            try:
                w = HAWS()
                try:
                    r = w.call({"type": "camera/stream", "entity_id": eid, "format": "hls"})
                finally:
                    w.close()
                url = (r.get("result") or {}).get("url")
                if not url:
                    raise RuntimeError((r.get("error") or {}).get("message", "no stream"))
                STREAM_CACHE[eid] = (time.time(), url)
                return self.send(200, json.dumps({"url": url}).encode(), "application/json")
            except Exception as e:
                return self.send(502, json.dumps({"error": str(e)[:150]}).encode(), "application/json")
        if path == "/healthz":
            return self.send(200, b"ok", "text/plain")
        if path == "/status":
            # Shareable read-only status page for Adhip Pandey (GeniusX6).
            # Plain text, no actions, no tokens. Served as /wt/status.
            with LOCK:
                s = dict(SNAP)
            sm = s.get("summary") or {}
            sp = s.get("summary_page") or {}
            vpn = ((s.get("media") or {}).get("vpn") or {})
            lines = ["GX6 Watch Tower — Adhip Pandey (GeniusX6)",
                     f"Health: {sm.get('health', '?')}%  ·  Up: {sp.get('up_count', '?')}  ·  Down: {sp.get('down_count', '?')}  ·  Fixed (24 h): {sm.get('fixes_24h', '?')}",
                     f"VPN: {'connected' if vpn.get('connected') else 'DOWN'} {((vpn.get('exit') or {}).get('city') or '')} via {vpn.get('provider', '') or 'NordVPN'}",
                     f"Guests: {sm.get('running', '?')}/{sm.get('guests', '?')} running  ·  Nodes: {sm.get('nodes_online', '?')}/{sm.get('nodes', '?')} online",
                     "Down now: " + ("; ".join(sp.get("down") or []) or "nothing — all clear"),
                     f"Updated: {time.strftime('%Y-%m-%d %H:%M:%S %Z', time.localtime(s.get('ts') or 0))}"]
            return self.send(200, "\n".join(lines).encode(), "text/plain")
        if path == "/api/snooze":
            with LOCK:
                body = json.dumps({"snoozed": [{"key": k, "until": v.get("until")} for k, v in SNOOZED.items() if v.get("until", 0) > time.time()]}, default=str).encode()
            return self.send(200, body, "application/json")
        if path.startswith("/api/proxmox/"):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            node = (q.get("node") or [""])[0]
            if path == "/api/proxmox/node":
                return self.send(200, json.dumps(proxmox_node(node), default=str).encode(), "application/json")
            if path == "/api/proxmox/guest":
                gtype = (q.get("type") or ["lxc"])[0]
                vmid = (q.get("vmid") or ["0"])[0]
                if gtype not in ("lxc", "qemu") or not vmid.isdigit():
                    return self.send(400, b'{"error":"bad guest"}', "application/json")
                return self.send(200, json.dumps(proxmox_guest(node, gtype, vmid), default=str).encode(), "application/json")
            return self.send(404, b'{"error":"not found"}', "application/json")
        if path == "/api/setup":
            with LOCK:
                st = setup_status()
            return self.send(200, json.dumps(st, default=str).encode(), "application/json")
        if path in ("/manifest.webmanifest", "/icon-180.png", "/icon-512.png"):
            fn = os.path.join(STATIC, path.lstrip("/"))
            if os.path.exists(fn):
                with open(fn, "rb") as f:
                    return self.send(200, f.read(), "application/manifest+json" if path.endswith("manifest") else
                                     "application/javascript" if path.endswith(".js") else "image/png")
        if path in ("/", "/index.html"):
            with open(os.path.join(STATIC, "index.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        self.send(404, b"not found", "text/plain")


def _post(self):
    n = int(self.headers.get("Content-Length") or 0)
    try:
        body = json.loads(self.rfile.read(n) or b"{}") if n else {}
    except Exception:
        return self.send(400, b'{"error":"bad json"}', "application/json")
    path = self.path.split("?")[0]
    if path.startswith("/api/proxmox/"):
        ok = pin_ok(body.pop("pin", ""))
        if ok is None:
            return self.send(429, b'{"error":"Too many wrong PINs - wait 5 minutes"}', "application/json")
        if not ok:
            return self.send(403, b'{"error":"Wrong PIN"}', "application/json")
        node = str(body.get("node", ""))
        api = _pve_for(node)
        if not api:
            return self.send(503, b'{"error":"Proxmox not configured"}', "application/json")
        try:
            if path == "/api/proxmox/shell":
                cmd = str(body.get("cmd", "")).strip()
                if not cmd or len(cmd) > 2000:
                    return self.send(400, b'{"error":"bad command"}', "application/json")
                event("info", f"Shell on {node}: {cmd[:80]}", "", "proxmox")
                return self.send(200, json.dumps(proxmox_shell(node, cmd)).encode(), "application/json")
            gtype, vmid = str(body.get("type", "")), str(body.get("vmid", ""))
            if gtype not in ("lxc", "qemu") or not vmid.isdigit():
                return self.send(400, b'{"error":"bad guest"}', "application/json")
            base = f"/nodes/{node}/{gtype}/{vmid}"
            if path == "/api/proxmox/guest/action":
                action = str(body.get("action", ""))
                if action not in ("start", "stop", "shutdown", "reboot", "suspend", "resume"):
                    return self.send(400, b'{"error":"bad action"}', "application/json")
                upid = api.post(base + f"/status/{action}", {})
                event("info", f"Guest {vmid} {action}", str(upid), "proxmox")
                return self.send(200, json.dumps({"ok": True, "upid": upid}).encode(), "application/json")
            if path == "/api/proxmox/snapshot":
                name = re.sub(r"[^A-Za-z0-9_-]", "", str(body.get("name", "")))[:40]
                if not name:
                    return self.send(400, b'{"error":"snapshot name required"}', "application/json")
                upid = api.post(base + "/snapshot", {"snapname": name})
                event("info", f"Snapshot {name} on guest {vmid}", str(upid), "proxmox")
                return self.send(200, json.dumps({"ok": True, "upid": upid}).encode(), "application/json")
            if path == "/api/proxmox/node/action":
                action = str(body.get("action", ""))
                if action not in ("reboot", "shutdown"):
                    return self.send(400, b'{"error":"bad action"}', "application/json")
                upid = api.post(f"/nodes/{node}/status", {"command": action})
                event("warn", f"Node {node} {action} requested from app", str(upid), "proxmox")
                return self.send(200, json.dumps({"ok": True, "upid": upid}).encode(), "application/json")
            return self.send(404, b'{"error":"not found"}', "application/json")
        except Exception as e:
            return self.send(502, json.dumps({"error": str(e)[:250]}).encode(), "application/json")
    if path == "/api/agents/report":
        # NOTE: do NOT call this variable `agent` — _post also uses the
        # module-level agent() function (media-agent client) further down,
        # and a local named `agent` would shadow it and crash media heal
        # with UnboundLocalError (found live 24 Nov 11:31, fixed same day).
        agent_name = str(body.get("agent", ""))
        if agent_name not in KNOWN_AGENTS:
            return self.send(400, b'{"error":"unknown agent"}', "application/json")
        rep = {"agent": agent_name, "ts": body.get("ts") or int(time.time()),
               "up": list(body.get("up") or []), "down": list(body.get("down") or []),
               "fixed": list(body.get("fixed") or []), "checks": body.get("checks") or {}}
        with LOCK:
            AGENTS[agent_name] = rep
            for f in rep["fixed"]:
                AGENT_FIXES.insert(0, f if isinstance(f, dict) else
                                   {"what": str(f), "when": rep["ts"], "how": ""})
            del AGENT_FIXES[50:]
            save_agents()
            SNAP["agents"] = dict(AGENTS)
            SNAP["summary_page"] = build_summary_page(SNAP)
            sp = SNAP["summary_page"]
        return self.send(200, json.dumps({"ok": True, "summary_page": sp},
                                         default=str).encode(), "application/json")
    if path == "/api/discovery/rescan":
        # Force the service scanner to re-probe every running guest on its
        # next pass (within ~30 s + scan time) instead of waiting out the
        # 10-minute cache. Clears the cache only; nothing is restarted.
        with LOCK:
            svc_cache.clear()
        return self.send(200, b'{"ok":true,"queued":true}', "application/json")
    if path == "/api/discovery/add":
        dkey = str(body.get("key", ""))
        want = bool(body.get("added", True))
        if dkey not in DISCOVERED:
            return self.send(404, b'{"error":"unknown service"}', "application/json")
        with LOCK:
            if want:
                ADDED.add(dkey)
            else:
                ADDED.discard(dkey)
            save_added()
            for _d in SNAP.get("discovered", []):
                if _d.get("key") == dkey:
                    _d["added"] = want
            for _g in SNAP.get("guests", []):
                for _s in _g.get("services") or []:
                    if f"{_g.get('key')}|{_s.get('port')}" == dkey:
                        _s["added"] = want
        return self.send(200, json.dumps({"ok": True, "key": dkey, "added": want}).encode(),
                         "application/json")
    if path == "/api/ha/call":
        eid, svc = str(body.get("entity_id", "")), str(body.get("service", ""))
        dom = eid.split(".", 1)[0]
        if svc not in HA_CALL_OK.get(dom, set()) or not HA_CFG.get("token"):
            return self.send(403, b'{"error":"not allowed"}', "application/json")
        data = {"entity_id": eid}
        if dom == "script":
            svc, data = eid.split(".", 1)[1], dict(body.get("data") or {})
        elif isinstance(body.get("data"), dict):
            data.update({k: v for k, v in body["data"].items() if k in ("brightness_pct",)})
        try:
            ha_post(f"/api/services/{dom}/{svc}", data)
            return self.send(200, b'{"ok":true}', "application/json")
        except Exception as e:
            return self.send(502, json.dumps({"error": str(e)[:200]}).encode(), "application/json")
    if path == "/api/ha/webrtc":
        eid, sdp = str(body.get("entity_id", "")), body.get("offer")
        if not eid.startswith("camera.") or eid not in HA_CAMS or not sdp:
            return self.send(400, b'{"error":"bad request"}', "application/json")
        try:
            return self.send(200, json.dumps(rtc_offer(eid, sdp)).encode(), "application/json")
        except Exception as e:
            return self.send(502, json.dumps({"error": str(e)[:200]}).encode(), "application/json")
    if path == "/api/ha/webrtc/candidate":
        ok = rtc_candidate(str(body.get("sid", "")), body.get("candidate"))
        return self.send(200 if ok else 404, json.dumps({"ok": ok}).encode(), "application/json")
    if path == "/api/ha/webrtc/poll":       # late (trickled) ICE candidates from HA
        sess = RTC.get(str(body.get("sid", "")))
        if not sess:
            return self.send(404, b'{"candidates":[]}', "application/json")
        sess["last"] = time.time()
        evs, sess["events"] = sess["events"], []
        return self.send(200, json.dumps({"candidates": [e["candidate"] for e in evs if e.get("type") == "candidate"]}).encode(),
                         "application/json")
    if path == "/api/ha/webrtc/keepalive":
        sess = RTC.get(str(body.get("sid", "")))
        if sess:
            sess["last"] = time.time()
        return self.send(200 if sess else 404, json.dumps({"ok": bool(sess)}).encode(), "application/json")
    if path == "/api/ha/webrtc/close":
        rtc_close(str(body.get("sid", "")))
        return self.send(200, b'{"ok":true}', "application/json")
    if path.startswith("/api/media/") or path.startswith("/api/pin/"):
        if path == "/api/pin/set":
            pin = str(body.get("pin", ""))
            if pin_set():
                return self.send(409, b'{"error":"PIN already set"}', "application/json")
            if not re.fullmatch(r"\d{4,8}", pin):
                return self.send(400, b'{"error":"PIN must be 4-8 digits"}', "application/json")
            salt = os.urandom(16).hex()
            P["pin"] = {"salt": salt, "hash": pin_hash(pin, salt)}
            save_state()
            event("info", "VPN change PIN created", "", "media")
            return self.send(200, b'{"ok":true}', "application/json")
        if not MA.get("url"):
            return self.send(503, b'{"error":"media agent not configured"}', "application/json")
        sub = path[len("/api/media"):]
        if sub in ("/profile", "/profile/delete", "/switch"):       # protected actions
            ok = pin_ok(body.pop("pin", ""))
            if ok is None:
                return self.send(429, b'{"error":"Too many wrong PINs - wait 5 minutes"}', "application/json")
            if not ok:
                return self.send(403, b'{"error":"Wrong PIN"}', "application/json")
        if sub not in ("/heal", "/fix-all", "/restart", "/profile", "/profile/delete", "/switch"):
            return self.send(404, b'{"error":"not found"}', "application/json")
        # /heal is the old name for the same Gluetun-first fix - both go to the agent's /fix-all.
        # The agent returns 202 immediately and runs the fix in the background, so a 20s timeout is enough.
        agent_sub = "/fix-all" if sub in ("/heal", "/fix-all") else sub
        code, d = agent("POST", agent_sub, body, timeout=20)
        if code < 300:
            what = {"/heal": "Fix all connections started - Gluetun first, then media apps",
                    "/fix-all": "Fix all connections started - Gluetun first, then media apps",
                    "/restart": f"Restarted {body.get('name')}",
                    "/profile": f"VPN profile saved: {body.get('name')}", "/profile/delete": "VPN profile deleted",
                    "/switch": "VPN switch started"}[sub]
            event("info" if sub not in ("/heal", "/fix-all") else "fix", what, "", "media",
                  kind="fix" if sub in ("/heal", "/fix-all") else "detect")
        return self.send(code, json.dumps(d).encode(), "application/json")
    if path == "/api/snooze":
        key = str(body.get("key", ""))
        hours = float(body.get("hours", 24) or 24)
        if not key or hours <= 0 or hours > 168:
            return self.send(400, b'{"error":"bad snooze"}', "application/json")
        with LOCK:
            SNOOZED[key] = {"until": time.time() + hours * 3600, "by": OWNER["nickname"]}
            save_snoozed()
            SNAP["summary_page"] = build_summary_page(SNAP)
            sp = SNAP["summary_page"]
        event("info", f"Snoozed: {key}", f"hidden from the down list for {hours:g} h", key, kind="detect")
        return self.send(200, json.dumps({"ok": True, "summary_page": sp}, default=str).encode(), "application/json")
    if path == "/api/snooze/clear":
        key = str(body.get("key", ""))
        with LOCK:
            SNOOZED.pop(key, None)
            save_snoozed()
            SNAP["summary_page"] = build_summary_page(SNAP)
            sp = SNAP["summary_page"]
        return self.send(200, json.dumps({"ok": True, "summary_page": sp}, default=str).encode(), "application/json")
    if path == "/api/setup/test":
        kind = str(body.get("kind", ""))
        url = str(body.get("url", "") or body.get("host", "")).strip()
        token = str(body.get("token", ""))
        token_id = str(body.get("token_id", ""))
        if kind not in ("homeassistant", "proxmox", "media") or not url:
            return self.send(400, b'{"error":"kind + url required"}', "application/json")
        ok, detail = test_integration(kind, url, token, token_id)
        return self.send(200 if ok else 502,
                         json.dumps({"ok": ok, "detail": detail}).encode(), "application/json")
    if path == "/api/setup/save":
        # Explicit permission: the guide asks "Save these tokens?" first.
        # Tokens go only to /etc/watchtower/config.env (0600), never to code.
        if body.get("confirm") is not True:
            return self.send(400, b'{"error":"confirm required - saving stores tokens on this host"}', "application/json")
        mapping = {"ha_url": "HA_URL", "ha_token": "HA_TOKEN",
                   "pve_host": "PVE_HOST", "pve_token_id": "PVE_TOKEN_ID",
                   "pve_token_secret": "PVE_TOKEN_SECRET",
                   "media_url": "MEDIA_AGENT_URL", "media_token": "MEDIA_AGENT_TOKEN"}
        vals = {}
        for field, key in mapping.items():
            v = str(body.get(field, "") or "").strip()
            if v:
                vals[key] = v
        if not vals:
            return self.send(400, b'{"error":"nothing to save"}', "application/json")
        try:
            save_config_env(vals)
            _apply_env_values(vals)
            rebuild_apis()
            globals()["HA_CFG"] = CFG.get("homeassistant") or {}
            globals()["MA"] = CFG.get("media_agent") or {}
        except Exception as e:
            return self.send(500, json.dumps({"error": f"save failed: {e}"[:150]}).encode(), "application/json")
        st = setup_status()
        return self.send(200, json.dumps({"ok": True, "saved": sorted(vals),
                                         "still_needs_token": st["still_needs_token"]}).encode(), "application/json")
    if path == "/api/setup/install-agents":
        # Each agent needs its own explicit yes: the guide confirm()s per
        # agent and only confirmed names reach this endpoint.
        if body.get("confirmed") is not True:
            return self.send(400, b'{"error":"confirmed required - each agent needs an explicit yes"}', "application/json")
        wanted = [str(a) for a in (body.get("agents") or []) if str(a) in KNOWN_AGENTS]
        if not wanted:
            return self.send(400, b'{"error":"no known agents requested"}', "application/json")
        out = []
        for name in sorted(set(wanted)):
            if name not in (SETUP.get("agents_requested") or []):
                SETUP.setdefault("agents_requested", []).append(name)
            if name not in (SETUP.get("agents_confirmed") or []):
                SETUP.setdefault("agents_confirmed", []).append(name)
            # LXC creation needs `pct` on the Proxmox host - the dashboard
            # cannot create LXCs itself, so hand back the exact host command.
            out.append({"agent": name,
                        "status": "installed" if name in AGENTS else "run-on-host",
                        "command": f"bash scripts/install-agents.sh --agent {name} --yes",
                        "note": "Run this as root on your Proxmox host; the agent reports back here when it is up."})
        save_setup()
        return self.send(200, json.dumps({"ok": True, "agents": out}).encode(), "application/json")
    if path == "/api/setup/complete":
        if body.get("confirm") is not True:
            return self.send(400, b'{"error":"confirm required"}', "application/json")
        SETUP["done"] = True
        SETUP["completed_at"] = int(time.time())
        save_setup()
        with LOCK:
            SNAP["setup_done"] = True
        st = setup_status()
        return self.send(200, json.dumps({"ok": True, "done": True,
                                         "still_needs_token": st["still_needs_token"],
                                         "agents": st["agents"]}).encode(), "application/json")
    if path == "/api/backup":
        key = str(body.get("key", ""))
        with LOCK:
            g = next((x for x in SNAP.get("guests", []) if x["key"] == key), None)
        if not g:
            return self.send(404, b'{"error":"unknown guest"}', "application/json")
        added = bk_enqueue(key, "manual backup (Back up now)", front=True)
        if added:
            event("info", f"Backup requested: {g['name']}", "from the dashboard", key, kind="backup")
        return self.send(200, json.dumps({"ok": True, "queued": added}).encode(), "application/json")
    self.send(404, b'{"error":"not found"}', "application/json")


H.do_POST = _post


def main():
    P["bk_fail"] = {}
    P["events"] = [e for e in P["events"] if not re.match(r"^(Auto-fix failed: start lxc-10[0-9]|lxc-10[0-9]: )", e.get("title", ""))]
    if not P["events"]:
        event("info", "GX6 Watch Tower online", f"Watching {len(APIS)} Proxmox endpoint(s)", kind="discover")
    threading.Thread(target=sweep_loop, daemon=True).start()
    threading.Thread(target=services_loop, daemon=True).start()
    threading.Thread(target=ha_loop, daemon=True).start()
    threading.Thread(target=bk_loop, daemon=True).start()
    threading.Thread(target=grab_reaper, daemon=True).start()
    threading.Thread(target=rtc_reaper, daemon=True).start()
    threading.Thread(target=media_loop, daemon=True).start()
    threading.Thread(target=collector_loop, daemon=True).start()
    log.info("dashboard on :%s", PORT)
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()


if __name__ == "__main__":
    main()
