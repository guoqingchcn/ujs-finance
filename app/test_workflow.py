from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

import invoices
import ledger


class WorkflowTests(unittest.TestCase):
    def test_product_memory(self):
        def bill(no, name='长款ＡＢ 收纳盒', model='X-１'):
            return dict(invoiceNo=no, rows=[dict(slot='0', name='收纳盒', originalName=name,
                        model=model, suggested='普通材料', qty='2',amount='21.50')], confirmed=True)
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'products.db'
            first = bill("12345678")
            token = ledger.record(path, first)
            ledger.save_name(path,dict(entry=token,slot='0',name='工具盒'))
            work = dict(state='已提交',kinds={'0':'仪器设备'})
            ledger.save_work(path,dict(invoiceNo=first['invoiceNo'],entry=token,work=work))
            second = bill("12345679",'长款ab收纳盒','x - 1')
            second['sellerId'] = '00TEST000000000001'
            second['rows'][0]['amount']='80.00'
            token2 = ledger.record(path,second)
            r = second['rows'][0]
            self.assertEqual((r['name'],r['rememberedKind'],r['amount']),('工具盒','仪器设备','80.00'))
            self.assertFalse(second['confirmed'])
            self.assertEqual(ledger.history(path)['records'][0]['work'],{})
            ledger.save_name(path,dict(entry=token2,slot='0',name='零件盒'))
            other = bill('12345680')
            ledger.record(path,other)
            self.assertEqual(other['rows'][0]['name'],'零件盒')
            self.assertEqual(other['rows'][0]['rememberedKind'],'仪器设备')
            for other in [bill('12345681',model='X-2'),bill('12345682',name='短款AB收纳盒'),
                          bill('12345683',model='')]:
                ledger.record(path,other)
                self.assertEqual(other['rows'][0]['name'],'收纳盒')
                self.assertNotIn('rememberedKind',other['rows'][0])

    def test_card_as_material(self):
        self.assertEqual(invoices.classify('*计算机网络设备*数据采集卡'),'普通材料')
        self.assertEqual(invoices.classify('数据采集卡维修'),'维修服务')

    def test_legacy_upgrade_and_profile(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'legacy.db'
            db = sqlite3.connect(path)
            db.executescript("""
                CREATE TABLE entries (id INTEGER PRIMARY KEY,token TEXT UNIQUE NOT NULL,
                    invoice TEXT NOT NULL,issued TEXT NOT NULL,seller TEXT NOT NULL,
                    fen INTEGER NOT NULL,entered TEXT NOT NULL);
                INSERT INTO entries VALUES (1,'legacy','12345678','2026-01-01','00TEST000000000001',
                    100000,'2026-01-01T18:00:00');
                CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                INSERT INTO settings VALUES ('buyer','123456789012345678');
            """)
            db.close()
            result = ledger.history(path)
            old = result['records'][0]
            self.assertEqual((result['buyer'],old['times'],old['fen'],old['work']),
                             ('123456789012345678',1,100000,{}))
            for state in ledger.STATES:
                work = dict(state=state,docs={'支付凭证':'凭证.pdf'},reason='需核对')
                ledger.save_work(path,dict(invoiceNo=old['invoiceNo'],work=work))
                self.assertEqual(ledger.history(path)['records'][0]['work'],work)
            ledger.record(path,dict(invoiceNo=old['invoiceNo'],total='1000'))
            new = ledger.history(path)['records'][0]
            self.assertEqual((new['times'],new['work']),(2,work))

    def test_classification_mixed_invoice(self):
        self.assertEqual(invoices.classify('*化工制品*样品'),'化学试剂')
        self.assertEqual(invoices.classify('仪器维修'),'维修服务')
        self.assertEqual(invoices.classify('测试服务'),'测试加工')
        self.assertEqual(invoices.classify('住宿费'),'住宿')
        rows = [dict(name="护目镜",model="",unit="",qty="3",amount="52.52",kind="普通材料"),
                dict(name="维修服务",model="",unit="",qty="",amount="100",kind="维修服务")]
        bill = dict(total="161.02",rows=rows,confirmed=True,fees=[dict(name="配送费",amount="8.50")])
        self.assertEqual(invoices.validate([bill]),[['护目镜','','','3','17.507','52.52']])
        # include_all=True allows exporting non-material categories (e.g. chemical reagents / services) in ledger batch export
        self.assertEqual(
            invoices.validate([bill], include_all=True),
            [['护目镜','','','3','17.507','52.52'], ['维修服务','','','1','100.00','100.00']],
        )
        bill["total"] = "161.03"
        with self.assertRaises(ValueError):
            invoices.validate([bill])

    def test_negative_and_red_header(self):
        metadata = {}
        boxes = [('红字发票',0,0,80,12),('价税合计(小写)￥-1,000.00',0,40,200,12)]
        _,total,_,_ = invoices.parse(boxes,metadata)
        self.assertTrue(metadata['credit'])
        self.assertEqual(total,'-1000.00')
