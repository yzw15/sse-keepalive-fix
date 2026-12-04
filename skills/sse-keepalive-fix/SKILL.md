---
name: sse-keepalive-fix
description: >-
  Diagnoses and fixes recurring ~60-second SSE streaming unexpected EOF / idle
  disconnect errors during long-running AI agent tasks (Antigravity, Codex,
  Claude Code, Cursor) behind Clash Verge Rev / Mihomo proxies without switching
  subscriptions, by chaining a free Cloudflare WARP WireGuard keepalive tunnel
  over an existing US/JP relay node. Use when the user reports streaming EOF,
  unexpected EOF, SSE disconnect, or ~60s idle timeout errors in long tasks.
---

# SSE Keepalive Fix (60s Upstream Proxy EOF Elimination)

Use this runbook when long-running AI tasks repeatedly fail around **45–115 seconds** with `stream reading error: unexpected EOF`, `SSE disconnected`, or idle timeouts behind Clash Verge Rev / Mihomo.

For the full network theory and empirical proof, read [references/root-cause.md](./references/root-cause.md). For manual templates, see [references/clash-verge-templates.md](./references/clash-verge-templates.md).

## Workflow

### Step 1: Isolate the Root Cause Empirically

Do not guess between TUN stack bugs, Google/OpenAI server issues, and upstream proxy timeouts. Run the concurrent probe script:

```bash
python3 ./scripts/sse_keepalive.py diagnose --proxy 127.0.0.1:7897 --wait 75
```

Interpret the verdict:
- **Upstream 60s L7 idle timeout** (`TUN`, `Proxy`, `1.1.1.1`, and `api.openai.com` all drop at ~59.5–59.9s while `H2Ping15s` survives): proceed to **Step 2**.
- **TUN-only drop** (`TUN` drops while `Proxy` survives): switch Clash Verge TUN stack from `gvisor` to `system` (Settings -> TUN Mode -> gear icon -> Stack: `System`).
- **All probes survive**: the issue is not a 60s proxy cutoff; check local Wi-Fi/DNS flapping or macOS sleep settings (`pmset -g`).

### Step 2: Register Free Cloudflare WARP & Install Clash Verge Chain

Generate a fresh per-user free Cloudflare WARP WireGuard keypair and install the idempotent Clash Verge Rev Global Extend Script (`Script.js`) + `Merge.yaml` (existing files are automatically backed up with timestamps, and validated with `verge-mihomo -t` if present):

```bash
python3 ./scripts/sse_keepalive.py install-clash-verge
```

> Use `--dry-run` first to preview changes, or `--output-script ./Script.js` if the user uses another Mihomo client (FlClash, Clash Nyanpasu, etc.).

### Step 3: Activate in Clash Verge Rev UI (Important)

Clash Verge Rev caches runtime settings in memory and does **not** re-run `Script.js` on a simple "Restart Core". Guide the user to perform these 3 quick UI clicks:

1. **Profiles -> Global Extend Script -> Save** (compiles `Script.js` into `clash-verge.yaml`).
2. **Proxies -> switch mode to `Rule`** and verify:
   - `WARP-中转前置` selects a **US or Japan** relay node.
   - `AI-长连接保活` selects **`WARP-SSE保活`**.
3. **Settings -> TUN Mode (gear icon) -> Stack: `System` -> Save**.

> **Critical GeoIP Pitfall**: Never use Singapore (`SG`), Germany (`DE`), or Hong Kong (`HK`) as the `WARP-中转前置` relay for Google Antigravity / Gemini. Google frequently geotags SG WARP IPs as `CN` (`LOCATION_NOT_ELIGIBLE`) and DE WARP IPs as `RU`. Always prefer **US** (`Google_GL=US`) or **JP** (`Google_GL=JP`).

### Step 4: Verify Region Eligibility & 135s Silent Survival

1. Confirm Google recognizes the active WARP exit as an eligible country:

```bash
python3 ./scripts/sse_keepalive.py check-region
```

2. Run a live 135-second completely silent HTTP/2 verification (zero HTTP/2 PINGs) followed by a live PING ACK check:

```bash
python3 ./scripts/sse_keepalive.py verify --proxy 127.0.0.1:7897 --wait 135
```

Only consider the fix complete when `check-region` reports `ELIGIBLE (OK)` and `verify` prints `PASS` with `SURVIVED 135.00s SILENT + LIVE PING ACK`.
