#!/usr/bin/env python3
"""驗證事件紀錄是否符合 schema 與收錄標準（docs/event-criteria.md）。

用法：
    python3 scripts/validate_events.py [目錄或檔案 ...]

未指定時，驗證 data/events/ 底下所有 .json 檔。
"""
import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = json.loads((ROOT / "schema" / "event.schema.json").read_text(encoding="utf-8"))

# 類別與類型的對應（收錄標準第 3 節）
TYPES_BY_CATEGORY = {
    "honesty": {"false_statement", "correction"},
    "integrity": {"asset_anomaly", "conflict_of_interest", "political_donation_violation"},
    "legality": {"criminal_conviction", "administrative_penalty"},
    "parliamentary_conduct": {"disciplinary_action", "physical_altercation"},
    "respect": {"sexual_harassment", "workplace_misconduct"},
    "accountability": {"apology", "resignation", "corrective_action"},
    "consistency": {"double_standard"},
}

# 各類型可接受的狀態（收錄門檻）；overturned 一律允許，代表後續被撤銷
ALLOWED_STATUS = {
    "false_statement": {"verified"},
    "correction": {"verified"},
    "asset_anomaly": {"final"},
    "conflict_of_interest": {"final"},
    "political_donation_violation": {"final"},
    "criminal_conviction": {"final"},
    "administrative_penalty": {"final"},
    "disciplinary_action": {"final"},
    "physical_altercation": {"verified"},
    "sexual_harassment": {"substantiated", "final"},
    "workplace_misconduct": {"substantiated", "final"},
    "apology": {"verified"},
    "resignation": {"verified"},
    "corrective_action": {"verified"},
    "double_standard": {"verified"},
}

# 各類型必須具備的證據種類（至少一項符合）
REQUIRED_EVIDENCE = {
    "false_statement": {"fact_check"},
    "criminal_conviction": {"court_judgment"},
    "physical_altercation": {"official_video"},
    "disciplinary_action": {"official_record", "official_decision"},
}


def check_rules(event):
    """檢查 schema 無法表達的收錄規則，回傳錯誤訊息列表。"""
    errors = []
    category, etype, status = event["category"], event["type"], event["status"]

    if etype not in TYPES_BY_CATEGORY[category]:
        errors.append(f"類型 {etype} 不屬於類別 {category}")

    if status != "overturned" and status not in ALLOWED_STATUS[etype]:
        allowed = "、".join(sorted(ALLOWED_STATUS[etype]))
        errors.append(f"類型 {etype} 的狀態必須是 {allowed}，目前是 {status}")

    kinds = {e["kind"] for e in event["evidence"]}
    needed = REQUIRED_EVIDENCE.get(etype)
    if needed and not kinds & needed:
        errors.append(f"類型 {etype} 需要以下證據之一：{'、'.join(sorted(needed))}")

    if etype == "double_standard":
        statements = [e for e in event["evidence"] if e["kind"] in {"self_statement", "official_video"}]
        if len(statements) < 2:
            errors.append("雙重標準需要至少兩段當事人的一手發言紀錄")

    if event["response"]["state"] == "not_requested":
        errors.append("尚未請求當事人回應，不可正式發布")

    review = event["review"]
    if not set(review["approved_by"]) - {review["submitted_by"]}:
        errors.append("至少需要一位非提交者的審核者")

    urls = [e.get(k) for e in event["evidence"] for k in ("url", "archived_url")]
    urls.append(event["response"].get("source_url"))
    for url in filter(None, urls):
        if not url.lower().startswith(("https://", "http://")):
            errors.append(f"連結必須是 http(s) 網址：{url}")

    if not event["id"].startswith(event["date"]):
        errors.append("id 必須以事件日期開頭")

    return errors


def iter_files(args):
    targets = [Path(a) for a in args] or [ROOT / "data" / "events"]
    for target in targets:
        if target.is_dir():
            yield from sorted(target.rglob("*.json"))
        else:
            yield target


def main(argv):
    validator = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
    seen_ids = {}
    failed = 0
    count = 0

    for path in iter_files(argv[1:]):
        count += 1
        try:
            event = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            print(f"✗ {path}: JSON 格式錯誤：{exc}")
            failed += 1
            continue

        errors = [
            f"{'/'.join(map(str, e.absolute_path)) or '(根)'}: {e.message}"
            for e in validator.iter_errors(event)
        ]
        if not errors:
            errors = check_rules(event)
            if event["id"] in seen_ids:
                errors.append(f"id 與 {seen_ids[event['id']]} 重複")
            seen_ids[event["id"]] = path

        if errors:
            failed += 1
            print(f"✗ {path}")
            for err in errors:
                print(f"    - {err}")
        else:
            print(f"✓ {path}")

    print(f"\n共 {count} 筆，{failed} 筆未通過")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
