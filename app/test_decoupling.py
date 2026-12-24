"""Integration tests for multi-university decoupling: school config packs,
neutral generic edition defaults, self-check degradation, and build_share editions.
"""
import base64
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import app
import build_share
import forms
import ledger


class SchoolConfigAndEditionTests(unittest.TestCase):
    def test_school_profile_aliases_prefixes_url_and_toc(self):
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "school.sqlite3"
            saved = ledger.save_school(db, {
                "name": "东南大学",
                "buyerAliases": ["东南大学无锡校区", "东南大学苏州校区", "东南大学无锡校区"],
                "guideUrl": "https://cw.seu.edu.cn/guide",
                "rules": {
                    "thresholdFen": 150000,
                    "builtinRules": False,
                    "researchFundPrefixes": ["KY", "224"],
                    "centralFundPrefixes": ["ZY"],
                    "requiredDocs": {"普通材料": ["申购单", "验收单"]},
                },
            })
            self.assertEqual(saved["name"], "东南大学")
            self.assertEqual(saved["buyerAliases"], ["东南大学无锡校区", "东南大学苏州校区"])
            self.assertEqual(saved["guideUrl"], "https://cw.seu.edu.cn/guide")
            self.assertEqual(saved["rules"]["researchFundPrefixes"], ["KY", "224"])
            self.assertEqual(saved["rules"]["centralFundPrefixes"], ["ZY"])
            self.assertEqual(saved["rules"]["requiredDocs"], {"普通材料": ["申购单", "验收单"]})

            loaded = ledger.school(db)
            self.assertEqual(loaded["name"], "东南大学")
            self.assertEqual(loaded["buyerAliases"], ["东南大学无锡校区", "东南大学苏州校区"])
            self.assertEqual(loaded["guideUrl"], "https://cw.seu.edu.cn/guide")
            self.assertEqual(loaded["rules"]["thresholdFen"], 150000)
            self.assertFalse(loaded["rules"]["builtinRules"])

            # Invalid URL rejected
            with self.assertRaisesRegex(ValueError, "http"):
                ledger.save_school(db, {"guideUrl": "javascript:alert(1)"})

            # TOC validation
            toc = ledger.clean_toc({"pageOffset": -2, "chapters": [[0, "封面"], [2, "差旅费"]]})
            self.assertEqual(toc, {"pageOffset": -2, "chapters": [[0, "封面"], [2, "差旅费"]]})
            with self.assertRaises(ValueError):
                ledger.clean_toc({"pageOffset": 999, "chapters": []})
            with self.assertRaises(ValueError):
                ledger.clean_toc({"pageOffset": 0, "chapters": [["bad", "title"]]})

    def test_generic_edition_neutral_defaults(self):
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "neutral.sqlite3"
            old = os.environ.get("REIMB_EDITION")
            os.environ["REIMB_EDITION"] = "generic"
            try:
                profile = ledger.school(db)
                self.assertEqual(profile["edition"], "generic")
                self.assertEqual(profile["name"], "")
                self.assertEqual(profile["buyer"], "")
                self.assertEqual(profile["guideUrl"], "")
                self.assertFalse(profile["rules"]["builtinRules"])
                self.assertEqual(profile["rules"]["researchFundPrefixes"], [])
                self.assertEqual(profile["rules"]["centralFundPrefixes"], [])
            finally:
                if old is None:
                    os.environ.pop("REIMB_EDITION", None)
                else:
                    os.environ["REIMB_EDITION"] = old

    def test_build_share_generic_and_ujs_source_packages(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            generic_zip = build_share.package(out, offline=False, edition="generic")
            ujs_zip = build_share.package(out, offline=False, edition="ujs")
            self.assertTrue(generic_zip.is_file())
            self.assertTrue(ujs_zip.is_file())

            with ZipFile(generic_zip) as z:
                names = z.namelist()
                self.assertIn("reimbursement-tool/docs/edition.json", names)
                self.assertEqual(json.loads(z.read("reimbursement-tool/docs/edition.json")), {"edition": "generic"})
                self.assertIn("reimbursement-tool/docs/使用说明.md", names)
                self.assertFalse(any("江苏大学" in n for n in names))
                self.assertFalse(any(n.lower().endswith(".pdf") for n in names))
                self.assertFalse(any("/data/" in n or "/发票/" in n for n in names))

            with ZipFile(ujs_zip) as z:
                names = z.namelist()
                self.assertEqual(json.loads(z.read("reimbursement-tool/docs/edition.json")), {"edition": "ujs"})
                if (build_share.BASE / "docs" / "江苏大学日常业务报销指南.pdf").is_file():
                    self.assertIn("reimbursement-tool/docs/江苏大学日常业务报销指南.pdf", names)
                self.assertIn("reimbursement-tool/docs/江苏大学材料出入库模板.docx", names)
                self.assertFalse(any("/data/" in n or "/发票/" in n for n in names))

    def test_self_check_passes_in_neutral_mode(self):
        env = os.environ.copy()
        env["REIMB_EDITION"] = "generic"
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", "-B", str(Path(__file__).resolve().parent / "self_check.py")],
            capture_output=True, text=True, encoding="utf-8", env=env,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("未内置", proc.stdout)
        self.assertIn("环境自检完成", proc.stdout)

    def test_guide_rules_decimal_and_chinese_numerals(self):
        # Decimal & comma amounts must never drop decimal points and multiply by 100
        self.assertEqual(app.parse_amount_fen("1,000.00元"), 100000)
        self.assertEqual(app.parse_amount_fen("1000元"), 100000)
        self.assertEqual(app.parse_amount_fen("500.5元"), 50050)
        self.assertEqual(app.parse_amount_fen("一千元"), 100000)
        self.assertEqual(app.parse_amount_fen("两万元"), 2000000)
        self.assertEqual(app.parse_amount_fen("5万元"), 5000000)
        self.assertEqual(app.parse_amount_fen("20万元"), 20000000)
        self.assertEqual(app.parse_amount_fen("2.5万元"), 2500000)

        # Chinese & Arabic durations
        self.assertEqual(app.parse_duration_months("一年"), 12)
        self.assertEqual(app.parse_duration_months("1年"), 12)
        self.assertEqual(app.parse_duration_months("半年"), 6)
        self.assertEqual(app.parse_duration_months("三个月"), 3)
        self.assertEqual(app.parse_duration_months("六个月"), 6)
        self.assertEqual(app.parse_duration_months("12个月"), 12)

        # End-to-end extraction with decimal comma amount & Chinese durations
        sample_cn = (
            "本单位单笔支付金额达到 1,000.00 元的，原则上实行对公转账。"
            "发票自开票之日起一年内有效，会议结束后三个月内办理报销，"
            "差旅归校之日起最迟六个月内结清。采购材料须附购货清单和材料出入库单。"
        )
        rules = app.extract_guide_rules_from_text(sample_cn)
        self.assertEqual(rules["thresholdFen"], 100000)
        self.assertEqual(rules["invoiceDeadlineMonths"], 12)
        self.assertEqual(rules["eventDeadlineMonths"], 3)
        self.assertEqual(rules["travelHardDeadlineMonths"], 6)
        self.assertIn("购货清单", rules["requiredDocs"]["普通材料"])

        sample_cn_amount = "结算起点为一千元，发票自开票之日起12个月有效。"
        rules2 = app.extract_guide_rules_from_text(sample_cn_amount)
        self.assertEqual(rules2["thresholdFen"], 100000)
        self.assertEqual(rules2["invoiceDeadlineMonths"], 12)

        sample_wan = "单笔金额为两万元的须对公结算。"
        self.assertEqual(app.extract_guide_rules_from_text(sample_wan)["thresholdFen"], 2000000)

    def test_forgiving_agent_config_pack_import_reports_missing_without_failing(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "agent.sqlite3"
            sdir = root / "school-config"
            # Minimal zip produced by an external AI agent inside a subfolder, missing optional files & fields
            buf = BytesIO()
            with ZipFile(buf, "w") as z:
                z.writestr(
                    "学校配置包-南京大学/school.json",
                    json.dumps({
                        "name": "南京大学",
                        "buyer": "",
                        "rules": {
                            "thresholdFen": 100000,
                            "builtinRules": False,
                            "contractFen": None,
                            "unknownAgentField": 123,
                        },
                    }, ensure_ascii=False),
                )
            profile, missing = app.import_school_bundle(buf.getvalue(), db_path=db, school_dir=sdir)
            self.assertEqual(profile["name"], "南京大学")
            self.assertFalse(profile["rules"]["builtinRules"])
            self.assertEqual(profile["rules"]["thresholdFen"], 100000)
            # Optional gaps are reported clearly without preventing import or runtime use
            joined = "；".join(missing)
            self.assertIn("标准购买方税号", joined)
            self.assertIn("报销指南 PDF", joined)
            self.assertIn("出入库单模板", joined)


if __name__ == "__main__":
    unittest.main()
