# Clash Verge Rev / Mihomo Configuration Templates

## 1. Global Merge Template (`profiles/Merge.yaml`)

```yaml
profile:
  store-selected: true

keep-alive-idle: 15
keep-alive-interval: 15
disable-keep-alive: false
```

## 2. Recommended TUN Settings (Clash Verge UI -> Settings -> TUN Mode)

```yaml
tun:
  enable: true
  stack: system   # Prefer `system` over `gvisor` on macOS for long-lived streams
  auto-route: true
  auto-detect-interface: true
  dns-hijack:
    - any:53
```

## 3. WireGuard Chain Node Structure (Generated into `profiles/Script.js`)

Run `python3 scripts/sse_keepalive.py register-warp` to generate your own unique `private-key`, `ip`, `reserved`, and `server` values — never share private keys publicly.

```yaml
- name: WARP-SSE保活
  type: wireguard
  server: 162.159.192.2
  port: 2408
  ip: 172.16.0.2
  private-key: <YOUR_GENERATED_PRIVATE_KEY>
  public-key: bmXOC+F1FxEMF9dyiK2H5/1SUtzH0JuVo51h2wPfgyo=
  reserved: [<B0>, <B1>, <B2>]
  udp: true
  mtu: 1280
  remote-dns-resolve: true
  dns: [1.1.1.1, 8.8.8.8]
  dialer-proxy: WARP-中转前置
  persistent-keepalive: 20
```

## 4. Prepended Rules

```yaml
rules:
  - AND,((NETWORK,UDP),(DST-PORT,443)),REJECT
  - DOMAIN-SUFFIX,googleapis.com,AI-长连接保活
  - DOMAIN-SUFFIX,openai.com,AI-长连接保活
  - DOMAIN-SUFFIX,chatgpt.com,AI-长连接保活
  - DOMAIN-SUFFIX,anthropic.com,AI-长连接保活
  - DOMAIN-SUFFIX,claude.ai,AI-长连接保活
```
