# TG SOCKS5 Pool

自动收集公开发布的 SOCKS5 节点，做协议握手、Telegram 目标连通性和下载速度测试，按质量生成 Telegram 一键导入链接。

## 设计原则
- 只读取公开代理列表；只对列表中的 `IP:PORT` 做 SOCKS5 握手，不扫描网段、不爆破账号密码。
- 节点必须能通过 SOCKS5 CONNECT 到 `api.telegram.org:443` 才算 Telegram 可用。
- GitHub Actions runner 的测试结果标记为 `runner`，不能冒充中国电信/联通/移动。
- 真正三网结果需自行部署在三家运营商网络中的探针服务，并在仓库 Actions Secrets 设置 `TELECOM_PROBE_URL`、`UNICOM_PROBE_URL`、`MOBILE_PROBE_URL`。探针接收 POST JSON：`{"proxies":["1.2.3.4:1080"]}`，返回 `{"carrier":"telecom","results":[{"proxy":"1.2.3.4:1080","ok":true,"latency_ms":80,"speed_mbps":4.2}]}`。探针应只测试传入清单，不做端口扫描。
- 公共代理不可信；不要通过代理登录敏感账户。优先使用自建节点。

## 本地运行
```bash
python -m pip install -r requirements.txt
python scripts/pool.py --output docs
``

## GitHub Actions
工作流每 30 分钟更新一次 `docs/data.json` 和 `docs/index.html`。在仓库 Settings → Pages 中选择 GitHub Actions 作为发布源。若未配置三家探针，页面会明确显示“仅 GitHub runner 单出口测试”。

## Telegram 一键配置
每个节点生成 `https://t.me/socks?server=HOST&port=PORT` 链接。手机安装 Telegram 后点击链接并确认添加即可；仅展示通过 Telegram 目标连通性测试的节点。
