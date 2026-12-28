# Epic 免费游戏领取（epic-claimer）for 飞牛 fnOS

> **⚠️ 免责声明**：本项目是个人开发的**非官方第三方工具**，与 Epic Games, Inc. 无任何隶属、合作、授权或背书关系。自动访问与领取可能违反 Epic 服务条款，存在账号被限制、暂停或封禁等风险；本项目仅供个人学习与技术研究，**不破解或绕过验证码**，请自行查阅并遵守 Epic 最新条款，优先使用官方客户端/商店手动领取。使用即表示你自行承担相关风险；完整条款见 [DISCLAIMER.md](DISCLAIMER.md)。

原生 fnOS 服务应用（`.fpk`）：自动领取 Epic Games 商店每周 / 每日限免游戏，**不依赖 Docker、不内置浏览器**，自带 Apple 风格的**图形化管理界面**（与「摄像头回放台」「飞牛小管家」一样接入**飞牛统一网关**：管理界面只走 Unix Socket、**不监听页面 TCP 端口、不需要访问令牌**，登录态由飞牛统一校验；桌面图标在飞牛 Web 弹窗打开，工具栏「独立页面打开」可在浏览器新标签页独立打开）。进入页面会自动探测飞牛 Chrome 浏览器 CDP 与 Epic 登录态并展示登录指引，登录正常时读取 Epic 账号订单历史核对当前 / 历史免费游戏是否已在库并缓存到 `library.json`（减少重复探测）；另带每次运行的**步骤轨迹日志与逐步截图**和独立的**日志**页（纯日志 / 每一步截图日志，每 2 秒实时刷新、可暂停、手动切割与历史归档下载，步骤截图可在本页弹层放大查看），以及可选的 **Agent API 临时高权限 Key**（仅存在有效 Key 时监听 `8640` 端口，供 Agent 实时监控状态、轨迹、截图并触发领取），通知按事件拆分（领取成功 / 领取失败 / 登录丢失 / 无法访问）并通过 **Webhook Hub** 推送，另带**定时心跳**做失联监测；Epic 历史赠送目录默认每 24 小时从多个公开镜像自动更新，全部失败时保留本地目录并发送「无法访问」通知。

> 核心思路：Epic 公开的免费游戏接口拿列表 → 通过 CDP 复用飞牛应用中心「Chrome 浏览器」（fygo-browser）里**已登录的 Epic 会话** → 打开官方 0 元结算页点击「下订单 / Place Order」→ 轮询订单结果 → 失败写日志并发 Webhook Hub 通知。

## 免责声明（请先阅读）

本项目为个人独立编写的非官方开源工具，与 **Epic Games, Inc.** 不存在任何隶属、合作、授权、代理、赞助或背书关系；Epic Games、Epic Games Store 及相关游戏名称、商标与素材归其各自权利人所有。

- **仅供个人学习与技术研究**：请勿用于商业代领、批量注册、账号交易、绕过风控或侵害平台及他人合法权益的用途。
- **可能违反服务条款**：自动化访问与领取可能不符合 Epic 服务条款或其他规则，并可能导致领取失败、功能限制、账号暂停或封禁、游戏或优惠被收回等后果。请在使用前自行查阅并遵守 Epic 最新条款，自行评估风险；**如果不同意或无法接受风险，请停止使用并改用 Epic 官方客户端/商店手动领取**。
- **不破解验证**：本项目不会破解、转发或自动提交验证码 / 人机校验；遇到验证会中断并通知用户，由用户在官方页面手动完成。
- **无担保与责任限制**：本项目按 AGPL-3.0-only 许可证“现状”提供，不附带任何明示或暗示担保；因使用或无法使用本项目产生的账号处罚、数据或资产损失、法律争议及第三方索赔等风险与损失由使用者自行承担，作者不承担责任（适用法律另有强制规定的除外）。
- **登录态与隐私**：应用不收集 Epic 账号密码，仅复用本机浏览器登录态；Cookie、临时 Key 与通知密钥不会写入仓库，请勿公开分享。

完整免责声明、第三方参考声明与权利主张联系方式见 [DISCLAIMER.md](DISCLAIMER.md)。开始安装或使用本项目即表示你已阅读并同意自行承担相关风险。

## 图形化管理界面

装好后在飞牛桌面点击 **Epic 免费游戏** 图标即可在 **飞牛 Web 弹窗**里打开；界面工具栏也有 **独立页面打开** 按钮，会在浏览器新标签页打开同一个飞牛网关地址 `/app/epic-claimer/#/…`（复用同一浏览器的飞牛登录态，参考 `xiaomi-camera-viewer` 的「独立页面打开」）。

**接入方式（为什么不用端口、不用令牌、也不用改 `WEB_HOST`）**

- 与 `xiaomi-camera-viewer` v1.8.0+ 相同：管理界面只监听飞牛统一网关使用的 Unix Socket（`/var/apps/epic-claimer/target/app.sock` 与 `/var/apps/epic-claimer/var/app.sock`），**默认不监听页面 TCP 端口**（manifest 里也没有 `service_port`），不会与任何服务抢端口。只有你在设置页生成有效 Agent API Key 后，才会额外监听 `AGENT_API_HOST:AGENT_API_PORT`（默认 `0.0.0.0:8640`），吊销全部 Key 后立即停止监听。
- 桌面图标（`fpk/ui/config` 里的 `type: iframe` + `gatewayPrefix: /app/epic-claimer` + `gatewaySocket: app.sock`）和「独立页面打开」新标签页都走飞牛网关；**登录态由飞牛统一校验**，应用自身没有访问令牌、没有令牌文件，也不需要 `trim-web-app.js` 之类的宿主 SDK。
- 网关地址没有尾斜杠（`/app/epic-claimer`）时，服务端会向 `index.html` 注入 `<base href="/app/epic-claimer/">`（启动脚本同时导出 `EPIC_BASE_PATH`，即便网关剥掉前缀也能算对），并把 CSP 的 `base-uri` 设为 `'self'`，保证相对路径的 `app.css` / `app.js` 正常加载——之前 1.2.2 在此处会 404，表现为页面裸样式、按钮无响应。
- 如果浏览器里没登录飞牛，网关会直接要求先登录飞牛 NAS —— 与其它飞牛应用一致。
- 应用不提供、也不需要额外密码；如需局域网 / Tailscale 绕过网关直连，可在 `epic-claimer.env` 里显式设置 `WEB_TCP=1`（并自行用防火墙限制来源，仅建议调试用）。

界面按 Apple HIG 设计：系统字体栈、语义色与浅色 / 深色跟随系统、宽屏（≥900px）左侧边栏、窄屏底部标签栏、44px 触控热区，文本对比度经 `apple-design/scripts/contrast.mjs` 校验（浅色 / 深色全部 ≥ 4.5:1），不加载任何外链字体 / 脚本 / 图片。

| 页面 | 能做什么 |
| --- | --- |
| **免费** | 顶部**账号卡**：**浏览器登录状态**（已登录 Epic / 未登录 Epic / 被安全验证 / 浏览器不可达，含检测时间、耗时与登录指引，未登录时给出步骤并可点「重新检测登录」自动探测）与 **Epic 账号库（免费游戏核对）**（显示上次同步时间、条目数、缓存小时数、来源与错误，可点「刷新账号库」）；当前限免卡片（封面、**是否已领取 / 已在库**、状态来源、失败原因、**免费时间窗口与剩余倒计时 + 剩余进度条**、在 Epic 查看）、**即将免费**列表、下次自动检查时间与失败重试时间；工具栏 **立即领取**（手动触发守护进程执行并自动刷新结果） |
| **历史** | 顶部**游戏库价值卡**（已领取免费游戏估值、已领取 / 全部数量、历史赠送总价值，按 Epic 美区原价参考）；三个分段：**免费记录**（历史免费场次，含历史状态与「Epic 账号库已确认 / 账号库未找到」，筛选名称）、**在库中**（Epic 账号库订单历史 + 本软件领取记录，合并同款重复订单，按**实际入库时间**倒序，支持按名称搜索、按来源筛选，标注「入库于 / 领取于」与美区原价）、**Epic 送过**（内置 Epic 历史赠送 PC 游戏清单并默认每 24 小时自动更新，标记是否已领取与入库时间，支持搜索、按领取状态筛选、按赠送日期 / 原价 / 名称排序；上方同步信息卡显示上次成功时间、来源、更新周期、下次检查与最近新增，可点「立即更新」）；顶部显示账号库核对进度与上次同步时间 |
| **通知** | 统一 / 特殊 Webhook 渠道状态、**四类事件**（领取成功 / 领取失败 / 登录丢失 / 无法访问）的统一开关与特殊渠道开关、**心跳状态**（上次成功、下次时间、次数、失败原因）、按事件**发送测试通知**、上次运行结果（逐游戏状态与失败原因）、**通知记录**（含渠道：统一 / 特殊）、**失败截图与页面快照**（领取失败 / 登录丢失 / 安全验证 / 异常时自动保存的 PNG 截图与 txt，可在线预览、查看原图、下载，自动保留最新 80 个）；运行日志与运行轨迹已移到独立的「日志」页（本页保留下载入口卡片） |
| **日志** | 左右分栏：**左侧日志列表**（带筛选）+ **右侧日志详情**，分段切换 **纯日志** / **每一步截图日志**，每 2 秒自动刷新（标签页不可见时暂停轮询，可手动暂停 / 继续）：**纯日志**固定使用深色代码查看器终端（背景 `#0F1B2D`、正文 `#ECECEC`，不随浅 / 深色主题变化），左侧可按名称 / 日期搜索、按「全部 / 仅当前日志 / 仅历史归档」筛选，点击历史归档在右侧只读查看全文并可下载；当前日志显示最近 300 行、跟随最新日志且向上翻阅不跳回底部，支持手动刷新、立即切割、下载当前日志，显示日志大小 / 行数 / 切割周期 / 上次与下次归档时间；**每一步截图日志**左侧运行记录支持按日期、触发方式、状态搜索及按「全部 / 有失败异常 / 已完成 / 运行中 / 其他」筛选，右侧展示选中运行的每步耗时、动作、点击坐标与按钮文案、页面地址、截图缩略图与页面文本摘要，点击截图在当前页面弹层放大（支持上一张 / 下一张、新标签页打开、Esc 或点击遮罩关闭，窄屏全屏），可下载 `journal.json`，运行中每 2 秒自动刷新；窄屏先显示列表，点击后进入全屏详情并可返回列表 |
| **设置** | 多级分类菜单：左侧 7 个分类（**定时任务 / 领取行为 / Epic 登录态 / 通知与心跳 / 日志与归档 / Agent API / 免责声明**，每项显示当前配置摘要），右侧只展示所选分组；切换分类不会丢失未保存的编辑，窄屏先显示分类列表、点击进入分组并可返回。包含**Epic 登录态导入**（从 Ego / Chrome 导出的 `epic-cookies.json` 替换飞牛 Chrome 浏览器的 Epic 登录态并自动验证）、**定时任务**（每日检查时间、接下来 5 次运行时间、失败重试间隔、赠送目录更新周期 0–168 小时）、领取超时 / 账号库缓存 / 试运行、**日志与归档**（日志切割周期、归档保留份数、步骤截图日志保留天数）、**统一 / 特殊 Webhook URL**（各自可清除、留空不改）、**通知事件独立开关**、**心跳开关与间隔**、通知冷却、**Agent API 高权限密钥**（生成带有效期的临时 Key、一次性明文复制、查看 / 吊销 Key 与监听状态）、**免责声明**（非官方工具、服务条款与账号风险说明） —— 保存后写入 `epic-claimer.env` 并立即生效，无需重启 |

| 浅色 · 宽屏 | 深色 · 宽屏 |
| --- | --- |
| ![免费页-浅色](docs/screenshots/free-desktop-light.png) | ![免费页-深色](docs/screenshots/free-desktop-dark.png) |
| **历史·免费记录 / 在库中** | **历史·Epic 送过（含价值统计）** |
| ![历史免费记录](docs/screenshots/history-free-desktop-light.png) ![历史在库中](docs/screenshots/history-library-desktop-light.png) | ![历史 Epic 送过](docs/screenshots/history-giveaways-desktop-light.png) |
| **历史·在库中（手机深色）** | **历史·Epic 送过（手机深色）** |
| ![历史在库中-手机深色](docs/screenshots/history-library-mobile-dark.png) | ![历史 Epic 送过-手机深色](docs/screenshots/history-giveaways-mobile-dark.png) |
| **通知页** | **设置页（多级分类 · 深色）** |
| ![通知页](docs/screenshots/notify-desktop-light.png) | ![设置页](docs/screenshots/settings-desktop-dark.png) |
| **日志 · 纯日志（左侧列表 + 右侧深色终端）** | **日志 · 每一步截图日志（左侧筛选 + 右侧详情）** |
| ![日志纯日志-浅色](docs/screenshots/logs-raw-desktop-light.png) ![日志纯日志-手机深色](docs/screenshots/logs-raw-mobile-dark.png) | ![步骤截图日志-浅色](docs/screenshots/logs-journal-desktop-light.png) ![步骤截图日志-手机深色](docs/screenshots/logs-journal-mobile-dark.png) |
| **日志截图页内弹层放大（宽屏浅色）** | **日志截图页内弹层放大（手机深色）** |
| ![截图页内预览-浅色](docs/screenshots/logs-lightbox-desktop-light.png) | ![截图页内预览-手机深色](docs/screenshots/logs-lightbox-mobile-dark.png) |
| **设置 · 分类列表（手机深色）** | **设置 · 分组详情（手机深色）** |
| ![设置分类列表-手机深色](docs/screenshots/settings-mobile-list-dark.png) | ![设置分组详情-手机深色](docs/screenshots/settings-mobile-detail-dark.png) |
| **Agent API 高权限密钥（设置页）** | **登录状态与 Epic 账号库（免费页）** |
| ![Agent Key-深色](docs/screenshots/agent-keys-desktop-dark.png) ![Agent Key-手机浅色](docs/screenshots/agent-keys-mobile-light.png) | ![账号卡-桌面浅色](docs/screenshots/account-free-desktop-light.png) ![账号卡-手机深色](docs/screenshots/account-free-mobile-dark.png) |
| **账号库核对与未登录指引（历史 / 手机）** | |
| ![历史页账号库核对](docs/screenshots/account-history-desktop-light.png) ![未登录指引](docs/screenshots/account-login-required-mobile-light.png) | |

## 功能特性

- **原生、零依赖**：纯 Python 3 标准库（自带极简 WebSocket 客户端与 `http.server` 管理界面服务），不打包 Node / Chromium / Playwright，不占几百 MB，单包同时兼容 x86 与 arm（`platform=all`）。
- **图形化管理界面**：内嵌 Web 管理界面（随守护进程同进程启动），可查当前限免 / 是否领取 / 免费时间倒计时 / 即将免费 / 历史免费游戏 / 本软件领取记录 / 领取失败通知记录与运行日志 / 定时任务与接下来 5 次运行时间，并支持立即领取、发送测试通知、在线修改设置。
- **复用现有登录态**：不保存 Epic 账号密码；默认直接复用飞牛「Chrome 浏览器」里的会话（与 `jlc-sign` 凭证同步同一套 CDP 习惯）。飞牛浏览器过不了登录验证时，可用 `scripts/export_epic_cookies.py` 从本机 Ego / Chrome 导出 Epic Cookie，在界面「设置 → Epic 登录态」导入：Cookie 仅在内存中经 CDP 写入飞牛 Chrome 浏览器（由浏览器自身保存），不写入应用数据目录、不写日志、不回显。
- **免费列表纯 HTTP**：调用 Epic 公开的 `freeGamesPromotions` 接口，同时给出「当前免费」与「即将免费」。
- **幂等**：本地 `state.json` 记录每个 offer 的领取状态与场次结束时间，已领过的自动跳过；同一 offer 新一期免费活动会重新尝试。
- **进入页面自动探测登录与账号库核对**：打开管理界面后自动检测飞牛 Chrome 浏览器 CDP 与 Epic 登录态，结果写入 `state.json` 并在免费页顶部展示；未登录 / 被安全验证 / 浏览器不可达时给出对应指引。登录正常后（或点「刷新账号库」）在已登录的 Epic 账号页同源读取**订单历史**（按 `nextPageToken` 翻页，最多 300 页 / 120 秒；未读完会标「未读完」并提示），同时记录每笔订单的**实际入库时间**（`createdAtMillis`）；核对时除精确 offerId / namespace 外，还会通过内置赠送目录的别名 offerId 与归一化标题兜底（免费活动 offerId 与订单里的游戏本体 offerId 往往不同，例如神秘游戏 Monument Valley 3 / DEATHLOOP），命中库缓存的游戏直接标为「已在库」并跳过结算页，首页与历史免费记录也会把旧的「领取失败 / 已错过」纠偏为「已在库」；结果写入 `library.json` 缓存（`LIBRARY_CACHE_HOURS` 默认 6 小时，0 = 每次刷新），期限内复用缓存减少探测；领取成功 / 已在库时增量更新缓存。
- **Epic 赠送历史与游戏库价值**：1.10.0 起由守护进程在运行时定时更新：默认每 24 小时（`GIVEAWAY_UPDATE_HOURS`，`0` = 仅手动）依次尝试 `https://v4.gh-proxy.org/`、`https://gh-proxy.com/`、`https://cdn.jsdelivr.net/` 与 `https://raw.githubusercontent.com/` 四个公开来源获取 `epic_free_games.json`，与现有目录合并（保留已有原价、合并日期与别名、不丢弃旧游戏）并最多为 20 款缺价游戏补查 Epic 美区原价，原子写入 `<数据目录>/epic-giveaways.json`；全部来源失败时保留本地现有目录、60 分钟后重试，并按 `unreachable` 事件发送通知（同时尝试特殊渠道）；历史页显示同步状态并支持手动「立即更新」。随 fpk 打包的内置 `vendor/app/data/epic-giveaways.json` 作为离线兜底快照，由 `scripts/build-giveaway-catalog.py` 合并 `josephmate/EpicFreeGamesList` 赠送记录与 Epic Games Launcher GraphQL 美区原价生成（当前 653 款、597 款有原价）；「历史 → 在库中」按实际入库时间倒序并合并同款重复订单，支持搜索与按来源筛选，显示每款游戏美区原价；「历史 → Epic 送过」逐款标记是否已领取、入库时间与价格，支持搜索、领取状态筛选与按赠送日期 / 原价 / 名称排序；顶部价值卡汇总「已领取免费游戏估值」与「历史赠送总价值」。原价与赠送清单均为公开数据参考，未收录原价的游戏不计入估值。
- **结算页安全验证识别与告警**：结算页点击后若弹出 hCaptcha / Cloudflare Turnstile / reCAPTCHA 等跨域 iframe 人机验证，会立刻记为「下单后遇到安全验证 / 人机校验」（被安全验证拦截）并保存失败截图，不再误报等待订单超时或重复点击；1.10.0 起领取或登录阶段遇到安全验证 / 验证码时，会立即发 `login_lost` 事件「Epic 安全验证拦截」通知（统一 + 特殊渠道，含冷却）。**1.11.0 起遇到验证码会直接中断本次领取**（不再继续尝试其余游戏，并暂停这些游戏的自动领取/失败重试，手动点「立即领取」仍可重试）；之后每天 **18:00**（`DAILY_CHECK_TIME`）检查一次当前免费游戏是否已领取（拉取免费列表 + 探测账号库/本地记录），已领取自动解除阻断并取消提醒。**未领取到期提醒**：有效期最后一天 18:00 发送第 1 次提醒；像现在这种有效期只有一天的限免，检测到未领取后立即发送第 1 次；之后每 60 分钟一次、共 3 次（`REMINDER_INTERVAL_MIN` / `REMINDER_COUNT`），领取成功/已入库自动停止，消息带「第 X/3 次」。提醒复用 `claim_failed` 事件（`kind=expiry_reminder`），可直接命中 Webhook Hub 现有「Epic 领取结果通知」路由。人机验证需在飞牛「Chrome 浏览器」打开 `store.epicgames.com` 手动完成，本应用不会尝试自动破解验证码。
- **失败与事件可观测**：失败原因分类（浏览器 CDP 不可达 / 未登录 / 被安全验证拦截 / 结算页未找到下单按钮 / 验证码 / 下单超时 / 接口失败 / 脚本异常），失败时把页面**文本快照 + PNG 截图**落到 `debug/`（`*-login.png` / `*-security.png` / `*-fail.png` / `*-exception.png`），界面「通知」页可直接预览与下载，同时把结构化消息发给 Webhook Hub。
- **运行轨迹与逐步截图**：每次运行（定时 / 手动 / CLI）生成 `journal/<run_id>/journal.json` + 步骤 PNG，记录做了什么、点击坐标与按钮文案、当时页面 URL / 标题 / 文本摘要、截图与失败级别；独立「日志」页可实时查看、切换最近 20 次运行并下载 JSON，Agent API 也可实时轮询。默认按 30 天 / 最多 30 次清理、每次最多 40 张截图。运行日志默认每 24 小时或单文件超过 2MB 自动切割到 `logs/archive/` 并保留最近 14 份，可在日志页手动「立即切割」或下载历史归档。
- **Agent API（可选，临时高权限 Key）**：在设置页生成 `epk_…` 临时 Key（有效期 1–1440 分钟，默认 60；只存 SHA-256，明文只显示一次，可随时吊销），仅存在有效 Key 时监听 `AGENT_API_HOST:AGENT_API_PORT`（默认 `0.0.0.0:8640`，已避开 32768–60999 临时端口段），吊销最后一个 Key 后立即停止监听；支持读取状态 / 概览 / 运行轨迹与截图 / 日志 / 失败快照 / 脱敏配置 / 通知，以及触发立即领取、测试通知、心跳。管理界面自身仍只走飞牛统一网关 Unix Socket。
- **多事件通知**：
  - `claim_success`：本轮有新领取成功；
  - `claim_failed`：领取流程失败（未登录 / CDP 不可达这类会优先归到 `login_lost` / `unreachable`，方便单独走特殊渠道）；
  - `login_lost`：CDP 正常但 Epic 未登录 / 登录态失效 / 被安全验证拦截；
  - `unreachable`：Epic 免费列表接口请求失败或 Chrome 浏览器 CDP 不可达；
  - `heartbeat`：守护进程定时心跳（默认每 5 分钟评估一次），供 Webhook Hub 心跳任务做失联监测。
- **统一渠道 + 特殊渠道**：`WEBHOOK_URL` 接收所有已开启事件；`WEBHOOK_SPECIAL_URL` 只接收 `login_lost` / `unreachable`（可分别开关 `NOTIFY_SPECIAL_*`），适合把「登录丢失」或「领取器失联」单独推到即时提醒渠道。每个事件都有统一开关与冷却（默认 12 小时），测试通知绕过开关与冷却并保留事件类型供 Webhook Hub 路由。
- **Webhook Hub 配套脚本**：内置 `scripts/setup_webhook_hub.py` 用 Agent API 一次创建会话 `epic-claimer`（可选 `--special-session epic-claimer-alert`）与三条任务：「Epic 领取结果通知」「Epic 登录丢失与无法访问提醒」「Epic 领取器心跳监测」（`notify_when=unmatched`，参考 `clawhunt_vm` 的失联监测）；通知渠道（邮箱 / PushPlus / ntfy 等由 Webhook Hub 侧配置）参考 `bettergi` 任务的字段，见 [docs/webhookhub.md](docs/webhookhub.md)。
- **计划 + 重试**：默认每天 `09:20`、`21:20` 检查；若当前有免费游戏尚未领到，会按 `RETRY_COOLDOWN_MIN`（默认 180 分钟）自动重试；遇到安全验证会中断并停止自动重试，改为每天 18:00 状态检查与到期提醒；安装后首次启动会立即自检一次。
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
│  ├─ manifest                 appname=epic-claimer，platform=all，ctl_stop=true，desktop_uidir=ui（已删 service_port / checkport，不占 TCP 端口）
│  ├─ config/privilege         run-as: root
│  ├─ cmd/main                 start / stop / status：拉起 epic-claimer.py --daemon，管理界面只走飞牛统一网关 app.sock（Agent API 仅在有有效 Key 时监听 8640）
│  ├─ cmd/install_init         安装前检查 root / python3
│  ├─ cmd/install_callback     建目录、生成默认 epic-claimer.env（不覆盖已有）
│  ├─ cmd/upgrade_init|callback  升级停旧、补权限
│  ├─ cmd/uninstall_init|callback  卸载停进程，按向导选择保留/删除数据
│  ├─ wizard/install|uninstall 安装说明、卸载确认
│  ├─ ui/config                飞牛桌面图标 / 「打开」按钮入口（epic-claimer.main，gatewayPrefix=/app/epic-claimer，gatewaySocket=app.sock；打包时会放进 app.tgz → target/ui/config，与 xiaomi-camera-viewer 一致）
│  ├─ ui/images/               桌面图标 icon_64.png / icon_256.png
│  └─ ICON.PNG / ICON_256.PNG
├─ vendor/app/epic-claimer.py  领取核心（免费列表 / CDP 页面操作 / 状态 / Webhook 通知 / 守护）
├─ vendor/app/epic_claimer_web.py  内嵌 Web 管理界面服务（HTTP API + 静态资源 + unix socket）
├─ vendor/app/epic_agent_api.py    Agent API 临时 Key 存储与独立 HTTP 监听（仅存在有效 Key 时启动）
├─ vendor/app/ui/              管理界面前端（index.html / app.css / app.js / favicon.svg，无外链、无内联脚本）
├─ vendor/app/data/epic-giveaways.json  Epic 历史赠送 PC 游戏清单 + 美区原价快照（随 fpk 打包，离线可用）
├─ scripts/build-fpk.mjs       零依赖 fpk 打包脚本（Windows 可跑，沿用 fygo-cdp-forward-fpk 模板）
├─ scripts/build-giveaway-catalog.py  重新生成赠送历史与美区原价快照（GitHub 镜像拉清单 + Epic Launcher GraphQL 查价）
├─ scripts/setup_webhook_hub.py  用 Webhook Hub Agent API 一键建会话 + 三条任务（领取结果 / 登录丢失与无法访问 / 心跳监测）
├─ scripts/export_epic_cookies.py  Windows 本机从 Ego / Edge / Chrome 导出 Epic 登录 Cookie（epic-cookies.json），供界面导入飞牛 Chrome 浏览器
├─ tests/                      单元测试 + Web 接口测试 + CDP 集成测试（本地 Chrome + mock 站点）
└─ docs/                       补充文档与界面截图（docs/screenshots/）
```

## 安装

**前置条件**

1. 飞牛 fnOS（已在 1.1.3100+ 验证过同类 fpk 结构，纯 Python 无架构二进制依赖）。
2. 应用中心已安装 **「Chrome 浏览器」（tieron / fygo-browser）** 并能打开（本应用通过其只监听回环的 CDP 网关 `127.0.0.1:16002` 操作浏览器；网关只认 loopback `Host` 头，本程序默认即带）。
3. 在「Chrome 浏览器」里打开 `https://www.epicgames.com` 登录一次 Epic 账号，并保留至少一个标签页（`fygo-browser` 空闲约 1 分钟会释放内存，收到 CDP 请求会自动唤醒）。

**安装步骤**

1. 把 `dist/epic-claimer_1.11.1_all.fpk` 拷到 NAS。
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
python3 /var/apps/epic-claimer/target/epic-claimer.py --test-webhook  # 给统一渠道发一条测试消息（event=test）
python3 /var/apps/epic-claimer/target/epic-claimer.py --test-webhook login_lost  # 指定事件测试（claim_success/claim_failed/login_lost/unreachable/heartbeat/test），同时发统一与特殊渠道
python3 /var/apps/epic-claimer/target/epic-claimer.py --heartbeat     # 立即发一次心跳
python3 /var/apps/epic-claimer/target/epic-claimer.py --web --web-host 127.0.0.1 --web-port 39394 # 只启动界面预览（不领取、不监听 app.sock；仅调试时开本机 TCP）
```

## 配置（`/var/apps/epic-claimer/var/epic-claimer.env`）

安装时自动生成，`chmod 600`；修改后到应用中心重启本应用。

| 键 | 默认 | 说明 |
| --- | --- | --- |
| `CDP_BASE` | `http://127.0.0.1:16002` | 飞牛「Chrome 浏览器」CDP 网关（只监听回环） |
| `CDP_HOST_HEADER` | 自动 | CDP 请求 `Host` 头，默认 `127.0.0.1:<CDP_BASE 端口>`（fygo-browser 网关要求 loopback） |
| `WEBHOOK_URL` | 空 | **统一渠道**：Webhook Hub 会话的静态接收 URL（含 Token）；留空则只写日志。由 `scripts/setup_webhook_hub.py` 生成 |
| `WEBHOOK_SPECIAL_URL` | 空 | **特殊渠道**：只用于 `login_lost` / `unreachable` 的第二个接收 URL（通常指向独立会话 `epic-claimer-alert`）；可留空 |
| `RUN_TIMES` | `09:20,21:20` | 每天定时检查时刻（本地时间，逗号分隔） |
| `DAILY_CHECK_TIME` | `18:00` | 每天领取状态检查时刻（本地时间 HH:MM；留空 = 关闭）：遇到安全验证中断后按此时间核对是否已领取，并在有效期最后一天触发提醒 |
| `REMINDER_ENABLED` | `1` | 未领取到期提醒开关（复用 `claim_failed` 事件发送，`kind=expiry_reminder`） |
| `REMINDER_COUNT` | `3` | 每场限免最多提醒次数（1–12） |
| `REMINDER_INTERVAL_MIN` | `60` | 多次提醒间隔（分钟，5–1440）；第 1 次在最后一天 18:00 或仅一天场次检测到未领取时立即发送，之后按此间隔重复 |
| `RETRY_COOLDOWN_MIN` | `180` | 有游戏失败 / 未登录时的重试间隔（分钟） |
| `LIBRARY_CACHE_HOURS` | `6` | Epic 账号库（订单历史）缓存有效小时数；期限内复用 `library.json`，不重复探测；`0` = 每次运行都刷新 |
| `GIVEAWAY_UPDATE_HOURS` | `24` | Epic 历史赠送目录自动更新周期（小时，0–168；`0` = 关闭定时更新，仍可在历史页手动更新）；全部来源失败时保留本地目录、60 分钟后重试并按「无法访问」通知 |
| `LOG_ROTATE_HOURS` | `24` | 运行日志定时切割周期（小时，1–168）；到期自动归档到 `logs/archive/claimer-YYYYMMDD-HHMMSS.log` 并开始新文件（单文件超过 2MB 也会立即归档） |
| `LOG_KEEP_FILES` | `14` | `logs/archive/` 最多保留的归档份数（1–100），超出后清理最旧的 |
| `JOURNAL_RETENTION_DAYS` | `30` | 每一步截图轨迹按天保留（0–365；`0` 表示不按天清理，仍最多保留最近 30 次） |
| `NOTIFY_COOLDOWN_HOURS` | `12` | 同一事件 / 失败原因的 Webhook 通知冷却（小时） |
| `NOTIFY_SUCCESS` | `1` | 领取成功是否发通知（`event=claim_success`） |
| `NOTIFY_FAILURE` | `1` | 普通领取失败是否发通知（`event=claim_failed`） |
| `NOTIFY_LOGIN_LOST` | `1` | 登录丢失 / 安全验证是否发通知（`event=login_lost`） |
| `NOTIFY_UNREACHABLE` | `1` | Epic 接口 / CDP 不可达是否发通知（`event=unreachable`） |
| `NOTIFY_SPECIAL_LOGIN_LOST` | `1` | 登录丢失是否同时发到 `WEBHOOK_SPECIAL_URL` |
| `NOTIFY_SPECIAL_UNREACHABLE` | `1` | 无法访问是否同时发到 `WEBHOOK_SPECIAL_URL` |
| `HEARTBEAT_ENABLED` | `1` | 是否发送定时心跳（供 Webhook Hub 失联监测） |
| `HEARTBEAT_INTERVAL_MIN` | `5` | 心跳最小间隔（分钟） |
| `DRY_RUN` | `0` | 置 `1` 时只定位按钮不点击（守护进程同理） |
| `CLAIM_TIMEOUT` | `75` | 点击下单后等待订单结果的秒数 |
| `PAGE_TIMEOUT` | `45` | 打开页面 / 等待按钮出现的秒数 |
| `MAX_CLAIMS_PER_RUN` | `0` | 单次最多尝试领取几个（0 = 不限） |
| `COUNTRY` / `LOCALE` | `CN` / `zh-CN` | 免费列表区域与语言 |
| `DAEMON_START_DELAY_SEC` | `15` | 守护进程启动后首次运行前等待秒数 |
| `WEB_TCP` | `0` | 管理界面默认不监听 TCP 端口，只走飞牛统一网关的 `app.sock`；置 `1` 才额外在 `WEB_HOST:WEB_PORT` 上监听（仅供本机/自建反代调试） |
| `WEB_HOST` | `127.0.0.1` | 仅 `WEB_TCP=1` 时生效的 TCP 监听地址 |
| `WEB_PORT` | 空（`WEB_TCP=1` 时用 `TRIM_SERVICE_PORT` 或 `39393`） | 仅 `WEB_TCP=1` 时生效的 TCP 端口 |
| `WEB_SOCKETS` | 空 | 管理界面 unix socket 路径（冒号分隔）；留空自动用 `target/app.sock` 与 `var/app.sock` 两处供飞牛统一网关反代 |
| `AGENT_API_HOST` | `0.0.0.0` | 可选 Agent API 监听地址（**仅存在有效 Key 时才启动监听**；监听失败后修复配置并重启应用或重新生成 Key 会重试）。建议仅在 Tailscale / 可信局域网使用 |
| `AGENT_API_PORT` | `8640` | Agent API 监听端口（避开 32768–60999 临时端口段；与飞牛小管家 `8630`、Webhook Hub `8787` 错开；修改后重启应用生效） |

## 接入 Webhook Hub（多事件通知 + 心跳）

本应用向 `WEBHOOK_URL`（统一渠道）POST 一条 JSON（`Content-Type: application/json`），事件按 `event` 字段区分；`login_lost` / `unreachable` 还会同时发到 `WEBHOOK_SPECIAL_URL`（特殊渠道，若已配置）：

| event | 触发条件 | 是否可发特殊渠道 | 消息示例（`message`） |
| --- | --- | --- | --- |
| `claim_success` | 本轮有新领取成功 | 否 | `Epic 免费游戏领取成功：Sea of Stars…` |
| `claim_failed` | 领取流程失败（结算页找不到按钮 / 验证码 / 下单超时等）；**未领取到期提醒也复用此事件**（`kind=expiry_reminder`，消息含「第 X/3 次」） | 否 | `Epic 免费游戏领取失败：Sea of Stars（结算页未找到下单按钮）…` / `Epic 领取提醒（第 1/3 次）：《Sea of Stars》尚未领取…` |
| `login_lost` | 未登录 / 登录态失效 / 被安全验证拦截 | 是（`NOTIFY_SPECIAL_LOGIN_LOST`） | `Epic 登录丢失：… 请在 Chrome 浏览器里重新登录 Epic 账号` |
| `unreachable` | Epic 免费列表接口失败 / Chrome 浏览器 CDP 不可达 | 是（`NOTIFY_SPECIAL_UNREACHABLE`） | `Epic 领取器无法访问：Chrome 浏览器 CDP 不可达…` |
| `heartbeat` | 守护进程定时心跳（默认每 5 分钟评估） | 否 | `Epic 领取器心跳：运行正常…`（供 Webhook Hub 心跳任务做 `unmatched` 失联监测） |
| `test`（或 `--test-webhook <event>`） | 界面 / CLI 测试 | 按事件 | `Epic 领取器测试通知（<事件名>，不是真实事件）` |

失败消息体示例：

```json
{
  "source": "epic-claimer",
  "app": "epic-claimer/1.11.1",
  "event": "claim_failed",
  "level": "error",
  "message": "Epic 免费游戏领取失败：Sea of Stars（未登录 Epic 账号）。时间 2026-12-25 21:20:05，详情见 NAS 日志 /var/apps/epic-claimer/var/logs",
  "time": "2026-12-25 21:20:05",
  "host": "FN-8100T",
  "failures": [{"offer_id": "b515…", "title": "Sea of Stars", "reason": "未登录 Epic 账号", "detail": "…"}],
  "total_failures": 1
}
```

> 详细字段与 Webhook Hub 任务配置见 [docs/webhookhub.md](docs/webhookhub.md)。通知渠道推荐使用 Webhook Hub 的 `mail_gateway`（转发到自建邮件网关，SMTP 凭据不落在 Webhook Hub），也支持邮箱 SMTP、PushPlus 等；失联监测参考 `clawhunt_vm` 心跳任务。

### 一键创建会话与三条任务

1. 管理员登录 Webhook Hub 后台 → **接入密钥**（`/admin/agent-keys`）→ 生成临时 Key（勾选 `sessions:read/write`、`tasks:read/write/run`、`messages:read`）。Key 只显示一次，形如 `whk_xxxxxxxx_…`。
2. 在任意能访问 Webhook Hub（`http://100.100.10.77:8787`）的机器上运行：

   ```bash
   # 推荐：Webhook Hub 的 mail_gateway 渠道（由自建邮件网关统一发信）
   # notifiers.json 内容示例（mgw_ 为邮件网关会话密钥）：
   # [{"type":"mail_gateway","config":{"api_base":"http://host.docker.internal:18765",
   #   "api_key":"mgw_xxx","to":"receiver@example.com","subject_prefix":"[Epic 领取] "}}]
   python3 scripts/setup_webhook_hub.py --key whk_xxx \
       --notifiers-json notifiers.json --test

   # 备选：邮箱 SMTP SSL 465（与 bettergi 任务字段一致）
   python3 scripts/setup_webhook_hub.py --key whk_xxx \
       --email-to receiver@example.com --smtp-user bot@163.com --smtp-pass '<163授权码>' \
       --subject-prefix '[Epic 领取] ' --test
   # 可选：特殊渠道（登录丢失 / 无法访问）单独一个会话 + PushPlus / 另一个邮箱
   #   --special-session epic-claimer-alert --special-pushplus-token <token>
   #   （或不建特殊会话，直接 --special-notifiers-json special.json 把特殊渠道挂在主会话的告警任务上）
   ```

   > 临时 `whk_`、接收 URL（含 Token）和邮件网关 `mgw_` 都只用于本次配置；`notifiers.json` 含密钥，注意文件权限，不要提交到仓库。

   脚本会：
   - 创建 / 复用会话 `epic-claimer`（`display_fields=event,message`，保留 30 天），打印**一次性的** `WEBHOOK_URL=…`；
   - 创建三条任务（cron 默认 `*/5 * * * *`，回溯 `recent_min` 6 分钟，间隔略小于窗口以确保不漏消息）：
     - **Epic 领取结果通知**：`event = claim_success | claim_failed`（`field_equals`，`any`），`notify_when=matched`，发统一渠道；
     - **Epic 登录丢失与无法访问提醒**：`event = login_lost | unreachable`，`matched`，发统一渠道 + 特殊渠道（`--special-session` 时在特殊会话里单独建一条走特殊渠道的任务）；
     - **Epic 领取器心跳监测**：`keyword = Epic 领取器心跳`，`notify_when=unmatched`（参考 `clawhunt_vm`），窗口内没收到心跳就通知 → 领取器/GCD 失联监测；cron 为 `*/5 * * * *\n30 8 * * *` 每天 08:30 额外汇总一次。
   - `--write-env <epic-claimer.env 路径>` 会把 `WEBHOOK_URL` / `WEBHOOK_SPECIAL_URL` 直接写进 NAS 上的配置。
3. 如果会话已存在但没保存过接收 URL：`--rotate-token` 可重置并返回新的 `WEBHOOK_URL`（旧 URL 立即失效）。
4. 验证：界面「通知」页按事件发送测试通知，或运行 `epic-claimer.py --test-webhook login_lost`、`--heartbeat`，再到 Webhook Hub 后台点任务「立即运行」查看通知结果。

> 说明：Webhook Hub 的任务引擎不会记录「哪条消息已通知过」，因此脚本把 cron 间隔（5 分钟）设得比回溯窗口（6 分钟）略短，让同一条消息只被一个运行窗口命中一次；任务级 `run_task` 无消息级去重，若把窗口开太大可能重复推送。本应用侧另有按事件冷却（默认 12 小时），测试通知会绕过开关与冷却。新版任务不依赖 `message` 关键词做事件路由（改用 `field_equals event`），`message` 关键词只用于心跳任务。

## 运行轨迹日志与截图

每次运行（定时 / 立即领取 / CLI）都会创建 `journal/<run_id>/`（`run_id` 形如 `20261226-212000-3fa2`）：

- `journal.json`：运行元信息（开始 / 结束时间、触发方式、是否试运行、状态、错误、摘要）与 `steps[]`（序号、时间、`+t` 秒、动作、消息、`click: {x, y, text}`、页面 URL / 标题、`detail` 摘要、截图文件名、级别 `info/warn/error`）。
- PNG 截图：关键节点通过 CDP 截图（打开结算页、按钮 disabled / 可用、勾选同意条款、点击下单前后、订单轮询、重新点击下单、失败结果等）；单次最多 40 张，自动保留最近 30 次运行。
- 常见 `action`：`run_start` 开始运行、`free_games` 获取免费列表、`skip_done` 跳过已完成、`cdp_connected` CDP 已连接、`browser_tab` 创建标签页、`login_check` 检查登录态、`claim_start` 开始领取、`open_checkout` 打开结算页、`toggle_agree` 勾选同意条款、`button_disabled` 下单按钮暂不可用、`button_ready` 下单按钮可点击、`click_order` 点击下单、`click_order_retry` 重新点击下单、`order_poll` 等待订单结果、`result` 最终结果等。
- 日志页「每一步截图日志」：左侧运行记录列表支持按日期 / 触发方式 / 状态搜索与筛选（全部 / 有失败异常 / 已完成 / 运行中 / 其他），右侧查看选中运行的每步耗时、点击坐标与目标文案、页面地址、截图缩略图（点击在当前页面弹层放大，可切换上一张 / 下一张或在新标签页看原图，Esc / 点击遮罩关闭）、页面文本摘要，或下载 `journal.json`；每 2 秒自动刷新（可暂停），自动保留最近 30 次 / 30 天、单次最多 40 张截图；窄屏先看列表、点击进详情并可返回。
- 日志页「纯日志」：左侧为当前日志与历史归档列表（可按名称 / 日期搜索、按当前 / 归档筛选），右侧为固定深色终端（`#0F1B2D` 背景、`#ECECEC` 正文）显示最近 300 行并实时刷新，向上翻阅不跳回底部；可暂停/继续自动刷新、手动「立即切割」、下载当前日志；点击左侧历史归档可在右侧只读查看全文并可下载；日志默认每 24 小时或 >2MB 切割并保留最近 14 份。
- 界面在内容区底部常驻免责声明提示，侧边栏底部也有简要提示；设置页左侧新增 **免责声明** 分类，显示完整使用边界与风险说明；安装向导第一步同样展示免责声明。
- 文件位置：`/var/apps/epic-claimer/var/journal/`（与失败快照 `debug/` 并存，不替代 `debug/*-fail.*`）。Agent API 可直接读取：`GET /api/agent/journal/latest`。

## 历史记录、Epic 赠送清单与游戏库价值

- **数据来源**：赠送记录来自公开仓库 [josephmate/EpicFreeGamesList](https://github.com/josephmate/EpicFreeGamesList)（仅保留 PC 记录、按归一化标题合并同一游戏多次限免）；原价通过 Epic Games Launcher 公共 GraphQL `Catalog.searchStore(country=US)` 查询，金额单位为美分、币种 USD（Epic 美区标价，仅作参考，不等同实付金额或国区价格）。重新生成快照：
  ```powershell
  python scripts/build-giveaway-catalog.py --workers 8
  ```
  脚本会尝试 GitHub 镜像 `https://v4.gh-proxy.org/`，结果写入 `vendor/app/data/epic-giveaways.json` 并随 fpk 打包，运行时无需联网查询历史清单。
- **账户库核对**：`library.json` v2 为每条订单保存 `offer_id`、`namespace`、`title`、`obtained_ts` / `obtained_at`（来自订单 `createdAtMillis`），并生成 `titles` / `base_titles` 索引。核对当前 / 历史免费游戏时依次匹配：精确 `offerId` / `namespace` → 赠送目录中同一游戏的别名 offerId（`price_id` / 历史活动 `epic_ids`）→ 归一化标题 / 去版本后缀标题兜底。因此免费活动 offerId 与订单里的游戏本体 offerId 不同（如 Monument Valley 3 `c44e…` vs `359f…`）也能识别为「已在库」，首页不再误显示「领取失败」。
- **在库中**：Epic 账号库订单（含免费领取与购买）+ 本软件领取记录，按归一化标题合并同款重复订单（保留最早入库时间），按 `acquired_ts` 倒序排列（无入库时间的旧记录排最后）；支持按名称搜索、按来源筛选（全部来源 / 本软件领取 / Epic 账号库）；每行显示实际入库时间与匹配到的美区原价。
- **Epic 送过**：展示全部 653 款历史赠送 PC 游戏，逐款标记已领取 / 未领取（同时参考账号库订单与本地领取记录）、入库时间；支持名称搜索、领取状态筛选、按赠送日期 / 原价从高到低 / 名称排序。
- **价值统计**：历史页顶部的价值卡显示「已领取免费游戏估值」（账号库 + 本地领取记录中能匹配到赠送历史且有美区原价的游戏原价之和）、「已领取 / 全部」数量与「历史赠送总价值」；未收录原价的游戏不计入估值，并在卡片底部注明。

## Agent API（临时高权限 Key，可选）

- **生成**：管理界面「设置 → Agent API 高权限密钥」填写用途 / 领取人（写入日志用于区分调用方）与有效期（1–1440 分钟，默认 60），点击「生成高权限 Key」。明文 `epk_…` **只显示一次**；服务端只保存 SHA-256 摘要、前缀与有效期。Key 为高权限（`read` + `run`：读取监控数据与触发领取 / 测试通知 / 心跳；不能管理其他 Key，避免提权）。
- **监听**：只有存在未过期、未吊销的 Key 时才监听 `AGENT_API_HOST:AGENT_API_PORT`（默认 `0.0.0.0:8640`；HTTP 明文，仅建议在 Tailscale / 可信局域网使用）；吊销最后一个有效 Key 后自动停止监听。管理界面本身仍只监听飞牛统一网关 `app.sock`，不占页面端口、不需要访问令牌。
- **鉴权**：请求头 `Authorization: Bearer epk_…` 或 `X-API-Key: epk_…`；过期 / 吊销返回 401，只读 Key 调写接口返回 403。`GET /api/agent/health` 无需鉴权（只返回版本与 `auth_required: true`）。

```bash
KEY=epk_xxx   # 生成时只显示一次
BASE=http://100.100.10.77:8640

curl -H "Authorization: Bearer $KEY" $BASE/api/agent/status
curl -H "Authorization: Bearer $KEY" $BASE/api/agent/journal/latest
curl -H "Authorization: Bearer $KEY" "$BASE/api/agent/journal/file?run=<run_id>&name=06-login_check.png" -o step.png
curl -H "Authorization: Bearer $KEY" "$BASE/api/agent/logs?lines=200"
curl -H "Authorization: Bearer $KEY" $BASE/api/agent/debug/files
curl -H "X-API-Key: $KEY" -X POST $BASE/api/agent/actions/run-now -H 'Content-Type: application/json' -d '{"dry_run": false}'
curl -H "Authorization: Bearer $KEY" $BASE/api/agent/library
curl -H "Authorization: Bearer $KEY" -X POST $BASE/api/agent/actions/login-check -H 'Content-Type: application/json' -d '{}'
```

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/agent/health` | 无鉴权健康检查 |
| GET | `/api/agent/me` | 当前 Key 公开信息 + Agent API 监听状态 |
| GET | `/api/agent/status` | 轻量实时状态（守护进程状态、是否运行中、最新轨迹摘要、下次运行计划、登录状态 `login`、账号库 `library`） |
| GET | `/api/agent/overview` | 完整概览（免费列表、计数、上次运行、脱敏配置视图、最新轨迹摘要、登录状态与账号库状态） |
| GET | `/api/agent/library` | 登录状态与 Epic 账号库缓存（同步时间、条目数、是否过期、最近错误；不回显订单明细） |
| GET | `/api/agent/history/claimed` | 「在库中」列表（账号库 + 本地领取，按实际入库时间倒序、合并同款，含美区原价与估值） |
| GET | `/api/agent/history/giveaways` | Epic 送过的 PC 游戏清单（是否已领取、原价、价值统计） |
| GET | `/api/agent/journal/runs?limit=20` | 最近运行轨迹列表 |
| GET | `/api/agent/journal/latest` | 最新一次运行完整轨迹（无记录返回 `run: null`） |
| GET | `/api/agent/journal/run?id=<run_id>` | 指定运行完整轨迹 |
| GET | `/api/agent/journal/file?run=<run_id>&name=<文件名>` | 轨迹截图 / JSON（`download=1` 作为附件下载） |
| GET | `/api/agent/logs?lines=200` | 最近日志（最多 300 行） |
| GET | `/api/agent/debug/files` | 失败快照列表（附 API URL） |
| GET | `/api/agent/debug/file?name=<文件名>` | 失败快照图片 / 文本 |
| GET | `/api/agent/config` | 配置脱敏视图 |
| GET | `/api/agent/notifications` | 通知状态与通道脱敏信息 |
| POST | `/api/agent/actions/run-now` | 触发立即领取（body 可带 `{"dry_run": true}`） |
| POST | `/api/agent/actions/login-check` | 立即探测 Chrome CDP 与 Epic 登录态（body 可带 `{"force_library": true}` 同时强制刷新账号库） |
| POST | `/api/agent/library/sync` | 登录正常时立即刷新 Epic 账号库缓存（忽略 TTL） |
| POST | `/api/agent/actions/test-webhook` | 发送测试通知（body 可带 `{"event": "claim_failed"}`） |
| POST | `/api/agent/actions/heartbeat` | 立即发送心跳 |

### 失败原因（`failures[].reason`）

| reason | 含义 / 处理 |
| --- | --- |
| `Chrome 浏览器 CDP 不可达` | `fygo-browser` 没运行 / 未安装 / CDP 网关端口变了。打开一次「Chrome 浏览器」应用，或检查 `CDP_BASE` |
| `未登录 Epic 账号` / `登录态失效（被跳转到登录页）` | 在「Chrome 浏览器」里重新登录 epicgames.com；如果登录验证一直过不去，用下面「从 Ego / Chrome 导入 Epic 登录态」 |
| `被安全验证拦截` / `下单后遇到安全验证 / 人机校验` / `下单后出现验证码` | Epic / Cloudflare / hCaptcha 风控。1.11.0 起会立即中断本次领取、暂停自动重试并按 `login_lost` 发送「Epic 安全验证拦截」通知；之后每天 18:00 检查是否已领取，有效期最后一天 18:00 起/仅一天有效期检测后每小时提醒一次共 3 次。请在飞牛 Chrome 里打开 `store.epicgames.com` 手动完成验证并领取，或点「立即领取」手动重试；必要时按 Epic 官方建议关代理/VPN、清 Cookie 或用无痕窗口 |
| `结算页未找到下单/获取按钮` / `结算页下单按钮不可点击` | Epic 结算页改版、被拦截，或页面加载超时。1.4.1 起会先勾选同意条款复选框、支持 Shadow DOM 与常见付款按钮 class，等待按钮可用后再点击；失败时 `/var/apps/epic-claimer/var/debug/*-fail.txt` 末尾含 `--- diagnose ---`（可见控件与按钮 disabled 状态），配合 `*-fail.png` 截图可快速定位，提 Issue 时请附上（去掉个人信息） |
| `等待订单结果超时` | 点了下单但 75 秒内没看到成功/失败文案；看 debug 快照或手动到 Epic 订单页确认 |
| `免费游戏列表接口请求失败` | 访问 `store-site-backend-static-ipv4.ak.epicgames.com` 失败（网络 / DNS / 代理） |
| `脚本异常` | 代码异常，日志里有 traceback |

### 从 Ego / Chrome 导入 Epic 登录态（登录验证过不去时）

当飞牛「Chrome 浏览器」里 Epic 登录验证反复失败（例如邮箱安全码提示「错误回复。请刷新页面。」），可以在本机电脑用 Ego / Chrome 登录 Epic，再把登录 Cookie 导入飞牛 Chrome 浏览器：

1. 在本机 Ego / Chrome 打开 `https://store.epicgames.com` 登录 Epic，确认右上角能看到账号头像；**登录成功后关闭该浏览器窗口**（释放 Cookies 数据库）。
2. 在电脑的项目目录运行导出脚本（Windows；解密 Cookie 需要 `pycryptodome`，首次可执行 `python -m pip install pycryptodome`）：

   ```powershell
   python scripts/export_epic_cookies.py --browser ego --output epic-cookies.json
   # 或 --browser auto 自动选择含 Epic 登录 Cookie 的最新浏览器配置
   ```

   如果本机 Edge / Chrome 是较新版本，Cookie 数据库使用 App-Bound（v20）加密且运行时锁库，数据库模式会报 `v20 不支持` 或 `被浏览器占用`。改用 CDP 模式实时读取，不需要解密数据库：

   ```powershell
   # 打开一个独立临时 Edge 窗口（不影响正在运行的浏览器），在里面登录 Epic 后脚本自动导出并关闭窗口
   python scripts/export_epic_cookies.py --browser edge --cdp --fresh-profile --output epic-cookies.json
   ```

   > 新版 Edge / Chrome 不允许对默认配置目录开启调试端口（会忽略 `--remote-debugging-port`），所以 `--cdp` 需要配合 `--fresh-profile` 在独立临时配置里登录一次；脚本检测到 `EPIC_BEARER_TOKEN` 等关键 Cookie 后自动导出并清理临时配置。

   脚本只导出 `epicgames.com` / `epicgames.dev` 域名的 Cookie，不会打印 Cookie 值；输出文件包含登录凭据，导入后请删除，不要提交到 git（`.gitignore` 已忽略 `epic-cookies*.json`）。
3. 打开飞牛上的 epic-claimer 管理界面 → **设置 → Epic 登录态（从 Ego / Chrome 导入）** → 选择 `epic-cookies.json` → 点 **导入登录态**。后端会经 CDP 清理飞牛 Chrome 浏览器里旧的 epicgames Cookie、写入导入的 Cookie，并自动打开 Epic 账号页验证，约 10–45 秒返回是否 `已登录`。
4. 验证成功后回「免费」页点「立即领取」，或在「通知 → 下载完整日志」里确认 `Epic 登录态: logged_in`。

说明：导入的 Cookie 只在内存中经 CDP 写入飞牛「Chrome 浏览器」（由 Chrome 自己保存），不会写入 `/var/apps/epic-claimer/var/`，也不写日志；接口为 `POST /api/session/import`（仅允许 `epicgames.com` / `epicgames.dev` 域名，最多 500 个）。

## 日志与状态

| 路径（`/var/apps/epic-claimer/var/`，即 `TRIM_PKGVAR`） | 说明 |
| --- | --- |
| `epic-claimer.env` | 配置（600 权限） |
| `state.json` | 每个 offer 的状态、领取历史（最近 300 条）、历史免费场次 `offers_seen`（最近 400 条）、通知记录 `notifications`（最近 60 条，含 `event` / `channel` 统一或特殊）、上次运行摘要、手动触发记录、通知冷却记录、心跳状态 `heartbeat`、下次计划/重试时间戳 |
| `logs/claimer.log` | 运行日志（单文件 >2MB 或到达 `LOG_ROTATE_HOURS` 自动归档到 `logs/archive/claimer-YYYYMMDD-HHMMSS.log` 并重新开始记录） |
| `logs/archive/claimer-*.log` | 历史归档日志（保留最近 `LOG_KEEP_FILES` 份，可在日志页下载） |
| `logs/maintenance.json` | 日志维护元数据（上次/下次切割时间、上次切割原因与归档文件名、轨迹清理记录） |
| `logs/lifecycle.log` | 安装 / 升级 / 启动 / 停止记录 |
| `debug/*-fail.txt` / `*-fail.png` | 失败时的页面 URL + 文本快照与页面截图（诊断页面改版用，不含 Cookie；登录丢失为 `*-login.*`、安全验证为 `*-security.*`、异常为 `*-exception.*`；自动保留最新 80 个） |
| `journal/<run_id>/journal.json` + `*.png` | 每次运行的逐步轨迹（动作、耗时、点击坐标与按钮文案、页面 URL / 文本摘要、截图）；按 `JOURNAL_RETENTION_DAYS`（默认 30 天）与最近 30 次清理、单次最多 40 张截图 |
| `library.json` | Epic 账号库缓存 v2（订单历史核对结果：`synced_at` / `offers`（每条含 `offer_id` / `namespace` / `title` / `obtained_ts` / `obtained_at`）/ `namespaces` / `titles` / `base_titles` / 条目数、`pages`、`truncated` 是否未读完、来源、最近一次错误、登录状态）；`LIBRARY_CACHE_HOURS` 内复用，减少重复探测；只保存游戏标识、名称与入库时间，不保存完整订单号或支付信息 |
| `agent_keys.json` | Agent API 临时 Key 记录（只存 `epk_` 前缀、SHA-256 摘要、名称、有效期、吊销 / 最近使用；不存明文；尝试 `chmod 600`） |

## 安全说明

- 不保存 Epic 账号密码；不把 Epic Cookie 写入应用数据目录或日志——默认复用飞牛「Chrome 浏览器」自身保存的会话；从 Ego / Chrome 导入时仅经 CDP 写入该浏览器（具体字段校验后写入，最多 500 个、仅限 epicgames 域名）。CDP 只用于在同源页面上下文里读 DOM 与模拟鼠标点击。
- `WEBHOOK_URL` / `WEBHOOK_SPECIAL_URL` 含接收 Token：只写在权限 600 的 `epic-claimer.env`（以及 `data/` 下 gitignored 的本地草稿），日志与界面里一律脱敏（`mask_secret`）；界面只显示域名前缀与尾号。
- 管理界面鉴权：只监听飞牛统一网关的 Unix Socket（`app.sock`，权限 666 供网关进程连接），**不开放页面 TCP 端口**，登录态由飞牛统一校验，应用不设访问令牌或密码（与 `xiaomi-camera-viewer` 一致）。只有显式开启 `WEB_TCP=1` 调试时才会在 `WEB_HOST:WEB_PORT` 上额外提供 HTTP（请自行限制来源）。
- 可选 Agent API：仅在存在有效临时 Key 时监听 `AGENT_API_HOST:AGENT_API_PORT`（默认 `0.0.0.0:8640`，HTTP 明文）；Key 形如 `epk_…`，只存 SHA-256、明文只显示一次、有效期 1–1440 分钟且可随时吊销，不提供管理 Key 的 API 以防提权，写操作需 `run` scope；吊销全部 Key 后立即停止监听。不需要 Agent API 时请吊销所有 Key，或将其限制在 Tailscale / 可信局域网。
- 运行轨迹与失败快照中的截图可能包含 Epic 页面上的账号昵称或订单信息：只保存在应用数据目录（仅本机网关界面与持有效 Key 的 Agent 可读），提 Issue 时请注意打码。`library.json` 只保存订单历史中游戏的 offerId / namespace / 标题 / 入库时间，用于核对是否已在库与排序，不保存价格、订单号等支付信息；日志只记录同步到的条目数与页数，不打印订单明细。内置的 `vendor/app/data/epic-giveaways.json` 与运行时更新的 `<数据目录>/epic-giveaways.json` 只含公开的 Epic 历史赠送游戏名称、日期、公开 offerId 与美区标价，不包含任何账号数据；运行时只从公开镜像拉取赠送清单、向 Epic Launcher GraphQL 查询公开原价，不会在运行时上传本地游戏库。界面写操作只有「立即领取」「发送测试通知」「立即心跳」「导入 Epic 登录态」「重新检测登录」「刷新账号库」「保存白名单设置项」，保存设置时只写回 `epic-claimer.env` 的白名单键，不会读取或回显明文 Token。
- 不向任何第三方上报数据；只访问 Epic 官方域名（界面卡片封面图直连 Epic CDN）、本机 CDP 与你配置的 Webhook Hub。
- 自动化领取处于 Epic 服务条款的灰色地带，存在风控 / 封号理论风险，请自行评估（建议用不常用的小号先试）。

## 已知限制

- 依赖 Epic 结算页的**按钮文案 / 成功文案**匹配（`ORDER_BUTTON_LABELS`、`SUCCESS_MARKERS` 等常量在 `vendor/app/epic-claimer.py` 顶部），Epic 改版后可能需要更新文案；有 `debug/*-fail.txt` 便于快速定位。也可在「Chrome 浏览器」里手动打开免费页点「获取」——vogler 原版的内嵌 iframe 流程本实现未做（跨域 iframe 里点按钮更复杂），改用 claabs 的顶层结算页方案。
- 只支持 Epic Games Store，不处理 Prime Gaming / GOG。
- 只处理 100% off 的「免费领取」；其他折扣一律忽略。
- 「Mystery Game」等未公布的占位条目没有促销时间窗，会自动跳过，等 Epic 公布后下一轮检查再领。

## 开发与测试

```powershell
# 单元测试（纯函数 / 状态 / 多事件通知与特殊渠道 / 心跳 / 配置 / 调度 / Webhook Hub 配置脚本 / Web 管理界面统一网关模式）
python -m unittest tests.test_epic_claimer tests.test_setup_webhook_hub tests.test_web tests.test_export_epic_cookies tests.test_journal_agent -v

# CDP 集成测试：需要本机 Chrome（自动 headless 启动）；无 Chrome 时自动跳过，可用 CHROME_PATH 指定
python -m unittest tests.test_cdp_integration -v

# 打包（改版本先改 fpk/manifest 的 version / changelog）
node scripts/build-fpk.mjs
# 或指定版本：node scripts/build-fpk.mjs --version 1.0.1
```

- `cmd/`、`wizard/`、`vendor/app`（含 `vendor/app/ui/*`）必须 LF 换行，打包脚本强制检查。
- **桌面入口必须在 app.tgz 里**：`fpk/ui/`（`config` + `images/icon_*.png`）会被打进 `app.tgz`，解压后位于 `target/ui/config`，fnOS 才能按 `desktop_uidir=ui` 识别并显示「打开」按钮与桌面图标；放到 fpk 外层包根目录无效（应用中心只会显示「停用」，无法打开，1.2.1 曾踩此坑）。
- 管理界面前端为原生 HTML / CSS / JS（无构建步骤、无外链资源）；CSP 禁止内联脚本与内联样式，新增样式请写进 `app.css`，动态 `style` 通过 CSSOM 设置。
- 打包不提交 `dist/`（Release 附件提供 fpk）。

## 许可证

[AGPL-3.0-only](LICENSE)。参考项目与许可证见上文「代码参考声明」。