#!/usr/bin/env python3
"""從立法院 API v2（ly.govapi.tw，歐噴公司維護）下載會議議事錄與質詢資料。

用法：
    LYAPI_TOKEN=你的金鑰 python3 scripts/fetch_lyapi.py [--term 11] [--refresh]

金鑰在 https://data.openfun.tw/user 申請。未設定 LYAPI_TOKEN 時仍會嘗試以訪客身分存取，
但很容易被限流（HTTP 429）。

輸出到 data/raw/lyapi/term<屆別>/：
    meets.json            該屆所有會議的列表
    meet/<會議代碼>.json   每場會議的詳細資料（含議事錄的出席、列席、質詢名單）
    interpellations.json  院會書面質詢（含全文）
    review_reports.json   已三讀的法律案「併案審查報告」，含併案的各版本（關連議案）
已下載且已有議事錄的會議不會重抓，除非加上 --refresh。
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://ly.govapi.tw/v2"
USER_AGENT = "tw-politician-ranking/0.1 (open data research)"
# 需要出席與質詢資料的會議種類
DETAIL_TYPES = {"院會", "委員會", "聯席會議", "全院委員會"}
PAGE_LIMIT = 100
DELAY = 1.0


def get(path, params=None, retries=8):
    url = f"{BASE}/{urllib.parse.quote(path)}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    headers = {"User-Agent": USER_AGENT}
    token = os.environ.get("LYAPI_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=120) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            wait = 60 * (attempt + 1) if exc.code == 429 else 2 ** (attempt + 1)
            print(f"  HTTP {exc.code}：{url}；{wait} 秒後重試", file=sys.stderr)
        except Exception as exc:  # noqa: BLE001 - 網路錯誤種類多，統一重試
            wait = 2 ** (attempt + 1)
            print(f"  {exc}：{url}；{wait} 秒後重試", file=sys.stderr)
        time.sleep(wait)
    raise RuntimeError(f"下載失敗：{url}")


def fetch_list(endpoint, key, params):
    rows, page = [], 1
    while True:
        data = get(endpoint, {**params, "limit": PAGE_LIMIT, "page": page})
        rows += data[key]
        if page >= data["total_page"]:
            return rows
        page += 1
        time.sleep(DELAY)


def meet_dates(meet):
    return [d for d in (meet.get("日期") or []) if d]


def has_minutes(detail):
    minutes = (detail or {}).get("議事錄")
    return bool(minutes) and bool(minutes.get("出席委員") if isinstance(minutes, dict) else minutes)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--term", type=int, default=11, help="立法院屆別（預設 11）")
    parser.add_argument("--refresh", action="store_true", help="重新下載所有會議詳細資料")
    args = parser.parse_args()

    out_dir = ROOT / "data" / "raw" / "lyapi" / f"term{args.term}"
    meet_dir = out_dir / "meet"
    meet_dir.mkdir(parents=True, exist_ok=True)
    today = date.today().isoformat()

    print("下載會議列表…")
    meets = fetch_list("meets", "meets", {"屆": args.term})
    (out_dir / "meets.json").write_text(json.dumps(meets, ensure_ascii=False), encoding="utf-8")
    print(f"  {len(meets)} 場")

    targets = [m for m in meets
               if m["會議種類"] in DETAIL_TYPES and meet_dates(m) and max(meet_dates(m)) < today]
    print(f"下載 {len(targets)} 場已召開會議的詳細資料…")
    fetched = skipped = 0
    failed = []
    for i, m in enumerate(targets, 1):
        code = m["會議代碼"]
        path = meet_dir / f"{code}.json"
        if path.exists() and not args.refresh:
            if has_minutes(json.loads(path.read_text(encoding="utf-8"))):
                skipped += 1
                continue
        try:
            resp = get(f"meet/{code}")
        except RuntimeError as exc:
            print(f"  略過 {code}：{exc}（下次執行會再補抓）", file=sys.stderr)
            failed.append(code)
            continue
        detail = (resp or {}).get("data")
        path.write_text(json.dumps(detail, ensure_ascii=False), encoding="utf-8")
        fetched += 1
        if i % 50 == 0:
            print(f"  {i}/{len(targets)}")
        time.sleep(DELAY)
    print(f"  新下載 {fetched} 場，沿用快取 {skipped} 場，失敗 {len(failed)} 場")

    print("下載院會書面質詢…")
    interpellations = fetch_list("interpellations", "interpellations", {"屆": args.term})
    (out_dir / "interpellations.json").write_text(
        json.dumps(interpellations, ensure_ascii=False), encoding="utf-8")
    print(f"  {len(interpellations)} 筆")

    print("下載法律案審查報告…")
    reports = fetch_list("bills", "bills", {"屆": args.term, "提案來源": "審查報告", "議案類別": "法律案"})
    passed = [r for r in reports if r.get("議案狀態") == "三讀"]
    report_dir = out_dir / "report"
    report_dir.mkdir(exist_ok=True)
    details = []
    for r in passed:
        path = report_dir / f"{r['議案編號']}.json"
        if path.exists() and not args.refresh:
            details.append(json.loads(path.read_text(encoding="utf-8")))
            continue
        resp = get(f"bill/{r['議案編號']}")
        detail = (resp or {}).get("data")
        if detail:
            path.write_text(json.dumps(detail, ensure_ascii=False), encoding="utf-8")
            details.append(detail)
        time.sleep(DELAY)
    (out_dir / "review_reports.json").write_text(json.dumps(details, ensure_ascii=False), encoding="utf-8")
    print(f"  審查報告 {len(reports)} 件，其中已三讀 {len(passed)} 件")

    meta = {
        "term": args.term,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "source": BASE,
        "license": "CC-BY 4.0（歐噴公司 data.openfun.tw）",
        "meets": len(meets),
        "meet_details": len(targets),
        "meet_details_failed": failed,
        "interpellations": len(interpellations),
        "review_reports": len(reports),
        "review_reports_passed": len(details),
    }
    (out_dir / "_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"完成，存放於 {out_dir.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
