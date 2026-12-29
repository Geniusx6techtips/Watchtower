#!/usr/bin/env python3
# Created by GeniusX6 (Adhip Pandey). MIT licence — see LICENSE.
"""GX6 media agent - runs inside media-stack (CT 100).

* Health of every Docker service, and for apps behind the VPN: is their traffic really leaving via the VPN?
* VPN profiles (provider + credentials) stored here only (0600), never returned over the API.
* Safe profile switch: recreate gluetun + apps, verify tunnel and every app's exit IP, roll back on failure.

Only answers GX6 Sentinel (source IP allow-list + shared token). Stdlib only.
"""
import hmac
import json
import os
import re
import subprocess
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CONF = json.load(open("/etc/gx6-agent/agent.json"))
TOKEN = CONF["token"]
ALLOW = set(CONF.get("allow_from", []))
STACK_DIR = CONF["stack_dir"]
COMPOSE = os.path.join(STACK_DIR, "docker-compose.yml")
PROJECT = CONF.get("project", "media-empire")
VPN_ENV = os.path.join(STACK_DIR, "vpn.env")
PROFILE_DIR = "/etc/gx6-vpn/profiles"
ACTIVE_FILE = "/etc/gx6-vpn/active"
VPN_CONTAINER = CONF.get("vpn_container", "gluetun")
PROVIDERS = ["nordvpn", "mullvad", "protonvpn", "surfshark", "expressvpn", "private internet access", "windscribe",
             "ivpn", "airvpn", "cyberghost", "ipvanish", "purevpn", "torguard", "vyprvpn", "privado", "fastestvpn"]

STATE = {"ts": 0, "containers": [], "vpn": {}, "home_ip": None, "home_ts": 0, "egress": {}, "egress_ts": 0, "job": None}
LOCK = threading.Lock()
os.makedirs(PROFILE_DIR, mode=0o700, exist_ok=True)


def sh(args, timeout=30):
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def ipinfo_via(container=None):
    cmd = "curl -s -m 8 https://ipinfo.io/json 2>/dev/null || wget -qO- -T 8 https://ipinfo.io/json 2>/dev/null"
    try:
        if container:
            rc, out, _ = sh(["docker", "exec", container, "sh", "-c", cmd], timeout=15)
        else:
            out = urllib.request.urlopen("https://ipinfo.io/json", timeout=8).read().decode()
        d = json.loads(out)
        return {"ip": d.get("ip"), "city": d.get("city"), "country": d.get("country"), "org": d.get("org")}
    except Exception:
        return None


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "profile"


def load_profiles():
    out = []
    for fn in sorted(os.listdir(PROFILE_DIR)):
        if fn.endswith(".json"):
            try:
                out.append(json.load(open(os.path.join(PROFILE_DIR, fn))))
            except Exception:
                pass
    return out


def public_profile(p):
    """Profile without any secret fields."""
    return {k: p.get(k) for k in ("id", "name", "provider", "type", "countries", "cities", "hostnames", "created")} | {
        "has_credentials": bool(p.get("password") or p.get("wg_private_key"))}


def active_id():
    try:
        return open(ACTIVE_FILE).read().strip()
    except OSError:
        return None


def env_for(p):
    clean = lambda v: re.sub(r"[\r\n]", "", str(v or "")).strip()
    lines = [f"VPN_SERVICE_PROVIDER={clean(p['provider'])}", f"VPN_TYPE={clean(p.get('type') or 'openvpn')}"]
    if (p.get("type") or "openvpn") == "wireguard":
        lines += [f"WIREGUARD_PRIVATE_KEY={clean(p.get('wg_private_key'))}"]
        if p.get("wg_addresses"):
            lines.append(f"WIREGUARD_ADDRESSES={clean(p['wg_addresses'])}")
        if p.get("wg_preshared"):
            lines.append(f"WIREGUARD_PRESHARED_KEY={clean(p['wg_preshared'])}")
    else:
        lines += [f"OPENVPN_USER={clean(p.get('user'))}", f"OPENVPN_PASSWORD={clean(p.get('password'))}"]
    for key, field in (("SERVER_COUNTRIES", "countries"), ("SERVER_CITIES", "cities"), ("SERVER_HOSTNAMES", "hostnames")):
        if p.get(field):
            lines.append(f"{key}={clean(p[field])}")
    return "\n".join(lines) + "\n"


def write_secret(path, text):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


# ---------------------------------------------------------------- health collection
def collect():
    rc, out, _ = sh(["docker", "ps", "-a", "--format", "{{.Names}}"])
    names = [n for n in out.splitlines() if n]
    vpn_id = None
    rc, vid, _ = sh(["docker", "inspect", VPN_CONTAINER, "--format", "{{.Id}}"])
    if rc == 0:
        vpn_id = vid
    conts = []
    if names:
        rc, out, _ = sh(["docker", "inspect"] + names, timeout=30)
        for c in json.loads(out or "[]"):
            nm = c["Name"].lstrip("/")
            netmode = c["HostConfig"].get("NetworkMode", "")
            ports = sorted({int(p.split("/")[0]) for p, b in (c.get("NetworkSettings", {}).get("Ports") or {}).items() if b})
            conts.append({
                "name": nm, "image": c["Config"]["Image"].split("/")[-1], "state": c["State"]["Status"],
                "health": (c["State"].get("Health") or {}).get("Status"), "started": c["State"].get("StartedAt"),
                "restarts": c.get("RestartCount", 0), "project": (c["Config"].get("Labels") or {}).get("com.docker.compose.project"),
                "via_vpn": bool(vpn_id) and netmode == f"container:{vpn_id}", "is_vpn": nm == VPN_CONTAINER, "ports": ports})
    vpn = {}
    vc = next((c for c in conts if c["is_vpn"]), None)
    if vc:
        rc, envs, _ = sh(["docker", "inspect", VPN_CONTAINER, "--format", "{{range .Config.Env}}{{println .}}{{end}}"])
        env = dict(l.split("=", 1) for l in envs.splitlines() if "=" in l)
        rc, tun, _ = sh(["docker", "exec", VPN_CONTAINER, "sh", "-c", "ip -br addr show tun0 2>/dev/null || ip -br addr show wg0 2>/dev/null"])
        vpn = {"provider": env.get("VPN_SERVICE_PROVIDER"), "type": env.get("VPN_TYPE", "openvpn"),
               "countries": env.get("SERVER_COUNTRIES"), "cities": env.get("SERVER_CITIES"),
               "tunnel_up": rc == 0 and bool(tun), "state": vc["state"], "health": vc["health"], "started": vc["started"]}
        info = ipinfo_via(VPN_CONTAINER) if vpn["tunnel_up"] else None
        vpn["exit"] = info
    now = time.time()
    if now - STATE["home_ts"] > 300 or not STATE["home_ip"]:
        h = ipinfo_via(None)
        if h:
            STATE["home_ip"], STATE["home_ts"] = h["ip"], now
    home = STATE["home_ip"]
    vpn["leak_free"] = bool(vpn.get("exit") and home and vpn["exit"]["ip"] != home)
    vpn["connected"] = bool(vpn.get("tunnel_up") and vpn["leak_free"])
    # per-app exit check (once a minute)
    if now - STATE["egress_ts"] > 55:
        eg = {}
        for c in conts:
            if c["via_vpn"] and c["state"] == "running":
                rc, ip, _ = sh(["docker", "exec", c["name"], "sh", "-c",
                                "curl -s -m 8 https://ipinfo.io/ip 2>/dev/null || wget -qO- -T 8 https://ipinfo.io/ip 2>/dev/null"], timeout=15)
                ip = ip.strip() if rc == 0 else ""
                vip = (vpn.get("exit") or {}).get("ip")
                eg[c["name"]] = "vpn" if ip and ip == vip else "leak" if ip and ip == home else "other" if ip else "offline"
        STATE["egress"], STATE["egress_ts"] = eg, now
    for c in conts:
        c["egress"] = STATE["egress"].get(c["name"])
    with LOCK:
        STATE["containers"], STATE["vpn"], STATE["ts"] = conts, vpn, now


def collector():
    while True:
        try:
            collect()
        except Exception as e:
            STATE["error"] = str(e)[:200]
        time.sleep(20)


# ---------------------------------------------------------------- actions
def vpn_dependents():
    return [c["name"] for c in STATE["containers"] if c["via_vpn"]]


# The six apps that share Gluetun's network. They only work if Gluetun is
# up and healthy FIRST - restarting them while Gluetun is down leaves them
# with no internet even though their web pages answer on the LAN.
VPN_APPS = ["qbittorrent", "bazarr", "radarr", "sonarr", "flaresolverr", "prowlarr"]


def internet_ok(container):
    """True only if the app itself can reach the internet, with a hard
    10s timeout. Curl only - no wget fallback: a wget with no timeout
    once hung a check for 17 minutes."""
    rc, out, _ = sh(["docker", "exec", container, "sh", "-c",
                     "curl -s -m 10 -o /dev/null -w %{http_code} https://example.com"],
                    timeout=15)
    return rc == 0 and out.strip() == "200"


def heal():
    """Backwards-compatible name - now does the full Gluetun-first fix."""
    return fix_all()


def fix_all(force=False):
    """Fix all media connections, Gluetun first. Runs in a background
    thread (the HTTP handler starts it there, so a long fix never blocks
    the dashboard). At most ONE attempt per call: if Gluetun will not
    connect, or the apps will not verify, it stops and reports which
    step failed - it never loops forever.
    Returns a dict for the API; progress is also in STATE["job"]."""
    STATE["job"] = {"kind": "fix-all", "target": "media", "name": "Fix all connections",
                    "started": time.time(), "steps": [], "state": "running"}
    steps = []
    def step(msg, state="running"):
        steps.append(msg)
        job_step(msg, state)
    try:
        STATE["egress_ts"] = 0
        collect()
        home = STATE["home_ip"] or (ipinfo_via(None) or {}).get("ip")
        vc = next((c for c in STATE["containers"] if c["is_vpn"]), None)
        gluetun_healthy = bool(vc and vc["state"] == "running" and vc.get("health") == "healthy")
        vpn = STATE["vpn"] or {}
        vpn_connected = bool(vpn.get("connected"))
        exit_ip = (vpn.get("exit") or {}).get("ip")
        deps = [n for n in VPN_APPS if n in [c["name"] for c in STATE["containers"]]] or vpn_dependents()
        bad = [c["name"] for c in STATE["containers"]
               if c["via_vpn"] and c.get("egress") in ("offline", "leak", "other")]
        net_ok = internet_ok("qbittorrent") if any(c["name"] == "qbittorrent" and c["state"] == "running"
                                                   for c in STATE["containers"]) else False
        already = gluetun_healthy and vpn_connected and not bad and net_ok
        result = {"fixed": False, "already_healthy": already, "gluetun_healthy": gluetun_healthy,
                  "vpn_connected": vpn_connected, "exit_ip": exit_ip, "home_ip": home,
                  "apps_restarted": [], "internet_ok": net_ok, "steps": steps}
        if already and not force:
            step("Already healthy - Gluetun up, VPN connected, apps have internet. No restarts needed.", "ok")
            result["fixed"] = False
            return result
        if not gluetun_healthy or not vpn_connected:
            step("Checking Gluetun - not healthy / VPN not connected, restarting Gluetun first")
            rc, _, err = sh(["docker", "restart", VPN_CONTAINER], timeout=120)
            if rc != 0:
                step(f"Gluetun restart failed: {err[-200:]}", "failed")
                result["failed_step"] = "gluetun_restart"
                return result
            step("Waiting for the VPN tunnel (up to 90s)")
            try:
                info = wait_connected(home, timeout=90)
            except AuthRejected as e:
                step(f"VPN login rejected: {e}", "failed")
                result["failed_step"] = "vpn_auth"
                return result
            if not info:
                step("Gluetun did not connect within 90s", "failed")
                result["failed_step"] = "vpn_connect"
                return result
            exit_ip = info["ip"]
            step(f"Gluetun healthy - VPN connected, exit {exit_ip} ({info.get('city')}, {info.get('country')})")
            STATE["egress_ts"] = 0
            collect()
            gluetun_healthy, vpn_connected = True, True
        else:
            step("Gluetun healthy and VPN connected - no Gluetun restart needed")
        step("Restarting media apps (after Gluetun is healthy)")
        rc, _, err = sh(["docker", "restart"] + deps, timeout=120)
        if rc != 0:
            step(f"App restart failed: {err[-200:]}", "failed")
            result["failed_step"] = "app_restart"
            return result
        result["apps_restarted"] = deps
        step("Waiting 30s for the apps to come back up")
        time.sleep(30)
        STATE["egress_ts"] = 0
        collect()
        vpn = STATE["vpn"] or {}
        exit_ip = (vpn.get("exit") or {}).get("ip")
        result["exit_ip"] = exit_ip
        result["vpn_connected"] = bool(vpn.get("connected"))
        bad = verify_apps(exit_ip, home, timeout=60) if exit_ip else {"all": "no-vpn-exit"}
        net_ok = internet_ok("qbittorrent")
        result["internet_ok"] = net_ok
        if bad:
            step(f"Verification failed - apps not protected: {bad}", "failed")
            result["failed_step"] = "verify_apps"
            result["bad_apps"] = bad
            return result
        if not net_ok:
            step("Verification failed - qbittorrent still has no internet", "failed")
            result["failed_step"] = "verify_internet"
            return result
        step(f"Done - all apps protected via VPN exit {exit_ip}, internet OK", "ok")
        result["fixed"] = True
        result["gluetun_healthy"] = True
        return result
    except Exception as e:
        step(f"Fix-all failed: {e}", "failed")
        return {"fixed": False, "already_healthy": False, "gluetun_healthy": False,
                "vpn_connected": False, "exit_ip": None, "apps_restarted": [],
                "internet_ok": False, "failed_step": "exception", "error": str(e)[:200], "steps": steps}
    finally:
        STATE["egress_ts"] = 0


def _run_fix_all():
    try:
        fix_all()
    except Exception as e:
        STATE["job"] = {"kind": "fix-all", "target": "media", "name": "Fix all connections",
                        "started": time.time(), "steps": [{"t": time.time(), "msg": f"Fix-all crashed: {e}"}],
                        "state": "failed"}


def compose_up():
    return sh(["docker", "compose", "-p", PROJECT, "-f", COMPOSE, "up", "-d", "--force-recreate", "--remove-orphans"], timeout=300)


def job_step(msg, state="running"):
    j = STATE["job"]
    j["steps"].append({"t": time.time(), "msg": msg})
    j["state"] = state


class AuthRejected(RuntimeError):
    pass


def wait_connected(home, timeout=150, since=None):
    """Wait for the tunnel. Fails fast when the provider rejects the login (AUTH_FAILED), so bad
    credentials cost one or two attempts instead of hammering the provider for minutes."""
    t0 = time.time()
    since = since or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0 - 2))
    while time.time() - t0 < timeout:
        rc, logs, err = sh(["docker", "logs", "--since", since, VPN_CONTAINER], timeout=15)
        txt = logs + "\n" + err
        if txt.count("AUTH_FAILED") >= 2:
            raise AuthRejected("the VPN provider rejected the login (AUTH_FAILED) - check the username/password "
                               "(service credentials) or wait a few minutes if you just switched several times")
        rc, tun, _ = sh(["docker", "exec", VPN_CONTAINER, "sh", "-c", "ip -br addr show tun0 2>/dev/null || ip -br addr show wg0 2>/dev/null"])
        if rc == 0 and tun:
            info = ipinfo_via(VPN_CONTAINER)
            if info and info["ip"] and info["ip"] != home:
                return info
        time.sleep(5)
    return None


def verify_apps(vip, home, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        collect_containers_only()
        bad = {}
        for n in vpn_dependents():
            rc, ip, _ = sh(["docker", "exec", n, "sh", "-c",
                            "curl -s -m 8 https://ipinfo.io/ip 2>/dev/null || wget -qO- -T 8 https://ipinfo.io/ip 2>/dev/null"], timeout=15)
            ip = ip.strip()
            if ip == home:
                return {n: "leak"}            # never accept a leak
            if ip != vip:
                bad[n] = "offline" if not ip else "other"
        if not bad:
            return {}
        time.sleep(8)
    return bad


def collect_containers_only():
    STATE["egress_ts"] = 0
    try:
        collect()
    except Exception:
        pass


def switch(profile_id):
    prof = next((p for p in load_profiles() if p["id"] == profile_id), None)
    STATE["job"] = {"kind": "switch", "target": profile_id, "name": prof["name"] if prof else profile_id,
                    "started": time.time(), "steps": [], "state": "running"}
    if not prof:
        job_step("Profile not found", "failed")
        return
    prev_env = open(VPN_ENV).read() if os.path.exists(VPN_ENV) else None
    prev_active = active_id()
    home = STATE["home_ip"] or (ipinfo_via(None) or {}).get("ip")
    try:
        job_step(f"Applying {prof['name']} ({prof['provider']}, {prof.get('type', 'openvpn')})")
        write_secret(VPN_ENV, env_for(prof))
        job_step("Recreating VPN container and apps")
        rc, out, err = compose_up()
        if rc != 0:
            raise RuntimeError("compose failed: " + (err or out)[-200:])
        job_step("Waiting for the VPN tunnel")
        info = wait_connected(home, since=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 40)))
        if not info:
            raise RuntimeError("VPN did not connect within 150 s (check the credentials / server)")
        job_step(f"Connected: {info['ip']} ({info.get('city')}, {info.get('country')})")
        job_step("Checking every app exits through the VPN")
        bad = verify_apps(info["ip"], home)
        if bad:
            raise RuntimeError("apps not protected: " + ", ".join(f"{k}={v}" for k, v in bad.items()))
        write_secret(ACTIVE_FILE, prof["id"])
        job_step(f"Done - all apps protected via {prof['name']}", "ok")
    except Exception as e:
        job_step(f"Failed: {e}", "rolling back")
        if prev_env is not None:
            write_secret(VPN_ENV, prev_env)
            t_rb = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 1))
            compose_up()
            try:
                info = wait_connected(home, timeout=180, since=t_rb)
                msg = f"Rolled back to the previous VPN ({info['ip']})" if info else \
                    "Rolled back, but the previous VPN has not connected yet - it keeps retrying"
            except AuthRejected:
                msg = ("Rolled back, but the provider is ALSO rejecting the previous login right now - usually a temporary "
                       "block after many reconnects. Apps stay offline (no leak) until it is accepted again.")
            if prev_active:
                write_secret(ACTIVE_FILE, prev_active)
            job_step(msg, "failed")
        else:
            job_step("No previous VPN to roll back to", "failed")
    finally:
        STATE["egress_ts"] = 0
        collect_containers_only()


# ---------------------------------------------------------------- HTTP
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authed(self):
        if ALLOW and self.client_address[0] not in ALLOW:
            self.reply(403, {"error": "forbidden"})
            return False
        if not hmac.compare_digest(self.headers.get("X-GX6-Token", ""), TOKEN):
            self.reply(401, {"error": "unauthorized"})
            return False
        return True

    def do_GET(self):
        if not self.authed():
            return
        if self.path == "/status":
            with LOCK:
                out = {k: STATE[k] for k in ("ts", "containers", "vpn", "home_ip", "job")}
            out["profiles"] = [public_profile(p) for p in load_profiles()]
            out["active"] = active_id()
            out["providers"] = PROVIDERS
            return self.reply(200, out)
        self.reply(404, {"error": "not found"})

    def do_POST(self):
        if not self.authed():
            return
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self.reply(400, {"error": "bad json"})
        busy = STATE["job"] and STATE["job"]["state"] in ("running", "rolling back")
        if self.path in ("/heal", "/fix-all"):
            if busy:
                return self.reply(409, {"error": "a fix is already in progress"})
            threading.Thread(target=_run_fix_all, daemon=True).start()
            return self.reply(202, {"ok": True, "job": "fix-all",
                                    "note": "Fix-all started in the background - Gluetun first, then the media apps. Poll /status for job progress."})
        if self.path == "/restart":
            name = str(body.get("name", ""))
            if name not in [c["name"] for c in STATE["containers"]]:
                return self.reply(404, {"error": "unknown container"})
            rc, _, err = sh(["docker", "restart", name], timeout=120)
            STATE["egress_ts"] = 0
            return self.reply(200 if rc == 0 else 500, {"ok": rc == 0, "error": err[-200:] if rc else None})
        if self.path == "/profile":
            name = str(body.get("name", "")).strip()[:60]
            provider = str(body.get("provider", "")).strip().lower()
            vtype = "wireguard" if body.get("type") == "wireguard" else "openvpn"
            if not name or provider not in PROVIDERS:
                return self.reply(400, {"error": "name and a supported provider are required"})
            pid = str(body.get("id") or slug(name))
            path = os.path.join(PROFILE_DIR, f"{slug(pid)}.json")
            old = json.load(open(path)) if os.path.exists(path) else {}
            prof = {"id": slug(pid), "name": name, "provider": provider, "type": vtype,
                    "countries": str(body.get("countries", "")).strip()[:200], "cities": str(body.get("cities", "")).strip()[:200],
                    "hostnames": str(body.get("hostnames", "")).strip()[:300], "created": old.get("created", time.time())}
            # secrets: keep existing ones unless new values were supplied
            for k in ("user", "password", "wg_private_key", "wg_addresses", "wg_preshared"):
                v = body.get(k)
                prof[k] = str(v)[:500] if v else old.get(k, "")
            if vtype == "openvpn" and not (prof["user"] and prof["password"]):
                return self.reply(400, {"error": "OpenVPN needs a username and password (service credentials)"})
            if vtype == "wireguard" and not prof["wg_private_key"]:
                return self.reply(400, {"error": "WireGuard needs a private key"})
            write_secret(path, json.dumps(prof))
            return self.reply(200, {"ok": True, "profile": public_profile(prof)})
        if self.path == "/profile/delete":
            pid = slug(str(body.get("id", "")))
            if pid == active_id():
                return self.reply(409, {"error": "cannot delete the active profile"})
            path = os.path.join(PROFILE_DIR, f"{pid}.json")
            if os.path.exists(path):
                os.remove(path)
            return self.reply(200, {"ok": True})
        if self.path == "/switch":
            if busy:
                return self.reply(409, {"error": "a VPN change is already in progress"})
            pid = slug(str(body.get("id", "")))
            threading.Thread(target=switch, args=(pid,), daemon=True).start()
            return self.reply(202, {"ok": True})
        self.reply(404, {"error": "not found"})


if __name__ == "__main__":
    threading.Thread(target=collector, daemon=True).start()
    ThreadingHTTPServer((CONF.get("listen", "0.0.0.0"), CONF.get("port", 9201)), H).serve_forever()
