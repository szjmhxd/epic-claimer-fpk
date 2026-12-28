#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在 Webhook Hub 里一键配置「Epic 免费游戏领取」的多事件通知、渠道与心跳监测。

前置：管理员登录 Webhook Hub 后台 → 「接入密钥」(/admin/agent-keys) 生成一个临时 Key
（勾选 sessions:read/write、tasks:read/write，可再加 tasks:run 用于测试通知），
格式形如 whk_xxxxxxxx_...；Key 只用于本次运行，不要写进仓库或日志。

脚本会：
  1. 校验 Key 与权限（GET /api/agent/me）
  2. 创建（或复用）会话 `epic-claimer`：display_fields=event,message，保留 30 天
     - 新建时返回一次性的静态接收 URL（含 Token），可写入 --write-env 的 WEBHOOK_URL
     - 可选 --special-session <名称>：再建一个独立告警会话，把它的接收 URL 写入 WEBHOOK_SPECIAL_URL
       （让「登录丢失 / 无法访问」在 epic-claimer 的统一渠道之外，额外发一份到特殊渠道）
  3. 创建（或更新）三条定时任务：
     - 「Epic 领取结果通知」：最近 5 分钟消息中 event=claim_success / claim_failed → 统一渠道（邮箱等）
     - 「Epic 登录丢失与无法访问提醒」：event=login_lost / unreachable → 特殊渠道（未配特殊渠道则用统一渠道）
     - 「Epic 领取器心跳监测」（参考 clawhunt_vm）：最近 10 分钟没有「Epic 领取器心跳」→ 发告警
  4. 可选 --test：对每个任务调用一次 test-notify 验证渠道

用法示例（Windows / NAS 均可，python3 标准库）：
  python setup_webhook_hub.py --base-url http://100.100.10.77:8787 --key whk_xxx \\
      --notifiers-json notifiers.json --test
  # 或：--email-to receiver@example.com --smtp-user bot@163.com --smtp-pass '<授权码>'
  # 可再加 --special-session epic-claimer-alert --special-pushplus-token '<token>'
"""

import argparse
import getpass
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_BASE_URL = "http://100.100.10.77:8787"
DEFAULT_SESSION = "epic-claimer"
DEFAULT_SPECIAL_SESSION = ""
DEFAULT_EVENT_TASK_NAME = "Epic 领取结果通知"
DEFAULT_ALERT_TASK_NAME = "Epic 登录丢失与无法访问提醒"
DEFAULT_HEARTBEAT_TASK_NAME = "Epic 领取器心跳监测"
DEFAULT_EVENT_CRON = "*/5 * * * *"
DEFAULT_EVENT_SCOPE_MINUTES = 6
DEFAULT_HEARTBEAT_CRON = "*/5 * * * *\n30 8 * * *"
DEFAULT_HEARTBEAT_SCOPE_MINUTES = 10
DEFAULT_HEARTBEAT_KEYWORD = "Epic 领取器心跳"
EVENT_VALUES = ("claim_success", "claim_failed", "login_lost", "unreachable")

_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class HubError(RuntimeError):
    pass


class HubClient:
    def __init__(self, base_url, api_key):
        self.base = base_url.rstrip("/")
        self.key = api_key.strip()

    def request(self, method, path, payload=None, params=None):
        url = self.base + "/api/agent" + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = None
        headers = {"Accept": "application/json", "Authorization": f"Bearer {self.key}"}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with _OPENER.open(req, timeout=20) as resp:
                raw = resp.read().decode("utf-8", "replace")
                code = resp.status
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")
            raise HubError(f"{method} {path} 返回 HTTP {exc.code}: {detail[:400]}") from exc
        except urllib.error.URLError as exc:
            raise HubError(f"无法连接 Webhook Hub {self.base}：{exc.reason}（检查地址、服务是否运行、是否被代理拦截）") from exc
        try:
            body = json.loads(raw)
        except ValueError as exc:
            raise HubError(f"{method} {path} 返回的不是 JSON（HTTP {code}）：{raw[:200]}") from exc
        if not body.get("ok"):
            raise HubError(f"{method} {path} 失败：{body.get('error') or raw[:300]}")
        return body


def mask(value, keep=6):
    if not value:
        return "***"
    if len(value) <= keep * 2:
        return value[:2] + "***"
    return value[:keep] + "…" + value[-4:]


def mask_url(url):
    try:
        u = urllib.parse.urlparse(url)
        parts = [p for p in u.path.split("/") if p]
        if parts:
            parts[-1] = mask(parts[-1])
        return f"{u.scheme}://{u.netloc}/" + "/".join(parts)
    except Exception:
        return "***"


def ensure_scopes(me, need):
    scopes = set((me.get("key") or {}).get("scopes") or [])
    missing = set(need) - scopes
    if missing:
        raise HubError("临时 Key 缺少权限：" + ", ".join(sorted(missing)) + "；请在 /admin/agent-keys 重新生成并勾选")


def ensure_session(client, session, display_name, rotate_token=False):
    """返回 (action, session_obj, secret_dict|None)。"""
    listing = client.request("GET", "/sessions")
    existing = next((s for s in listing.get("sessions") or [] if s.get("session") == session), None)
    if existing is None:
        body = client.request("POST", "/sessions", {
            "session": session,
            "display_name": display_name,
            "token_mode": "static",
            "display_fields": ["event", "message"],
            "retention_days": 30,
        })
        return "created", body.get("session") or {}, body.get("secret") or {}
    if rotate_token:
        body = client.request("POST", f"/sessions/{session}/rotate-token", {"kind": "receive"})
        return "rotated", body.get("session") or {}, body.get("secret") or {}
    return "exists", existing, None


def _build_one_notifier(args, special=False):
    p = "special_" if special else ""
    notifiers_json = getattr(args, p + "notifiers_json", "")
    if notifiers_json:
        text = notifiers_json.strip()
        if os.path.exists(text):
            with open(text, "r", encoding="utf-8") as fh:
                text = fh.read()
        notifiers = json.loads(text)
        if not isinstance(notifiers, list) or not notifiers:
            raise HubError(f"--{p}notifiers-json 必须是非空 JSON 数组（与 Agent API 的 notifiers 结构一致）")
        return notifiers
    notifiers = []
    email_to = getattr(args, p + "email_to", "")
    if email_to:
        passwd = getattr(args, p + "smtp_pass", "") or os.environ.get("EPIC_SMTP_PASS", "")
        label = "特殊渠道 " if special else ""
        if not passwd:
            if not sys.stdin.isatty():
                raise HubError(f"缺少{label}SMTP 授权码：请传 --{p}smtp-pass 或设置环境变量 EPIC_SMTP_PASS")
            passwd = getpass.getpass(f"请输入{label}邮箱 SMTP 授权码（不回显）: ").strip()
        if not passwd:
            raise HubError(f"{label}SMTP 授权码不能为空")
        notifiers.append({
            "type": "email",
            "config": {
                "to": email_to,
                "subject_prefix": (getattr(args, p + "subject_prefix", "") or ("[Epic 领取告警] " if special else "[Epic 领取] ")),
                "smtp_host": getattr(args, p + "smtp_host", "smtp.163.com"),
                "smtp_port": int(getattr(args, p + "smtp_port", "465")),
                "smtp_user": getattr(args, p + "smtp_user", "") or email_to.split(",")[0].strip(),
                "smtp_password": passwd,
                "smtp_from_name": getattr(args, p + "smtp_from_name", "Webhook Hub"),
            },
        })
    pp = getattr(args, p + "pushplus_token", "")
    if pp:
        notifiers.append({"type": "pushplus", "config": {"token": pp, "template": "txt"}})
    return notifiers


def build_notifiers(args, special=False):
    return _build_one_notifier(args, special=special)


def _conditions_for_events(events):
    return [{"type": "field_equals", "path": "event", "value": ev} for ev in events]


def upsert_task(client, session, name, payload, notifiers):
    listing = client.request("GET", "/tasks", params={"session": session})
    tasks = listing.get("tasks") or []
    existing = next((t for t in tasks if t.get("name") == name), None)
    payload = dict(payload)
    payload.update({"session": session, "name": name, "enabled": True})
    if existing is not None:
        if notifiers:
            payload["notifiers"] = notifiers
        body = client.request("PATCH", f"/tasks/{existing['id']}", payload)
        return "updated", body.get("task") or {}
    if not notifiers:
        raise HubError(f"新建任务「{name}」至少需要一个通知渠道：请传 --email-to/--smtp-pass、--special-email-to/--special-smtp-pass 或 --pushplus-token")
    payload["notifiers"] = notifiers
    body = client.request("POST", "/tasks", payload)
    return "created", body.get("task") or {}


def write_env_keys(env_path, values):
    """在 epic-claimer.env 中写入/替换多个 KEY=value，保留其余行。"""
    lines = []
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    remaining = dict(values)
    out = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in remaining:
                out.append(f"{key}={remaining.pop(key)}")
                continue
        out.append(line)
    for key, val in remaining.items():
        out.append(f"{key}={val}")
    tmp = env_path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(out) + "\n")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, env_path)


def build_parser():
    p = argparse.ArgumentParser(description="在 Webhook Hub 配置 Epic 领取的多事件通知、渠道与心跳监测")
    p.add_argument("--base-url", default=os.environ.get("WEBHOOK_HUB_BASE", DEFAULT_BASE_URL), help="Webhook Hub 地址，默认 " + DEFAULT_BASE_URL)
    p.add_argument("--key", default=os.environ.get("WHK", ""), help="管理员生成的临时 Agent API Key（whk_...），也可用环境变量 WHK")
    p.add_argument("--session", default=DEFAULT_SESSION, help="会话标识，默认 epic-claimer")
    p.add_argument("--display-name", default="Epic 免费游戏领取", help="会话展示名称")
    p.add_argument("--special-session", default=DEFAULT_SPECIAL_SESSION,
                   help="可选的独立告警会话名（如 epic-claimer-alert）：配置后脚本会额外创建它，并把其接收 URL 写入 WEBHOOK_SPECIAL_URL")
    p.add_argument("--special-display-name", default="", help="独立告警会话展示名（默认取 --display-name + 告警）")
    p.add_argument("--event-task-name", default=DEFAULT_EVENT_TASK_NAME, help="领取结果任务名，默认「" + DEFAULT_EVENT_TASK_NAME + "」")
    p.add_argument("--alert-task-name", default=DEFAULT_ALERT_TASK_NAME, help="登录丢失/无法访问任务名，默认「" + DEFAULT_ALERT_TASK_NAME + "」")
    p.add_argument("--heartbeat-task-name", default=DEFAULT_HEARTBEAT_TASK_NAME, help="心跳任务名，默认「" + DEFAULT_HEARTBEAT_TASK_NAME + "」")
    p.add_argument("--event-cron", default=DEFAULT_EVENT_CRON, help="领取结果任务 cron，默认 " + DEFAULT_EVENT_CRON)
    p.add_argument("--event-scope-minutes", type=int, default=DEFAULT_EVENT_SCOPE_MINUTES, help="领取结果任务回溯分钟数，默认 %d" % DEFAULT_EVENT_SCOPE_MINUTES)
    p.add_argument("--heartbeat-cron", default=DEFAULT_HEARTBEAT_CRON, help="心跳任务 cron（可多行），默认每 5 分钟 + 每天 08:30，参考 clawhunt_vm")
    p.add_argument("--heartbeat-scope-minutes", type=int, default=DEFAULT_HEARTBEAT_SCOPE_MINUTES, help="心跳任务回溯分钟数，默认 %d" % DEFAULT_HEARTBEAT_SCOPE_MINUTES)
    p.add_argument("--heartbeat-keyword", default=DEFAULT_HEARTBEAT_KEYWORD, help="心跳消息关键词，默认「" + DEFAULT_HEARTBEAT_KEYWORD + "」")
    p.add_argument("--no-event-task", action="store_true", help="不创建/更新领取结果任务")
    p.add_argument("--no-alert-task", action="store_true", help="不创建/更新登录丢失/无法访问任务")
    p.add_argument("--no-heartbeat-task", action="store_true", help="不创建/更新心跳监测任务")
    p.add_argument("--rotate-token", action="store_true", help="会话已存在时轮换接收 Token（旧 URL 立即失效）")
    p.add_argument("--no-task", action="store_true", help="只创建/查看会话，不创建定时任务")
    p.add_argument("--write-env", default="", help="把拿到的接收 URL 写入指定的 epic-claimer.env（WEBHOOK_URL / WEBHOOK_SPECIAL_URL）")
    p.add_argument("--test", action="store_true", help="创建完成后对每个任务调用 test-notify 验证渠道（需要 tasks:run 权限）")
    # 统一渠道
    p.add_argument("--email-to", default="", help="统一渠道通知邮箱（逗号分隔多个）")
    p.add_argument("--smtp-host", default="smtp.163.com")
    p.add_argument("--smtp-port", default="465")
    p.add_argument("--smtp-user", default="", help="统一渠道发件邮箱（默认取 --email-to 第一个）")
    p.add_argument("--smtp-pass", default="", help="统一渠道 SMTP 授权码（不传则交互输入）")
    p.add_argument("--smtp-from-name", default="Webhook Hub")
    p.add_argument("--subject-prefix", default="", help="统一渠道邮件主题前缀（默认「[Epic 领取] 」）")
    p.add_argument("--pushplus-token", default="", help="统一渠道 PushPlus Token（可选）")
    p.add_argument("--notifiers-json", default="", help="统一渠道 Agent API notifiers JSON（字符串或文件路径）")
    # 特殊渠道（登录丢失 / 无法访问）
    p.add_argument("--special-email-to", default="", help="特殊渠道通知邮箱（可选）")
    p.add_argument("--special-smtp-host", default="smtp.163.com")
    p.add_argument("--special-smtp-port", default="465")
    p.add_argument("--special-smtp-user", default="", help="特殊渠道发件邮箱（默认取 --special-email-to 第一个）")
    p.add_argument("--special-smtp-pass", default="", help="特殊渠道 SMTP 授权码（不传则交互输入）")
    p.add_argument("--special-smtp-from-name", default="Webhook Hub")
    p.add_argument("--special-subject-prefix", default="", help="特殊渠道邮件主题前缀（默认「[Epic 领取告警] 」）")
    p.add_argument("--special-pushplus-token", default="", help="特殊渠道 PushPlus Token（可选）")
    p.add_argument("--special-notifiers-json", default="", help="特殊渠道 Agent API notifiers JSON（字符串或文件路径）")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        key = (args.key or "").strip()
        if not key:
            if not sys.stdin.isatty():
                raise HubError("缺少临时 Key：请用 --key whk_... 或环境变量 WHK 提供（在 Webhook Hub 后台 /admin/agent-keys 生成）")
            key = getpass.getpass("请输入 Webhook Hub 临时 Key（不回显）: ").strip()
        if not key.startswith("whk_"):
            raise HubError("临时 Key 应以 whk_ 开头")

        client = HubClient(args.base_url, key)
        me = client.request("GET", "/me")
        k = me.get("key") or {}
        print(f"Key 校验通过：{k.get('name') or '-'}（前缀 {k.get('key_prefix') or '-'}，剩余 {k.get('remaining_seconds', '?')} 秒）")
        print("权限：" + ", ".join(k.get("scopes") or []))
        ensure_scopes(me, ("sessions:read", "sessions:write", "tasks:read", "tasks:write"))

        action, session, secret = ensure_session(client, args.session, args.display_name, rotate_token=args.rotate_token)
        action_cn = {"created": "已创建", "rotated": "已轮换 Token", "exists": "已存在（沿用）"}[action]
        print(f"会话 {args.session}: {action_cn}；脱敏 Token: {session.get('token_masked') or '-'}")
        receive_url = (secret or {}).get("receive_url") or ""

        special_url = ""
        if args.special_session:
            s_action, s_session, s_secret = ensure_session(
                client, args.special_session,
                args.special_display_name or (args.display_name + " 告警"),
                rotate_token=args.rotate_token,
            )
            s_cn = {"created": "已创建", "rotated": "已轮换 Token", "exists": "已存在（沿用）"}[s_action]
            print(f"特殊渠道会话 {args.special_session}: {s_cn}；脱敏 Token: {s_session.get('token_masked') or '-'}")
            special_url = (s_secret or {}).get("receive_url") or ""

        created_tasks = []
        if not args.no_task:
            unified = build_notifiers(args, special=False)
            special = build_notifiers(args, special=True)
            if not args.no_event_task:
                t_action, task = upsert_task(client, args.session, args.event_task_name, {
                    "cron": args.event_cron,
                    "scope_type": "recent_min",
                    "scope_minutes": int(args.event_scope_minutes),
                    "condition_logic": "any",
                    "conditions": _conditions_for_events(("claim_success", "claim_failed")),
                    "notify_when": "matched",
                }, unified)
                created_tasks.append((args.session, args.event_task_name, t_action, task))
            if not args.no_alert_task:
                if args.special_session:
                    # 特殊会话单独承接登录丢失 / 无法访问；主会话的告警任务仍走统一渠道
                    alert_fallback = special or unified
                    s_action, s_task = upsert_task(client, args.special_session, args.alert_task_name, {
                        "cron": args.event_cron,
                        "scope_type": "recent_min",
                        "scope_minutes": int(args.event_scope_minutes),
                        "condition_logic": "any",
                        "conditions": _conditions_for_events(("login_lost", "unreachable")),
                        "notify_when": "matched",
                    }, alert_fallback)
                    created_tasks.append((args.special_session, args.alert_task_name, s_action, s_task))
                    main_alert_notifiers = unified
                else:
                    main_alert_notifiers = (unified + special) if special else unified
                t_action, task = upsert_task(client, args.session, args.alert_task_name, {
                    "cron": args.event_cron,
                    "scope_type": "recent_min",
                    "scope_minutes": int(args.event_scope_minutes),
                    "condition_logic": "any",
                    "conditions": _conditions_for_events(("login_lost", "unreachable")),
                    "notify_when": "matched",
                }, main_alert_notifiers)
                created_tasks.append((args.session, args.alert_task_name, t_action, task))
            if not args.no_heartbeat_task:
                t_action, task = upsert_task(client, args.session, args.heartbeat_task_name, {
                    "cron": args.heartbeat_cron,
                    "scope_type": "recent_min",
                    "scope_minutes": int(args.heartbeat_scope_minutes),
                    "condition_logic": "all",
                    "conditions": [{"type": "keyword", "value": args.heartbeat_keyword}],
                    "notify_when": "unmatched",
                }, unified)
                created_tasks.append((args.session, args.heartbeat_task_name, t_action, task))
            for sess, name, t_action, task in created_tasks:
                print(f"定时任务「{name}」({sess}) {'已更新' if t_action == 'updated' else '已创建'}：id={task.get('id')} cron={task.get('cron')!r} scope={task.get('scope_minutes')} 分钟 notify_when={task.get('notify_when')}")
                sched = task.get("schedule") or {}
                if sched.get("next_run_at"):
                    print(f"  下次运行: {sched.get('next_run_at')}（{sched.get('interval_text') or ''}）")

        if receive_url or special_url:
            print("")
            if receive_url:
                print("把下面这行写入 NAS 的 epic-claimer 数据目录 epic-claimer.env（统一渠道）：")
                print(f"WEBHOOK_URL={receive_url}")
                print(f"（脱敏显示: {mask_url(receive_url)}；明文只显示这一次，请勿发到公开渠道）")
            if special_url:
                print("把下面这行也写入 epic-claimer.env（特殊告警渠道：登录丢失 / 无法访问）：")
                print(f"WEBHOOK_SPECIAL_URL={special_url}")
                print(f"（脱敏显示: {mask_url(special_url)}）")
            if args.write_env:
                env_values = {}
                if receive_url:
                    env_values["WEBHOOK_URL"] = receive_url
                if special_url:
                    env_values["WEBHOOK_SPECIAL_URL"] = special_url
                write_env_keys(args.write_env, env_values)
                print(f"已写入 {args.write_env} 的 " + "、".join(env_values))
        elif not args.no_task:
            print("")
            print("会话已存在，接口不会再次返回明文 Token。若 fpk 里没有保存过 WEBHOOK_URL，请加 --rotate-token 重新生成（旧 URL 会失效）。")

        if args.test:
            if not created_tasks:
                raise HubError("--test 需要至少创建一个定时任务（不要加 --no-task / 全部 --no-*-task）")
            for _sess, name, _t_action, task in created_tasks:
                r = client.request("POST", f"/tasks/{task['id']}/test-notify")
                print(f"test-notify「{name}」: sent={r.get('sent')} failures={r.get('failures')}")
        return 0
    except HubError as exc:
        print(f"失败：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())