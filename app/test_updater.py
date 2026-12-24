"""Tests for safe allowlist-based local updater (updater.py)."""
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

import updater


def make_zip(entries):
    buf = BytesIO()
    with ZipFile(buf, "w") as zf:
        for name, content in entries.items():
            zf.writestr(name, content.encode("utf-8") if isinstance(content, str) else content)
    return buf.getvalue()


class UpdaterTests(unittest.TestCase):
    def _seed_install(self, root):
        (root / "app").mkdir(parents=True, exist_ok=True)
        (root / "app" / "runtime").mkdir(parents=True, exist_ok=True)
        (root / "docs" / "data").mkdir(parents=True, exist_ok=True)
        (root / "docs" / "school-config").mkdir(parents=True, exist_ok=True)
        (root / "发票" / "2026年").mkdir(parents=True, exist_ok=True)

        (root / "app" / "app.py").write_text("# old app\n", "utf-8")
        (root / "app" / "index.html").write_text("<html>old</html>", "utf-8")
        (root / "app" / "version.json").write_text(json.dumps({"version": "2.0.0"}), "utf-8")
        (root / "app" / "requirements-win64.lock").write_text("pkg==1.0\n", "utf-8")
        (root / "docs" / "data" / "ledger.sqlite").write_bytes(b"USER_SQLITE_DATA")
        (root / "docs" / "school-config" / "报销指南.pdf").write_bytes(b"USER_SCHOOL_GUIDE")
        (root / "发票" / "2026年" / "real.pdf").write_bytes(b"USER_INVOICE")
        (root / "课题组报销清单.xlsm").write_bytes(b"USER_EXCEL")
        (root / "app" / "runtime" / "ready.txt").write_text("ok", "utf-8")

    def test_github_zip_updates_allowlist_and_preserves_user_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._seed_install(root)
            zbytes = make_zip({
                "ujs-finance-main/app/app.py": "# new app\n",
                "ujs-finance-main/app/index.html": "<html>new</html>",
                "ujs-finance-main/app/version.json": json.dumps({"version": "2.2.0"}),
                "ujs-finance-main/app/sponsor.jpg": b"\xff\xd8\xffNEW",
                "ujs-finance-main/app/requirements-win64.lock": "pkg==2.0\n",
                # Malicious or stray paths in zip must be ignored completely:
                "ujs-finance-main/docs/data/ledger.sqlite": b"WIPED",
                "ujs-finance-main/docs/school-config/报销指南.pdf": b"WIPED",
                "ujs-finance-main/发票/2026年/real.pdf": b"WIPED",
                "ujs-finance-main/课题组报销清单.xlsm": b"WIPED",
                "ujs-finance-main/README.md": "ignored",
            })

            res = updater.apply_update(zbytes, root_dir=root, verify_fn=lambda _r: (True, "OK"))
            self.assertIn("app/app.py", res["updated"])
            self.assertIn("app/sponsor.jpg", res["added"])
            self.assertTrue(res["lockChanged"])
            self.assertEqual((root / "app" / "app.py").read_text("utf-8"), "# new app\n")
            self.assertEqual((root / "app" / "sponsor.jpg").read_bytes(), b"\xff\xd8\xffNEW")

            # User files must be 100% untouched
            self.assertEqual((root / "docs" / "data" / "ledger.sqlite").read_bytes(), b"USER_SQLITE_DATA")
            self.assertEqual((root / "docs" / "school-config" / "报销指南.pdf").read_bytes(), b"USER_SCHOOL_GUIDE")
            self.assertEqual((root / "发票" / "2026年" / "real.pdf").read_bytes(), b"USER_INVOICE")
            self.assertEqual((root / "课题组报销清单.xlsm").read_bytes(), b"USER_EXCEL")
            self.assertFalse((root / "README.md").exists())

            # Re-applying identical zip is a no-op
            res2 = updater.apply_update(zbytes, root_dir=root, verify_fn=lambda _r: (True, "OK"))
            self.assertEqual(res2["added"], [])
            self.assertEqual(res2["updated"], [])
            self.assertIsNone(res2["backup"])

            # Manual rollback restores old versions and removes added files
            bp = updater.latest_backup(root)
            self.assertIsNotNone(bp)
            updater.restore_backup(bp, root)
            self.assertEqual((root / "app" / "app.py").read_text("utf-8"), "# old app\n")
            self.assertFalse((root / "app" / "sponsor.jpg").exists())

    def test_failed_self_check_triggers_automatic_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._seed_install(root)
            zbytes = make_zip({
                "reimbursement-tool/app/app.py": "# broken app\n",
                "reimbursement-tool/app/index.html": "<html>broken</html>",
                "reimbursement-tool/app/sponsor.jpg": b"NEW_FILE",
            })

            with self.assertRaises(RuntimeError) as ctx:
                updater.apply_update(zbytes, root_dir=root, verify_fn=lambda _r: (False, "boom"))
            self.assertIn("已自动回滚", str(ctx.exception))
            self.assertEqual((root / "app" / "app.py").read_text("utf-8"), "# old app\n")
            self.assertEqual((root / "app" / "index.html").read_text("utf-8"), "<html>old</html>")
            self.assertFalse((root / "app" / "sponsor.jpg").exists())


if __name__ == "__main__":
    unittest.main()
