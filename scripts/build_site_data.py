#!/usr/bin/env python3
"""把 data/metrics/term<屆別>.json 精簡成網頁使用的 web/data/term<屆別>.json。

用法：
    python3 scripts/build_site_data.py [--term 11]

網頁只需要每位委員的指標數值、分母，以及較短的查證清單
（主提案三讀的議案、缺席的委員會會議、院會書面質詢）。
完整清單（例如每一件主提案）仍在 data/metrics/ 中。
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))


def load_events(events_dir):
    """讀取 data/events/ 中通過驗證的事件，依 politician_id 分組。

    事件只做時間軸呈現，不計分。驗證失敗的事件一律不輸出，避免未審核的內容上線。
    """
    from jsonschema import Draft202012Validator, FormatChecker
    from validate_events import SCHEMA, check_rules

    validator = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
    by_person, rejected = {}, []
    for path in sorted(Path(events_dir).rglob("*.json")):
        event = json.loads(path.read_text(encoding="utf-8"))
        if any(validator.iter_errors(event)) or check_rules(event):
            rejected.append(path.name)
            continue
        by_person.setdefault(event["politician_id"], []).append({
            "id": event["id"],
            "date": event["date"],
            "category": event["category"],
            "type": event["type"],
            "title": event["title"],
            "summary": event["summary"],
            "status": event["status"],
            "response": event["response"],
            "evidence": [{k: e[k] for k in ("kind", "title", "publisher", "date", "url", "archived_url") if k in e}
                         for e in event["evidence"]],
        })
    for events in by_person.values():
        events.sort(key=lambda e: e["date"], reverse=True)
    return by_person, rejected


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--term", default="11")
    term = parser.parse_args().term

    metrics = json.loads((ROOT / "data" / "metrics" / f"term{term}.json").read_text(encoding="utf-8"))
    raw_ly = ROOT / "data" / "raw" / "ly" / f"term{term}"
    raw_api = ROOT / "data" / "raw" / "lyapi" / f"term{term}"

    bill_names = {b["billNo"]: b["billName"] for b in json.loads((raw_ly / "bills.json").read_text(encoding="utf-8"))}
    meetings = {}
    for m in json.loads((raw_api / "meets.json").read_text(encoding="utf-8")):
        days = [d for d in (m.get("會議資料") or []) if d.get("日期")]
        meetings[m["會議代碼"]] = {
            "t": m.get("會議標題") or m.get("name") or m["會議代碼"],
            "d": min((d["日期"][:10] for d in days), default=None),
            "u": next((d["ppg_url"] for d in days if d.get("ppg_url")), None),
        }
    interps = {
        q["質詢編號"]: {"t": q.get("事由", "")[:120], "d": q.get("刊登日期"), "u": q.get("來源PDF")}
        for q in json.loads((raw_api / "interpellations.json").read_text(encoding="utf-8"))
    }

    events, rejected = load_events(ROOT / "data" / "events")
    if rejected:
        print(f"警告：{len(rejected)} 筆事件未通過驗證，未輸出：{', '.join(rejected)}")

    used_bills, used_meets, used_interps = set(), set(), set()
    people = []
    for l in metrics["legislators"]:
        m = l["metrics"]
        passed = m["bills_lead_passed"]["bill_nos"]
        merged = m["bills_lead_merged_passed"]["bill_nos"]
        used_bills.update(merged)
        missed = m["committee_attendance"]["missed_meetings"]
        on_leave = m["committee_attendance"]["on_leave_meetings"]
        used_meets.update(on_leave)
        written = m["plenary_written_interpellations"]["ids"]
        used_bills.update(passed)
        used_meets.update(missed)
        used_interps.update(written)
        people.append({
            "id": l["id"],
            "name": l["name"],
            "party": l["party"],
            "area": l["area"],
            "inOffice": l["in_office"],
            "days": l["days_in_office"],
            "leave": l["leave_reason"],
            "v": {
                "committeeAtt": [m["committee_attendance"]["attended"], m["committee_attendance"]["expected"],
                                 m["committee_attendance"]["on_leave"]],
                "committeeNA": m["committee_attendance"]["not_applicable"],
                "plenaryAtt": [m["plenary_attendance"]["attended"], m["plenary_attendance"]["expected"],
                               m["plenary_attendance"]["on_leave"]],
                "oral": m["oral_interpellations"]["count"],
                "passed": m["bills_lead_passed"]["count"],
                "mergedPassed": m["bills_lead_merged_passed"]["count"],
                "caucus": m["caucus_bills_share"],
                "caucusPassed": m["caucus_passed_share"],
                "legislation": m["legislation_outcomes"],
                "personalLaws": m["personal_passed_laws"],
                "proposals": m["proposals_sole_or_caucus"],
                "sole": m["bills_lead_sole"]["count"],
                "lead": m["bills_lead"]["count"],
                "cosigned": m["bills_cosigned"]["count"],
                "cross": m["cross_party_cosign_rate"],
                "sitIn": m["committee_sit_in"]["count"],
                "pWritten": m["plenary_written_interpellations"]["count"],
            },
            "partyGroup": l["party_group"],
            "lists": {"passed": passed, "merged": merged, "missed": missed, "onLeave": on_leave, "written": written},
            "events": events.get(l["id"], []),
        })

    out = {
        "term": term,
        "fetched": {
            "ly": metrics["source"]["ly_open_data"]["fetched_at"],
            "lyapi": (metrics["source"]["lyapi"] or {}).get("fetched_at"),
        },
        "coverage": metrics["summary"]["attendance_coverage"],
        "caucusBills": metrics["summary"]["caucus_bills"],
        "people": people,
        "bills": {k: bill_names.get(k, "") for k in sorted(used_bills)},
        "meetings": {k: meetings.get(k, {"t": k}) for k in sorted(used_meets)},
        "interps": {k: interps.get(k, {"t": k}) for k in sorted(used_interps)},
    }
    out_path = ROOT / "web" / "data" / f"term{term}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"輸出：{out_path.relative_to(ROOT)}（{out_path.stat().st_size // 1024} KB）")


if __name__ == "__main__":
    main()
