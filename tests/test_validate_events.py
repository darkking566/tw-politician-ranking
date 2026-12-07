"""事件收錄規則的測試。執行：python3 -m unittest discover -s tests"""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import validate_events as ve  # noqa: E402

EXAMPLE = json.loads((ROOT / "examples" / "events" / "2025-04-15-example-false-statement.json").read_text(encoding="utf-8"))


class ValidateEventsTest(unittest.TestCase):
    def test_example_passes(self):
        self.assertEqual(ve.check_rules(EXAMPLE), [])

    def test_criminal_case_needs_final_judgment(self):
        e = copy.deepcopy(EXAMPLE)
        e.update(category="legality", type="criminal_conviction")
        errors = ve.check_rules(e)
        self.assertTrue(any("final" in x for x in errors))
        self.assertTrue(any("court_judgment" in x for x in errors))

    def test_response_must_be_requested(self):
        e = copy.deepcopy(EXAMPLE)
        e["response"] = {"state": "not_requested"}
        self.assertTrue(any("不可正式發布" in x for x in ve.check_rules(e)))

    def test_submitter_cannot_be_only_reviewer(self):
        e = copy.deepcopy(EXAMPLE)
        e["review"] = {"submitted_by": "a", "approved_by": ["a"]}
        self.assertTrue(any("非提交者" in x for x in ve.check_rules(e)))

    def test_double_standard_needs_two_statements(self):
        e = copy.deepcopy(EXAMPLE)
        e.update(category="consistency", type="double_standard")
        self.assertTrue(any("兩段" in x for x in ve.check_rules(e)))

    def test_links_must_be_http(self):
        e = copy.deepcopy(EXAMPLE)
        e["evidence"][0]["url"] = "javascript:alert(1)"
        self.assertTrue(any("http(s)" in x for x in ve.check_rules(e)))


class LoadEventsTest(unittest.TestCase):
    def test_only_valid_events_are_published(self):
        import tempfile
        import build_site_data as bsd
        bad = copy.deepcopy(EXAMPLE)
        bad["id"] = "2025-04-16-bad"
        bad["date"] = "2025-04-16"
        bad["response"] = {"state": "not_requested"}
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "good.json").write_text(json.dumps(EXAMPLE, ensure_ascii=False), encoding="utf-8")
            Path(tmp, "bad.json").write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
            events, rejected = bsd.load_events(tmp)
        self.assertEqual(rejected, ["bad.json"])
        self.assertEqual([e["id"] for e in events["example-legislator"]], [EXAMPLE["id"]])
        self.assertNotIn("review", events["example-legislator"][0])


if __name__ == "__main__":
    unittest.main()
