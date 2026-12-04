# sse-keepalive-fix（AI 长任务 SSE 60 秒断流超时一键修复工具）

[English Documentation (README.md)](./README.md)

**一条命令、零第三方依赖、不换梯子、零 MITM，彻底解决 Antigravity / Codex / Claude Code / Cursor 跑长任务时遇到的 `stream reading error: unexpected EOF`（约 60 秒静默断流超时）问题。**

---

## 一、 一键安装并修复

### 方式 1：直接发给你的 AI Agent（最省事，复制即用）

把下面这段话直接发给 **Antigravity / Claude Code / Codex / Cursor**：

```text
请根据 https://github.com/yzw15/sse-keepalive-fix 帮我一键修复长任务 60 秒 SSE 断流超时 (unexpected EOF) 问题：
1. 根据我的系统执行一键安装脚本（macOS/Linux 执行 `curl -fsSL https://raw.githubusercontent.com/yzw15/sse-keepalive-fix/main/install.sh | bash`，Windows PowerShell 执行 `irm https://raw.githubusercontent.com/yzw15/sse-keepalive-fix/main/install.ps1 | iex`）。
2. 安装完成后提醒我在 Clash Verge Rev 界面完成 3 步激活（订阅 -> 全局扩展脚本 -> 保存；代理切规则模式并确认 `WARP-中转前置` 选美/日节点、`AI-长连接保活` 选 `WARP-SSE保活`；设置 -> TUN 堆栈改 `System` -> 保存），并等我回复确认。
3. 我确认后，帮我运行 `sse-keepalive-fix check-region` 和 `sse-keepalive-fix verify --proxy 127.0.0.1:7897` 完成地区合规性与 135 秒静默断流验收。
```

### 方式 2：手动在终端运行

只需 **Python 3.9+**（纯标准库实现，不安装任何第三方包）。

### macOS / Linux

```bash
curl -fsSL https://raw.githubusercontent.com/yzw15/sse-keepalive-fix/main/install.sh | bash
```

> 先预览不改配置：`... | bash -s -- --dry-run`  
> 仅安装命令行工具暂不修改配置：`... | bash -s -- --no-run`

### Windows（PowerShell）

```powershell
irm https://raw.githubusercontent.com/yzw15/sse-keepalive-fix/main/install.ps1 | iex
```

### 通过 `uvx` 免安装直接运行

```bash
uvx --from git+https://github.com/yzw15/sse-keepalive-fix sse-keepalive-fix auto
```

---

## 二、 Clash Verge Rev 界面最后 3 下点击（约 10 秒）

脚本会自动带时间戳备份你原本的 `Script.js` 和 `Merge.yaml`、为你本地注册免费 Cloudflare WARP 凭证，并用 `verge-mihomo -t` 校验语法无误。运行完后在 Clash Verge Rev 点 3 下即可激活：

1. 左侧 **「订阅」** -> **「全局扩展脚本」** -> 点击 **「保存」**（触发编译生效）。
2. 左侧 **「代理」** -> 顶部切到 **「规则 (Rule)」** 模式，并确认：
   - **`WARP-中转前置`**：选择 **美国** 或 **日本** 节点（避开新加坡/德国/香港，见下方避坑表）；
   - **`AI-长连接保活`**：选择 **`WARP-SSE保活`**。
3. 左侧 **「设置」** -> **「虚拟网卡模式 (TUN)」** 右侧齿轮 -> 将 **堆栈 (Stack)** 改为 **`System`** -> **保存**。

### 一键验收（地区合规 + 135 秒完全静默零断流）

```bash
sse-keepalive-fix check-region
sse-keepalive-fix verify --proxy 127.0.0.1:7897
```

---

## 三、 问题根因与原理解析

AI Agent 跑长任务时通过 **HTTPS + HTTP/2 + SSE** 维持长连接。深度思考超过 60 秒无数据推送时，大量机场节点/中转端（Trojan / Xray / Nginx stream / HAProxy）的 **60 秒应用层空闲超时（`connIdle = 60s`）** 会直接发 TCP `FIN` 断开连接：

- 客户端默认不发 HTTP/2 `PING`；
- 本地或 Mihomo 的 **TCP Keepalive 只发 0 字节空 ACK**，无法重置上游服务端的应用层空闲计时器；
- 结果就是在第 **59.5–59.9 秒** 精确报错 `unexpected EOF`。

```text
AI 客户端（Antigravity / Codex / Claude Code / Cursor）
   │  全程端到端 TLS 1.3 加密（零 MITM、不装自签名证书、不改客户端）
   ▼
Clash Verge Rev / Mihomo（规则模式 + TUN System 协议栈）
   │  仅将 googleapis.com / openai.com / anthropic.com 等 AI 域名分流
   ▼
WARP-SSE保活（Mihomo 原生 WireGuard，persistent-keepalive = 20s）
   │  每 20 秒发送真实 32B 加密 UDP 心跳 -> 持续重置机场 60 秒空闲计时器！
   ▼  dialer-proxy（美/日节点前置，避开 SG/DE/HK 地区误判）
你现有的代理节点（需支持 udp: true） ──► Cloudflare 边缘 ──► AI API
```

### 实测对照数据（目标：`daily-cloudcode-pa.googleapis.com`）

| 链路方案 | 完全静默存活时长 | 结果 |
| :--- | :--- | :--- |
| 原 Trojan 节点（走 TUN `gvisor` 或 HTTP 代理 `7897`） | 59.5s | 强制 `EOF` 断流 |
| 原 Trojan 节点 + Mihomo `keep-alive-idle: 15` | 59.9s | 依然 `EOF`（空 ACK 无法重置 L7 计时） |
| **原 Trojan 节点（美/日）+ WARP WireGuard 链式保活（`persistent-keepalive: 20`）** | **135.00s+** | **零断流 + 第 135 秒 PING 正常 ACK** |

---

## 四、 避坑提示（Google GeoIP 地区误判）

| 前置节点地区（`WARP-中转前置`） | Cloudflare PoP | Google 识别地区 (`GL`) | Antigravity / Gemini 可用性 |
| :--- | :--- | :--- | :--- |
| **美国** | `SLC` (US) | `US` | **可用（推荐）** |
| **日本** | `NRT` (JP) | `JP` | **可用（亚洲低延迟）** |
| 新加坡 | `SIN` (SG) | `CN` | 不可用（报 `403 LOCATION_NOT_ELIGIBLE`） |
| 德国 | `FRA` (DE) | `RU` | 不可用（误标 `RU`） |
| 香港 | `HKG` (HK) | `HK` | 不可用（香港地区受限） |

## 五、 全部 CLI 子命令

| 命令 | 说明 |
| :--- | :--- |
| `sse-keepalive-fix auto` | 一键注册免费 WARP 并备份写入 Clash Verge Rev 配置 |
| `sse-keepalive-fix diagnose --proxy 127.0.0.1:7897` | 对比诊断 60 秒上游断流与本地 TUN 问题 |
| `sse-keepalive-fix register-warp` | 仅生成本地 X25519 密钥对并注册个人免费 WARP 凭证 |
| `sse-keepalive-fix check-region` | 检测 Google Gemini 地区合规性 |
| `sse-keepalive-fix verify --proxy 127.0.0.1:7897` | 135 秒完全静默 + 最终 HTTP/2 PING ACK 验收 |
| `sse-keepalive-fix install-clash-verge --output-script ./Script.js` | 导出独立 `Script.js` 供 FlClash / Clash Nyanpasu 等客户端使用 |

## 六、 隐私与安全说明

- 本仓库**不包含任何私钥、代理密码或订阅链接**；每位用户在本地运行时都会向 Cloudflare 官方接口独立注册自己的免费 WARP 密钥对（权限 `0600`）。
- 前置节点需支持 UDP 转发（`udp: true`）。

## License

[MIT](./LICENSE)
