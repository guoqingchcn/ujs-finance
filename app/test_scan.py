"""Synthetic fixtures. No user files, OCR network calls or production ledger."""
from io import BytesIO
import unittest
from unittest.mock import patch

from PIL import Image
from ingest import document_pages, supporting
from invoices import detail_lines, split_quantity, lines, txt
from offline_ocr import qr_fields, reconcile


class ScanTests(unittest.TestCase):
    def test_qr(self):
        no = '1'*20
        qr = qr_fields(f'01,32,,{no},109.00,20260116,other')
        self.assertEqual(qr, (no, '109.00','2026-01-16'))
        self.assertIsNone(qr_fields('https://example.invalid/'))
        self.assertIsNone(qr_fields(f'01,32,,{no},109.00,20260230'))
        meta, warnings = {}, []
        self.assertEqual(reconcile({qr}, meta, '2'*20, '108.92', warnings), ('','108.92'))
        self.assertTrue(meta['qrAmountConflict'])
        self.assertEqual(len(warnings),2)

    def test_stamp_continuation(self):
        groups = lines([('*货物*热电',5,0,40,10),('4米',110,0,20,10),
                        ('根',210,0,10,10),('2',310,0,10,10),
                        ('偶',5,15,10,10),('已查验',405,45,55,16)])
        rows = detail_lines(groups, list(range(100,800,100)), [])
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0][:4], ['*货物*热电偶','4米','根','2'])

    def test_quantity(self):
        self.assertEqual(split_quantity('25', '3.960396039604','107.92'), ('2','53.960396039604'))
        self.assertEqual(split_quantity('25', '3.960396039604','57.41'), ('25','3.960396039604'))

    def test_attachments(self):
        self.assertTrue(supporting('预约报销单'))
        self.assertFalse(supporting('发票号码价税合计订单号'))
        data = BytesIO()
        with Image.new('RGB',(100,100),'white') as im:
            im.save(data,format='PDF',save_all=True,append_images=[im.copy()])
        with patch('ingest.pdf_sheet',side_effect=[{'attachment':'订单'}, {'warnings':[],'confirmed':True}]):
            pages = []
            a,b = document_pages(data.getvalue(),None,lambda i,n: pages.append((i,n)))
        self.assertEqual(pages, [(1,2),(2,2)])
        self.assertNotEqual(a['digest'],b['digest'])
        self.assertEqual([a['sourcePage'],b['sourcePage']],[1,2])
        self.assertFalse(b['confirmed'])
        self.assertTrue(b['warnings'])
