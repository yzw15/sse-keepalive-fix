# sse-keepalive-fix

[中文文档 (README_CN.md)](./README_CN.md)

**One-command, zero-dependency CLI to eliminate recurring ~60s `stream reading error: unexpected EOF` / SSE idle disconnects on long-running AI agent tasks (Antigravity, Codex, Claude Code, Cursor) — without changing your proxy subscription.**

---

## Quick Start

### Option 1: Let Your AI Agent Do Everything (Copy & Paste)

Send this message directly to **Antigravity / Claude Code / Codex / Cursor**:

```text
Help me fix my ~60s SSE streaming unexpected EOF timeout using https://github.com/yzw15/sse-keepalive-fix:
1. Run the installer (`curl -fsSL https://raw.githubusercontent.com/yzw15/sse-keepalive-fix/main/install.sh | bash` on macOS/Linux, or `irm https://raw.githubusercontent.com/yzw15/sse-keepalive-fix/main/install.ps1 | iex` on Windows).
2. Tell me the 3 clicks to activate it in Clash Verge Rev (save Global Extend Script, switch to Rule mode with `WARP-中转前置` set to a US/Japan node and `AI-长连接保活` set to `WARP-SSE保活`, and set TUN Stack to `System`) and wait for me to confirm.
3. After I confirm, run `sse-keepalive-fix check-region` and `sse-keepalive-fix verify --proxy 127.0.0.1:7897` to verify 135s silent survival.
```

### Option 2: Run Manually in Terminal

Requires only **Python 3.9+** (pure standard library — zero third-party packages).

### macOS / Linux

```bash
curl -fsSL https://raw.githubusercontent.com/yzw15/sse-keepalive-fix/main/install.sh | bash
```

> Preview first without touching Clash Verge files: `... | bash -s -- --dry-run`  
> Install CLI only without running yet: `... | bash -s -- --no-run`

### Windows (PowerShell)

```powershell
irm https://raw.githubusercontent.com/yzw15/sse-keepalive-fix/main/install.ps1 | iex
```

### Run Directly via `uvx` (No Install Needed)

```bash
uvx --from git+https://github.com/yzw15/sse-keepalive-fix sse-keepalive-fix auto
```

---

## Final 3 Clicks in Clash Verge Rev UI

The command automatically backs up your existing `Script.js` & `Merge.yaml`, registers a fresh personal free Cloudflare WARP keypair, and validates the generated config with `verge-mihomo -t`. Finish with 3 clicks in Clash Verge Rev:

1. **Profiles** -> **Global Extend Script** -> click **Save** (compiles `Script.js` into live config).
2. **Proxies** -> switch mode to **Rule** -> confirm:
   - **`WARP-中转前置`** = a **US or Japan** node (avoid SG/DE/HK — see GeoIP note below).
   - **`AI-长连接保活`** = **`WARP-SSE保活`**.
3. **Settings** -> **TUN Mode** (gear icon) -> set **Stack** to **`System`** -> **Save**.

Verify end-to-end 135s silent survival:

```bash
sse-keepalive-fix check-region
sse-keepalive-fix verify --proxy 127.0.0.1:7897
```

---

## Why This Happens & How It Works

During deep thinking or complex tool-call generation, AI agents hold an HTTPS/HTTP2 SSE stream open silently for >60 seconds. Many commercial proxy relays (Trojan / Xray / Nginx stream / HAProxy) enforce a **60-second application-layer idle timeout (`connIdle = 60s`)**:

- Standard Go/Node HTTP/2 clients do not emit HTTP/2 `PING` frames during idle SSE reads.
- TCP Keepalive (`keep-alive-idle`) sends 0-byte TCP ACKs that **do not reset** an upstream application-layer idle timer.
- At **59.5–59.9s**, the upstream relay sends a raw TCP `FIN` -> your agent hits `stream reading error: unexpected EOF`.

```text
AI Agent (Antigravity / Codex / Claude Code / Cursor)
   │  End-to-End TLS 1.3 + HTTP/2 SSE (100% untouched, zero MITM)
   ▼
Clash Verge Rev / Mihomo (Rule Mode + TUN System Stack)
   │  Routes only AI domains (googleapis.com, openai.com, anthropic.com...)
   ▼
WARP-SSE保活 (Mihomo native WireGuard, persistent-keepalive = 20s)
   │  Sends real 32B encrypted UDP keepalive every 20s -> resets 60s timer!
   ▼  dialer-proxy (US / Japan relay — Google GeoIP eligible)
Your Existing Proxy Node (udp: true)  ──►  Cloudflare Edge  ──►  AI API
```

### Real-World Benchmark (`daily-cloudcode-pa.googleapis.com`)

| Setup | Silent HTTP/2 Hold | Result |
| :--- | :--- | :--- |
| Existing Trojan node (TUN `gvisor` or HTTP proxy `7897`) | 59.5s | `EOF` (disconnected) |
| Existing Trojan node + Mihomo `keep-alive-idle: 15` | 59.9s | `EOF` (TCP keepalive ignored by L7 timer) |
| **Existing Trojan node (US/JP) + WARP WireGuard chain (`persistent-keepalive: 20`)** | **135.00s+** | **Survived + live HTTP/2 PING ACK** |

---

## CLI Subcommands

| Command | Purpose |
| :--- | :--- |
| `sse-keepalive-fix auto` | One-shot setup: register free WARP + back up & patch Clash Verge Rev |
| `sse-keepalive-fix diagnose --proxy 127.0.0.1:7897` | Empirically isolate 60s upstream idle cutoff vs local TUN bugs |
| `sse-keepalive-fix register-warp` | Generate pure-Python X25519 keys & register a personal free WARP profile |
| `sse-keepalive-fix check-region` | Check Google Gemini GeoIP eligibility |
| `sse-keepalive-fix verify --proxy 127.0.0.1:7897` | 135s completely silent HTTP/2 test + live PING ACK check |
| `sse-keepalive-fix install-clash-verge --output-script ./Script.js` | Export standalone `Script.js` for FlClash / Clash Nyanpasu / other Mihomo clients |

## Important GeoIP Note

When choosing the relay node in **`WARP-中转前置`**:
- **Use US or Japan nodes** (`Google_GL=US` / `Google_GL=JP`) — verified eligible for Google Antigravity & Gemini.
- **Avoid Singapore (`SG`), Germany (`DE`), and Hong Kong (`HK`)** — Google frequently geotags SG WARP IPs as `CN` (`403 LOCATION_NOT_ELIGIBLE`) and DE WARP IPs as `RU`.
- Your existing proxy node must support **UDP relay** (`udp: true`).

## Security & Privacy

- Every user generates their **own** fresh RFC 7748 X25519 WireGuard keypair locally (`~/.config/sse-keepalive-fix/warp_profile.json`, `chmod 600`).
- Zero private keys, proxy passwords, or subscription URLs are stored in this repository.
- Zero TLS interception / zero custom root certificates.

## License

[MIT](./LICENSE)
