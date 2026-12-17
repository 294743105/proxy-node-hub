# Proxy Node Hub

自动筛选免费公开节点、生成 Clash 订阅的小项目。抓取 8 个公开节点源，解析去重，TCP 粗筛，再用 mihomo 发起真实延迟精测，只保留测通的节点，上传到 Cloudflare R2 私有桶，由 Cloudflare Worker 通过带密钥的路径提供订阅。订阅提供两种格式：Clash YAML，以及 Shadowrocket / v2rayN 等客户端用的 Base64 版（链接后加 `/base64`）。

## 两种部署方式，先选一种

| | 方式一：GitHub Actions | 方式二：家里机器（推荐国内用户） |
| --- | --- | --- |
| 测速位置 | GitHub 美国机房 | 你自己家里的网络 |
| 国内可用性 | 差。美国测通的节点，国内大多被墙（实测 100 个只有 2 个能连） | 好。测通的就是你家能连的（实测每轮 8~15 个） |
| 需要什么 | GitHub + Cloudflare 账号 | 一台能常开的旧手机/NAS/小主机 + Cloudflare 账号 |
| 费用 | 免费 | 免费（电费忽略） |

两种方式可以同时部署：家里机器为主力，GitHub 手动触发当备用。Worker 优先发 3 小时内新鲜的家里版（`clash-home.yaml`），家里机器没电/断网时自动退回 GitHub 版（`clash.yaml`），订阅链接不变。

## 工作原理

```text
8 个公开节点源（脚本直连抓取，不依赖任何聚合站）
        ▼
解析协议（Clash / SS / VMess / VLESS / Trojan / Hysteria2 / TUIC）
        ▼
字段校验 → 去重 → TCP 粗筛 → mihomo 真实延迟精测
        ▼
测通的节点 + stats.json
        ▼
Cloudflare R2 私有桶（proxy-nodes）
        ▼
Cloudflare Worker /<订阅密钥>        → Clash 订阅
                     /<订阅密钥>/status → JSON 运行统计
```

实测数据（2026-12，国内家庭宽带）：去重约 2100 个节点 → 家里 TCP 探活只活约 320 个 → mihomo 精测通过 8~15 个，延迟 360~1400 ms。免费源质量就这样，够当备用线路，别指望它替代付费机场。

## 共用准备：Cloudflare R2 + Worker

两种方式都要先做这一步。

### 1. 创建 R2 桶

登录 Cloudflare 控制台 → **R2 Object Storage** → 创建名为 `proxy-nodes` 的桶。保持私有，不要打开公共开发域名。

### 2. 创建只写 R2 的 API Token

Cloudflare 控制台 → My Profile → API Tokens → 创建令牌，权限只给 **Workers R2 Storage: Edit**（或 R2 桶写入）。完整值只显示一次，保存好。家里机器和 GitHub 各建一个，方便单独吊销。

### 3. 部署 Worker

把本仓库的 `worker.js` 部署为 Cloudflare Worker（Wrangler 或控制台粘贴均可）：

1. R2 bucket binding：变量名 `BUCKET`，目标桶 `proxy-nodes`。
2. Worker secret：变量名 `SUB_TOKEN`，值是一段足够长的随机字符串，就是你的订阅密码。
3. 绑定自定义域名，例如 `sub.example.com`。

Wrangler 配置示例：

```toml
name = "proxy-node-hub"
main = "worker.js"
compatibility_date = "2026-12-17"

[[r2_buckets]]
binding = "BUCKET"
bucket_name = "proxy-nodes"
```

订阅链接：`https://你的域名/你的密钥`（Clash YAML）；Shadowrocket / v2rayN 等用 Base64 版：`https://你的域名/你的密钥/base64`；统计：`https://你的域名/你的密钥/status`。根路径返回 404，别人知道域名也拉不到订阅。

### 存储选 KV 还是 R2？推荐 KV

Cloudflare R2 开通需要绑支付卡，很多人没有。**推荐用 Workers KV**：免费版不用绑卡，1GB 存储、每天 1000 次写入，每小时上传几个小文件绰绰有余。两种存储订阅效果完全一样，选一个即可：

| | KV（推荐） | R2 |
| --- | --- | --- |
| 绑卡 | 不用 | 要 |
| Worker 文件 | `worker-kv.js`，binding 名 `SUB_KV` | `worker.js`，binding 名 `BUCKET` |
| 上传方式 | `STORAGE=kv KV_NAMESPACE_ID=xxx ./run-home.sh` | 默认 `./run-home.sh` |
| GitHub Actions | Secrets 另加 `KV_NAMESPACE_ID`，仓库 Variables 设 `STORAGE=kv` | 默认 |

KV 部署步骤：

1. Cloudflare 控制台 → Workers & Pages → KV → 创建命名空间（名字随意，如 `proxy-nodes`），记下 Namespace ID。
2. 部署 `worker-kv.js` 为 Worker，KV binding 变量名 `SUB_KV` 指向该命名空间，secret `SUB_TOKEN` 同前。
3. API Token 权限改给 **Workers KV Storage: Edit**。
4. 家里机器运行时加环境变量：`STORAGE=kv KV_NAMESPACE_ID=你的命名空间ID ./run-home.sh`（定时任务里同样带上）。

## 方式一：GitHub Actions 部署

1. Fork 本仓库。
2. 仓库 **Settings → Secrets and variables → Actions** 添加两个 Secret：`CF_API_TOKEN`（第 2 步的令牌）、`CF_ACCOUNT_ID`（Cloudflare 账号 ID）。
3. **Actions → Update Clash subscription → Run workflow** 手动跑一次，确认 R2 里出现 `clash.yaml` 和 `stats.json`。
4. 想每小时自动跑：在 `.github/workflows/update.yml` 的 `on:` 下加回

   ```yaml
     schedule:
       - cron: '17 * * * *'
   ```

   注意：频率别太高（15 分钟一轮容易被判滥用）；私有仓库 Actions 免费额度 2000 分钟/月，每小时精测不够用，公开仓库不限量。仓库里只有代码和公开源地址，订阅结果在 R2 私有桶，不进仓库。

## 方式二：家里机器部署（国内推荐）

任何能跑 Python 的常开设备都行：旧安卓手机刷 Debian、NAS、树莓派、软路由。**不需要公网 IP**，全程出站连接（抓源、探活、上传 R2）。配置实测：4 核 ARM、2GB 内存足够，一轮约 5 分钟。

### 1. 装依赖

```bash
python3 --version        # 需要 3.9+
python3 -m pip install --user pyyaml   # 没有 pip3 就用 python3 -m pip
which curl flock
```

### 2. 放脚本和令牌

把 `filter_nodes.py` 和 `run-home.sh` 放到同一目录（例如 `~/proxy-home/`），然后：

```bash
echo '你的R2只写令牌' > ~/.proxy-home-token
chmod 600 ~/.proxy-home-token
# 编辑 run-home.sh，把 CF_ACCOUNT_ID 换成你的 Cloudflare 账号 ID
# 或运行时传环境变量 CF_ACCOUNT_ID=xxxx ./run-home.sh
```

### 3. 先手动跑一轮验证

```bash
cd ~/proxy-home
MAX_DELAY_MS=2000 python3 filter_nodes.py
cat stats.json   # 看 tcp_alive / precision_passed / degraded
```

国内延迟普遍偏高，家里版建议 `MAX_DELAY_MS=2000`（默认 1000 会把能连的 1100~1300ms 节点筛掉）。`degraded: false` 且 `precision_passed` 大于 0 就是真精测成功。

### 4. 设每小时定时

有 systemd 的系统（Debian/Ubuntu 等），用 user timer，不需要 root：

```bash
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/proxy-home.service <<'EOF'
[Unit]
Description=proxy-node-hub home runner
[Service]
Type=oneshot
ExecStart=/home/你的用户名/proxy-home/run-home.sh
EOF
cat > ~/.config/systemd/user/proxy-home.timer <<'EOF'
[Unit]
Description=hourly proxy-node-hub home runner
[Timer]
OnCalendar=*:23
Persistent=true
[Install]
WantedBy=timers.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now proxy-home.timer
loginctl enable-linger $USER   # 没登录也跑
```

没有 systemd 就用 crontab：`23 * * * * ~/proxy-home/run-home.sh`。

`run-home.sh` 的保护逻辑：精测降级或可用节点少于 3 个时不上传，保留上一轮订阅；文件锁防止两轮重叠。

### 5. 可选：远程维护

机器在家里没公网 IP，想远程 SSH 维护可以用 Cloudflare Tunnel 把 22 端口映射成一个子域名（`cloudflared access ssh` 连接）。注意：知道该子域名的人就能尝试 SSH 登录，务必用强密码或只留公钥登录。

## 配置项

- 延迟上限：环境变量 `MAX_DELAY_MS`（默认 1000，家里版建议 2000）。
- 保留数量：`filter_nodes.py` 中精测和降级分支的 `[:100]`。
- 节点源：`filter_nodes.py` 顶部 `SOURCES` 列表，格式 `(名称, URL, 格式)`，格式可用 `clash` / `base64` / `uri`。源站跑路了换一行就行。
- 抓源镜像：`raw.githubusercontent.com` 拉不到时脚本自动走 `MIRRORS` 里的 GitHub 镜像兜底，可自行增删。
- 亚洲优先、排除 CN：脚本按 IP 归属地把亚洲节点排前面，CN 节点直接排除（国内节点当代理没意义），SS 协议最多保留 25 个（免费源里 SS 多为欧美节点，国内基本连不上）。

## 安全说明

- `SUB_TOKEN` 等同订阅密码，不要发布、截图或提交到仓库；泄露后立即更换 Worker secret。
- R2 桶保持私有；令牌只给 R2 写权限，家里和 GitHub 分开建。
- 免费公开节点不受本项目控制，可能记录流量、失效或被滥用。不要用免费节点传密码、支付等敏感信息。

## 常见问题

### `stats.json` 里 `degraded` 是 `true`？

mihomo 下载或启动失败，本轮按 TCP 耗时排序降级。看 `degraded_reason` 定位：常见是下载到了错误架构的包（脚本已按 amd64/arm64 自动选 `.gz` 版）、网络拉不到 GitHub（已加镜像兜底）。

### mihomo 报 `Parse config error`？

脚本先丢弃缺必填字段的节点（vmess 缺 `cipher` 会自动补 `auto`）；仍报错会按日志定位坏节点剔除重试，最多 20 次。

### 家里版可用节点只有十来个，正常吗？

正常。免费源在国内存活率就这么低。订阅里有 AUTO 自动测速组，Clash 会自己挑能用的。想要更多只能加节点源，或接受它就是个备用线路。

### 订阅返回 404 或 503？

404 是域名/路径/密钥不对；503 是 R2 还没上传过。先手动跑一轮，再查 Worker 的 `BUCKET` 绑定。

## 免责声明

本项目仅用于学习和网络连通性测试，节点来自公开互联网，作者不保证其合法性、可用性、安全性、速度或稳定性。使用者须自行遵守所在地法律、网络服务商规定和节点提供方条款，并对使用本项目产生的一切后果负责。

## License

MIT

## 用 AI 智能体部署

现在很多人把部署交给 AI 智能体（Muse、Codex、Cursor 等）。把下面这段话连同仓库链接发给你的智能体，它就能照着做；每一步的验收标准也写好了，做完让它逐项汇报，不要只听它说"成功"。

```text
帮我部署这个项目：<仓库链接>
要求：
1. 先读 README，按"家里机器"方式部署（我在国内，GitHub Actions 测速没用），
   除非我没有常开设备，才用 GitHub Actions 方式。
2. Cloudflare 部分：建 R2 桶 proxy-nodes（私有）、建只写 R2 的 API Token、
   部署 worker.js（binding 名 BUCKET、secret 名 SUB_TOKEN 用随机长字符串）。
   Token 和订阅密钥不要写进任何仓库文件，不要发到公开渠道。
3. 家里机器部分：装 python3 + PyYAML，把 filter_nodes.py 和 run-home.sh
   放到 ~/proxy-home，令牌写 ~/.proxy-home-token 并 chmod 600，
   run-home.sh 里的账号 ID 换成我的。
4. 先手动跑一轮 MAX_DELAY_MS=2000 python3 filter_nodes.py，
   把 stats.json 的 tcp_alive / precision_passed / degraded 发我看；
   degraded 必须是 false 才算精测成功，是 true 就按 degraded_reason 修，
   不要拿降级结果糊弄我。
5. 设每小时定时（systemd user timer 或 crontab），确认下一次触发时间。
6. 最后把订阅链接发我，并验证：根路径 404、密钥路径 200 且是 Clash YAML、
   /status 能返回统计。验证要用真实请求，不要只看配置。
7. 涉及花钱、绑卡、删东西、改我现有服务的操作，先停下来问我。
```

智能体部署的常见坑（提前告诉它能少走弯路）：

- mihomo 下载要按机器架构选 `.gz` 包（amd64/arm64），选到 `.deb`/`.rpm` 会报 `Exec format error`。
- vmess 节点缺 `cipher` 字段会拖崩 mihomo 配置解析，脚本已自动补 `auto`，别删这段逻辑。
- 国内拉 `raw.githubusercontent.com` 经常失败，脚本已带镜像兜底；智能体自己下东西也要注意。
- 延迟上限家里版用 2000ms，不要用默认 1000ms。
- 验收看真实数字：`precision_passed` 是几就是几，十来个是正常水平，不要为了凑数放宽到把测不通的也放进来。
