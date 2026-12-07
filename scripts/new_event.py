#!/usr/bin/env python3
"""產生一筆事件紀錄的草稿，填好委員 id 與事件 id，其餘欄位留給提交者填寫。

用法：
    python3 scripts/new_event.py 委員姓名 2025-04-15 類型 [--term 11] > 草稿.json

類型見 docs/event-criteria.md 第 3 節，例如 false_statement、criminal_conviction。
草稿的 response.state 是 not_requested，validate_events.py 會拒絕它，
直到提交者請當事人回應、兩位審核者通過為止，網頁也不會顯示它。
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_events import ALLOWED_STATUS, REQUIRED_EVIDENCE, TYPES_BY_CATEGORY  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("name")
    parser.add_argument("date", help="事件日期 YYYY-MM-DD")
    parser.add_argument("type", choices=sorted(ALLOWED_STATUS))
    parser.add_argument("--term", default="11")
    parser.add_argument("--slug", default="", help="事件 id 的英文簡稱，例如 false-statement")
    args = parser.parse_args()

    metrics = json.loads((ROOT / "data" / "metrics" / f"term{args.term}.json").read_text(encoding="utf-8"))
    matches = [l for l in metrics["legislators"] if l["name"] == args.name]
    if len(matches) != 1:
        sys.exit(f"第 {args.term} 屆找不到唯一一位「{args.name}」（找到 {len(matches)} 位）")

    category = next(c for c, types in TYPES_BY_CATEGORY.items() if args.type in types)
    slug = args.slug or args.type.replace("_", "-")
    needed = sorted(REQUIRED_EVIDENCE.get(args.type, {"official_record"}))
    draft = {
        "id": f"{args.date}-{matches[0]['id']}-{slug}",
        "criteria_version": "0.1",
        "politician_id": matches[0]["id"],
        "date": args.date,
        "category": category,
        "type": args.type,
        "title": "（30 字內，只寫事實，不加形容詞）",
        "summary": "（200 字內：發生什麼事、哪個機關或法院如何認定）",
        "status": sorted(ALLOWED_STATUS[args.type])[0],
        "evidence": [{
            "kind": needed[0],
            "title": "（文件名稱）",
            "publisher": "（發布機關）",
            "date": args.date,
            "url": "https://",
            "archived_url": "https://web.archive.org/",
        }],
        "response": {"state": "not_requested"},
        "review": {"submitted_by": "（你的 GitHub 帳號）", "approved_by": []},
    }
    json.dump(draft, sys.stdout, ensure_ascii=False, indent=2)
    print()
    print(f"已產生草稿：{matches[0]['name']}（{matches[0]['party']}），需要的證據種類：{'、'.join(needed)}",
          file=sys.stderr)


if __name__ == "__main__":
    main()
