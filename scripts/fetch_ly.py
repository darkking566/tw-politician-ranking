#!/usr/bin/env python3
"""從立法院開放資料平台（data.ly.gov.tw）下載原始資料。

用法：
    python3 scripts/fetch_ly.py [--term 11]

下載結果存放在 data/raw/ly/term<屆別>/，每個檔案都保留 API 原始回傳內容，
另附 _meta.json 紀錄下載時間與來源網址，方便日後重現與查證。
資料來源與已知問題見 docs/data-sources.md。
"""
import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://data.ly.gov.tw/odw"
USER_AGENT = "tw-politician-ranking/0.1 (open data research)"

CURRENT_TERM = "11"
# 資料集編號 -> (輸出檔名, API 參數)。參數空字串代表不篩選。
# 委員資料：當屆用資料集 9，歷屆用資料集 16（兩者欄位相同）
LEGISLATORS_CURRENT = (9, "legislators", {"name": "", "sex": "", "party": "", "partyGroup": "",
                                          "areaName": "", "committee": ""})
LEGISLATORS_PAST = (16, "legislators", {"term": "{term}", "name": "", "sex": "", "party": "",
                                        "partyGroup": "", "areaName": ""})
DATASETS = {
    20: ("bills", {"term": "{term}", "sessionPeriod": "", "sessionTimes": "",
                   "meetingTimes": "", "billName": "", "billOrg": "",
                   "billProposer": "", "billCosignatory": ""}),
    1: ("interpellation_replies", {"term": "{term}", "sessionPeriod": "",
                                   "sessionTimes": "", "item": ""}),
}


def fetch_json(url, retries=4):
    """下載並解析 JSON，失敗時以指數退避重試。"""
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=180) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if not isinstance(data, dict) or not ("dataList" in data or "jsonList" in data):
                raise ValueError(f"非預期的回傳格式：{str(data)[:200]}")
            return data
        except Exception as exc:  # noqa: BLE001 - 網路錯誤種類多，統一重試
            wait = 2 ** (attempt + 1)
            print(f"  第 {attempt + 1} 次失敗：{exc}；{wait} 秒後重試", file=sys.stderr)
            time.sleep(wait)
    raise RuntimeError(f"下載失敗：{url}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--term", default="11", help="立法院屆別（預設 11）")
    args = parser.parse_args()

    out_dir = ROOT / "data" / "raw" / "ly" / f"term{args.term}"
    out_dir.mkdir(parents=True, exist_ok=True)
    meta = {"term": args.term, "fetched_at": datetime.now(timezone.utc).isoformat(), "sources": {}}

    legislators = LEGISLATORS_CURRENT if args.term == CURRENT_TERM else LEGISLATORS_PAST
    datasets = {legislators[0]: legislators[1:], **DATASETS}
    for ds_id, (name, params) in datasets.items():
        query = {k: v.format(term=args.term) for k, v in params.items()}
        query["fileType"] = "json"
        url = f"{BASE}/ID{ds_id}Action.action?{urllib.parse.urlencode(query)}"
        print(f"下載資料集 {ds_id}（{name}）…")
        data = fetch_json(url)
        rows = data.get("dataList") or data.get("jsonList") or []
        (out_dir / f"{name}.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        meta["sources"][name] = {
            "dataset_id": ds_id,
            "dataset_page": f"https://data.ly.gov.tw/getds.action?id={ds_id}",
            "url": url,
            "rows": len(rows),
        }
        print(f"  {len(rows)} 筆")
        time.sleep(1)  # 對官方伺服器保持禮貌

    (out_dir / "_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"完成，存放於 {out_dir.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
