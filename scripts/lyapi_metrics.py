"""由立法院 API v2 的會議議事錄計算出席與質詢指標。

由 build_metrics.py 呼叫；原始資料由 fetch_lyapi.py 下載。
指標定義與限制見 docs/data-sources.md。
"""
import json
import re
from collections import defaultdict
from datetime import date
from pathlib import Path

COMMITTEE_TYPES = {"委員會", "聯席會議"}

# 正副院長依慣例主持院會、不參加委員會，委員會出席率對他們不適用
PRESIDING_OFFICERS = {
    "10": {"游錫堃", "蔡其昌"},
    "11": {"韓國瑜", "江啟臣"},
}


def _date(s):
    return date.fromisoformat(s[:10]) if s else None


def _in_office(leg, day):
    start = _date(leg["onboardDate"].replace("/", "-"))
    end = _date(leg["leaveDate"].replace("/", "-")) if leg["leaveDate"] else None
    return (start is None or start <= day) and (end is None or day < end)


def _minutes_date(text):
    """議事錄時間「中華民國115年10月27日…」→ '2026-10-27'"""
    m = re.search(r"(\d{2,3})年(\d{1,2})月(\d{1,2})日", text or "")
    if not m:
        return None
    return f"{int(m.group(1)) + 1911:04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


def _memberships(leg):
    """委員會欄位格式：「第11屆第3會期：內政委員會;…」→ {(3, '內政委員會'), …}"""
    result = set()
    for part in leg["committee"].split(";"):
        m = re.match(r"第\d+屆第(\d+)會期：(.+)", part.strip())
        if m:
            result.add((int(m.group(1)), m.group(2).strip()))
    return result


def _minutes(detail):
    """議事錄可能是單一物件或列表，統一成列表。"""
    m = (detail or {}).get("議事錄")
    if not m:
        return []
    return m if isinstance(m, list) else [m]


def compute(raw_dir, legislators, matcher, term="11"):
    """回傳 (每位委員的指標 dict，涵蓋率摘要)。以委員中文姓名為鍵。"""
    raw_dir = Path(raw_dir)
    meets = json.loads((raw_dir / "meets.json").read_text(encoding="utf-8"))
    interpellations = json.loads((raw_dir / "interpellations.json").read_text(encoding="utf-8"))
    names = lambda lst: {l["name"] for l in matcher.resolve("　　".join(lst or []))}
    members = {l["name"]: _memberships(l) for l in legislators}

    s = defaultdict(lambda: {
        "plenary_attended": 0, "plenary_expected": 0, "plenary_on_leave": [],
        "committee_attended": 0, "committee_expected": 0, "committee_missed": [], "committee_on_leave": [],
        "committee_sit_in": 0, "oral": [], "written_in_minutes": 0, "plenary_written": [],
    })
    cov = defaultdict(int)

    for m in meets:
        kind = m["會議種類"]
        if kind not in COMMITTEE_TYPES and kind != "院會":
            continue
        path = raw_dir / "meet" / f"{m['會議代碼']}.json"
        detail = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        minutes = _minutes(detail)

        if kind == "院會":
            # 院會出席以「每個會議日」為單位。會議列表有每日名單；議事錄只記錄其中一天，
            # 用來補足列表空白的日子。兩者都沒有的日子（公報尚未刊登）不列入計算。
            by_day = {}
            for day in m.get("會議資料") or []:
                if day.get("日期"):
                    by_day.setdefault(day["日期"][:10], []).extend(day.get("出席委員") or [])
            leave_by_day = {}
            for x in minutes:
                d = _minutes_date(x.get("時間"))
                if d and d in by_day and not by_day[d]:
                    by_day[d] = x.get("出席委員") or []
                if d:
                    # 請假名單只在議事錄記錄的那一天才有
                    leave_by_day[d] = names(x.get("請假委員"))
            for d, attendees in by_day.items():
                cov["plenary_days"] += 1
                if not attendees or d >= date.today().isoformat():
                    continue
                cov["plenary_days_with_data"] += 1
                attended = names(attendees)
                on_leave = leave_by_day.get(d, set())
                if d in leave_by_day:
                    cov["plenary_days_with_leave_list"] += 1
                for leg in legislators:
                    if _in_office(leg, _date(d)):
                        n = leg["name"]
                        s[n]["plenary_expected"] += 1
                        if n in attended:
                            s[n]["plenary_attended"] += 1
                        elif n in on_leave:
                            s[n]["plenary_on_leave"].append(d)

        if kind in COMMITTEE_TYPES:
            dates = [x for x in (m.get("日期") or []) if x]
            if not dates or max(dates) >= date.today().isoformat():
                continue
            cov["committee_meetings"] += 1
            attended = set().union(*(names(x.get("出席委員")) for x in minutes)) if minutes else set()
            if not attended:
                continue  # 沒有議事錄或出席名單，不列入計算
            cov["committee_meetings_with_data"] += 1
            sitting_in = set().union(*(names(x.get("列席委員")) for x in minutes))
            on_leave = set().union(*(names(x.get("請假委員")) for x in minutes))
            committees = set(m.get("委員會代號:str") or [])
            d = _date(min(dates))
            for leg in legislators:
                n = leg["name"]
                is_member = any((m["會期"], c) in members[n] for c in committees)
                if is_member and _in_office(leg, d):
                    s[n]["committee_expected"] += 1
                    if n in attended:
                        s[n]["committee_attended"] += 1
                    elif n in on_leave:
                        s[n]["committee_on_leave"].append(m["會議代碼"])
                    else:
                        s[n]["committee_missed"].append(m["會議代碼"])
                elif n in sitting_in:
                    s[n]["committee_sit_in"] += 1

        # 質詢紀錄（院會與委員會皆有）
        for x in minutes:
            for q in x.get("質詢") or []:
                for n in names(q.get("委員")):
                    if q.get("種類") == "口頭質詢":
                        s[n]["oral"].append(m["會議代碼"])
                    elif q.get("種類") == "書面質詢":
                        s[n]["written_in_minutes"] += 1

    for q in interpellations:
        for n in names(q.get("質詢委員")):
            s[n]["plenary_written"].append(q["質詢編號"])

    ratio = lambda a, b: round(a / b, 4) if b else None
    presiding = PRESIDING_OFFICERS.get(str(term), set())
    result = {}
    for leg in legislators:
        x = s[leg["name"]]
        if leg["name"] in presiding:
            x["committee_expected"] = x["committee_attended"] = 0
            x["committee_missed"] = []
            x["committee_on_leave"] = []
        oral_meetings = sorted(set(x["oral"]))
        result[leg["name"]] = {
            "plenary_attendance": {
                "attended": x["plenary_attended"], "expected": x["plenary_expected"],
                "rate": ratio(x["plenary_attended"], x["plenary_expected"]),
                "on_leave": len(x["plenary_on_leave"]),
                "rate_excluding_leave": ratio(x["plenary_attended"], x["plenary_expected"] - len(x["plenary_on_leave"])),
                "on_leave_days": sorted(x["plenary_on_leave"]),
            },
            "committee_attendance": {
                "attended": x["committee_attended"], "expected": x["committee_expected"],
                "rate": ratio(x["committee_attended"], x["committee_expected"]),
                "on_leave": len(x["committee_on_leave"]),
                "rate_excluding_leave": ratio(x["committee_attended"], x["committee_expected"] - len(x["committee_on_leave"])),
                "not_applicable": "正副院長" if leg["name"] in presiding else None,
                # missed_meetings：未請假而缺席；on_leave_meetings：請假
                "missed_meetings": sorted(x["committee_missed"]),
                "on_leave_meetings": sorted(x["committee_on_leave"]),
            },
            "committee_sit_in": {"count": x["committee_sit_in"]},
            "oral_interpellations": {"count": len(oral_meetings), "meetings": oral_meetings},
            "written_interpellations_in_minutes": {"count": x["written_in_minutes"]},
            "plenary_written_interpellations": {
                "count": len(x["plenary_written"]), "ids": sorted(x["plenary_written"]),
            },
        }
    cov["plenary_written_interpellations"] = len(interpellations)
    return result, dict(cov)
