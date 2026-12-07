#!/usr/bin/env python3
"""由原始資料計算每位立委的指標。

用法：
    python3 scripts/build_metrics.py [--term 11]

讀取 data/raw/ly/term<屆別>/（由 fetch_ly.py 產生），
輸出 data/metrics/term<屆別>.json。
每個指標都附上構成它的議案編號或原文，任何人都可以回頭查證。
指標定義與限制見 docs/data-sources.md。
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PASSED_STATUS = "三讀"
# 提案單位中的黨團名稱 → 委員資料的黨團（partyGroup）
# 其他黨團（例如時代力量）名稱與 partyGroup 相同時直接對應
CAUCUS_NAMES = {"國民黨": "中國國民黨", "民進黨": "民主進步黨"}
# 官方委員資料中的錯誤，依屆別更正：(屆別, 官方寫法) → 正確姓名
NAME_CORRECTIONS = {("10", "游毓蘭"): "葉毓蘭"}
# 各屆任期結束日：歷屆資料的委員多半沒有離職日期，在職天數算到任期結束為止
TERM_END = {"9": date(2020, 1, 31), "10": date(2024, 1, 31), "11": date(2028, 1, 31)}
WITHDRAWN_STATUSES = {"撤案", "同意撤回"}


def normalize(name):
    """去除空白與原住民族名中的間隔號，供比對用。"""
    return re.sub(r"[\s　‧·・]", "", name)


def cjk_key(name):
    """取開頭的中文部分作為比對鍵（原住民委員兩個資料集的族名寫法不一致）。"""
    # 含私用區字元：舊資料中的罕見字（例如鳯、崐）常被存成私用區字元
    m = re.match(r"[\u3400-\u9fff\uf900-\ufaff\ue000-\uf8ff]+", normalize(name))
    return m.group(0) if m else normalize(name)


def split_names(field):
    """提案人、連署人欄位以兩個以上全形空白分隔；兩字姓名中間另有一個全形空白。

    舊資料偶有分隔錯誤：兩字姓名的兩個字被拆開（「楊」「曜」），
    或原住民族名的羅馬拼音被拆成獨立一項（「鄭天財Sra」「Kacaw」），在此合併回去。
    """
    tokens = [p for p in (s.strip() for s in re.split(r"[\u3000 ]{2,}", field or "")) if p]
    merged = []
    for t in tokens:
        if merged and re.fullmatch(r"[A-Za-z\u2027\u00b7\u30fb ]+", t):
            merged[-1] += " " + t
        elif merged and len(t) == 1 and len(normalize(merged[-1])) == 1:
            merged[-1] += t
        else:
            merged.append(t)
    return merged


def slugify(ename, fallback):
    slug = re.sub(r"[^a-z0-9]+", "-", (ename or "").lower()).strip("-")
    return slug or fallback


def parse_date(s):
    return datetime.strptime(s, "%Y/%m/%d").date() if s else None


class Matcher:
    """把各資料集中的姓名對應到委員。"""

    def __init__(self, legislators):
        self.by_key = {cjk_key(l["name"]): l for l in legislators}
        if len(self.by_key) != len(legislators):
            sys.exit("錯誤：委員中文姓名有重複，無法唯一比對")
        self.unmatched = defaultdict(int)
        self.fuzzy = {}  # 容錯比對的紀錄：原始寫法 → 對應到的委員

    def lookup(self, raw_name):
        key = cjk_key(raw_name)
        leg = self.by_key.get(key)
        if leg is not None:
            return leg
        if raw_name in self.fuzzy:
            return self.by_key[cjk_key(self.fuzzy[raw_name])]
        # 容錯比對：長度相同、只差一個字，且只對得到唯一一位委員。
        # 用來處理錯字（王琬諭→王婉諭）、異體字（寶／寳）與私用區亂碼。
        # 兩字姓名風險較高，只在含私用區字元時才容錯。
        has_pua = re.search(r"[\ue000-\uf8ff]", key) is not None
        if len(key) < 3 and not has_pua:
            return None
        cands = [k for k in self.by_key
                 if len(k) == len(key) and sum(a != b for a, b in zip(k, key)) == 1]
        if len(cands) == 1:
            self.fuzzy[raw_name] = self.by_key[cands[0]]["name"]
            return self.by_key[cands[0]]
        return None

    def resolve(self, field):
        """把提案人或連署人欄位轉成委員列表。"""
        result = []
        for raw_name in split_names(field):
            if raw_name.endswith("黨團"):
                continue  # 黨團名稱誤放在提案人欄位，由提案單位判斷
            leg = self.lookup(raw_name)
            if leg is not None:
                result.append(leg)
                continue
            # 來源資料偶有姓名未分隔而黏在一起，嘗試拆成已知姓名
            parts = self._segment(normalize(raw_name))
            if parts:
                result.extend(parts)
            else:
                self.unmatched[raw_name] += 1
        return result

    def _segment(self, text):
        if not text:
            return []
        for key, leg in self.by_key.items():
            if text.startswith(key):
                rest = self._segment(text[len(key):])
                if rest is not None:
                    return [leg] + rest
        return None

    def mentioned_in(self, text):
        """書面答復的寫法有「委員王小明」與「王委員小明」兩種。"""
        hits = []
        for key, leg in self.by_key.items():
            variants = [key] + [key[:k] + "委員" + key[k:] for k in (1, 2) if len(key) > k]
            if any(v in text for v in variants):
                hits.append(leg)
        return hits


def build(term, root=ROOT):
    """root：專案根目錄，測試時可指向假資料。"""
    raw_dir = root / "data" / "raw" / "ly" / f"term{term}"
    if not raw_dir.exists():
        sys.exit(f"找不到 {raw_dir}，請先執行 scripts/fetch_ly.py --term {term}")
    load = lambda n: json.loads((raw_dir / f"{n}.json").read_text(encoding="utf-8"))
    meta = load("_meta")
    fetched_on = datetime.fromisoformat(meta["fetched_at"]).date()
    # 計算在職天數的截止日：任期已結束的屆別算到任期結束
    cutoff = min(fetched_on, TERM_END.get(str(term), fetched_on))

    legislators = [l for l in load("legislators") if l["term"] == term]
    corrections = []
    for l in legislators:
        fixed = NAME_CORRECTIONS.get((term, l["name"]))
        if fixed:
            corrections.append({"official": l["name"], "corrected": fixed})
            l["name"] = fixed
    matcher = Matcher(legislators)

    # 去除重複議案
    bills = {}
    for b in load("bills"):
        bills.setdefault(b["billNo"], b)

    # 已三讀的併案審查報告所涵蓋的各版本（立法院 API v2；沒有資料時為空）
    lyapi_dir = root / "data" / "raw" / "lyapi" / f"term{term}"
    merged_passed = {}
    if (lyapi_dir / "review_reports.json").exists():
        for r in json.loads((lyapi_dir / "review_reports.json").read_text(encoding="utf-8")):
            for rel in r.get("關連議案") or []:
                merged_passed.setdefault(rel["議案編號"], r["議案編號"])
    # 院會會次 → 日期，用來判斷黨團提案時哪些委員在職
    sitting_dates = {}
    if (lyapi_dir / "meets.json").exists():
        for m in json.loads((lyapi_dir / "meets.json").read_text(encoding="utf-8")):
            if m["會議種類"] == "院會" and m.get("會次") and m.get("日期"):
                dates = sorted(d for d in m["日期"] if d)
                if dates:
                    sitting_dates[(int(m["會期"]), int(m["會次"]))] = date.fromisoformat(dates[0])

    def in_office(leg, day):
        start, end = parse_date(leg["onboardDate"]), parse_date(leg["leaveDate"])
        return (start is None or start <= day) and (end is None or day < end)

    stats = defaultdict(lambda: {
        "lead": [], "lead_sole": 0, "lead_passed": [], "lead_merged_passed": [], "lead_withdrawn": [],
        "lead_from_org": [], "caucus_share": 0.0, "caucus_passed_share": 0.0,
        "cosigned": 0, "cosigned_cross_party": 0,
        "lead_cosigners": 0, "lead_cosigners_cross_party": 0,
        "interpellation_replies": [],
    })
    caucus_bills = 0
    unattributed = 0
    caucus_groups = {l["partyGroup"] for l in legislators}
    caucus_counts = defaultdict(lambda: {"bills": 0, "passed": 0, "undated": 0})
    caucus_outcomes = defaultdict(dict)

    for bill_no, b in bills.items():
        proposers = matcher.resolve(b["billProposer"])
        cosigners = matcher.resolve(b["billCosignatory"])
        passed_any = b["billStatus"] == PASSED_STATUS or bill_no in merged_passed
        org = re.sub(r"\s", "", b["billOrg"])
        from_org = False
        if not proposers:
            # 提案人欄位空白但提案單位寫「本院委員王小明等17人」：以第一位委員為提案人
            m = re.match(r"本院委員(.+?)等\d+人", org)
            if m:
                proposers = matcher.resolve(m.group(1))
                from_org = bool(proposers)
        if not proposers:
            m = re.match(r"本院(.+?)黨團$", org)
            group = CAUCUS_NAMES.get(m.group(1), m.group(1)) if m else None
            if group not in caucus_groups:
                group = None
            if group:
                # 黨團提案：平均分給提案當時在職的黨團成員
                caucus_counts[group]["bills"] += 1
                caucus_counts[group]["passed"] += passed_any
                day = sitting_dates.get((int(b["sessionPeriod"]), int(b["sessionTimes"] or 0)))
                members = [l for l in legislators if l["partyGroup"] == group and (day is None or in_office(l, day))]
                if day is None:
                    caucus_counts[group]["undated"] += 1
                for l in members:
                    stats[l["name"]]["caucus_share"] += 1 / len(members)
                if passed_any:
                    # 同一份併案審查報告只算一次
                    outcome = merged_passed.get(bill_no, bill_no) if b["billStatus"] != PASSED_STATUS else bill_no
                    caucus_outcomes[group].setdefault(outcome, members)
            else:
                unattributed += org.startswith("本院委員")
            caucus_bills += 1  # 政府或黨團提案，不歸屬個別委員
            continue
        lead_parties = {p["party"] for p in proposers}
        for p in proposers:
            s = stats[p["name"]]
            s["lead"].append(bill_no)
            if len(proposers) == 1:
                s["lead_sole"] += 1
            if b["billStatus"] == PASSED_STATUS:
                s["lead_passed"].append(bill_no)
            elif bill_no in merged_passed:
                s["lead_merged_passed"].append(bill_no)
            if from_org:
                s["lead_from_org"].append(bill_no)
            if b["billStatus"] in WITHDRAWN_STATUSES:
                s["lead_withdrawn"].append(bill_no)
            s["lead_cosigners"] += len(cosigners)
            s["lead_cosigners_cross_party"] += sum(c["party"] != p["party"] for c in cosigners)
        for c in cosigners:
            s = stats[c["name"]]
            s["cosigned"] += 1
            if c["party"] not in lead_parties:
                s["cosigned_cross_party"] += 1

    for group, outcomes in caucus_outcomes.items():
        caucus_counts[group]["passed_laws"] = len(outcomes)
        for members in outcomes.values():
            for l in members:
                stats[l["name"]]["caucus_passed_share"] += 1 / len(members)

    replies = load("interpellation_replies")
    for r in replies:
        for leg in matcher.mentioned_in(r["item"]):
            stats[leg["name"]]["interpellation_replies"].append(
                {"session": r["sessionPeriod"], "sitting": r["sessionTimes"], "text": r["item"]})

    # 出席與質詢（需要先執行 fetch_lyapi.py；沒有資料時略過）
    lyapi, lyapi_coverage, lyapi_meta = {}, None, None
    if (lyapi_dir / "meets.json").exists():
        from lyapi_metrics import compute
        lyapi, lyapi_coverage = compute(lyapi_dir, legislators, matcher, term)
        lyapi_meta = json.loads((lyapi_dir / "_meta.json").read_text(encoding="utf-8"))
    else:
        print("提醒：找不到 data/raw/lyapi，略過出席與質詢指標（請執行 scripts/fetch_lyapi.py）")

    out = []
    used_ids = set()
    for l in legislators:
        s = stats[l["name"]]
        ly_code = re.search(r"/(\d+)\.\w+$", l.get("picUrl") or "")
        ly_code = ly_code.group(1) if ly_code else None
        pid = slugify(l["ename"], f"ly-{ly_code}")
        if pid in used_ids:
            sys.exit(f"錯誤：委員 id 重複：{pid}")
        used_ids.add(pid)
        start, end = parse_date(l["onboardDate"]), parse_date(l["leaveDate"])
        ratio = lambda a, b: round(a / b, 4) if b else None
        out.append({
            "id": pid,
            "ly_code": ly_code,
            "name": l["name"],
            "party": l["party"],
            "party_group": l["partyGroup"],
            "area": l["areaName"],
            "in_office": l["leaveFlag"] == "否" and cutoff == fetched_on,
            "onboard_date": start.isoformat() if start else None,
            "leave_date": end.isoformat() if end else None,
            "leave_reason": l["leaveReason"] or None,
            "days_in_office": (min(end or cutoff, cutoff) - start).days if start else None,
            "committees": [c for c in l["committee"].split(";") if c],
            "metrics": {
                "bills_lead": {"count": len(s["lead"]), "bill_nos": sorted(s["lead"])},
                "bills_lead_sole": {"count": s["lead_sole"]},
                "bills_lead_passed": {"count": len(s["lead_passed"]), "bill_nos": sorted(s["lead_passed"])},
                "bills_lead_merged_passed": {
                    # 計數為「參與通過的法案數」：同一份併案審查報告只算一次
                    "count": len({merged_passed[n] for n in s["lead_merged_passed"]}),
                    "versions": len(s["lead_merged_passed"]),
                    "bill_nos": sorted(s["lead_merged_passed"]),
                    "via_reports": {n: merged_passed[n] for n in sorted(s["lead_merged_passed"])},
                },
                # 立法成果：自己的版本三讀或併案三讀，依法案去重（同一份審查報告只算一次），
                # 再加上黨團提案三讀的分攤。讓個人提案與黨團提案兩種方式只比較一次。
                "legislation_outcomes": round(
                    len({merged_passed.get(n, n) for n in s["lead_passed"] + s["lead_merged_passed"]})
                    + s["caucus_passed_share"], 3),
                "personal_passed_laws": len({merged_passed.get(n, n) for n in s["lead_passed"] + s["lead_merged_passed"]}),
                # 提案數：單獨主提案加上黨團提案的分攤
                "proposals_sole_or_caucus": round(s["lead_sole"] + s["caucus_share"], 3),
                "bills_lead_from_org": {"count": len(s["lead_from_org"]), "bill_nos": sorted(s["lead_from_org"])},
                "caucus_bills_share": round(s["caucus_share"], 3),
                "caucus_passed_share": round(s["caucus_passed_share"], 3),
                "bills_lead_withdrawn": {"count": len(s["lead_withdrawn"]), "bill_nos": sorted(s["lead_withdrawn"])},
                "bills_lead_pass_rate": ratio(len(s["lead_passed"]), len(s["lead"])),
                "bills_cosigned": {"count": s["cosigned"]},
                "cross_party_cosign_rate": ratio(s["cosigned_cross_party"], s["cosigned"]),
                "cross_party_cosigner_rate": ratio(s["lead_cosigners_cross_party"], s["lead_cosigners"]),
                "interpellation_replies": {
                    "count": len(s["interpellation_replies"]),
                    "items": s["interpellation_replies"],
                },
                **lyapi.get(l["name"], {}),
            },
        })

    result = {
        "term": term,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": {"ly_open_data": meta, "lyapi": lyapi_meta},
        "definitions": "docs/data-sources.md",
        "summary": {
            "legislators": len(out),
            "bills": len(bills),
            "bills_without_individual_proposer": caucus_bills,
            "bills_unattributed_legislator": unattributed,
            "caucus_bills": dict(caucus_counts),
            "merged_passed_versions": len(merged_passed),
            "interpellation_replies": len(replies),
            "attendance_coverage": lyapi_coverage,
            "unmatched_names": dict(matcher.unmatched),
            "fuzzy_matched_names": matcher.fuzzy,
            "name_corrections": corrections,
        },
        "legislators": out,
    }
    out_path = root / "data" / "metrics" / f"term{term}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"委員 {len(out)} 位，議案 {len(bills)} 件（無個別提案人 {caucus_bills} 件），書面答復 {len(replies)} 筆")
    if matcher.unmatched:
        print(f"警告：{len(matcher.unmatched)} 個姓名無法對應：{dict(matcher.unmatched)}")
    print(f"輸出：{out_path.relative_to(root)}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--term", default="11", help="立法院屆別（預設 11）")
    build(parser.parse_args().term)


if __name__ == "__main__":
    main()
