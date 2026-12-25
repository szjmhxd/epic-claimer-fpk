#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在 Webhook Hub 里一键创建「Epic 免费游戏领取失败提醒」所需的会话与定时任务。

前置：管理员登录 Webhook Hub 后台 → 「接入密钥」(/admin/agent-keys) 生成一个临时 Key
（勾选 sessions:write、tasks:write、tasks:read，可再加 tasks:run 用于测试通知），
格式形如 whk_xxxxxxxx_...；Key 只用于本次运行，不要写进仓库或日志。

脚本会：
  1. 校验 Key 与权限（GET /api/agent/me）
  2. 创建（或复用）会话 `epic-claimer`：display_fields=event,message，保留 30 天
     - 新建时打印一次性的静态接收 URL（含 Token），可写入 --write-env 指定的 epic-claimer.env 的 WEBHOOK_URL
     - 会话已存在时不会再次返回明文 Token；可用 --rotate-token 轮换出新的接收 URL
  3. 创建（或更新）定时任务「Epic 免费游戏领取失败提醒」：
     cron 每 30 分钟检查一次最近 35 分钟的消息，内容包含「领取失败」时通知到指定渠道
  4. 可选 --test：调用 test-notify / run 验证渠道与任务

用法示例（Windows / NAS 均可，python3 标准库）：
  python setup_webhook_hub.py --base-url http://100.100.10.77:8787 --key whk_xxx \\
      --email-to 1554764876@qq.com --smtp-user zlzzz122@163.com --smtp-pass '<授权码>'
  # 已有通知渠道可用 --notifiers-json 传入与 Agent API 一致的 notifiers 数组
  # 只想先建会话拿 URL：加 --no-task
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
DEFAULT_TASK_NAME = "Epic 免费游戏领取失败提醒"
DEFAULT_CRON = "*/30 * * * *"
DEFAULT_SCOPE_MINUTES = 35
DEFAULT_KEYWORD = "领取失败"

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


def ensure_sessions_scope(me):
    scopes = set((me.get("key") or {}).get("scopes") or [])
    need = {"sessions:write", "tasks:write", "tasks:read"}
    missing = need - scopes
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


def build_notifiers(args):
    if args.notifiers_json:
        text = args.notifiers_json.strip()
        if os.path.exists(text):
            with open(text, "r", encoding="utf-8") as fh:
                text = fh.read()
        notifiers = json.loads(text)
        if not isinstance(notifiers, list) or not notifiers:
            raise HubError("--notifiers-json 必须是非空 JSON 数组（与 Agent API 的 notifiers 结构一致）")
        return notifiers
    notifiers = []
    if args.email_to:
        passwd = args.smtp_pass or os.environ.get("EPIC_SMTP_PASS") or ""
        if not passwd:
            if not sys.stdin.isatty():
                raise HubError("缺少 SMTP 授权码：请传 --smtp-pass 或设置环境变量 EPIC_SMTP_PASS")
            passwd = getpass.getpass("请输入邮箱 SMTP 授权码（不回显）: ").strip()
        if not passwd:
            raise HubError("SMTP 授权码不能为空")
        notifiers.append({
            "type": "email",
            "config": {
                "to": args.email_to,
                "subject_prefix": "[Epic 领取] ",
                "smtp_host": args.smtp_host,
                "smtp_port": int(args.smtp_port),
                "smtp_user": args.smtp_user or args.email_to.split(",")[0].strip(),
                "smtp_password": passwd,
                "smtp_from_name": args.smtp_from_name,
            },
        })
    if args.pushplus_token:
        notifiers.append({"type": "pushplus", "config": {"token": args.pushplus_token, "template": "txt"}})
    return notifiers


def upsert_task(client, args, notifiers):
    listing = client.request("GET", "/tasks", params={"session": args.session})
    tasks = listing.get("tasks") or []
    existing = next((t for t in tasks if t.get("name") == args.task_name), None)
    payload = {
        "session": args.session,
        "name": args.task_name,
        "enabled": True,
        "cron": args.cron,
        "scope_type": "recent_min",
        "scope_minutes": int(args.scope_minutes),
        "condition_logic": "all",
        "conditions": [{"type": "keyword", "value": args.keyword}],
        "notify_when": "matched",
    }
    if existing is not None:
        if notifiers:
            payload["notifiers"] = notifiers
        body = client.request("PATCH", f"/tasks/{existing['id']}", payload)
        return "updated", body.get("task") or {}
    if not notifiers:
        raise HubError("新建任务至少需要一个通知渠道：请传 --email-to/--smtp-pass 或 --pushplus-token 或 --notifiers-json")
    payload["notifiers"] = notifiers
    body = client.request("POST", "/tasks", payload)
    return "created", body.get("task") or {}


def write_env_webhook_url(env_path, receive_url):
    """在 epic-claimer.env 中写入/替换 WEBHOOK_URL=...，保留其余行。"""
    lines = []
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    found = False
    out = []
    for line in lines:
        if line.strip().startswith("WEBHOOK_URL="):
            out.append(f"WEBHOOK_URL={receive_url}")
            found = True
        else:
            out.append(line)
    if not found:
        out.append(f"WEBHOOK_URL={receive_url}")
    tmp = env_path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(out) + "\n")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, env_path)


def build_parser():
    p = argparse.ArgumentParser(description="在 Webhook Hub 创建 Epic 领取失败提醒的会话与定时任务")
    p.add_argument("--base-url", default=os.environ.get("WEBHOOK_HUB_BASE", DEFAULT_BASE_URL), help="Webhook Hub 地址，默认 " + DEFAULT_BASE_URL)
    p.add_argument("--key", default=os.environ.get("WHK", ""), help="管理员生成的临时 Agent API Key（whk_...），也可用环境变量 WHK")
    p.add_argument("--session", default=DEFAULT_SESSION, help="会话标识，默认 epic-claimer")
    p.add_argument("--display-name", default="Epic 免费游戏领取", help="会话展示名称")
    p.add_argument("--task-name", default=DEFAULT_TASK_NAME, help="定时任务名称")
    p.add_argument("--cron", default=DEFAULT_CRON, help="检查 cron（Asia/Shanghai），默认每 30 分钟")
    p.add_argument("--scope-minutes", type=int, default=DEFAULT_SCOPE_MINUTES, help="回溯分钟数，默认 35（略大于 cron 间隔，保证每条消息被检查到一次）")
    p.add_argument("--keyword", default=DEFAULT_KEYWORD, help="触发通知的关键词，默认「领取失败」")
    p.add_argument("--rotate-token", action="store_true", help="会话已存在时轮换接收 Token（旧 URL 立即失效）")
    p.add_argument("--no-task", action="store_true", help="只创建/查看会话，不创建定时任务")
    p.add_argument("--write-env", default="", help="把拿到的接收 URL 写入指定的 epic-claimer.env 的 WEBHOOK_URL")
    p.add_argument("--test", action="store_true", help="创建完成后调用 test-notify 与 run 验证（需要 tasks:run 权限）")
    p.add_argument("--email-to", default="", help="通知邮箱（逗号分隔多个）")
    p.add_argument("--smtp-host", default="smtp.163.com")
    p.add_argument("--smtp-port", default="465")
    p.add_argument("--smtp-user", default="", help="发件邮箱（默认取 --email-to 第一个）")
    p.add_argument("--smtp-pass", default="", help="SMTP 授权码（不传则交互输入）")
    p.add_argument("--smtp-from-name", default="Webhook Hub")
    p.add_argument("--pushplus-token", default="", help="PushPlus Token（可选）")
    p.add_argument("--notifiers-json", default="", help="直接传 Agent API notifiers JSON（字符串或文件路径），优先级最高")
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
        ensure_sessions_scope(me)

        action, session, secret = ensure_session(client, args.session, args.display_name, rotate_token=args.rotate_token)
        action_cn = {"created": "已创建", "rotated": "已轮换 Token", "exists": "已存在（沿用）"}[action]
        print(f"会话 {args.session}: {action_cn}；脱敏 Token: {session.get('token_masked') or '-'}")
        receive_url = (secret or {}).get("receive_url") or ""

        if args.no_task:
            pass
        else:
            notifiers = build_notifiers(args)
            t_action, task = upsert_task(client, args, notifiers)
            print(f"定时任务「{args.task_name}」{'已更新' if t_action == 'updated' else '已创建'}：id={task.get('id')} cron={task.get('cron')}")
            sched = task.get("schedule") or {}
            if sched.get("next_run_at"):
                print(f"  下次运行: {sched.get('next_run_at')}（{sched.get('interval_text') or ''}）")
            print(f"  触发条件: 最近 {args.scope_minutes} 分钟消息内容包含「{args.keyword}」→ 通知")

        if receive_url:
            print("")
            print("把下面这行写入 NAS 上的 /var/apps/epic-claimer/var/epic-claimer.env（或在应用中心向导里对应的数据目录）：")
            print(f"WEBHOOK_URL={receive_url}")
            print(f"（脱敏显示: {mask_url(receive_url)}；明文只显示这一次，请勿发到公开渠道）")
            if args.write_env:
                write_env_webhook_url(args.write_env, receive_url)
                print(f"已写入 {args.write_env} 的 WEBHOOK_URL")
        elif not args.no_task:
            print("")
            print("会话已存在，接口不会再次返回明文 Token。若 fpk 里没有保存过 WEBHOOK_URL，请加 --rotate-token 重新生成（旧 URL 会失效）。")

        if args.test:
            task_id = (locals().get("task") or {}).get("id")
            if not task_id:
                raise HubError("--test 需要同时创建/更新任务（不要加 --no-task）")
            r1 = client.request("POST", f"/tasks/{task_id}/test-notify")
            print(f"test-notify: sent={r1.get('sent')} failures={r1.get('failures')}")
            r2 = client.request("POST", f"/tasks/{task_id}/run")
            print(f"run: {json.dumps(r2.get('result'), ensure_ascii=False)}")
        return 0
    except HubError as exc:
        print(f"失败：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())