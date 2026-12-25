# AGENTS.md — epic-claimer-fpk 开发约定

## 项目定位
- fnOS 原生 fpk：`appname=epic-claimer`、`platform=all`、`checkport=false`、`ctl_stop=true`、`config/privilege` run-as root、`desktop_uidir=ui`、`desktop_applaunchname=epic-claimer.main`。
- 不依赖 Docker、不打包浏览器；领取核心在 `vendor/app/epic-claimer.py`（纯 Python 3 标准库），仅通过 `127.0.0.1:16002`（fygo-browser CDP 网关，只认 loopback Host 头）驱动飞牛「Chrome 浏览器」。
- 通知发往 Webhook Hub：`WEBHOOK_URL` 为统一渠道，`WEBHOOK_SPECIAL_URL` 仅用于 `login_lost` / `unreachable`（特殊渠道）；事件类型：`claim_success` / `claim_failed` / `login_lost` / `unreachable` / `heartbeat` / `test`，Webhook Hub 任务用 `field_equals event` 路由、心跳用 `keyword` + `notify_when=unmatched`；`message` 文本保持中文摘要便于阅读与日志搜索。
- 内嵌 Web 管理界面：`vendor/app/epic_claimer_web.py`（同进程 `start_servers`；默认**只监听**飞牛统一网关的 unix socket `target/app.sock` / `var/app.sock`，**不监听 TCP 端口**，manifest 不含 `service_port`，兼容 `/app/epic-claimer` 前缀；`_serve_static` 必须给 HTML 注入 `<base href="{网关前缀}/">`，`cmd/main` 导出 `EPIC_BASE_PATH="${GATEWAY_PREFIX}"`，CSP 用 `base-uri 'self'`（否则无尾斜杠打开时相对路径静态资源 404；仅 `--web` 本地预览或显式 `WEB_TCP=1` 才开 TCP）。前端在 `vendor/app/ui/`（原生 HTML/CSS/JS，无外链、CSP 禁内联脚本与内联样式）；飞牛统一网关负责校验飞牛登录态，应用不需要访问令牌/密码，也不要再加 `trim-web-app.js` 宿主凭证 SDK。工具栏「独立页面打开」= 新标签页打开 `location.origin + BASE + hash`（复用飞牛登录态）。结算页下单按钮查找：`_wait_for_button()` 每轮先勾选未选中的同意条款复选框，再调用 `Page.find_clickable(ORDER_BUTTON_LABELS)`；`JS_FIND_CLICKABLE` 递归 open shadowRoot 并兼容 `[class*="payment-btn"]` 等非 button 元素，只点击 `disabled=false` 的按钮；持续 disabled 时报「结算页下单按钮不可点击」；失败快照 txt 末尾附 `--- diagnose ---`（Page.diagnose：可见控件/iframe/shadow 数）。Epic 登录态导入：`scripts/export_epic_cookies.py`（Windows，DPAPI + AES-GCM 解密 Ego/Edge/Chrome 的 `epicgames.com` Cookie）导出 `epic-cookies.json`（新版 Edge/Chrome 为 App-Bound v20 加密，数据库解不了时用 `--cdp` 走调试端口 `Storage.getCookies`；`--fresh-profile` 开临时独立窗口重新登录），界面「设置 → Epic 登录态」POST `/api/session/import` → `epic.import_cookies()` 经 CDP 清理旧 Cookie、`Network.setCookie` 写入并 `check_login` 验证；只允许 epicgames.com / epicgames.dev 域名，Cookie 值不得落盘/写日志/回显；领取任务运行中或导入进行中返回 409；`epic-cookies*.json` 已在 .gitignore。Web 另提供 `GET /api/debug/files`、`GET /api/debug/file?name=`、`GET /api/logs/download` 用于失败截图/文本快照与完整日志下载；`epic-claimer.py` 在领取失败 / 登录丢失 / 安全验证 / 异常时用 `Page.captureScreenshot` 保存 PNG（`_dump_debug(..., page=page)`），`_prune_debug` 保留最新 80 个。前端改动遵循用户安装的 apple-design skill，并用 `contrast.mjs` 校验对比度、用本机 Chrome headless 截图核验浅色/深色与窄屏。
- 打包：脚本 `scripts/build-fpk.mjs` 必须把 `fpk/ui/`（含 `ui/config` 与 `ui/images/icon_*.png`）和 `fpk/config/` 放进 `app.tgz`（解压后 `target/ui/config`），fnOS 才会按 `desktop_uidir=ui` 显示「打开」按钮和桌面图标；放在 fpk 外层根目录无效（只会显示「停用」）。manifest 不要写 `service_port` / `checkport`。

## 常用命令
- 单测：`python -m unittest tests.test_epic_claimer tests.test_setup_webhook_hub tests.test_web -v`
- CDP 集成测试（本机 Chrome headless + mock 站点）：`python -m unittest tests.test_cdp_integration -v`
- 界面本地预览：`python vendor/app/epic-claimer.py --web --web-port 39401`（`EPIC_CLAIMER_DATA_DIR` 可指向临时目录；预览模式无守护进程，「立即领取」返回 409）
- 打包：`node scripts/build-fpk.mjs`（产物在 `dist/`，`dist/` 不入库；Release 附件发布 fpk）
- 改版本：同步 `fpk/manifest` 的 `version` 与 `changelog`、`vendor/app/epic-claimer.py` 的 `APP_VERSION`，再打包 `--version`（可省略，默认读 manifest）。

## 约定
- `fpk/cmd/*`、`fpk/wizard/*`、`vendor/app`（含 `ui/*`）必须 LF；打包脚本会检查 CRLF 并拒绝打包。
- 不记录、不输出任何凭据：`WEBHOOK_URL` 的 token 只允许经 `mask_secret()` 脱敏后出现；永远不打印 Cookie；界面接口不得回显明文 Token。
- 提交信息用 Conventional Commits（feat/fix/docs/refactor/test/chore）并中文简述；每个独立改动单独 commit。
- 参考来源声明见 README「代码参考声明」，新增参考必须同步更新 README 与许可证说明。