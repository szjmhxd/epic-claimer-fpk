# Epic 免费游戏领取（epic-claimer）for 飞牛 fnOS

原生 fnOS 服务应用（`.fpk`）：自动领取 Epic Games 商店每周 / 每日限免游戏，**不依赖 Docker、不内置浏览器**，自带 Apple 风格的**图形化管理界面**，领取失败时通过 **Webhook Hub** 推送告警。

> 核心思路：Epic 公开的免费游戏接口拿列表 → 通过 CDP 复用飞牛应用中心「Chrome 浏览器」（fygo-browser）里**已登录的 Epic 会话** → 打开官方 0 元结算页点击「下订单 / Place Order」→ 轮询订单结果 → 失败写日志并发 Webhook Hub 通知。

## 图形化管理界面

装好后在飞牛桌面点击 **Epic 免费游戏** 图标即可打开（内嵌 HTTP 服务同时监听 `127.0.0.1:39393` 与桌面网关用的 `app.sock`，兼容 `/app/epic-claimer` 前缀）；同一局域网 / Tailscale 下也可直接访问 `http://<NAS 地址>:39393/`（需在 `epic-claimer.env` 里加 `WEB_HOST=0.0.0.0` 并重启应用）。

界面按 Apple HIG 设计：系统字体栈、语义色与浅色 / 深色跟随系统、宽屏（≥900px）左侧边栏、窄屏底部标签栏、44px 触控热区，文本对比度经 `apple-design/scripts/contrast.mjs` 校验（浅色 / 深色全部 ≥ 4.5:1），不加载任何外链字体 / 脚本 / 图片。

| 页面 | 能做什么 |
| --- | --- |
| **免费** | 当前限免卡片（封面、**是否已领取**、失败原因、**免费时间窗口与剩余倒计时 + 剩余进度条**、在 Epic 查看）、**即将免费**列表、下次自动检查时间与失败重试时间；工具栏 **立即领取**（手动触发守护进程执行并自动刷新结果） |
| **历史** | **历史免费游戏**（每次检查累计的免费场次，含历史状态，可按名称筛选）与 **本软件领取过的游戏列表**（新领取 / 当时已在库，按领取时间倒序） |
| **通知** | Webhook Hub 地址与冷却配置状态、**发送测试通知**、上次运行结果（逐游戏状态与失败原因）、**通知记录**（已发送 / 未发送 / 冷却中）、最近 80 行运行日志 |
| **设置** | 在线修改**定时任务时间**（每日检查时间、接下来 5 次运行时间、失败重试间隔）、超时、试运行、Webhook 接收 URL（可清除、留空不改）、通知冷却、领取成功也通知 —— 保存后写入 `epic-claimer.env` 并立即生效，无需重启 |

| 浅色 · 宽屏 | 深色 · 宽屏 |
| --- | --- |
| ![免费页-浅色](docs/screenshots/free-desktop-light.png) | ![免费页-深色](docs/screenshots/free-desktop-dark.png) |
| **历史·免费记录 / 领取记录** | **通知页** |
| ![历史免费记录](docs/screenshots/history-free-desktop-light.png) ![历史领取记录](docs/screenshots/history-claimed-desktop-light.png) | ![通知页](docs/screenshots/notify-desktop-light.png) |
| **设置页（深色）** | **手机宽度（浅色 / 深色）** |
| ![设置页](docs/screenshots/settings-desktop-dark.png) | ![手机浅色](docs/screenshots/free-mobile-light.png) ![手机深色](docs/screenshots/history-mobile-dark.png) |

## 功能特性

- **原生、零依赖**：纯 Python 3 标准库（自带极简 WebSocket 客户端与 `http.server` 管理界面服务），不打包 Node / Chromium / Playwright，不占几百 MB，单包同时兼容 x86 与 arm（`platform=all`）。
- **图形化管理界面**：内嵌 Web 管理界面（随守护进程同进程启动），可查当前限免 / 是否领取 / 免费时间倒计时 / 即将免费 / 历史免费游戏 / 本软件领取记录 / 领取失败通知记录与运行日志 / 定时任务与接下来 5 次运行时间，并支持立即领取、发送测试通知、在线修改设置。
- **复用现有登录态**：不保存、不读取、不落盘 Epic 账号密码或 Cookie；直接复用飞牛「Chrome 浏览器」里的会话（与 `jlc-sign` 凭证同步同一套 CDP 习惯）。
- **免费列表纯 HTTP**：调用 Epic 公开的 `freeGamesPromotions` 接口，同时给出「当前免费」与「即将免费」。
- **幂等**：本地 `state.json` 记录每个 offer 的领取状态与场次结束时间，已领过的自动跳过；同一 offer 新一期免费活动会重新尝试。
- **失败可观测**：失败原因分类（浏览器 CDP 不可达 / 未登录 / 被安全验证拦截 / 结算页未找到下单按钮 / 验证码 / 下单超时 / 接口失败 / 脚本异常），失败时把页面文本快照落到 `debug/`，同时把结构化消息发给 Webhook Hub。
- **Webhook Hub 告警**：内置 `scripts/setup_webhook_hub.py` 用 Agent API 一键创建 `epic-claimer` 会话 +「Epic 免费游戏领取失败提醒」定时任务，失败消息按关键词「领取失败」触发通知（邮箱 / PushPlus / ntfy 等 15 种渠道由 Webhook Hub 侧配置），带同因冷却（默认 12 小时）防打扰。
- **计划 + 重试**：默认每天 `09:20`、`21:20` 检查；若当前有免费游戏尚未领到，会按 `RETRY_COOLDOWN_MIN`（默认 180 分钟）自动重试；安装后首次启动会立即自检一次。
- 配置文件：`/var/apps/epic-claimer/var/epic-claimer.env`；界面「设置」页可直接在线修改并立即生效，手动编辑后重启应用生效。

## ⚠️ 代码参考声明（Code Credits）

本项目为独立编写（Python 标准库）的实现，但领取流程、接口与页面选择器参考了以下开源项目，在此明确声明并致谢：

| 参考项目 | 许可证 | 本项目参考了哪些部分 |
| --- | --- | --- |
| [vogler/free-games-claimer](https://github.com/vogler/free-games-claimer) | AGPL-3.0-only | 整体 Epic 领取流程思路：免费游戏判定、结算页交互步骤（勾选同意条款 → 点击「Place Order / 下订单」→ 等待成功文案 / 识别验证码与错误提示）、失败原因分类与通知内容组织。本项目**未复制**其源码，为 Python 独立重写。 |
| [claabs/epicgames-freegames-node](https://github.com/claabs/epicgames-freegames-node) | MIT | 免费游戏列表接口 `https://store-site-backend-static-ipv4.ak.epicgames.com/freeGamesPromotions`，以及 0 元结算页 URL 的生成方式 `https://www.epicgames.com/store/purchase?highlightColor=0078f2&offers=1-<namespace>-<offerId>&orderId&purchaseToken&showNavigation=true`。 |
| [szjmhxd/qinglong-scripts](https://github.com/szjmhxd/qinglong-scripts) 的 `jlc-sign/sync_from_chromium.py` | 私有脚本 | CDP WebSocket 极简客户端与飞牛 fygo-browser 网关访问做法（只认 loopback `Host` 头、`/json/new` 需 `PUT`、关闭临时标签前防止关掉最后一个标签）。 |

由于参考了 AGPL-3.0 项目的流程，**本仓库整体同样以 AGPL-3.0-only 发布**（见 [LICENSE](LICENSE)）。若你只打算使用 MIT 许可的部分，可自行移除 AGPL 相关参考再重新许可。

## 目录结构

```
epic-claimer-fpk/
├─ fpk/
│  ├─ manifest                 appname=epic-claimer，platform=all，checkport=false，ctl_stop=true，desktop_uidir=ui
│  ├─ config/privilege         run-as: root
│  ├─ cmd/main                 start / stop / status：拉起 epic-claimer.py --daemon，传入 TRIM_SERVICE_PORT 与 app.sock 路径
│  ├─ cmd/install_init         安装前检查 root / python3
│  ├─ cmd/install_callback     建目录、生成默认 epic-claimer.env（不覆盖已有）
│  ├─ cmd/upgrade_init|callback  升级停旧、补权限
│  ├─ cmd/uninstall_init|callback  卸载停进程，按向导选择保留/删除数据
│  ├─ wizard/install|uninstall 安装说明、卸载确认
│  ├─ ui/config                飞牛桌面图标入口（epic-claimer.main，gatewayPrefix=/app/epic-claimer，gatewaySocket=app.sock）
│  ├─ ui/images/               桌面图标 icon_64.png / icon_256.png
│  └─ ICON.PNG / ICON_256.PNG
├─ vendor/app/epic-claimer.py  领取核心（免费列表 / CDP 页面操作 / 状态 / Webhook 通知 / 守护）
├─ vendor/app/epic_claimer_web.py  内嵌 Web 管理界面服务（HTTP API + 静态资源 + unix socket）
├─ vendor/app/ui/              管理界面前端（index.html / app.css / app.js / favicon.svg，无外链、无内联脚本）
├─ scripts/build-fpk.mjs       零依赖 fpk 打包脚本（Windows 可跑，沿用 fygo-cdp-forward-fpk 模板）
├─ scripts/setup_webhook_hub.py  用 Webhook Hub Agent API 一键建会话 + 失败提醒任务
├─ tests/                      单元测试 + Web 接口测试 + CDP 集成测试（本地 Chrome + mock 站点）
└─ docs/                       补充文档与界面截图（docs/screenshots/）
```

## 安装

**前置条件**

1. 飞牛 fnOS（已在 1.1.3100+ 验证过同类 fpk 结构，纯 Python 无架构二进制依赖）。
2. 应用中心已安装 **「Chrome 浏览器」（tieron / fygo-browser）** 并能打开（本应用通过其只监听回环的 CDP 网关 `127.0.0.1:16002` 操作浏览器；网关只认 loopback `Host` 头，本程序默认即带）。
3. 在「Chrome 浏览器」里打开 `https://www.epicgames.com` 登录一次 Epic 账号，并保留至少一个标签页（`fygo-browser` 空闲约 1 分钟会释放内存，收到 CDP 请求会自动唤醒）。

**安装步骤**

1. 把 `dist/epic-claimer_1.1.0_all.fpk` 拷到 NAS。
2. fnOS 应用中心 → 手动安装 → 选择该 fpk（从 1.0.0 升级会保留配置与状态；升级向导里会尽量保留原有数据）。
3. 装完自动启动，桌面会出现 **Epic 免费游戏** 图标（点开即图形界面），并在约 15 秒后进行首次自检：正常会直接领取当前免费游戏；若未登录 / CDP 不通，会按失败原因发 Webhook 通知（未配置 `WEBHOOK_URL` 时只写本地日志）。

**手动命令**（调试用，在 NAS 上 root 执行）：

```bash
export EPIC_CLAIMER_DATA_DIR=/var/apps/epic-claimer/var
python3 /var/apps/epic-claimer/target/epic-claimer.py --version
python3 /var/apps/epic-claimer/target/epic-claimer.py --status        # 配置 + 上次运行 + 下次计划
python3 /var/apps/epic-claimer/target/epic-claimer.py --check         # 免费列表 + CDP + Epic 登录态（不领取）
python3 /var/apps/epic-claimer/target/epic-claimer.py --once --dry-run # 只定位「下订单」按钮，不真正点击
python3 /var/apps/epic-claimer/target/epic-claimer.py --once          # 立即领取一次
python3 /var/apps/epic-claimer/target/epic-claimer.py --test-webhook  # 给 WEBHOOK_URL 发一条测试消息
python3 /var/apps/epic-claimer/target/epic-claimer.py --web --web-host 127.0.0.1 --web-port 39394 # 只启动界面预览（不领取、不监听 app.sock）
```

## 配置（`/var/apps/epic-claimer/var/epic-claimer.env`）

安装时自动生成，`chmod 600`；修改后到应用中心重启本应用。

| 键 | 默认 | 说明 |
| --- | --- | --- |
| `CDP_BASE` | `http://127.0.0.1:16002` | 飞牛「Chrome 浏览器」CDP 网关（只监听回环） |
| `CDP_HOST_HEADER` | 自动 | CDP 请求 `Host` 头，默认 `127.0.0.1:<CDP_BASE 端口>`（fygo-browser 网关要求 loopback） |
| `WEBHOOK_URL` | 空 | Webhook Hub 会话的**静态接收 URL（含 Token）**；留空则失败只写日志。由 `scripts/setup_webhook_hub.py` 生成 |
| `RUN_TIMES` | `09:20,21:20` | 每天定时检查时刻（本地时间，逗号分隔） |
| `RETRY_COOLDOWN_MIN` | `180` | 有游戏失败 / 未登录时的重试间隔（分钟） |
| `NOTIFY_COOLDOWN_HOURS` | `12` | 同一失败原因的 Webhook 通知冷却（小时） |
| `NOTIFY_SUCCESS` | `0` | 置 `1` 时领取成功也发一条 Webhook 消息（`event=claim_success`） |
| `DRY_RUN` | `0` | 置 `1` 时只定位按钮不点击（守护进程同理） |
| `CLAIM_TIMEOUT` | `75` | 点击下单后等待订单结果的秒数 |
| `PAGE_TIMEOUT` | `45` | 打开页面 / 等待按钮出现的秒数 |
| `MAX_CLAIMS_PER_RUN` | `0` | 单次最多尝试领取几个（0 = 不限） |
| `COUNTRY` / `LOCALE` | `CN` / `zh-CN` | 免费列表区域与语言 |
| `DAEMON_START_DELAY_SEC` | `15` | 守护进程启动后首次运行前等待秒数 |
| `WEB_HOST` | `127.0.0.1` | 管理界面 TCP 监听地址；改 `0.0.0.0` 可局域网 / Tailscale 直连 `http://<NAS 地址>:39393/`（无登录鉴权，请只在可信网络开启） |
| `WEB_PORT` | 空（用 `TRIM_SERVICE_PORT`，即 `39393`） | 管理界面 TCP 端口 |
| `WEB_SOCKETS` | 空 | 管理界面 unix socket 路径（冒号分隔）；留空自动用 `target/app.sock` 与 `var/app.sock` 两处供飞牛桌面网关反代 |

## 接入 Webhook Hub（领取失败通知）

失败时本应用向 `WEBHOOK_URL` POST 一条 JSON（`Content-Type: application/json`）：

```json
{
  "source": "epic-claimer",
  "app": "epic-claimer/1.1.0",
  "event": "claim_failed",
  "level": "error",
  "message": "Epic 免费游戏领取失败：Sea of Stars（未登录 Epic 账号）。时间 2026-12-25 21:20:05，详情见 NAS 日志 /var/apps/epic-claimer/var/logs",
  "time": "2026-12-25 21:20:05",
  "host": "FN-8100T",
  "failures": [{"offer_id": "b515…", "title": "Sea of Stars", "reason": "未登录 Epic 账号", "detail": "…"}],
  "total_failures": 1
}
```

### 一键创建会话与提醒任务

1. 管理员登录 Webhook Hub 后台 → **接入密钥**（`/admin/agent-keys`）→ 生成临时 Key（有效期按需，勾选 `sessions:write`、`tasks:write`、`tasks:read`，需要 `--test` 时再加 `tasks:run`）。Key 只显示一次，形如 `whk_xxxxxxxx_…`。
2. 在任意能访问 Webhook Hub（`http://100.100.10.77:8787`）的机器上运行：

   ```bash
   # 例：通知到邮箱（163 等 SMTP SSL 465）
   python3 scripts/setup_webhook_hub.py --key whk_xxx \
       --email-to 你的邮箱 --smtp-user 发件邮箱 --smtp-pass '<SMTP授权码>' --test
   # 或者复用已有 notifiers 配置：--notifiers-json notifiers.json（结构见 Webhook Hub docs/agent-api.md）
   # 也可以同时通知 PushPlus：追加 --pushplus-token <token>
   ```

   脚本会：创建会话 `epic-claimer`（`display_fields=event,message`，保留 30 天）→ 创建任务「Epic 免费游戏领取失败提醒」（cron `*/30 * * * *`，回溯最近 35 分钟消息，`条件=内容包含「领取失败」`，命中即通知）→ 打印**一次性的** `WEBHOOK_URL=…` → 可用 `--write-env <epic-claimer.env 路径>` 直接写入 NAS 上的配置。
3. 如果会话已存在但没保存过接收 URL：`python3 scripts/setup_webhook_hub.py --key whk_xxx --rotate-token --write-env …`（旧 URL 立即失效）。
4. 验证：`python3 /var/apps/epic-claimer/target/epic-claimer.py --test-webhook` 或后台点任务「立即运行」。

> 说明：Webhook Hub 的定时任务本身不记录「哪条消息已通知过」，所以任务间隔与回溯窗口要匹配：默认 cron 30 分钟 + 回溯 35 分钟，每条失败消息只会被命中一次；本应用侧还有同因 12 小时通知冷却，避免反复打扰。

### 失败原因（`failures[].reason`）

| reason | 含义 / 处理 |
| --- | --- |
| `Chrome 浏览器 CDP 不可达` | `fygo-browser` 没运行 / 未安装 / CDP 网关端口变了。打开一次「Chrome 浏览器」应用，或检查 `CDP_BASE` |
| `未登录 Epic 账号` / `登录态失效（被跳转到登录页）` | 在「Chrome 浏览器」里重新登录 epicgames.com |
| `被安全验证拦截` / `下单后遇到安全验证 / 人机校验` / `下单后出现验证码` | Epic / Cloudflare / hCaptcha 风控。在 Chrome 里打开 `store.epicgames.com` 手动领一次；脚本会按重试冷却再试 |
| `结算页未找到下单/获取按钮` | Epic 结算页可能改版，或页面加载超时。`/var/apps/epic-claimer/var/debug/*-fail.txt` 里有当时的页面文本，提 Issue 时请附上（去掉个人信息） |
| `等待订单结果超时` | 点了下单但 75 秒内没看到成功/失败文案；看 debug 快照或手动到 Epic 订单页确认 |
| `免费游戏列表接口请求失败` | 访问 `store-site-backend-static-ipv4.ak.epicgames.com` 失败（网络 / DNS / 代理） |
| `脚本异常` | 代码异常，日志里有 traceback |

## 日志与状态

| 路径（`/var/apps/epic-claimer/var/`，即 `TRIM_PKGVAR`） | 说明 |
| --- | --- |
| `epic-claimer.env` | 配置（600 权限） |
| `state.json` | 每个 offer 的状态、领取历史（最近 300 条）、历史免费场次 `offers_seen`（最近 400 条）、通知记录 `notifications`（最近 60 条）、上次运行摘要、手动触发记录、通知冷却记录、下次计划/重试时间戳 |
| `logs/claimer.log` | 运行日志（>2MB 轮转为 `.1`） |
| `logs/lifecycle.log` | 安装 / 升级 / 启动 / 停止记录 |
| `debug/*-fail.txt` | 失败时的页面 URL + 文本快照（诊断页面改版用，不含 Cookie） |

## 安全说明

- 不保存 Epic 账号、密码、Cookie、Token；CDP 只用于在同源页面上下文里读 DOM 与模拟鼠标点击。
- `WEBHOOK_URL` 含接收 Token：只写在权限 600 的 `epic-claimer.env`，日志与界面里一律脱敏（`mask_secret`）；界面只显示域名前缀与尾号。
- 管理界面**没有登录鉴权**：默认只监听 `127.0.0.1`，由飞牛桌面网关经 `app.sock` 访问；界面提供的写操作只有「立即领取」「发送测试通知」「保存白名单设置项」，保存时只写回 `epic-claimer.env` 的白名单键，不会读取或回显明文 Token。只有在可信局域网 / Tailscale 内才建议设置 `WEB_HOST=0.0.0.0`。
- 不向任何第三方上报数据；只访问 Epic 官方域名（界面卡片封面图直连 Epic CDN）、本机 CDP 与你配置的 Webhook Hub。
- 自动化领取处于 Epic 服务条款的灰色地带，存在风控 / 封号理论风险，请自行评估（建议用不常用的小号先试）。

## 已知限制

- 依赖 Epic 结算页的**按钮文案 / 成功文案**匹配（`ORDER_BUTTON_LABELS`、`SUCCESS_MARKERS` 等常量在 `vendor/app/epic-claimer.py` 顶部），Epic 改版后可能需要更新文案；有 `debug/*-fail.txt` 便于快速定位。也可在「Chrome 浏览器」里手动打开免费页点「获取」——vogler 原版的内嵌 iframe 流程本实现未做（跨域 iframe 里点按钮更复杂），改用 claabs 的顶层结算页方案。
- 只支持 Epic Games Store，不处理 Prime Gaming / GOG。
- 只处理 100% off 的「免费领取」；其他折扣一律忽略。
- 「Mystery Game」等未公布的占位条目没有促销时间窗，会自动跳过，等 Epic 公布后下一轮检查再领。

## 开发与测试

```powershell
# 单元测试（纯函数 / 状态 / 通知冷却 / 配置 / 调度 / Webhook 配置脚本 / Web 管理界面接口）
python -m unittest tests.test_epic_claimer tests.test_setup_webhook_hub tests.test_web -v

# CDP 集成测试：需要本机 Chrome（自动 headless 启动）；无 Chrome 时自动跳过，可用 CHROME_PATH 指定
python -m unittest tests.test_cdp_integration -v

# 打包（改版本先改 fpk/manifest 的 version / changelog）
node scripts/build-fpk.mjs
# 或指定版本：node scripts/build-fpk.mjs --version 1.0.1
```

- `cmd/`、`wizard/`、`vendor/app`（含 `vendor/app/ui/*`）必须 LF 换行，打包脚本强制检查。
- 管理界面前端为原生 HTML / CSS / JS（无构建步骤、无外链资源）；CSP 禁止内联脚本与内联样式，新增样式请写进 `app.css`，动态 `style` 通过 CSSOM 设置。
- 打包不提交 `dist/`（Release 附件提供 fpk）。

## 许可证

[AGPL-3.0-only](LICENSE)。参考项目与许可证见上文「代码参考声明」。