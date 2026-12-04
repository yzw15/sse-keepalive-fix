# Root Cause Analysis: Why Long AI SSE Tasks Hit 60s `unexpected EOF`

## 1. The Exact Mechanism

Long-running AI coding agents (Antigravity, Codex, Claude Code, Cursor) stream responses over **HTTPS + HTTP/2 + Server-Sent Events (SSE)** (e.g. `POST /v1internal:streamGenerateContent?alt=sse`).

During deep reasoning or large tool-call generation, the stream frequently goes quiet for **> 60 seconds** while the model thinks. Many commercial proxy relays (Trojan / Xray / Nginx stream / HAProxy) enforce a **60-second application-layer idle timeout** (`connIdle = 60` or `proxy_timeout 60s`):

1. Go's standard `http2.Transport` defaults to `ReadIdleTimeout = 0` — it does **not** send HTTP/2 `PING` frames while waiting for SSE chunks.
2. Local or Mihomo **TCP Keepalive** (`keep-alive-idle: 15`) only sends 0-byte TCP ACK probes on the wire; it does **not** emit application-layer bytes inside the Trojan/TLS stream, so the upstream server's `read()`/`write()` idle timer still expires at **60.0 seconds**.
3. At `t = 59.5s–59.9s`, the upstream proxy server sends a raw TCP `FIN` (no HTTP/2 `GOAWAY` frame) -> Mihomo relays `EOF` -> the AI agent logs `stream reading error: unexpected EOF` and exhausts all retries.

## 2. Controlled Experimental Proof

| Probe Path | Keepalive Mechanism | Observed Result |
| :--- | :--- | :--- |
| Clash TUN (`gvisor`) -> `daily-cloudcode-pa.googleapis.com` | None | `EOF` at **59.90s** |
| Clash TUN (`gvisor`) -> `daily-cloudcode-pa.googleapis.com` | Local TCP Keepalive (15s) | `EOF` at **59.91s** |
| Local HTTP Proxy (`127.0.0.1:7897`, bypassing TUN) | None | `EOF` at **59.42s–59.81s** |
| Isolated Mihomo across 5 nodes / 3 relay domains | Outbound `keep-alive-idle: 15` | `EOF` at **59.46s–59.93s** |
| Unrelated targets (`api.openai.com`, `1.1.1.1`) | None | `EOF` at **59.92s–59.93s** |
| Same TUN + Trojan node | 15s HTTP/2 `PING` (app-layer bytes) | **Survived 135.03s+** |
| Same TUN + Trojan node + **Chained WARP WireGuard (`persistent-keepalive: 20`)** | 20s WireGuard encrypted UDP keepalive | **Survived 135.00s+ silent + live PING ACK** |

## 3. Why Chaining Free Cloudflare WARP Works Without Changing Subscriptions

- Mihomo natively supports `type: wireguard` with `dialer-proxy` (chaining WireGuard UDP through your existing UDP-enabled proxy node) and `persistent-keepalive: 20`.
- Every 20 seconds, WireGuard emits a real 32-byte authenticated keepalive packet through your upstream proxy's UDP tunnel, permanently resetting its 60-second idle timer.
- The inner HTTPS/HTTP2 SSE connection to Google/OpenAI/Anthropic remains **100% end-to-end TLS encrypted** (zero MITM, zero custom CAs, zero binary patching).
- Only AI API domains are routed through the WARP chain; normal web/video traffic stays on your original proxy directly.

## 4. Critical Pitfall: Cloudflare WARP Google GeoIP Mapping

Cloudflare WARP exits at the nearest Cloudflare PoP to your `dialer-proxy` relay. Empirical testing shows Google's GeoIP database maps certain PoPs to restricted countries:

| Relay Region (`WARP-中转前置`) | Cloudflare PoP | Google `GL` Detection | Gemini / Antigravity Status |
| :--- | :--- | :--- | :--- |
| US (`美国US01` / `US02`) | `SLC` (US) | `US` | **Eligible (Recommended)** |
| Japan (`日本JP01`) | `NRT` (JP) | `JP` | **Eligible (Lowest latency in Asia)** |
| Singapore (`新加坡SG02`) | `SIN` (SG) | `CN` | **Blocked (`403 LOCATION_NOT_ELIGIBLE`)** |
| Germany (`德国DE01`) | `FRA` (DE) | `RU` | **Blocked (`RU` geotag)** |
| Hong Kong (`香港HK01`) | `HKG` (HK) | `HK` | **Blocked (HK geo-restricted)** |

Always pin `WARP-中转前置` to a **US** or **Japan** node and confirm with `check-region`.
