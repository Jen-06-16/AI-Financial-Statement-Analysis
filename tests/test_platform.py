from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from wsgiref.util import setup_testing_defaults

from finreport.app import ai_select, create_app, evidence_summary
from finreport.evidence import extract_candidates, source_date


class PlatformTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.app = create_app(self.directory.name)

    def call_api(self, route, query="", body=None):
        environ = {}
        setup_testing_defaults(environ)
        environ.update(PATH_INFO=route, QUERY_STRING=query)
        if body is not None:
            payload = json.dumps(body).encode()
            environ.update(REQUEST_METHOD="POST", CONTENT_LENGTH=str(len(payload)),
                           CONTENT_TYPE="application/json")
            environ["wsgi.input"] = BytesIO(payload)
        status = []
        result = b"".join(self.app(environ, lambda value, _: status.append(int(value[:3]))))
        return status[0], json.loads(result)

    def test_real_company_snapshot(self):
        status, body = self.call_api("/api/analysis", "code=600519&year=2025")
        self.assertEqual(status, 200)
        self.assertAlmostEqual(body["prediction"], .2898559874)
        self.assertAlmostEqual(body["baseline"], .3162018845)
        self.assertEqual(body["cutoff"], "2025-04-30")
        self.assertLessEqual(body["round"]["last_label_date"], body["cutoff"])
        self.assertEqual(body["risk"]["source"]["disclosed"], "2025-04-03")
        self.assertIn(22, {r["page"] for r in body["risk"]["items"]})
        for evidence in body["risk"]["items"]:
            self.assertTrue(evidence["url"].endswith(f'#page={evidence["page"]}'))

    def test_distress_case_and_historical_timeline(self):
        status, body = self.call_api("/api/analysis", "code=000820.SZ&year=2021")
        self.assertEqual(status, 200)
        self.assertTrue(body["excluded_from_scoring"])
        self.assertTrue(all(r["year"] <= 2021 for r in body["trend"]))
        self.assertEqual(body["risk"]["items"][0]["page"], 79)
        self.assertIn("持续经营", body["risk"]["items"][0]["quote"])

    def test_catalog_invalid_and_missing(self):
        self.assertEqual(self.call_api("/api/catalog")[1]["mode"], "demo")
        self.assertEqual(self.call_api("/api/analysis", "code=00700.HK&year=2023")[0], 400)
        self.assertEqual(self.call_api("/api/analysis", "code=600519&year=2026")[0], 400)
        self.assertEqual(self.call_api("/api/analysis", "code=600000&year=2025")[0], 404)
        self.assertEqual(self.call_api("/api/analysis/ai", body={})[0], 400)

    def test_prediction_without_report(self):
        data = Path(self.directory.name)
        fixture = {"schema": 1, "rounds": {"2025": {}}, "records": {"600000.SH/2025": {
            "baseline": .01, "prediction": .02, "income_date": "2025-04-21",
            "excluded_from_scoring": False}}}
        (data / "predictions.json").write_text(json.dumps(fixture))
        self.app = create_app(data)
        status, body = self.call_api("/api/analysis", "code=600000&year=2025")
        self.assertEqual(status, 200)
        self.assertEqual(body["risk"]["status"], "missing")
        self.assertEqual(body["risk"]["items"], [])


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.report = {
            "title": "2024 年年度报告", "disclosed": "2025-04-03", "page_count": 3,
            "url": "https://static.cninfo.com.cn/finalpage/2025-04-03/123.PDF",
            "candidates": [{"id": "E1", "page": 3, "category": "经营与市场", "quote": "公司提示宏观经济风险。"}],
        }

    def test_cutoff_and_domain(self):
        self.assertEqual(evidence_summary(self.report, "2025-04-01", "2025-04-01")["status"], "missing")
        with self.assertRaises(ValueError):
            source_date("https://static.cninfo.com.cn.example/finalpage/2025-04-03/123.PDF")

    def test_table_and_negation(self):
        candidates = extract_candidates([{"pdf_page": 3, "text": (
            "借款单位 逾期金额 逾期原因 年底。公司未发生债务违约。"
            "一、可能面对的风险 √适用 □不适用 一是宏观经济风险；二是环境保护风险。"
        )}], {})
        self.assertTrue(candidates)
        self.assertFalse(any("逾期原因" in row["quote"] or "未发生" in row["quote"]
                             for row in candidates))

    def test_invalid_ai_result_and_fallback(self):
        class Reply(BytesIO):
            pass

        with patch("finreport.app.build_opener") as cli:
            cli.return_value.open.return_value = Reply(
                b'{"message":{"content":"{\\"evidence_ids\\":[\\"E999\\"]}"}}')
            with self.assertRaises(ValueError):
                ai_select(self.report["candidates"], "test")
        with patch("finreport.app.ai_select", side_effect=TimeoutError):
            response = evidence_summary(self.report, "2025-04-03", "2025-04-30", "test")
        self.assertEqual(response["mode"], "fallback")
        self.assertEqual(response["items"][0]["quote"], self.report["candidates"][0]["quote"])

    def test_ai_valid_id_preserves_original_quote(self):
        class Reply(BytesIO):
            pass

        with patch("finreport.app.build_opener") as cli:
            cli.return_value.open.return_value = Reply(
                b'{"message":{"content":"{\\"evidence_ids\\":[\\"E1\\"]}"}}')
            response = evidence_summary(self.report, "2025-04-03", "2025-04-30", "test")
        self.assertEqual(response["mode"], "ai")
        self.assertEqual(response["items"][0]["url"], self.report["url"] + "#page=3")


if __name__ == "__main__":
    unittest.main()
