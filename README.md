# 免费代理 Clash 订阅

这个项目每 15 分钟从 8 个公开代理源抓取节点，解析 Clash YAML、VLESS、VMess、Trojan、Shadowsocks、Hysteria2 和 TUIC，先做 TCP 连通性粗筛，再用 mihomo 测试真实代理延迟，生成 `clash.yaml` 与 `stats.json`。

订阅地址格式如下，把占位符替换成自己的 GitHub 用户名和仓库名：

```text
https://raw.githubusercontent.com/<user>/<repo>/main/clash.yaml
```

工作流由 GitHub Actions 的 `*/15 * * * *` 定时任务触发，也可以手动运行。每轮最多保留 100 个节点，只保留 mihomo 延迟不超过 1000ms 的节点；TCP 探活最多并发 300 个，精测最多并发 50 个。mihomo 下载或启动失败时会降级为按 TCP 探活耗时排序的结果，并在 `stats.json` 中将 `degraded` 标为 `true`。

当某一轮没有可用节点时，脚本会保留已有的 `clash.yaml`；仓库第一次运行且没有旧文件时，会写入只包含 `DIRECT` 的最小配置。`stats.json` 会记录时间、每个源的抓取和解析数量、去重数、探活数、精测通过数、最终保留数、中位延迟以及是否为空或降级。

免费节点的可用性、速度、稳定性和安全性都无法保证，请勿通过免费节点传输敏感信息，并自行遵守当地法律及服务条款。
