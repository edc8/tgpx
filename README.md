# TG SOCKS5 Pool

自动收集公开发布的 SOCKS5 节点，做 Telegram 连通性和下载速度测试，并生成 Telegram 一键配置链接。

## 设计原则
- 只读取公开代理列表；只测试来源明确发布或请求清单中给出的 IP:PORT，不扫描网段、不猜测账号密码。
- 节点必须通过 SOCKS5 CONNECT 到 `api.telegram.org:443` 才算 Telegram 可用。
- GitHub Actions runner 结果标记为 `runner`，不会冒充中国电信/联通/移动。
- 真正三网测试必须分别部署在三家运营商实际网络中的三台设备/服务器上。三台机器可以是你自己的云主机、家庭宽带设备或其他可控 Linux 主机，但出口网络必须确实不同且属于对应运营商。
- 公共代理不可信；不要通过代理登录敏感账户。优先使用自建节点。

## 三网探针自动部署

仓库提供 Docker 探针服务，以及 GitHub Actions 的 SSH 一键部署工作流。每个运营商节点只需配置一次 SSH 连接和 Token；勾选部署项后，工作流会自动更新代码、写入对应运营商标签与 Token、构建并重启容器。

### SSH 自动部署所需 Secrets

每家运营商分别配置以下 Repository secrets（不要复用不同运营商的 Token）：

| 电信 | 联通 | 移动 |
|---|---|---|
| `TELECOM_SSH_HOST` | `UNICOM_SSH_HOST` | `MOBILE_SSH_HOST` |
| `TELECOM_SSH_USER` | `UNICOM_SSH_USER` | `MOBILE_SSH_USER` |
| `TELECOM_SSH_KEY` | `UNICOM_SSH_KEY` | `MOBILE_SSH_KEY` |
| `TELECOM_SSH_PORT` | `UNICOM_SSH_PORT` | `MOBILE_SSH_PORT` |
| `TELECOM_PROBE_TOKEN` | `UNICOM_PROBE_TOKEN` | `MOBILE_PROBE_TOKEN` |

SSH 用户必须能运行 Docker Compose。主机需要提前安装 Docker Engine、Docker Compose 插件，并允许 GitHub Actions runner 通过 SSH 访问。SSH 端口默认 22。

### 点击部署

进入 Actions → **Deploy carrier probes** → Run workflow，填写要部署的 ref（默认当前功能分支），勾选实际拥有的运营商主机，然后运行。工作流逐台 SSH 部署并执行本机健康检查。部署成功后，还要将对应 HTTPS `/probe` 地址写入 `TELECOM_PROBE_URL`、`UNICOM_PROBE_URL`、`MOBILE_PROBE_URL`；中央代理池使用同名 `*_PROBE_TOKEN` 调用探针。

探针服务默认监听主机 TCP 8787。生产环境请通过 HTTPS 反向代理发布 `/probe`，并限制来源；不要直接以明文 HTTP 将 Bearer Token 暴露在公网。探针容器本身不自动申请域名或 TLS 证书。

### 1. 每个运营商节点执行

在三台分别接入电信、联通、移动网络的 Linux 主机上安装 Docker 与 Docker Compose，然后克隆仓库并进入项目目录：

```bash
git clone https://github.com/edc8/tgpx.git
cd tgpx
```

切换到包含探针程序的分支（合并 PR 后可直接使用 main）：

```bash
git checkout feature/socks5-telegram-pool
cp .env.probe.example .env
```

编辑 `.env`：
- 电信主机：`PROBE_CARRIER=telecom`
- 联通主机：`PROBE_CARRIER=unicom`
- 移动主机：`PROBE_CARRIER=mobile`
- 每台主机都设置不同的随机 `PROBE_TOKEN`（至少 24 个字符）。

启动并检查：

```bash
docker compose up -d --build
curl http://127.0.0.1:8787/health
docker compose logs --tail=50
```

将 TCP 8787（或你自定义的映射端口）限制为仅允许 GitHub Actions 出口访问；如果无法固定 GitHub 出口，请使用 HTTPS 反向代理/访问控制，不要把无认证的探针端点暴露到公网。探针只开放带 Bearer Token 的 `/probe`，健康检查 `/health` 不含敏感信息。

### 2. 在 GitHub 仓库设置 Secrets

进入 Settings → Secrets and variables → Actions，添加以下六个 Repository secrets：

| Secret | 内容 |
|---|---|
| `TELECOM_PROBE_URL` | 电信探针完整地址，例如 `https://ct.example.com/probe` |
| `TELECOM_PROBE_TOKEN` | 电信主机的 PROBE_TOKEN |
| `UNICOM_PROBE_URL` | 联通探针完整地址 |
| `UNICOM_PROBE_TOKEN` | 联通主机的 PROBE_TOKEN |
| `MOBILE_PROBE_URL` | 移动探针完整地址 |
| `MOBILE_PROBE_TOKEN` | 移动主机的 PROBE_TOKEN |

不要把 Token 写进仓库文件、提交记录或公开 Issue。三个探针必须使用不同 Token。

### 3. 自动运行方式

`.github/workflows/socks5-pool.yml` 每 30 分钟触发一次，也可以在 Actions 页面手动运行。每轮会收集代理、分别请求三网探针、合并成功结果并更新 Pages。页面按实际返回结果显示测试出口；未配置或失败的探针不会计入该节点的运营商测试记录。

## 本地运行代理池

```bash
python -m pip install -r requirements.txt
python scripts/pool.py --output docs
```

## Telegram 一键配置

每个可用节点生成 `https://t.me/socks?server=HOST&port=PORT`。手机安装 Telegram 后点击并确认添加即可。

## 重要说明
- 代码和容器可以自动构建、启动和接入；但不能从 GitHub Actions 凭空创建三家运营商网络出口。你必须提供/控制三台真实接入对应网络的主机，并为其配置可访问的 HTTPS 地址。
- 若只有一台主机或同一运营商出口，结果只能代表该出口，不能标记为三网。
- 公共 SOCKS5 代理可能被运营者监听或篡改，不适合敏感通信。
