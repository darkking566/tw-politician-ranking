"""指標計算的測試：用一份小型假資料，涵蓋已知的棘手情況，核對每個數字。

執行：python3 -m unittest discover -s tests
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_metrics as bm  # noqa: E402
import lyapi_metrics as lm  # noqa: E402

FW = "　"  # 全形空白
SEP = FW * 2   # 姓名之間的分隔
INDIG_LY = "伍麗華Saidhai‧Tahovecahe"     # 委員資料的寫法
INDIG_BILL = "伍麗華Saidhai Tahovecahe"   # 議案資料的寫法


def legislator(name, party, group, committees="", onboard="2024/02/01", leave="", reason=""):
    return {"term": "11", "name": name, "ename": "", "party": party, "partyGroup": group,
            "areaName": "測試選區", "committee": committees, "onboardDate": onboard,
            "leaveDate": leave, "leaveReason": reason, "leaveFlag": "是" if leave else "否",
            "picUrl": f"http://example.org/{abs(hash(name)) % 100000}.jpg"}


def bill(no, proposer, org="", status="交付審查", cosign="", session="01", times="01"):
    return {"term": "11", "sessionPeriod": session, "sessionTimes": times, "billNo": no,
            "billName": f"議案{no}", "billOrg": org, "billProposer": proposer,
            "billCosignatory": cosign, "billStatus": status}


LEGISLATORS = [
    legislator("王小明", "中國國民黨", "中國國民黨", "第11屆第1會期：內政委員會;"),
    legislator("黃仁", "民主進步黨", "民主進步黨", "第11屆第1會期：內政委員會;"),
    legislator(INDIG_LY, "民主進步黨", "民主進步黨", "第11屆第1會期：財政委員會;"),
    legislator("林大華", "台灣民眾黨", "台灣民眾黨", "第11屆第1會期：內政委員會;"),
    # 離職前屬於內政委員會；離職後的委員會會議不應計入分母
    legislator("陳美", "台灣民眾黨", "台灣民眾黨", "第11屆第1會期：內政委員會;", leave="2024/03/01", reason="辭職"),
    legislator("韓國瑜", "中國國民黨", "中國國民黨", ""),
]

BILLS = [
    # 兩位共同主提案、三讀；連署人中有跨黨的民眾黨委員
    bill("B1", f"王小明{SEP}黃{FW}仁{SEP}", status="三讀", cosign=f"{INDIG_BILL}{SEP}林大華{SEP}"),
    # 同一份審查報告 R1 併案的兩個版本：只算一部法律
    bill("B2", f"王小明{SEP}", status="審查完畢"),
    bill("B3", f"王小明{SEP}"),
    # 民眾黨黨團提案，也在 R1 中；提案時陳美已離職
    bill("B4", "", org="本院台灣民眾黨黨團", status="審查完畢", times="02"),
    # 提案人欄位空白，但提案單位寫委員姓名
    bill("B5", "", org=f"本院委員黃{FW}仁等17人"),
    # 兩個姓名黏在一起
    bill("B6", "王小明黃仁"),
    # 政府提案
    bill("B8", "", org="行政院"),
    # 重複的議案
    bill("B1", f"王小明{SEP}黃{FW}仁{SEP}", status="三讀", cosign=f"{INDIG_BILL}{SEP}林大華{SEP}"),
]

REPLIES = [
    {"sessionPeriod": "01", "sessionTimes": "01", "item": "一、行政院函送王委員小明就某問題所提質詢之書面答復，請查照案。"},
    {"sessionPeriod": "01", "sessionTimes": "01", "item": f"二、行政院函送委員{INDIG_BILL}就某問題所提質詢之書面答復，請查照案。"},
]

ALL_PLENARY = ["王小明", "黃仁", "林大華", "陳美", INDIG_BILL, "韓國瑜"]

MEETS = [
    {"會議代碼": "院會-11-1-1", "會議種類": "院會", "會期": 1, "會次": 1,
     "日期": ["2024-02-20", "2024-02-23"],
     "會議資料": [{"日期": "2024-02-20", "出席委員": ALL_PLENARY},
                {"日期": "2024-02-23", "出席委員": []}]},   # 由議事錄補上
    {"會議代碼": "院會-11-1-2", "會議種類": "院會", "會期": 1, "會次": 2,
     "日期": ["2024-03-05"], "會議資料": [{"日期": "2024-03-05", "出席委員": ["王小明"]}]},
    {"會議代碼": "委員會-11-1-15-1", "會議種類": "委員會", "會期": 1, "會次": 1,
     "日期": ["2024-03-06"], "委員會代號:str": ["內政委員會"], "會議資料": []},
    {"會議代碼": "委員會-11-1-15-2", "會議種類": "委員會", "會期": 1, "會次": 2,
     "日期": ["2024-03-07"], "委員會代號:str": ["內政委員會"], "會議資料": []},  # 沒有議事錄
    {"會議代碼": "委員會-11-1-15-9", "會議種類": "委員會", "會期": 1, "會次": 9,
     "日期": ["2999-01-01"], "委員會代號:str": ["內政委員會"], "會議資料": []},  # 尚未召開
]

MEET_DETAILS = {
    "院會-11-1-1": {"議事錄": {"時間": "中華民國113年2月23日（星期五）上午9時", "出席委員": ["王小明", "黃仁"],
                             "請假委員": ["林大華"]}},
    "院會-11-1-2": {"議事錄": None},
    "委員會-11-1-15-1": {"議事錄": {
        "出席委員": ["王小明"], "請假委員": ["黃仁"], "列席委員": [INDIG_LY],
        "質詢": [{"種類": "口頭質詢", "委員": ["王小明", INDIG_LY]},
               {"種類": "書面質詢", "委員": ["林大華"]}]}},
    "委員會-11-1-15-2": {"議事錄": None},
}

INTERPELLATIONS = [{"質詢編號": "11-1-1", "質詢委員": ["王小明"]}]
REPORTS = [{"議案編號": "R1", "關連議案": [{"議案編號": n} for n in ("B2", "B3", "B4")]}]


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


class BuildMetricsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        ly = root / "data" / "raw" / "ly" / "term11"
        write(ly / "_meta.json", {"fetched_at": "2026-12-01T00:00:00+00:00"})
        write(ly / "legislators.json", LEGISLATORS)
        write(ly / "bills.json", BILLS)
        write(ly / "interpellation_replies.json", REPLIES)
        api = root / "data" / "raw" / "lyapi" / "term11"
        write(api / "_meta.json", {"fetched_at": "2026-12-01T00:00:00+00:00"})
        write(api / "meets.json", MEETS)
        write(api / "interpellations.json", INTERPELLATIONS)
        write(api / "review_reports.json", REPORTS)
        for code, detail in MEET_DETAILS.items():
            write(api / "meet" / f"{code}.json", detail)
        cls.result = bm.build("11", root=root)
        cls.p = {l["name"]: l["metrics"] for l in cls.result["legislators"]}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_all_names_matched(self):
        self.assertEqual(self.result["summary"]["unmatched_names"], {})

    def test_duplicate_bills_removed(self):
        self.assertEqual(self.result["summary"]["bills"], 7)
        self.assertEqual(self.result["summary"]["bills_without_individual_proposer"], 2)  # B4、B8

    def test_lead_bills(self):
        self.assertEqual(self.p["王小明"]["bills_lead"]["bill_nos"], ["B1", "B2", "B3", "B6"])
        self.assertEqual(self.p["王小明"]["bills_lead_sole"]["count"], 2)  # B2、B3
        self.assertEqual(self.p["黃仁"]["bills_lead"]["bill_nos"], ["B1", "B5", "B6"])

    def test_proposer_recovered_from_org(self):
        self.assertEqual(self.p["黃仁"]["bills_lead_from_org"]["bill_nos"], ["B5"])

    def test_merged_passed_counts_laws_not_versions(self):
        merged = self.p["王小明"]["bills_lead_merged_passed"]
        self.assertEqual(merged["bill_nos"], ["B2", "B3"])
        self.assertEqual(merged["versions"], 2)
        self.assertEqual(merged["count"], 1)
        self.assertEqual(self.p["王小明"]["personal_passed_laws"], 2)  # B1 與 R1
        self.assertEqual(self.p["王小明"]["legislation_outcomes"], 2)

    def test_caucus_share_only_members_in_office(self):
        # 提案時陳美已離職，黨團提案全部分給林大華
        self.assertEqual(self.p["林大華"]["caucus_bills_share"], 1.0)
        self.assertEqual(self.p["林大華"]["caucus_passed_share"], 1.0)
        self.assertEqual(self.p["陳美"]["caucus_bills_share"], 0)
        self.assertEqual(self.p["林大華"]["legislation_outcomes"], 1.0)
        self.assertEqual(self.p["林大華"]["proposals_sole_or_caucus"], 1.0)

    def test_cross_party_cosign(self):
        self.assertEqual(self.p["林大華"]["cross_party_cosign_rate"], 1.0)
        self.assertEqual(self.p[INDIG_LY]["cross_party_cosign_rate"], 0.0)  # 共同提案人有同黨委員

    def test_plenary_attendance(self):
        # 第二天的名單由議事錄補上；陳美離職後不列入分母
        att = lambda n: (self.p[n]["plenary_attendance"]["attended"], self.p[n]["plenary_attendance"]["expected"])
        self.assertEqual(att("王小明"), (3, 3))
        self.assertEqual(att("黃仁"), (2, 3))
        self.assertEqual(att("陳美"), (1, 2))
        # 林大華第二天請假（議事錄記錄的那天），第三天未請假缺席
        pl = self.p["林大華"]["plenary_attendance"]
        self.assertEqual((pl["attended"], pl["expected"], pl["on_leave"]), (1, 3, 1))
        self.assertEqual(pl["rate_excluding_leave"], 0.5)

    def test_committee_attendance(self):
        c = lambda n: self.p[n]["committee_attendance"]
        self.assertEqual((c("王小明")["attended"], c("王小明")["expected"]), (1, 1))
        self.assertEqual(c("林大華")["missed_meetings"], ["委員會-11-1-15-1"])  # 未請假
        self.assertEqual(c("黃仁")["on_leave_meetings"], ["委員會-11-1-15-1"])
        self.assertEqual(c("黃仁")["missed_meetings"], [])
        self.assertEqual(c("黃仁")["rate"], 0.0)
        self.assertIsNone(c("黃仁")["rate_excluding_leave"])  # 唯一一場請假，分母為 0
        self.assertIsNone(c(INDIG_LY)["rate"])  # 不是內政委員會成員
        self.assertEqual(self.p[INDIG_LY]["committee_sit_in"]["count"], 1)
        self.assertEqual(c("韓國瑜")["not_applicable"], "正副院長")
        self.assertEqual(c("陳美")["expected"], 0)  # 會議在她離職之後

    def test_coverage_excludes_missing_and_future_meetings(self):
        cov = self.result["summary"]["attendance_coverage"]
        self.assertEqual(cov["committee_meetings"], 2)
        self.assertEqual(cov["committee_meetings_with_data"], 1)
        self.assertEqual(cov["plenary_days_with_data"], 3)

    def test_interpellations(self):
        self.assertEqual(self.p["王小明"]["oral_interpellations"]["count"], 1)
        self.assertEqual(self.p[INDIG_LY]["oral_interpellations"]["count"], 1)
        self.assertEqual(self.p["林大華"]["written_interpellations_in_minutes"]["count"], 1)
        self.assertEqual(self.p["王小明"]["plenary_written_interpellations"]["ids"], ["11-1-1"])
        self.assertEqual(self.p["王小明"]["interpellation_replies"]["count"], 1)
        self.assertEqual(self.p[INDIG_LY]["interpellation_replies"]["count"], 1)


class HelperTest(unittest.TestCase):
    def test_split_names(self):
        self.assertEqual(bm.split_names(f"黃{FW}仁{SEP}{INDIG_BILL}{SEP}"), [f"黃{FW}仁", INDIG_BILL])

    def test_cjk_key_ignores_romanized_names(self):
        self.assertEqual(bm.cjk_key(INDIG_LY), bm.cjk_key(INDIG_BILL))
        self.assertEqual(bm.cjk_key(f"黃{FW}仁"), "黃仁")

    def test_split_repairs_broken_separators(self):
        # 兩字姓名被拆開、原住民族名的羅馬拼音被拆開
        self.assertEqual(bm.split_names(f"楊{SEP}曜{SEP}王小明{SEP}"), ["楊曜", "王小明"])
        self.assertEqual(bm.split_names(f"鄭天財Sra{SEP}Kacaw{SEP}"), ["鄭天財Sra Kacaw"])

    def test_fuzzy_match(self):
        legs = [legislator("王婉諭", "時代力量", "時代力量"), legislator("謝衣鳯", "中國國民黨", "中國國民黨"),
                legislator("王美惠", "民主進步黨", "民主進步黨"), legislator("王美玲", "民主進步黨", "民主進步黨"),
                legislator("楊曜", "民主進步黨", "民主進步黨")]
        m = bm.Matcher(legs)
        self.assertEqual(m.lookup("王琬諭")["name"], "王婉諭")          # 錯字
        self.assertEqual(m.lookup("謝衣\ue93f")["name"], "謝衣鳯")      # 私用區亂碼
        self.assertIsNone(m.lookup("王美華"))                            # 兩位候選人，不猜
        self.assertIsNone(m.lookup("楊耀"))                              # 兩字姓名不容錯
        self.assertEqual(m.fuzzy, {"王琬諭": "王婉諭", "謝衣\ue93f": "謝衣鳯"})

    def test_caucus_name_in_proposer_field_is_skipped(self):
        m = bm.Matcher([legislator("王小明", "中國國民黨", "中國國民黨")])
        self.assertEqual(m.resolve(f"時代力量立法院黨團{SEP}"), [])
        self.assertEqual(dict(m.unmatched), {})

    def test_minutes_date(self):
        self.assertEqual(lm._minutes_date("中華民國115年10月27日（星期二）"), "2026-10-27")
        self.assertIsNone(lm._minutes_date(""))

    def test_memberships(self):
        leg = {"committee": "第11屆第1會期：內政委員會;第11屆第2會期：財政委員會;"}
        self.assertEqual(lm._memberships(leg), {(1, "內政委員會"), (2, "財政委員會")})


if __name__ == "__main__":
    unittest.main()
