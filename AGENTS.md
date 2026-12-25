# AGENTS.md — epic-claimer-fpk 开发约定

## 项目定位
- fnOS 原生 fpk：`appname=epic-claimer`、`platform=all`、`checkport=false`、`ctl_stop=true`、`config/privilege` run-as root、`desktop_uidir=ui`、`desktop_applaunchname=epic-claimer.main`。
- 不依赖 Docker、不打包浏览器；领取核心在 `vendor/app/epic-claimer.py`（纯 Python 3 标准库），仅通过 `127.0.0.1:16002`（fygo-browser CDP 网关，只认 loopback Host 头）驱动飞牛「Chrome 浏览器」。
- 领取失败通知发往 Webhook Hub（`WEBHOOK_URL`，消息 `message` 必须以「领取失败」开头/包含该关键词，供 Webhook Hub 任务按关键词命中）。
- 内嵌 Web 管理界面：`vendor/app/epic_claimer_web.py`（同进程 `start_servers`，TCP `127.0.0.1:39393` + unix socket `target/app.sock` / `var/app.sock`，兼容 `/app/epic-claimer` 前缀）；前端在 `vendor/app/ui/`（原生 HTML/CSS/JS、无外链、CSP 禁内联脚本与内联样式）。前端改动遵循用户安装的 apple-design skill，并用 `contrast.mjs` 校验对比度、用本机 Chrome headless 截图核验浅色/深色与窄屏。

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