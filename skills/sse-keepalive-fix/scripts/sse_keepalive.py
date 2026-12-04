#!/usr/bin/env python3
"""Zero-dependency CLI to diagnose and fix 60s proxy idle EOF timeouts on AI SSE streams.

Works with Clash Verge Rev / Mihomo (Meta) on macOS, Linux, and Windows.
Chains a free Cloudflare WARP WireGuard tunnel (persistent-keepalive=20s) over an
existing proxy relay (dialer-proxy) so upstream 60s application-layer idle timers
never cut off long-running AI agent SSE streams (Antigravity, Codex, Claude Code, Cursor).
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import platform
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_WARP_PATH = Path.home() / ".config" / "sse-keepalive-fix" / "warp_profile.json"
DEFAULT_AI_DOMAINS = [
    "googleapis.com",
    "openai.com",
    "chatgpt.com",
    "anthropic.com",
    "claude.ai",
]

# ---------------------------------------------------------------------------
# Pure-Python RFC 7748 X25519 keygen (zero third-party dependencies)
# ---------------------------------------------------------------------------
_P = (1 << 255) - 19
_A24 = 121665


def _cswap(swap: int, x2: int, x3: int) -> tuple[int, int]:
    dummy = swap * (x2 ^ x3)
    return x2 ^ dummy, x3 ^ dummy


def _x25519(k_bytes: bytes, u_bytes: bytes) -> bytes:
    k = bytearray(k_bytes)
    k[0] &= 248
    k[31] &= 127
    k[31] |= 64
    k_int = int.from_bytes(k, "little")

    u = bytearray(u_bytes)
    u[31] &= 127
    u_int = int.from_bytes(u, "little") % _P

    x1 = u_int
    x2, z2 = 1, 0
    x3, z3 = u_int, 1
    swap = 0
    for t in range(254, -1, -1):
        kt = (k_int >> t) & 1
        swap ^= kt
        x2, x3 = _cswap(swap, x2, x3)
        z2, z3 = _cswap(swap, z2, z3)
        swap = kt

        a = (x2 + z2) % _P
        aa = (a * a) % _P
        b = (x2 - z2) % _P
        bb = (b * b) % _P
        e = (aa - bb) % _P
        c = (x3 + z3) % _P
        d = (x3 - z3) % _P
        da = (d * a) % _P
        cb = (c * b) % _P
        x3 = pow(da + cb, 2, _P)
        z3 = (x1 * pow(da - cb, 2, _P)) % _P
        x2 = (aa * bb) % _P
        z2 = (e * (aa + _A24 * e)) % _P

    x2, x3 = _cswap(swap, x2, x3)
    z2, z3 = _cswap(swap, z2, z3)
    res = (x2 * pow(z2, _P - 2, _P)) % _P
    return res.to_bytes(32, "little")


def generate_wireguard_keypair() -> tuple[str, str]:
    """Return (private_key_b64, public_key_b64) using RFC 7748 X25519."""
    priv = os.urandom(32)
    basepoint = bytes([9] + [0] * 31)
    pub = _x25519(priv, basepoint)
    return base64.b64encode(priv).decode(), base64.b64encode(pub).decode()


# ---------------------------------------------------------------------------
# Low-level socket / TLS / HTTP2 diagnostic helpers
# ---------------------------------------------------------------------------
def _make_ssl_context(verify_tls: bool = True, alpn: list[str] | None = None) -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if not verify_tls:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    if alpn:
        ctx.set_alpn_protocols(alpn)
    return ctx


def _connect_tls(
    host: str,
    port: int = 443,
    proxy: tuple[str, int] | None = None,
    alpn: str = "h2",
    verify_tls: bool = False,
    timeout: float = 15.0,
) -> ssl.SSLSocket:
    if proxy:
        sock = socket.create_connection(proxy, timeout=timeout)
        req = f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n"
        sock.sendall(req.encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = sock.recv(4096)
            if not chunk:
                sock.close()
                raise RuntimeError("Proxy CONNECT closed before headers")
            resp += chunk
        status_line = resp.split(b"\r\n", 1)[0].decode(errors="replace")
        if "200" not in status_line:
            sock.close()
            raise RuntimeError(f"Proxy CONNECT rejected: {status_line}")
    else:
        sock = socket.create_connection((host, port), timeout=timeout)

    ctx = _make_ssl_context(verify_tls=verify_tls, alpn=[alpn])
    return ctx.wrap_socket(sock, server_hostname=host)


def _https_get(
    host: str,
    path: str = "/",
    proxy: tuple[str, int] | None = None,
    verify_tls: bool = False,
    timeout: float = 15.0,
) -> str:
    tls = _connect_tls(host, 443, proxy=proxy, alpn="http/1.1", verify_tls=verify_tls, timeout=timeout)
    try:
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}\r\n"
            f"User-Agent: sse-keepalive-fix/1.0\r\n"
            f"Connection: close\r\n\r\n"
        )
        tls.sendall(req.encode())
        tls.settimeout(timeout)
        chunks: list[bytes] = []
        while True:
            try:
                data = tls.recv(4096)
                if not data:
                    break
                chunks.append(data)
            except socket.timeout:
                break
        return b"".join(chunks).decode(errors="replace")
    finally:
        tls.close()


def _probe_h2_connection(
    label: str,
    host: str,
    wait_seconds: int,
    proxy: tuple[str, int] | None = None,
    ping_interval: int = 0,
    verify_tls: bool = False,
    results: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    t0 = time.time()
    info: dict[str, Any] = {"label": label, "host": host, "status": "error", "elapsed": 0.0}
    try:
        tls = _connect_tls(host, 443, proxy=proxy, alpn="h2", verify_tls=verify_tls)
        try:
            preface = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"
            empty_settings = b"\x00\x00\x00\x04\x00\x00\x00\x00\x00"
            settings_ack = b"\x00\x00\x00\x04\x01\x00\x00\x00\x00"
            tls.sendall(preface + empty_settings)
            tls.settimeout(15.0)
            srv_settings = tls.recv(4096)
            tls.sendall(settings_ack)

            t_idle = time.time()
            peer = tls.getpeername()
            print(
                f"[{label}] H2 connected in {t_idle - t0:.2f}s (peer={peer}, srv={len(srv_settings)}B)",
                flush=True,
            )

            if ping_interval > 0:
                tls.settimeout(ping_interval + 10)
                while time.time() - t_idle < wait_seconds:
                    time.sleep(ping_interval)
                    tls.sendall(b"\x00\x00\x08\x06\x00\x00\x00\x00\x00KEEPALIV")
                    data = tls.recv(4096)
                    dt = time.time() - t_idle
                    if not data:
                        print(f"[{label}] >>> EOF at {dt:.2f}s (with H2 PING) <<<", flush=True)
                        info.update(status="eof", elapsed=dt)
                        return info
                    if len(data) >= 9 and data[3] == 7:
                        print(f"[{label}] >>> H2 GOAWAY at {dt:.2f}s <<<", flush=True)
                        info.update(status="goaway", elapsed=dt)
                        return info
                dt = time.time() - t_idle
                print(f"[{label}] +++ SURVIVED {dt:.2f}s (with {ping_interval}s H2 PING) +++", flush=True)
                info.update(status="survived", elapsed=dt)
                return info

            tls.settimeout(float(wait_seconds))
            while True:
                try:
                    data = tls.recv(4096)
                    dt = time.time() - t_idle
                    if not data:
                        print(f"[{label}] >>> EOF at {dt:.2f}s silent <<<", flush=True)
                        info.update(status="eof", elapsed=dt)
                        return info
                    ftype = data[3] if len(data) >= 9 else -1
                    if ftype == 7:
                        print(f"[{label}] >>> H2 GOAWAY at {dt:.2f}s <<<", flush=True)
                        info.update(status="goaway", elapsed=dt)
                        return info
                except socket.timeout:
                    dt = time.time() - t_idle
                    # Prove connection is genuinely still alive with an H2 PING ACK
                    tls.settimeout(10.0)
                    tls.sendall(b"\x00\x00\x08\x06\x00\x00\x00\x00\x00OKVERIFY")
                    ack = tls.recv(4096)
                    if not ack:
                        print(f"[{label}] >>> Half-open EOF on final PING at {dt:.2f}s <<<", flush=True)
                        info.update(status="eof", elapsed=dt)
                        return info
                    print(
                        f"[{label}] +++ SURVIVED {dt:.2f}s SILENT + LIVE PING ACK ({len(ack)}B) +++",
                        flush=True,
                    )
                    info.update(status="survived", elapsed=dt)
                    return info
        finally:
            tls.close()
    except Exception as exc:
        dt = time.time() - t0
        print(f"[{label}] FAILED at {dt:.2f}s: {type(exc).__name__}: {exc}", flush=True)
        info.update(status="error", elapsed=dt, error=str(exc))
        return info
    finally:
        if results is not None:
            results[label] = info


def _parse_proxy(proxy_str: str | None) -> tuple[str, int] | None:
    if not proxy_str:
        return None
    cleaned = re.sub(r"^https?://", "", proxy_str.strip())
    host, _, port_s = cleaned.rpartition(":")
    if not host or not port_s.isdigit():
        raise ValueError(f"Invalid proxy address '{proxy_str}'. Expected host:port (e.g. 127.0.0.1:7897).")
    return host, int(port_s)


# ---------------------------------------------------------------------------
# Subcommand 1: diagnose
# ---------------------------------------------------------------------------
def cmd_diagnose(args: argparse.Namespace) -> int:
    proxy = _parse_proxy(args.proxy)
    wait = args.wait
    print(f"=== SSE Idle EOF Diagnostic (wait={wait}s, proxy={args.proxy or 'none'}) ===", flush=True)

    probes: list[tuple[str, str, tuple[str, int] | None, int]] = [
        ("TUN-Google-Silent", args.target, None, 0),
        ("TUN-Google-H2Ping15s", args.target, None, 15),
    ]
    if proxy:
        probes.append(("Proxy-Google-Silent", args.target, proxy, 0))
        probes.append(("Proxy-Cloudflare-Silent", "1.1.1.1", proxy, 0))
        probes.append(("Proxy-OpenAI-Silent", "api.openai.com", proxy, 0))
    else:
        probes.append(("TUN-Cloudflare-Silent", "1.1.1.1", None, 0))

    results: dict[str, dict[str, Any]] = {}
    threads = [
        threading.Thread(
            target=_probe_h2_connection,
            args=(label, host, wait, prx, ping, args.verify_tls, results),
        )
        for label, host, prx, ping in probes
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    print("\n=== Diagnostic Verdict ===", flush=True)
    tun_g = results.get("TUN-Google-Silent", {})
    ping_g = results.get("TUN-Google-H2Ping15s", {})
    prx_g = results.get("Proxy-Google-Silent", {})
    cf = results.get("Proxy-Cloudflare-Silent") or results.get("TUN-Cloudflare-Silent") or {}

    if tun_g.get("status") == "survived" and (not prx_g or prx_g.get("status") == "survived"):
        print("OK: Silent HTTP/2 streams survived without EOF. No 60s upstream idle cutoff detected.")
        return 0

    if tun_g.get("status") == "eof" and ping_g.get("status") == "survived":
        t_eof = tun_g.get("elapsed", 0.0)
        if cf.get("status") == "eof" and abs(cf.get("elapsed", 0.0) - t_eof) < 3.0:
            print(
                f"ROOT CAUSE CONFIRMED: Upstream proxy server enforces a hard ~{t_eof:.0f}s "
                "application-layer idle timeout across ALL destinations (Google, Cloudflare, OpenAI)."
            )
            if prx_g and prx_g.get("status") == "eof":
                print("  - Both TUN and local HTTP proxy dropped identically (not just a TUN stack bug).")
            print("  - Sending application-layer keepalive frames (H2 PING) survived completely.")
            print("NEXT STEP: Run `register-warp` then `install-clash-verge` to chain WireGuard keepalive.")
            return 2
        if prx_g and prx_g.get("status") == "survived":
            print(
                f"ROOT CAUSE CONFIRMED: Local TUN stack dropped at {t_eof:.1f}s while HTTP proxy survived. "
                "Switch Clash Verge TUN stack from `gvisor` to `system`."
            )
            return 3

    print("INCONCLUSIVE: Inspect individual probe outputs above for errors or timeouts.")
    return 1


# ---------------------------------------------------------------------------
# Subcommand 2: register-warp
# ---------------------------------------------------------------------------
def register_warp_profile(output_path: Path, force: bool = False, verify_tls: bool = False) -> dict[str, Any]:
    if output_path.exists() and not force:
        with output_path.open("r", encoding="utf-8") as f:
            return json.load(f)

    priv_b64, pub_b64 = generate_wireguard_keypair()
    payload = {
        "key": pub_b64,
        "install_id": "",
        "fcm_token": "",
        "tos": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "model": "PC",
        "serial_number": "",
        "locale": "en_US",
    }
    ctx = _make_ssl_context(verify_tls=verify_tls)
    req = urllib.request.Request(
        "https://api.cloudflareclient.com/v0a2158/reg",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "okhttp/3.12.1",
            "CF-Client-Version": "a-6.10-2158",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, context=ctx, timeout=20) as resp:
        reg = json.loads(resp.read().decode("utf-8"))

    cfg = reg["config"]
    peer = cfg["peers"][0]
    reserved = list(base64.b64decode(cfg["client_id"])[:3])
    endpoint_v4 = peer["endpoint"]["v4"].split(":")[0]
    profile = {
        "private_key": priv_b64,
        "public_key": peer["public_key"],
        "ip": cfg["interface"]["addresses"]["v4"],
        "ipv6": cfg["interface"]["addresses"]["v6"],
        "reserved": reserved,
        "server": endpoint_v4,
        "port": 2408,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(profile, f, indent=2)
    try:
        os.chmod(output_path, 0o600)
    except OSError:
        pass
    return profile


def cmd_register_warp(args: argparse.Namespace) -> int:
    out = Path(args.output).expanduser()
    existed = out.exists() and not args.force
    profile = register_warp_profile(out, force=args.force, verify_tls=args.verify_tls)
    action = "Loaded existing" if existed else "Registered new"
    print(f"{action} Cloudflare WARP profile at: {out}")
    print(f"  endpoint : {profile['server']}:{profile['port']}")
    print(f"  ip       : {profile['ip']}")
    print(f"  reserved : {profile['reserved']}")
    return 0


# ---------------------------------------------------------------------------
# Subcommand 3: check-region
# ---------------------------------------------------------------------------
def cmd_check_region(args: argparse.Namespace) -> int:
    proxy = _parse_proxy(args.proxy)
    print(f"Checking exit region & Google Gemini eligibility (proxy={args.proxy or 'TUN/direct'})...")

    tr = _https_get("www.cloudflare.com", "/cdn-cgi/trace", proxy=proxy, verify_tls=args.verify_tls)
    cf_info = {k: v for line in tr.splitlines() if "=" in line for k, v in [line.split("=", 1)]}

    yt = _https_get("www.youtube.com", "/red", proxy=proxy, verify_tls=args.verify_tls)
    gl_match = re.search(r'"GL":"([A-Z]{2})"', yt)
    google_gl = gl_match.group(1) if gl_match else "UNKNOWN"

    gem = _https_get(
        "generativelanguage.googleapis.com",
        "/v1beta/models?key=invalid_probe_key",
        proxy=proxy,
        verify_tls=args.verify_tls,
    )
    gem_body = gem.split("\r\n\r\n", 1)[-1]
    location_blocked = "location is not supported" in gem_body.lower() or "not eligible" in gem_body.lower()

    print(f"  Default Route IP   : {cf_info.get('ip', '?')} (PoP={cf_info.get('colo', '?')}, loc={cf_info.get('loc', '?')}, warp={cf_info.get('warp', '?')})")
    print(f"  Default Google GL  : {google_gl} (via youtube.com)")
    print(f"  AI API (Gemini)    : {'BLOCKED (switch WARP relay to US/JP!)' if location_blocked else 'ELIGIBLE (OK via generativelanguage.googleapis.com)'}")

    if location_blocked:
        print("\nWARNING: Google maps your AI API exit IP to a restricted region.")
        print("TIP: Switch `WARP-中转前置` to a US or Japan node (avoid SG/DE/HK).")
        return 2
    return 0


# ---------------------------------------------------------------------------
# Subcommand 4: install-clash-verge (generate/install Script.js + Merge.yaml)
# ---------------------------------------------------------------------------
def detect_clash_verge_dir() -> Path | None:
    system = platform.system()
    candidates: list[Path] = []
    if system == "Darwin":
        candidates.append(
            Path.home() / "Library" / "Application Support" / "io.github.clash-verge-rev.clash-verge-rev"
        )
    elif system == "Windows":
        appdata = os.environ.get("APPDATA")
        if appdata:
            candidates.append(Path(appdata) / "io.github.clash-verge-rev.clash-verge-rev")
    else:
        candidates.append(Path.home() / ".local" / "share" / "io.github.clash-verge-rev.clash-verge-rev")
        candidates.append(Path.home() / ".config" / "clash-verge")

    for path in candidates:
        if path.is_dir():
            return path
    return None


def detect_mihomo_binary() -> Path | None:
    candidates = [
        Path("/Applications/Clash Verge.app/Contents/MacOS/verge-mihomo"),
        Path("/usr/bin/verge-mihomo"),
        Path("/usr/local/bin/mihomo"),
    ]
    for c in candidates:
        if c.exists():
            return c
    found = shutil.which("verge-mihomo") or shutil.which("mihomo")
    return Path(found) if found else None


def render_clash_script_js(
    warp: dict[str, Any],
    domains: list[str],
    keepalive_seconds: int = 20,
    prefer_node: str = "",
) -> str:
    rules = ["AND,((NETWORK,UDP),(DST-PORT,443)),REJECT"] + [
        f"DOMAIN-SUFFIX,{d},AI-长连接保活" for d in domains
    ]
    rules_js = json.dumps(rules, ensure_ascii=False, indent=2)
    reserved_js = json.dumps(warp["reserved"])
    prefer_js = json.dumps(prefer_node, ensure_ascii=False)
    return f"""// Generated by sse-keepalive-fix (Clash Verge Rev Global Extend Script)
// Chains free Cloudflare WARP (WireGuard persistent-keepalive={keepalive_seconds}s) over an
// existing US/JP proxy relay to eliminate upstream 60s idle EOF timeouts on AI SSE streams.

const WARP_PROXY_NAME = "WARP-SSE保活";
const WARP_RELAY_GROUP = "WARP-中转前置";
const AI_GROUP_NAME = "AI-长连接保活";
const PREFERRED_RELAY = {prefer_js};

const PREPEND_RULES = {rules_js};

function main(config, profileName) {{
  if (!config || !Array.isArray(config.proxies) || config.proxies.length === 0) {{
    return config;
  }}

  const existingNames = config.proxies
    .map((p) => p && p.name)
    .filter((n) => n && n !== WARP_PROXY_NAME);

  const nonInfoNames = existingNames.filter(
    (n) => !/官网|网址|失联|流量|到期|剩余|套餐|http/i.test(n)
  );

  // Prefer US / Japan / Canada / UK / Australia relays.
  // Avoid HK / SG / DE relays for WARP because Google frequently geotags SG/DE WARP IPs as CN/RU.
  const preferredRelays = [];
  const addMatching = (re) => {{
    for (const name of nonInfoNames) {{
      if (re.test(name) && !preferredRelays.includes(name)) {{
        preferredRelays.push(name);
      }}
    }}
  }};

  if (PREFERRED_RELAY && nonInfoNames.includes(PREFERRED_RELAY)) {{
    preferredRelays.push(PREFERRED_RELAY);
  }}
  addMatching(/美国|\\bUS\\b|US\\d|United States|America/i);
  addMatching(/日本|\\bJP\\b|JP\\d|Japan/i);
  addMatching(/加拿大|\\bCA\\b|英国|\\bUK\\b|\\bGB\\b|澳大利亚|\\bAU\\b/i);

  if (preferredRelays.length === 0) {{
    const fallback = nonInfoNames.filter((n) => !/香港|\\bHK\\b|新加坡|\\bSG\\b|德国|\\bDE\\b/i.test(n));
    preferredRelays.push(...(fallback.length > 0 ? fallback : existingNames));
  }}

  // Idempotently inject WireGuard WARP outbound
  config.proxies = config.proxies.filter((p) => p && p.name !== WARP_PROXY_NAME);
  config.proxies.push({{
    name: WARP_PROXY_NAME,
    type: "wireguard",
    server: {json.dumps(warp["server"])},
    port: {int(warp["port"])},
    ip: {json.dumps(warp["ip"])},
    "private-key": {json.dumps(warp["private_key"])},
    "public-key": {json.dumps(warp["public_key"])},
    reserved: {reserved_js},
    udp: true,
    mtu: 1280,
    "remote-dns-resolve": true,
    dns: ["1.1.1.1", "8.8.8.8"],
    "dialer-proxy": WARP_RELAY_GROUP,
    "persistent-keepalive": {int(keepalive_seconds)},
  }});

  if (!Array.isArray(config["proxy-groups"])) {{
    config["proxy-groups"] = [];
  }}
  config["proxy-groups"] = config["proxy-groups"].filter(
    (g) => g && g.name !== AI_GROUP_NAME && g.name !== WARP_RELAY_GROUP
  );

  config["proxy-groups"].unshift(
    {{
      name: AI_GROUP_NAME,
      type: "select",
      proxies: [WARP_PROXY_NAME, ...preferredRelays.slice(0, 6)],
    }},
    {{
      name: WARP_RELAY_GROUP,
      type: "select",
      proxies: preferredRelays,
    }}
  );

  if (!Array.isArray(config.rules)) {{
    config.rules = [];
  }}
  const filteredRules = config.rules.filter((r) => !PREPEND_RULES.includes(r));
  config.rules = PREPEND_RULES.concat(filteredRules);

  return config;
}}
"""


def render_merge_yaml() -> str:
    return """# Profile Enhancement Merge Template for Clash Verge (managed by sse-keepalive-fix)

profile:
  store-selected: true

keep-alive-idle: 15
keep-alive-interval: 15
disable-keep-alive: false
"""


def _backup_file(path: Path) -> Path | None:
    if not path.exists():
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    bak = path.with_name(f"{path.name}.{stamp}.bak")
    shutil.copy2(path, bak)
    return bak


def _validate_with_mihomo(warp: dict[str, Any], keepalive_seconds: int) -> bool:
    mihomo = detect_mihomo_binary()
    if not mihomo:
        return True
    sample = {
        "mode": "rule",
        "mixed-port": 17899,
        "keep-alive-idle": 15,
        "keep-alive-interval": 15,
        "disable-keep-alive": False,
        "proxies": [
            {
                "name": "US01",
                "type": "trojan",
                "server": "example.com",
                "port": 443,
                "password": "dummy",
                "udp": True,
            },
            {
                "name": "WARP-SSE保活",
                "type": "wireguard",
                "server": warp["server"],
                "port": int(warp["port"]),
                "ip": warp["ip"],
                "private-key": warp["private_key"],
                "public-key": warp["public_key"],
                "reserved": warp["reserved"],
                "udp": True,
                "mtu": 1280,
                "remote-dns-resolve": True,
                "dns": ["1.1.1.1", "8.8.8.8"],
                "dialer-proxy": "WARP-中转前置",
                "persistent-keepalive": int(keepalive_seconds),
            },
        ],
        "proxy-groups": [
            {"name": "AI-长连接保活", "type": "select", "proxies": ["WARP-SSE保活", "US01"]},
            {"name": "WARP-中转前置", "type": "select", "proxies": ["US01"]},
        ],
        "rules": [
            "AND,((NETWORK,UDP),(DST-PORT,443)),REJECT",
            "DOMAIN-SUFFIX,googleapis.com,AI-长连接保活",
            "MATCH,US01",
        ],
    }
    with tempfile.TemporaryDirectory() as tmpdir:
        cfg_path = Path(tmpdir) / "validate.yaml"
        cfg_path.write_text(json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf-8")
        proc = subprocess.run(
            [str(mihomo), "-t", "-d", tmpdir, "-f", str(cfg_path)],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            print("Mihomo validation FAILED:", proc.stdout, proc.stderr, file=sys.stderr)
            return False
        print(f"Mihomo syntax check PASSED ({mihomo.name}).")
        return True


def cmd_install_clash_verge(args: argparse.Namespace) -> int:
    warp_path = Path(args.warp_profile).expanduser()
    warp = register_warp_profile(warp_path, force=args.force_new_warp, verify_tls=args.verify_tls)
    domains = [d.strip() for d in args.domains.split(",") if d.strip()]
    script_content = render_clash_script_js(
        warp=warp,
        domains=domains,
        keepalive_seconds=args.keepalive,
        prefer_node=args.prefer_relay or "",
    )
    merge_content = render_merge_yaml()

    if not _validate_with_mihomo(warp, args.keepalive):
        return 1

    if args.output_script:
        out_path = Path(args.output_script).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(script_content, encoding="utf-8")
        print(f"Wrote Clash Verge Extend Script to: {out_path}")
        return 0

    verge_dir = Path(args.verge_dir).expanduser() if args.verge_dir else detect_clash_verge_dir()
    if not verge_dir or not (verge_dir / "profiles").is_dir():
        print(
            "Could not locate Clash Verge Rev data directory automatically.\n"
            "Pass `--verge-dir <path>` or `--output-script ./Script.js` to export the script manually.",
            file=sys.stderr,
        )
        return 1

    script_path = verge_dir / "profiles" / "Script.js"
    merge_path = verge_dir / "profiles" / "Merge.yaml"

    if args.dry_run:
        print(f"[DRY RUN] Would write:\n  - {script_path}\n  - {merge_path}")
        print("\n--- Script.js preview (first 40 lines) ---")
        print("\n".join(script_content.splitlines()[:40]))
        return 0

    bak_s = _backup_file(script_path)
    bak_m = _backup_file(merge_path)
    script_path.write_text(script_content, encoding="utf-8")
    merge_path.write_text(merge_content, encoding="utf-8")
    try:
        os.chmod(script_path, 0o600)
    except OSError:
        pass

    print("Installed Clash Verge Rev Global Extend Script & Merge config:")
    print(f"  Script.js  : {script_path}" + (f" (backup: {bak_s.name})" if bak_s else ""))
    print(f"  Merge.yaml : {merge_path}" + (f" (backup: {bak_m.name})" if bak_m else ""))
    print("\n=== Final 3 Clicks in Clash Verge Rev UI ===")
    print("1. Profiles -> Global Extend Script -> click Save (compiles Script.js into live config).")
    print("2. Proxies  -> switch top mode to Rule -> confirm:")
    print("     - `WARP-中转前置` = a US or Japan node (avoid SG/DE/HK)")
    print("     - `AI-长连接保活` = `WARP-SSE保活`")
    print("3. Settings -> TUN Mode (gear icon) -> set Stack to `System` -> Save.")
    print("\nThen verify with:\n  sse-keepalive-fix verify --proxy 127.0.0.1:7897")
    return 0


# ---------------------------------------------------------------------------
# Subcommand 5: verify
# ---------------------------------------------------------------------------
def cmd_verify(args: argparse.Namespace) -> int:
    proxy = _parse_proxy(args.proxy)
    wait = args.wait
    print(f"=== Live Silent Verification ({wait}s silent + final H2 PING ACK) ===", flush=True)

    probes: list[tuple[str, str, tuple[str, int] | None]] = [("LIVE-TUN", args.target, None)]
    if proxy:
        probes.append(("LIVE-Proxy", args.target, proxy))

    results: dict[str, dict[str, Any]] = {}
    threads = [
        threading.Thread(
            target=_probe_h2_connection,
            args=(label, host, wait, prx, 0, args.verify_tls, results),
        )
        for label, host, prx in probes
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    all_ok = all(r.get("status") == "survived" for r in results.values()) and len(results) == len(probes)
    if all_ok:
        print(f"\nPASS: All {len(results)} probe(s) survived {wait}s completely silent with live PING ACK!")
        return 0
    print("\nFAIL: At least one probe disconnected early. Check Clash Verge rule mode & selected group.")
    return 1


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sse-keepalive-fix",
        description="Diagnose and fix 60s upstream proxy idle EOF timeouts on long-running AI SSE streams.",
    )
    parser.add_argument(
        "--verify-tls",
        action="store_true",
        help="Enforce strict system CA verification (off by default on macOS framework Python without certifi).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_diag = sub.add_parser("diagnose", help="Detect 60s upstream idle EOF vs local TUN issues.")
    p_diag.add_argument("--proxy", default="127.0.0.1:7897", help="Local HTTP proxy host:port (empty to skip).")
    p_diag.add_argument("--target", default="daily-cloudcode-pa.googleapis.com", help="Target AI SSE host.")
    p_diag.add_argument("--wait", type=int, default=75, help="Idle observation window in seconds (default: 75).")
    p_diag.set_defaults(func=cmd_diagnose)

    p_reg = sub.add_parser("register-warp", help="Generate X25519 keypair and register a free Cloudflare WARP profile.")
    p_reg.add_argument("--output", default=str(DEFAULT_WARP_PATH), help="Path to save warp_profile.json.")
    p_reg.add_argument("--force", action="store_true", help="Overwrite existing WARP profile.")
    p_reg.set_defaults(func=cmd_register_warp)

    p_reg_chk = sub.add_parser("check-region", help="Check Cloudflare exit PoP and Google Gemini region eligibility.")
    p_reg_chk.add_argument("--proxy", default="", help="Optional HTTP proxy host:port (omit to test active TUN).")
    p_reg_chk.set_defaults(func=cmd_check_region)

    p_inst = sub.add_parser(
        "install-clash-verge",
        help="Install WARP keepalive chain into Clash Verge Rev Global Extend Script & Merge.yaml.",
    )
    p_inst.add_argument("--warp-profile", default=str(DEFAULT_WARP_PATH), help="Path to warp_profile.json.")
    p_inst.add_argument("--force-new-warp", action="store_true", help="Register a brand-new WARP keypair.")
    p_inst.add_argument("--verge-dir", default="", help="Custom Clash Verge Rev data directory.")
    p_inst.add_argument("--output-script", default="", help="Export Script.js to a standalone file instead of installing.")
    p_inst.add_argument("--prefer-relay", default="", help="Exact proxy node name to place first in WARP relay group.")
    p_inst.add_argument("--keepalive", type=int, default=20, help="WireGuard persistent-keepalive seconds (default: 20).")
    p_inst.add_argument(
        "--domains",
        default=",".join(DEFAULT_AI_DOMAINS),
        help="Comma-separated domain suffixes to route via AI keepalive group.",
    )
    p_inst.add_argument("--dry-run", action="store_true", help="Preview changes without modifying Clash Verge files.")
    p_inst.set_defaults(func=cmd_install_clash_verge)

    p_ver = sub.add_parser("verify", help="Run a live 135s completely silent HTTP/2 verification.")
    p_ver.add_argument("--proxy", default="127.0.0.1:7897", help="Local HTTP proxy host:port (empty for TUN only).")
    p_ver.add_argument("--target", default="daily-cloudcode-pa.googleapis.com", help="Target AI SSE host.")
    p_ver.add_argument("--wait", type=int, default=135, help="Silent hold duration in seconds (default: 135).")
    p_ver.set_defaults(func=cmd_verify)

    p_auto = sub.add_parser(
        "auto",
        help="One-shot setup: register free WARP, back up & patch Clash Verge Rev, and print activation steps.",
    )
    p_auto.add_argument("--warp-profile", default=str(DEFAULT_WARP_PATH), help="Path to warp_profile.json.")
    p_auto.add_argument("--force-new-warp", action="store_true", help="Register a brand-new WARP keypair.")
    p_auto.add_argument("--verge-dir", default="", help="Custom Clash Verge Rev data directory.")
    p_auto.add_argument("--output-script", default="", help="Export Script.js to a standalone file.")
    p_auto.add_argument("--prefer-relay", default="", help="Exact proxy node name to place first in WARP relay group.")
    p_auto.add_argument("--keepalive", type=int, default=20, help="WireGuard persistent-keepalive seconds (default: 20).")
    p_auto.add_argument(
        "--domains",
        default=",".join(DEFAULT_AI_DOMAINS),
        help="Comma-separated domain suffixes to route via AI keepalive group.",
    )
    p_auto.add_argument("--dry-run", action="store_true", help="Preview changes without modifying Clash Verge files.")
    p_auto.set_defaults(func=cmd_install_clash_verge)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
