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
WITHDRAWN_STATUSES = {"撤案", "同意撤回"}


def normalize(name):
    """去除空白與原住民族名中的間隔號，供比對用。"""
    return re.sub(r"[\s　‧·・]", "", name)


def cjk_key(name):
    """取開頭的中文部分作為比對鍵（原住民委員兩個資料集的族名寫法不一致）。"""
    m = re.match(r"[㐀-鿿豈-﫿]+", normalize(name))
    return m.group(0) if m else normalize(name)


def split_names(field):
    """提案人、連署人欄位以兩個以上全形空白分隔；兩字姓名中間另有一個全形空白。"""
    return [p for p in (s.strip() for s in re.split(r"[　 ]{2,}", field or "")) if p]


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

    def resolve(self, field):
        """把提案人或連署人欄位轉成委員列表。"""
        result = []
        for raw_name in split_names(field):
            leg = self.by_key.get(cjk_key(raw_name))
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


def build(term):
    raw_dir = ROOT / "data" / "raw" / "ly" / f"term{term}"
    if not raw_dir.exists():
        sys.exit(f"找不到 {raw_dir}，請先執行 scripts/fetch_ly.py --term {term}")
    load = lambda n: json.loads((raw_dir / f"{n}.json").read_text(encoding="utf-8"))
    meta = load("_meta")
    fetched_on = datetime.fromisoformat(meta["fetched_at"]).date()

    legislators = [l for l in load("legislators") if l["term"] == term]
    matcher = Matcher(legislators)

    # 去除重複議案
    bills = {}
    for b in load("bills"):
        bills.setdefault(b["billNo"], b)

    stats = defaultdict(lambda: {
        "lead": [], "lead_sole": 0, "lead_passed": [], "lead_withdrawn": [],
        "cosigned": 0, "cosigned_cross_party": 0,
        "lead_cosigners": 0, "lead_cosigners_cross_party": 0,
        "interpellation_replies": [],
    })
    caucus_bills = 0

    for bill_no, b in bills.items():
        proposers = matcher.resolve(b["billProposer"])
        cosigners = matcher.resolve(b["billCosignatory"])
        if not proposers:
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
            if b["billStatus"] in WITHDRAWN_STATUSES:
                s["lead_withdrawn"].append(bill_no)
            s["lead_cosigners"] += len(cosigners)
            s["lead_cosigners_cross_party"] += sum(c["party"] != p["party"] for c in cosigners)
        for c in cosigners:
            s = stats[c["name"]]
            s["cosigned"] += 1
            if c["party"] not in lead_parties:
                s["cosigned_cross_party"] += 1

    replies = load("interpellation_replies")
    for r in replies:
        for leg in matcher.mentioned_in(r["item"]):
            stats[leg["name"]]["interpellation_replies"].append(
                {"session": r["sessionPeriod"], "sitting": r["sessionTimes"], "text": r["item"]})

    # 出席與質詢（需要先執行 fetch_lyapi.py；沒有資料時略過）
    lyapi_dir = ROOT / "data" / "raw" / "lyapi" / f"term{term}"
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
            "in_office": l["leaveFlag"] == "否",
            "onboard_date": start.isoformat() if start else None,
            "leave_date": end.isoformat() if end else None,
            "leave_reason": l["leaveReason"] or None,
            "days_in_office": ((end or fetched_on) - start).days if start else None,
            "committees": [c for c in l["committee"].split(";") if c],
            "metrics": {
                "bills_lead": {"count": len(s["lead"]), "bill_nos": sorted(s["lead"])},
                "bills_lead_sole": {"count": s["lead_sole"]},
                "bills_lead_passed": {"count": len(s["lead_passed"]), "bill_nos": sorted(s["lead_passed"])},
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
            "interpellation_replies": len(replies),
            "attendance_coverage": lyapi_coverage,
            "unmatched_names": dict(matcher.unmatched),
        },
        "legislators": out,
    }
    out_path = ROOT / "data" / "metrics" / f"term{term}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"委員 {len(out)} 位，議案 {len(bills)} 件（無個別提案人 {caucus_bills} 件），書面答復 {len(replies)} 筆")
    if matcher.unmatched:
        print(f"警告：{len(matcher.unmatched)} 個姓名無法對應：{dict(matcher.unmatched)}")
    print(f"輸出：{out_path.relative_to(ROOT)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--term", default="11", help="立法院屆別（預設 11）")
    build(parser.parse_args().term)


if __name__ == "__main__":
    main()
