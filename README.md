# TG SOCKS5 Pool（GitHub-only）

全部流程在 GitHub 仓库内完成：GitHub Actions 定时收集公开 SOCKS5 列表、由三个独立 GitHub-hosted Runner 并行测试 Telegram 连通性和下载速度、合并排名、更新 GitHub Pages，并生成 Telegram 一键添加链接。

## 自动化功能
- 每 30 分钟自动运行，也可在 Actions 手动触发。
- 三个独立 GitHub-hosted Runner 并行执行同一套检测。
- 测试 SOCKS5 no-auth 握手及 `api.telegram.org:443` CONNECT。
- 通过独立 SOCKS5 隧道测试下载速度，按延迟升序、速度降序排名。
- 合并三个 Runner 的有效结果，以中位数减少单次波动。
- 输出 `docs/data.json` 和手机端页面 `docs/index.html`。
- Telegram 一键链接：`https://t.me/socks?server=HOST&port=PORT`。

## 重要的网络限制
这是一套纯 GitHub 托管方案，不需要用户购买服务器、配置 SSH、部署 Docker 或填写运营商探针 Secrets。

但 GitHub-hosted Runner 不是中国电信、联通、移动的网络探针。三个并行 Runner 只是三次独立云端运行，GitHub 不保证它们分别从三家中国运营商出口联网。因此结果会标记为 GitHub Runner 抽样，绝不伪装成真实三网实测。

如果要求真实三网出口测量，必须有处于对应运营商网络中的外部探针或运营商网络测量服务；仅靠 GitHub 托管资源无法凭空获得这三种接入网络。

## 启用
1. 合并本项目 PR 到默认分支。
2. 仓库 Settings → Pages → Build and deployment → Source 选择 GitHub Actions。
3. Actions 页面启用工作流；随后每 30 分钟自动更新。

不需要配置任何 Actions Secrets。
