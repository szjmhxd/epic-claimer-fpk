# Webhook Hub 接入补充说明

> 日常配置与验证可直接用图形界面的「通知」「设置」页完成：填写 / 清除 Webhook URL、点「发送测试通知」、在「通知记录」里查看每条通知是否发送成功（含未配置、冷却中、发送失败等说明），以及查看上次运行的逐游戏失败原因。也可以选择发送 `NOTIFY_SUCCESS` 的领取成功通知（成功消息同样会记入通知记录）。

## 消息体

### 失败（`event=claim_failed`，触发通知）

```json
{
  "source": "epic-claimer",
  "app": "epic-claimer/1.1.0",
  "event": "claim_failed",
  "level": "error",
  "message": "Epic 免费游戏领取失败：Sea of Stars（未登录 Epic 账号）。时间 2026-12-25 21:20:05，详情见 NAS 日志 …",
  "time": "2026-12-25 21:20:05",
  "host": "FN-8100T",
  "failures": [{"offer_id": "…", "title": "Sea of Stars", "reason": "未登录 Epic 账号", "detail": "…"}],
  "total_failures": 1
}
```

### 测试（`--test-webhook`）

`message` 为「Epic 免费游戏领取器 Webhook 测试消息（不是真正的领取失败）」——**刻意不含「领取失败」**，不会触发失败提醒任务；可在 Webhook Hub 后台「消息」里确认已收到。

### 成功（可选，`NOTIFY_SUCCESS=1`，`event=claim_success`，`level=info`）

不会命中「领取失败」任务条件。

## 推荐的 Webhook Hub 任务配置（`scripts/setup_webhook_hub.py` 自动创建）

| 字段 | 值 | 原因 |
| --- | --- | --- |
| `session` | `epic-claimer` | 会话标识，接收路径 `/hook/epic-claimer/<token>` |
| `name` | `Epic 免费游戏领取失败提醒` | 便于在后台识别 |
| `cron` | `*/30 * * * *` | 每 30 分钟检查 |
| `scope_type` / `scope_minutes` | `recent_min` / `35` | 回溯窗口略大于 cron 间隔 → 每条消息恰好命中一次 |
| `condition_logic` | `all` | — |
| `conditions` | `[{"type":"keyword","value":"领取失败"}]` | 只命中失败消息，不命中测试/成功消息 |
| `notify_when` | `matched` | 命中时才通知 |

> Webhook Hub 的任务发送引擎不会记录「哪条消息已经通知过」，也没有按消息 ID 去重：若把 `scope_minutes` 开得比 cron 间隔大很多，同一条失败可能被重复推送；本应用侧还有同因 12 小时冷却（`NOTIFY_COOLDOWN_HOURS`）。

## 手动 curl 验证（不走脚本）

```bash
# 向会话接收 URL 发一条模拟失败消息（替换 <token> 与地址）
curl -sS -X POST "http://100.100.10.77:8787/hook/epic-claimer/<token>" \
  -H "Content-Type: application/json" \
  -d '{"source":"epic-claimer","event":"claim_failed","level":"error","message":"Epic 免费游戏领取失败：手工测试（忽略）"}'
# 然后在后台把「Epic 免费游戏领取失败提醒」任务点「立即运行」查看通知结果
```

## 复用已有通知渠道

如果 Webhook Hub 后台已经配置过邮箱 / PushPlus 等渠道，可导出为 notifiers JSON（结构见 `E:\learn\webhook服务\docs\agent-api.md` 的 notifiers 章节），保存为 `notifiers.json` 后：

```bash
python3 scripts/setup_webhook_hub.py --key whk_xxx --notifiers-json notifiers.json
```