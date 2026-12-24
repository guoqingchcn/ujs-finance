"""Unit tests for automatic invoice archiving by date and category."""
from datetime import date
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

import archive
import ledger


def png_bytes(color="white"):
    buf = BytesIO()
    Image.new("RGB", (240, 160), color).save(buf, "PNG")
    return buf.getvalue()


class ArchiveTests(unittest.TestCase):
    def test_day_folder_and_category_organization(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "发票"
            db = Path(tmp) / "invoices.sqlite3"
            old_root = archive.ARCHIVE_ROOT
            archive.ARCHIVE_ROOT = root
            try:
                data = png_bytes("white")
                bill = dict(
                    invoiceNo="26000000000000000001",
                    issueDate="2026-08-04",
                    sellerId="00TEST000000000004",
                    sellerName="示例贸易有限公司",
                    total="86.00",
                    rows=[dict(name="化学试剂A", model="", unit="瓶", qty="1", amount="86.00",
                               suggested="化学试剂", slot="0")],
                    fees=[],
                )
                saved = archive.store_file(
                    ledger, db, data, "demo.png", [bill],
                    root=root, today=date(2026, 4, 3), pages=1,
                )
                self.assertEqual(saved["category"], "化学试剂")
                self.assertTrue(saved["path"].startswith("2026年/4.3/化学试剂/"))
                self.assertTrue((root / saved["path"]).is_file())
                self.assertFalse(saved["reused"])

                # Same content re-imported on another day reuses existing copy (dedup).
                again = archive.store_file(
                    ledger, db, data, "duplicate.png", [bill],
                    root=root, today=date(2026, 4, 4), pages=1,
                )
                self.assertTrue(again["reused"])
                self.assertEqual(again["path"], saved["path"])

                # Link into ledger and verify history returns archive metadata.
                bill["archiveDigest"] = saved["digest"]
                ledger.record(db, bill)
                hist = ledger.history(db)["records"]
                self.assertEqual(len(hist), 1)
                self.assertTrue(hist[0]["hasArchive"])
                self.assertEqual(hist[0]["archivePath"], saved["path"])
                self.assertEqual(hist[0]["archiveCategory"], "化学试剂")

                # Recategorizing via workflow moves archived file into the new category folder.
                work = dict(state="待提交", kinds={"0": "普通材料"})
                ledger.save_work(db, dict(invoiceNo=bill["invoiceNo"], work=work))
                moved = archive.recategorize_invoice(ledger, db, bill["invoiceNo"], work, root=root)
                self.assertTrue(moved.startswith("2026年/4.3/普通材料/"))
                self.assertTrue((root / moved).is_file())
                self.assertFalse((root / saved["path"]).exists())

                # Safe read returns original bytes; invalid digest rejected.
                raw, meta = archive.read_archived_bytes(ledger, db, saved["digest"], root=root)
                self.assertEqual(raw, data)
                self.assertEqual(meta["category"], "普通材料")
                with self.assertRaises(ValueError):
                    archive.read_archived_bytes(ledger, db, "../escape", root=root)
            finally:
                archive.ARCHIVE_ROOT = old_root

    def test_mixed_delivery_and_attachment_categories(self):
        material_with_fee = {
            "rows": [{"name": "扎带", "amount": "20.00", "suggested": "普通材料", "slot": "0"}],
            "fees": [{"name": "配送费", "amount": "8.00", "suggested": "运费配送", "slot": "1"}],
        }
        self.assertEqual(archive.resolve_category([material_with_fee]), "普通材料")
        delivery_only = {
            "rows": [],
            "fees": [{"name": "配送费", "amount": "8.00", "suggested": "运费配送", "slot": "0"}],
        }
        self.assertEqual(archive.resolve_category([delivery_only]), "运费配送")
        self.assertEqual(archive.resolve_category([{"attachment": "付款或订单附件"}]), "附件与未识别")

    def test_onboarding_preference_persists_in_sqlite(self):
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "invoices.sqlite3"
            self.assertEqual(ledger.get_onboarding(db), {"showOnStart": True})
            self.assertEqual(ledger.history(db)["onboarding"], {"showOnStart": True})
            ledger.save_onboarding(db, False)
            self.assertEqual(ledger.get_onboarding(db), {"showOnStart": False})
            self.assertEqual(ledger.history(db)["onboarding"], {"showOnStart": False})
            ledger.save_onboarding(db, True)
            self.assertEqual(ledger.get_onboarding(db), {"showOnStart": True})
            with self.assertRaises(ValueError):
                ledger.save_onboarding(db, "no")


if __name__ == "__main__":
    unittest.main()
