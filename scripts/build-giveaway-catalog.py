#!/usr/bin/env python3
"""生成 Epic 每周赠送历史 + 美区原价快照（vendor/app/data/epic-giveaways.json）。

数据来源：
- 赠送记录：https://github.com/josephmate/EpicFreeGamesList （epic_free_games.json）
- 原价查询：Epic Games Launcher 公共 GraphQL（Catalog.searchStore，country=US）

只保留 PC 记录（platform 为空或 pc），按归一化标题合并同一游戏多次限免。
输出为紧凑 JSON，随 fpk 打包，运行时离线可用。
"""
import argparse
import concurrent.futures
import datetime
import json
import os
import re
import sys
import time
import unicodedata
import urllib.request

HISTORY_URL = "https://v4.gh-proxy.org/https://raw.githubusercontent.com/josephmate/EpicFreeGamesList/main/epic_free_games.json"
GRAPHQL_URL = "https://launcher.store.epicgames.com/graphql"
QUERY = (
    "query searchStoreQuery($keywords:String!,$country:String!,$locale:String!){"
    " Catalog { searchStore(keywords:$keywords,country:$country,locale:$locale){"
    " elements { title id namespace price(country:$country){ totalPrice { originalPrice discountPrice currencyCode } } }"
    " } } }"
)
EDITION_SUFFIXES = [
    "standard edition", "complete edition", "deluxe edition", "definitive edition",
    "ultimate edition", "gold edition", "premium edition", "enhanced edition",
    "game of the year edition", "digital deluxe edition", "special edition",
    "next stop", "next level edition", "sunset edition", "starter edition",
    "the complete edition", "anniversary edition", "remastered",
]


def norm_title(s):
    s = str(s or "")
    for ch in ("\u2122", "\u00ae", "\u00a9"):
        s = s.replace(ch, "")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = s.lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return s


def base_title(s):
    n = norm_title(s)
    changed = True
    while changed:
        changed = False
        for suf in EDITION_SUFFIXES:
            if n.endswith(" " + suf) and len(n) > len(suf) + 3:
                n = n[: -(len(suf) + 1)].strip()
                changed = True
    return n


def fetch_json(url, data=None, headers=None, timeout=25):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def search_store(keywords, country="US"):
    body = json.dumps({"query": QUERY, "variables": {"keywords": keywords, "country": country, "locale": "en-US"}}).encode()
    headers = {"Content-Type": "application/json", "User-Agent": "EpicGamesLauncher/17.0.0"}
    data = fetch_json(GRAPHQL_URL, data=body, headers=headers)
    els = (((data or {}).get("data") or {}).get("Catalog") or {}).get("searchStore") or {}
    return els.get("elements") or []


def pick_price(title, elements):
    target = norm_title(title)
    base = base_title(title)
    best = None
    for e in elements:
        p = (((e.get("price") or {}).get("totalPrice")) or {})
        orig = int(p.get("originalPrice") or 0)
        if orig <= 0:
            continue
        en = norm_title(e.get("title"))
        eb = base_title(e.get("title"))
        score = 0
        if en == target:
            score = 3
        elif base and en == base:
            score = 2
        elif base and eb == base:
            score = 2
        elif base and len(base) >= 4 and (en.startswith(base + " ") or base.startswith(en + " ")):
            score = 1
        if score and (best is None or (score, orig) > (best[0], best[1])):
            best = (score, orig, str(e.get("id") or ""), str(e.get("namespace") or ""), str(e.get("title") or ""))
    return best


def resolve_one(item):
    title = item["title"]
    for attempt in range(3):
        try:
            els = search_store(title)
            hit = pick_price(title, els)
            if not hit and base_title(title) != norm_title(title):
                hit = pick_price(base_title(title), search_store(base_title(title)))
            return title, hit
        except Exception as exc:  # noqa: BLE001
            if attempt == 2:
                print(f"[warn] {title}: {exc}", file=sys.stderr)
                return title, None
            time.sleep(1.5 * (attempt + 1))
    return title, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vendor", "app", "data", "epic-giveaways.json"))
    ap.add_argument("--history-json", default="", help="本地 epic_free_games.json（默认在线获取）")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    if args.history_json and os.path.exists(args.history_json):
        raw = json.load(open(args.history_json, encoding="utf-8"))
    else:
        req = urllib.request.Request(HISTORY_URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=90) as r:
            raw = json.loads(r.read().decode("utf-8", "replace"))
    pc = [x for x in raw if str(x.get("platform") or "") in ("", "pc") and x.get("gameTitle")]
    groups = {}
    for x in pc:
        key = norm_title(x["gameTitle"])
        if not key:
            continue
        g = groups.setdefault(key, {"key": key, "titles": [], "dates": [], "links": [], "epic_ids": []})
        if x["gameTitle"] not in g["titles"]:
            g["titles"].append(x["gameTitle"])
        if x.get("freeDate"):
            g["dates"].append(str(x["freeDate"]))
        link = str(x.get("epicStoreLink") or "")
        if link and link not in g["links"]:
            g["links"].append(link)
        eid = str(x.get("epicId") or "")
        if eid and eid not in g["epic_ids"]:
            g["epic_ids"].append(eid)
    games = []
    for g in groups.values():
        dates = sorted(g["dates"])
        title = sorted(g["titles"], key=len)[0]
        games.append({
            "key": g["key"],
            "title": title,
            "titles": g["titles"],
            "latest_date": dates[-1] if dates else "",
            "first_date": dates[0] if dates else "",
            "dates": dates[-8:],
            "count": len(dates),
            "link": g["links"][0] if g["links"] else "",
            "epic_ids": g["epic_ids"][-4:],
        })
    games.sort(key=lambda x: (x["latest_date"], x["title"].lower()), reverse=True)
    targets = games[: args.limit] if args.limit else games
    print(f"unique PC giveaway titles: {len(games)}; querying prices for {len(targets)}...", file=sys.stderr)
    price_map = {}
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(resolve_one, it): it for it in targets}
        for fut in concurrent.futures.as_completed(futs):
            title, hit = fut.result()
            done += 1
            if hit:
                price_map[title] = hit
            if done % 25 == 0:
                print(f"  {done}/{len(targets)} priced={len(price_map)}", file=sys.stderr)
    matched = 0
    for g in games:
        hit = price_map.get(g["title"])
        if hit:
            matched += 1
            _, orig, pid, ns, ptitle = hit
            g["price"] = orig
            g["currency"] = "USD"
            g["price_id"] = pid
            g["price_namespace"] = ns
            if ptitle and ptitle not in g["titles"]:
                g["titles"].append(ptitle)
    out = {
        "version": 1,
        "updated_at": datetime.date.today().isoformat(),
        "currency": "USD",
        "currency_note": "Epic 美区原价，金额单位为美分",
        "source": "josephmate/EpicFreeGamesList + Epic Games Launcher GraphQL",
        "count": len(games),
        "priced_count": matched,
        "games": games,
    }
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, ensure_ascii=False, separators=(",", ":"))
    print(f"wrote {args.out}: {len(games)} games, {matched} priced, {os.path.getsize(args.out)} bytes")


if __name__ == "__main__":
    main()