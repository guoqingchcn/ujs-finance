"""Regression tests for local application imports and reversible ledger edits."""
import tempfile
import unittest
from pathlib import Path
import ledger


class ClaimTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db=Path(temp.name)/'test.sqlite3'
        self.row=dict(invoiceNo='11111111',issueDate='2026-01-01',fen=1200,
                      previous='待整理',previousClaim='',exists=False)
        self.data=dict(claim='A',submitted='2026-01-15',state='已提交',create=True,
                       rows=[self.row],project='模拟课题')
        ledger.apply_application(self.db,self.data)
        self.row.update(exists=True,previous='已提交',previousClaim='A')

    def records(self):
        return ledger.history(self.db)['records']

    def test_return_resubmit_and_recover(self):
        self.assertEqual(ledger.apply_application(self.db,self.data)['updated'],0)
        ledger.apply_application(self.db,dict(self.data,state='已退回',reason='补清单',statusOnly=True,project='勿覆盖'))
        self.assertEqual(self.records()[0]['work']['project'],'模拟课题')
        self.row['previous']='已退回'
        with self.assertRaises(ValueError):
            ledger.apply_application(self.db,dict(self.data,claim='B'))
        ledger.apply_application(self.db,dict(self.data,claim='B',replace=True))
        self.assertEqual(self.records()[0]['times'],1)
        no=self.row['invoiceNo']
        items=ledger.recycle(self.db,dict(action='delete',invoiceNo=no,times=1))
        self.assertEqual(self.records(),[])
        ledger.recycle(self.db,dict(action='restore',id=items[0]['id']))
        self.assertEqual(self.records()[0]['work']['claim'],'B')
        self.assertEqual(len(ledger.changes(self.db,no)),3)
        self.assertEqual(ledger.changes(self.db,no)[1]['after']['reason'],'补清单')

    def test_batch_delete_and_restore(self):
        extra = dict(self.row, invoiceNo='22222222', exists=False, previous='待整理', previousClaim='')
        ledger.apply_application(self.db, dict(self.data, claim='C', rows=[extra]))
        self.assertEqual(len(self.records()), 2)
        items = ledger.recycle(self.db, dict(
            action='delete_batch',
            items=[
                dict(invoiceNo=self.row['invoiceNo'], times=1),
                dict(invoiceNo='22222222', times=1),
            ],
        ))
        self.assertEqual(self.records(), [])
        self.assertEqual(len(items), 2)
        for item in items:
            ledger.recycle(self.db, dict(action='restore', id=item['id']))
        self.assertEqual(len(self.records()), 2)

    def test_original_replaces_stub(self):
        ledger.record(self.db,dict(invoiceNo=self.row['invoiceNo'],issueDate='2026-01-01',total='12.00',
                                   sellerId='123456789012345678',rows=[]))
        invoice=self.records()[0]
        self.assertEqual(invoice['times'],1)
        self.assertFalse(invoice.get('claimOnly'))
        self.assertEqual(invoice['work']['claim'],'A')

    def test_atomic_mismatch_and_protection(self):
        extra=dict(self.row,invoiceNo='22222222',exists=False,previous='待整理',previousClaim='')
        with self.assertRaises(ValueError):
            ledger.apply_application(self.db,dict(self.data,rows=[extra,dict(self.row,fen=1100)]))
        self.assertEqual(len(self.records()),1)
        ledger.apply_application(self.db,dict(self.data,state='已报销'))
        with self.assertRaises(ValueError):
            ledger.apply_application(self.db,dict(self.data,rows=[dict(self.row,previous='已报销')]))


class AdapterParserTests(unittest.TestCase):
    def test_ujs_adapter_legacy_format(self):
        import applications
        pages = [dict(
            raw_text='流程单号：BX20260001 申请时间：2026-03-10 报销金额：120.50 发票汇总金额：120.50',
            compact='流程单号：BX20260001申请时间：2026-03-10报销金额：120.50发票汇总金额：120.50',
            tables=[[
                ['流程单号', 'BX20260001', '申请时间', '2026-03-10 10:00'],
                ['项目编号', '161001', '项目名称', '测试项目'],
                ['报销人工号', '10001', '报销人', '张三', '项目负责人', '李四'],
                ['附件明细', '发票2张'],
                ['序号', '发票号码', '开票日期', '发票金额', '发票类别'],
                ['1', '12345678', '2026-03-01', '100.00', '电子发票'],
                ['2', '87654321', '2026-03-02', '20.50', '纸质普票'],
                ['发票汇总金额', '120.50', '', '', ''],
            ]],
        )]
        res = applications.parse_ujs_application(pages)
        self.assertEqual(res['adapter'], 'ujs')
        self.assertEqual(res['claim'], 'BX20260001')
        self.assertEqual(res['submitted'], '2026-03-10')
        self.assertEqual(res['total'], 12050)
        self.assertEqual(len(res['rows']), 2)
        self.assertEqual(res['rows'][0]['ticket'], '电子发票')

    def test_generic_table_adapter_with_aliases(self):
        import applications
        pages = [dict(
            raw_text='某高校网上预约报销单\n预约单号：YY20260405001 填报日期：2026年4月5日\n报销合计：￥350.00',
            compact='某高校网上预约报销单预约单号：YY20260405001填报日期：2026年4月5日报销合计：￥350.00',
            tables=[[
                ['预约单号', 'YY20260405001', '制单日期', '2026/04/05'],
                ['经费卡号', 'KY-2026-09', '课题名称', '智能感知课题'],
                ['经办人', '王五', '负责人', '赵六'],
                ['票号', '开票日', '价税合计', '票据类型'],
                ['26310000111122223333', '2026/4/1', '200.00', '数电电子发票'],
                ['26310000111122224444', '2026-04-02', '150.00', '纸质发票'],
                ['金额合计', '350.00', '', ''],
            ]],
        )]
        with self.assertRaises(applications._AdapterMiss):
            applications.parse_ujs_application(pages)
        res = applications.parse_generic_application(pages)
        self.assertEqual(res['adapter'], 'generic')
        self.assertEqual(res['claim'], 'YY20260405001')
        self.assertEqual(res['submitted'], '2026-04-05')
        self.assertEqual(res['fund'], 'KY-2026-09')
        self.assertEqual(res['project'], '智能感知课题')
        self.assertEqual(res['handler'], '王五')
        self.assertEqual(res['owner'], '赵六')
        self.assertEqual(res['total'], 35000)
        self.assertEqual(len(res['rows']), 2)

    def test_generic_gridless_text_fallback_and_validation(self):
        import applications
        raw = (
            '东南大学费用报销单\n'
            '单据编号：SEU-2026-889 申请日期：2026-05-12\n'
            '经费代码：F10023 课题名称：新型传感器研究 填报人：陈明 负责人：林教授\n'
            '1 25110000999988887777 2026-05-01 电子发票 88.50\n'
            '2 25110000999988887778 2026年5月3日 电子发票 111.50\n'
            '实报金额：200.00\n'
        )
        pages = [dict(raw_text=raw, compact=''.join(raw.split()), tables=[])]
        res = applications.parse_generic_application(pages)
        self.assertEqual(res['claim'], 'SEU-2026-889')
        self.assertEqual(res['submitted'], '2026-05-12')
        self.assertEqual(res['fund'], 'F10023')
        self.assertEqual(res['project'], '新型传感器研究')
        self.assertEqual(res['handler'], '陈明')
        self.assertEqual(res['owner'], '林教授')
        self.assertEqual(res['total'], 20000)
        self.assertEqual(len(res['rows']), 2)

        # Mismatched total must raise ValueError
        bad = raw.replace('200.00', '205.00')
        with self.assertRaisesRegex(ValueError, '不一致'):
            applications.parse_generic_application([dict(raw_text=bad, compact=''.join(bad.split()), tables=[])])

    def test_ingest_generic_application_detection(self):
        import ingest
        self.assertTrue(ingest.is_application_cover('某高校网上预约报销单预约单号：YY20260101填报日期：2026-01-02'))
        self.assertEqual(ingest.supporting('某高校费用报销单单据编号：BX001制单日期：2026-01-02'), '报销单或审批附件')
        self.assertEqual(ingest.supporting('增值税电子普通发票价税合计100.00'), '')

