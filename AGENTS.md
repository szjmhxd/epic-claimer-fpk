# AGENTS.md — epic-claimer-fpk 开发约定

## 项目定位
- fnOS 原生 fpk：`appname=epic-claimer`、`platform=all`、`checkport=false`、`ctl_stop=true`、`config/privilege` run-as root。
- 不依赖 Docker、不打包浏览器；领取核心在 `vendor/app/epic-claimer.py`（纯 Python 3 标准库），仅通过 `127.0.0.1:16002`（fygo-browser CDP 网关，只认 loopback Host 头）驱动飞牛「Chrome 浏览器」。
- 领取失败通知发往 Webhook Hub（`WEBHOOK_URL`，消息 `message` 必须以「领取失败」开头/包含该关键词，供 Webhook Hub 任务按关键词命中）。

## 常用命令
- 单测：`python -m unittest tests.test_epic_claimer tests.test_setup_webhook_hub -v`
- CDP 集成测试（本机 Chrome headless + mock 站点）：`python -m unittest tests.test_cdp_integration -v`
- 打包：`node scripts/build-fpk.mjs`（产物在 `dist/`，`dist/` 不入库；Release 附件发布 fpk）
- 改版本：同步 `fpk/manifest` 的 `version` 与 `changelog`，再打包 `--version`（可省略，默认读 manifest）。

## 约定
- `fpk/cmd/*`、`fpk/wizard/*`、`vendor/app/*.py` 必须 LF；打包脚本会检查 CRLF 并拒绝打包。
- 不记录、不输出任何凭据：`WEBHOOK_URL` 的 token 只允许经 `mask_secret()` 脱敏后出现；永远不打印 Cookie。
- 提交信息用 Conventional Commits（feat/fix/docs/refactor/test/chore）并中文简述；每个独立改动单独 commit。
- 参考来源声明见 README「代码参考声明」，新增参考必须同步更新 README 与许可证说明。