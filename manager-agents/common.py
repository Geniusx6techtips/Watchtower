#!/usr/bin/env python3
# Created by GeniusX6 (Adhip Pandey). MIT licence — see LICENSE.
"""Shared helpers for the GX6 Sentinel manager agents (stdlib only).

Agents never reboot, upgrade, or delete anything. They only read
health, write a JSON report, and POST that report to GX6 Sentinel.
Auto-fix actions (VPN heal, one media-container restart) live in the
individual agents, bounded by the rules in README.md.
"""
import json
import os
import ssl
import time
import urllib.error
import urllib.request

CONFIG_PATH = os.environ.get("MANAGERS_CONFIG", "/etc/managers/config.env")
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE  # Proxmox uses a self-signed cert


def load_config():
    # No defaults that point at anyone's home network: set these in
    # /etc/managers/config.env (see config.env.example) or as env vars.
    cfg = {
        "WT_URL": "",
        "WT_PIN": "",
        "PVE_HOSTS": "",
        "PVE_TOKEN": "",
        "HA_URL": "",
        "HA_TOKEN": "",
        "MEDIA_DOCKER": "",
        "NODE_EXPORTER": "",
        "NODE_NAME": "primary-node",
        "SUBNET": "192.168.0.0/24",
        "PIHOLE_IP": "",
        "OPNSENSE_IP": "",
        "EXTRA_SERVICES": "",
        "INTERVAL": "60",
        "REPORT_DIR": "/var/lib/managers",
    }
    try:
        with open(CONFIG_PATH) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                cfg[k.strip()] = v.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    for k in cfg:
        if k in os.environ and os.environ[k]:
            cfg[k] = os.environ[k]
    return cfg


CFG = load_config()


def http_json(method, url, body=None, headers=None, timeout=5):
    """One HTTP JSON call. Returns (status, dict). 0 = unreachable."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
            raw = r.read()
            try:
                return r.status, json.loads(raw.decode() or "{}")
            except ValueError:
                return r.status, {"_raw": raw.decode(errors="replace")}
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
        except ValueError:
            return e.code, {"error": "HTTP %s" % e.code}
    except Exception as e:  # noqa: BLE001 - upstream down is a normal state
        return 0, {"error": str(e)}


def http_get_json(url, timeout=5, retries=1):
    """GET JSON, retrying once on a transient failure (2s pause)."""
    status, body = http_json("GET", url, timeout=timeout)
    if status == 0 and retries:
        time.sleep(2)
        status, body = http_json("GET", url, timeout=timeout)
    return status, body


def http_get_text(url, timeout=5, retries=1):
    """GET raw text (for Node Exporter /metrics). Returns (status, text)."""
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
            return r.status, r.read().decode(errors="replace")
    except Exception:  # noqa: BLE001
        if retries:
            time.sleep(2)
            try:
                with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
                    return r.status, r.read().decode(errors="replace")
            except Exception as e:  # noqa: BLE001
                return 0, str(e)
        return 0, ""


def write_report(name, report):
    """Write report atomically to $REPORT_DIR/<name>.json."""
    d = CFG["REPORT_DIR"]
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, name + ".json")
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(report, f, indent=2)
    os.replace(tmp, path)
    return path


def load_state(name, default):
    path = os.path.join(CFG["REPORT_DIR"], name)
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return default


def save_state(name, data):
    d = CFG["REPORT_DIR"]
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, name)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def append_fix(what, how):
    """Append a fix to the shared fixes log (kept to last 50)."""
    fixes = load_state("fixes.json", [])
    entry = {"what": what, "when": int(time.time()), "how": how}
    fixes.insert(0, entry)
    del fixes[50:]
    save_state("fixes.json", fixes)
    return entry


def load_fixes():
    return load_state("fixes.json", [])


def post_to_watchtower(report):
    """POST a report to GX6 Sentinel. Returns (status, body)."""
    url = CFG["WT_URL"].rstrip("/") + "/wt/api/agents/report"
    body = dict(report)
    if CFG.get("WT_PIN"):
        body["pin"] = CFG["WT_PIN"]
    status, resp = http_json("POST", url, body=body, timeout=8)
    if status == 0:  # retry once on a transient failure
        time.sleep(2)
        status, resp = http_json("POST", url, body=body, timeout=8)
    return status, resp


def wt_state():
    """GET GX6 Sentinel state (the agents' main source of truth)."""
    return http_get_json(CFG["WT_URL"].rstrip("/") + "/wt/api/state", timeout=8)


def iso(ts=None):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts or time.time()))
