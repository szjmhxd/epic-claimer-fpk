# Webhook Hub 接入补充说明

> **免责声明**：epic-claimer 为非官方第三方工具，与 Epic Games 无关联；自动领取可能违反 Epic 服务条款并导致账号风险，仅供个人学习研究，请自行评估并优先使用官方渠道手动领取。详见 [DISCLAIMER.md](../DISCLAIMER.md)。

> 日常配置与验证可直接用图形界面的「通知」「设置」页完成：填写 / 清除统一 Webhook URL 与特殊 Webhook URL、按事件发送测试通知、查看心跳状态、在「通知记录」里查看每条通知发往「统一 / 特殊」渠道是否成功。也可以选择各事件是否开启通知（领取成功 / 领取失败 / 登录丢失 / 无法访问）。

## 消息事件（`event`）

| event | `level` | 触发条件 | 可否走特殊渠道 | `message` 开头 |
| --- | --- | --- | --- | --- |
| `claim_success` | `info` | 本轮有新领取成功 | 否 | `Epic 免费游戏领取成功：…` |
| `claim_failed` | `error` / `warn` | 普通领取失败（找不到按钮 / 下单超时 / 脚本异常等）；**未领取到期提醒也复用此事件**（`kind=expiry_reminder`，`level=warn`，消息含「第 X/3 次」） | 否 | `Epic 免费游戏领取失败：…` / `Epic 领取提醒（第 X/3 次）：…` |
| `login_lost` | `error` | 未登录 / 登录态失效 / 被安全验证拦截（`login_state=security_check`，收到后中断本轮、暂停自动重试，待每日 `DAILY_CHECK_TIME` 再检查是否已领取） | 是（`NOTIFY_SPECIAL_LOGIN_LOST`） | `Epic 登录丢失：…` |
| `unreachable` | `error` | Epic 免费列表接口失败 / CDP 不可达 / 赠送目录全部镜像同步失败 | 是（`NOTIFY_SPECIAL_UNREACHABLE`） | `Epic 领取器无法访问：…` |
| `heartbeat` | `info` | 守护进程心跳（默认每 5 分钟评估一次） | 否 | `Epic 领取器心跳：…` |
| `test` | `info` | 界面 / CLI 测试（`test=true`） | 按测试事件 | `Epic 领取器测试通知（…），不是真实事件` |

公共字段：`source=epic-claimer`、`app=epic-claimer/1.11.1`、`event`、`level`、`message`、`time`、`host`、`test`（仅测试）。各事件附加字段：

- `claim_success`：`claimed[]`（`offer_id` / `title` / `note`）、`claimed_total`、`already_owned`、`total_failures`、`run_time`；
- `claim_failed` / `login_lost`：`failures[]`（`offer_id` / `title` / `reason` / `detail`）、`total_failures`、`run_time`、`alert_kind` / `failure_kind`（如 `login_lost` / `security_check` / `verification_required`）；
- 到期提醒（`claim_failed` + `kind=expiry_reminder`）：`reminder_count`、`reminder_total`、`one_day`（是否仅一天有效期的场次），`cooldown=false`；
- `unreachable`：`alert_kind`（`epic_api` 免费列表接口失败 / `chrome_cdp` 浏览器 CDP 不可达 / `giveaway_sync` 赠送目录同步失败）、`detail`、`failures[]`（若有）。

### 示例：登录丢失（`event=login_lost`）

```json
{
  "source": "epic-claimer",
  "app": "epic-claimer/1.11.1",
  "event": "login_lost",
  "level": "error",
  "test": false,
  "message": "Epic 登录丢失：Chrome 浏览器里的 Epic 会话已失效（被跳转到登录页）… 请在 Chrome 浏览器里重新登录 Epic 账号",
  "time": "2026-12-25 21:20:05",
  "host": "FN-8100T",
  "alert_kind": "login_lost",
  "failures": [{"offer_id": "…", "title": "Sea of Stars", "reason": "登录态失效（被跳转到登录页）", "detail": "…"}],
  "total_failures": 1,
  "run_time": "2026-12-25 21:20:05"
}
```

### 示例：心跳（`event=heartbeat`）

```json
{
  "source": "epic-claimer",
  "app": "epic-claimer/1.11.1",
  "event": "heartbeat",
  "level": "info",
  "test": false,
  "message": "Epic 领取器心跳：运行正常（FN-8100T，第 42 次，上次运行 …，下次检查 …）",
  "time": "2026-12-25 21:25:00",
  "host": "FN-8100T",
  "ok": true,
  "count": 42,
  "last_run": "2026-12-25 21:20:03",
  "next_run": "2026-12-26 09:20:00",
  "interval_min": 5
}
```

## Webhook Hub 任务配置（`scripts/setup_webhook_hub.py` 自动创建）

脚本支持邮箱 SMTP 渠道、PushPlus，以及推荐的 Webhook Hub `mail_gateway` 渠道（由自建邮件网关发信，Webhook Hub 侧只保存邮件网关会话密钥 `mgw_`，不保存邮箱 SMTP 授权码）。任务条件按 `body.event` 用 `field_equals` 路由，不依赖 `message` 关键词；心跳任务沿用 `clawhunt_vm` 的思路（cron 多行 `*/5 * * * *` + `30 8 * * *`，`recent_min`，`notify_when=unmatched`）。

推荐通过 `--notifiers-json` 传入 `mail_gateway` 渠道（`mgw_...` 从邮件网关会话获取；`api_base` 默认用 Webhook Hub 容器内可访问的 `http://host.docker.internal:18765`）：

```json
[
  {
    "type": "mail_gateway",
    "config": {
      "api_base": "http://host.docker.internal:18765",
      "api_key": "mgw_xxx",
      "to": "receiver@example.com",
      "subject_prefix": "[Epic 领取] "
    }
  }
]
```

> `notifiers.json` 含密钥，仅用于本次配置并注意文件权限；不要提交到仓库或发到聊天/日志。Webhook Hub Agent API 对已有渠道密钥只回显 `***`，`PATCH` 更新已有任务时省略 `notifiers` 即保留原渠道。

| 任务 | 会话 | cron | 窗口 | 条件 | notify_when | 通知渠道 |
| --- | --- | --- | --- | --- | --- | --- |
| `Epic 领取结果通知` | `epic-claimer` | `*/5 * * * *` | `recent_min` 6 | `any`：`field_equals event=claim_success` / `field_equals event=claim_failed`（含 `kind=expiry_reminder` 领取提醒） | `matched` | 统一渠道（`--notifiers-json` / `mail_gateway` / `--email-to` / `--pushplus-token`） |
| `Epic 登录丢失与无法访问提醒` | `epic-claimer` | `*/5 * * * *` | `recent_min` 6 | `any`：`field_equals event=login_lost` / `field_equals event=unreachable` | `matched` | 统一渠道；若给了特殊渠道但没建特殊会话，则追加到同一任务 |
| `Epic 登录丢失与无法访问提醒`（特殊会话） | `epic-claimer-alert` | `*/5 * * * *` | `recent_min` 6 | 同上 | `matched` | 特殊渠道（`--special-email-to` / `--special-pushplus-token` / `--special-notifiers-json`） |
| `Epic 领取器心跳监测` | `epic-claimer` | `*/5 * * * *` 换行 `30 8 * * *` | `recent_min` 10 | `keyword = Epic 领取器心跳` | `unmatched` | 统一渠道（窗口内没收到心跳 → 领取器失联 / Webhook 发送失败） |

- `--special-session epic-claimer-alert`：额外创建特殊会话；其接收 URL 写入 `WEBHOOK_SPECIAL_URL`（应用只在 `login_lost` / `unreachable` 且对应 `NOTIFY_SPECIAL_*` 开启时发送）。主会话的告警任务仍走统一渠道 → **统一渠道收所有事件，特殊渠道额外收告警**。
- 不建特殊会话但给了特殊渠道参数时：特殊 notifiers 追加到主会话「登录丢失与无法访问提醒」任务中（统一 + 特殊一起发）。
- `body` 中 `event` 用 `field_equals` 路由，不依赖 `message` 关键词；`message` 关键词只用于心跳任务。
- 新建任务的 email notifier 必须带明文 `smtp_password`（Webhook Hub Agent API 对已有渠道的密码只回显 `***`，且在新建任务时 `***` 不会沿用其他任务的密文）；`mail_gateway` notifier 同样需要新的明文 `mgw_` 会话密钥。`--notifiers-json` 可传入已导出的完整 notifiers（含密钥，请注意文件权限，不要提交到仓库）。

### 参数速查

```bash
python3 scripts/setup_webhook_hub.py --base-url http://100.100.10.77:8787 --key whk_xxx \
  [--session epic-claimer] [--special-session epic-claimer-alert] \
  [--notifiers-json notifiers.json] [--special-notifiers-json special.json] \
  [--email-to receiver@example.com --smtp-host smtp.163.com --smtp-port 465 --smtp-user bot@163.com --smtp-pass '<授权码>' --subject-prefix '[Epic 领取] ' --smtp-from-name 'Webhook Hub'] \
  [--pushplus-token <token>] [--special-pushplus-token <token>] \
  [--event-cron '*/5 * * * *'] [--event-scope-minutes 6] \
  [--heartbeat-cron $'*/5 * * * *\n30 8 * * *'] [--heartbeat-scope-minutes 10] [--heartbeat-keyword 'Epic 领取器心跳'] \
  [--no-event-task] [--no-alert-task] [--no-heartbeat-task] \
  [--write-env /var/apps/epic-claimer/var/epic-claimer.env] [--dry-run] [--test] [--rotate-token]
```

## 手动 curl 验证

```bash
# 模拟一次登录丢失（替换 <token> 与地址）
curl -sS -X POST "http://100.100.10.77:8787/hook/epic-claimer/<token>" \
  -H "Content-Type: application/json" \
  -d '{"source":"epic-claimer","event":"login_lost","level":"error","message":"Epic 登录丢失：手工测试（忽略）"}'
# 然后在后台把「Epic 登录丢失与无法访问提醒」任务点「立即运行」查看通知结果
```

## 已知限制

- Webhook Hub 任务引擎没有「按消息去重」：`scope_minutes` 应只略大于 cron 间隔（默认 6 > 5），否则同一条消息可能被多个运行窗口重复命中；应用侧另有按事件冷却（`NOTIFY_COOLDOWN_HOURS`，默认 12 小时）。
- Webhook Hub Agent API 无法读取已有任务/渠道的 SMTP 密码：用新 Key 新建任务时需要重新提供 `--smtp-pass`；已有任务用 `PATCH` 更新时省略 `notifiers` 即保留原渠道（脚本已按此实现）。