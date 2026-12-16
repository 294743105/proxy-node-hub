# Proxy Node Hub

Proxy Node Hub 是一个自动更新的 Clash 订阅项目。GitHub Actions 每小时抓取 8 个公开节点源，解析并去重，先做 TCP 连通性粗筛，再用 mihomo 发起真实延迟测试，最多保留 100 个延迟不超过 1000 ms 的节点。生成的 `clash.yaml` 和 `stats.json` 上传到 Cloudflare R2 私有桶，Cloudflare Worker 通过订阅密钥安全提供访问。

## 工作原理

```text
8 个公开节点源
        │ 每小时由 GitHub Actions 触发
        ▼
解析协议（Clash / SS / VMess / VLESS / Trojan / Hysteria2 / TUIC）
        ▼
字段校验 → 去重 → TCP 粗筛 → mihomo 延迟精测（≤ 1000 ms）
        ▼
最多 100 个节点 + stats.json
        ▼
Cloudflare R2 私有桶（proxy-nodes）
        ▼
Cloudflare Worker /<订阅密钥>      → Clash 订阅
                     /<订阅密钥>/status → JSON 运行统计
```

## 功能

- 每小时自动更新，也支持在 Actions 页面手动运行。
- 支持 Clash YAML、Base64 订阅和常见 URI 节点格式。
- 精测前校验各协议必填字段；mihomo 配置解析失败时按日志定位坏节点并自动剔除，最多重试 20 次。
- TCP 或 mihomo 不可用时保留可用结果并在 `stats.json` 标记 `degraded: true`。
- R2 桶保持私有，Worker 只接受包含订阅密钥的路径。
- `/订阅密钥/status` 返回最新 `stats.json`，方便查看抓取数量、探活数量、延迟和降级原因。

## 快速开始

### 1. Fork 本仓库

点击 GitHub 页面右上角 **Fork**，将项目复制到自己的账号下。后续 Actions、R2 上传和 Worker 都在你的副本中运行。

### 2. 创建 Cloudflare R2 桶

1. 登录 Cloudflare 控制台，打开 **R2 Object Storage**。
2. 创建名称为 `proxy-nodes` 的桶，区域按账号默认设置即可。
3. 不要公开桶，也不要打开公共开发域名；订阅由 Worker 读取私有对象。

### 3. 创建只允许写入 R2 的 API Token

在 R2 的 API Tokens 页面创建令牌，权限选择只给目标 `proxy-nodes` 桶写入对象的权限（不需要账号管理、Worker 或读取权限）。保存生成的 Token；完整值只会显示一次。

### 4. 配置 GitHub Secrets

打开你 Fork 后仓库的 **Settings → Secrets and variables → Actions**，新增以下两个 Repository secrets：

| Secret | 值 |
| --- | --- |
| `CF_API_TOKEN` | 第 3 步创建的 R2 写入令牌 |
| `CF_ACCOUNT_ID` | Cloudflare 账号 ID |

工作流会使用这两个 Secret 将 `clash.yaml` 和 `stats.json` 写入 `proxy-nodes` 桶。

### 5. 部署 Worker

将本仓库的 `worker.js` 部署为 Cloudflare Worker，可以使用 Wrangler，也可以在控制台的 Worker 编辑器中直接粘贴代码。

1. 创建 R2 bucket binding，变量名必须是 `BUCKET`，目标桶选择 `proxy-nodes`。
2. 创建 Worker secret，变量名必须是 `SUB_TOKEN`，值设置为一段足够长、随机且只由你保存的密钥。
3. 绑定一个自定义域名（例如 `sub.example.com`）。Worker 路由和域名配置由 Cloudflare 控制台管理。

Wrangler 配置示例（把账号和密钥放在本地环境或 Secret 中）：

```toml
name = "proxy-node-hub"
main = "worker.js"
compatibility_date = "2026-12-17"

[[r2_buckets]]
binding = "BUCKET"
bucket_name = "proxy-nodes"
```

部署后确认 Worker 能访问 R2；`SUB_TOKEN` 不要写进这个文件或提交到 Git。

### 6. 手动运行一次 Actions

进入仓库的 **Actions → Update Clash subscription → Run workflow**，手动运行一次。任务完成后应在 R2 中看到 `clash.yaml` 和 `stats.json`。如果没有节点，脚本会保留上一份订阅；首次运行会生成只含 `DIRECT` 的配置。

### 7. 填入 Clash 订阅链接

将下面的地址替换成你的域名和密钥，添加到 Clash 的订阅设置：

```text
https://你的域名/你的密钥
```

查看运行统计：

```text
https://你的域名/你的密钥/status
```

## 配置项

- 延迟上限：编辑 `filter_nodes.py` 中 `precise_probe` 的 `delay <= 1000` 条件。
- 保留数量：编辑 `filter_nodes.py` 中精测和降级分支的 `[:100]`。
- 更新频率：编辑 `.github/workflows/update.yml` 的 `schedule.cron`。默认是每小时第 17 分钟运行一次；Actions 频率不要设置过高。
- 节点源：编辑 `filter_nodes.py` 顶部的 `SOURCES` 列表，按 `(名称, URL, 格式)` 添加或替换来源。格式可用 `clash`、`base64` 或 `uri`。

## 安全说明

- `SUB_TOKEN` 等同于订阅密码。不要发布、截图或提交到仓库；泄露后请立即更换 Worker secret。
- R2 桶应保持私有，GitHub Actions 的 `CF_API_TOKEN` 只授予目标 R2 桶写权限。
- 免费公开节点来源不受本项目控制，可能记录流量、注入内容、失效或被滥用。不要通过免费节点传输密码、支付信息或其他敏感数据。

## 常见问题

### `stats.json` 里的 `degraded` 是 `true`，怎么办？

这表示 mihomo 下载或启动失败，脚本暂时按 TCP 探活耗时排序生成结果。打开 `/你的密钥/status` 查看 `degraded_reason`，并检查 Actions 日志。下一轮运行会重新尝试 mihomo。

### mihomo 报 `Parse config error` 怎么办？

脚本会先丢弃缺少协议必填字段的节点；如果仍有配置错误，会从日志识别 `proxy N`，移除对应节点后重试，最多 20 次。若最终无法启动，会按降级逻辑继续并在统计中记录原因。

### 为什么 Actions 不能设置得太频繁？

公开源、GitHub Actions、Cloudflare API 和 mihomo 下载都可能有速率限制。频率过高还可能被上游判定为滥用。建议保持默认每小时一次。

### 订阅返回 404 或 503？

404 通常是域名、路径或 `SUB_TOKEN` 不一致；503 表示 R2 尚未上传对应对象。先手动运行一次 Actions，再检查 Worker 的 `BUCKET` 绑定和 R2 桶名称。

## 免责声明

本项目仅用于学习和网络连通性测试，节点来自公开互联网，作者不保证其合法性、可用性、安全性、速度或稳定性。使用者须自行遵守所在地法律、网络服务商规定和节点提供方条款，并对使用本项目产生的一切后果负责。
