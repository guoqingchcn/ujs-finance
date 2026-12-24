"""Workbook integration with a synthetic ledger. Never opens the user's files."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from io import BytesIO
from zipfile import ZipFile
from lxml import etree as ET
import ledger
import excel_link as xl


def workbook(notes):
    data=BytesIO()
    with ZipFile(data,'w') as z:
        z.writestr(xl.TYPES,'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr(xl.BOOK,f'<workbook xmlns="{xl.MAIN[1:-1]}" xmlns:r="{xl.RID[1:-1]}"><sheets><sheet name="课题组账目明细" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr(xl.RELS,f'<Relationships xmlns="{xl.PKG[1:-1]}"><Relationship Id="rId1" Target="worksheets/sheet1.xml" Type="{xl.RID[1:-1]}/worksheet"/></Relationships>')
        s=ET.Element(xl.MAIN+'worksheet',nsmap={None:xl.MAIN[1:-1]})
        rows=ET.SubElement(s,xl.MAIN+'sheetData')
        header=dict(A='日期',C='支出',E='备注',F='是否报销',M='报销批次')
        for i,fields in enumerate([header]+[dict(C='33.00',E=note,F='是',M='一季度') for note in notes],5):
            row=ET.SubElement(rows,xl.MAIN+'row',r=str(i))
            for col,v in fields.items():
                xl.set_text(ET.SubElement(row,xl.MAIN+'c',r=col+str(i)),v)
        z.writestr('xl/worksheets/sheet1.xml',xl.xml(s))
        z.writestr('xl/vbaProject.bin',b'preserve')
    return data.getvalue()


class LinkTest(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db=Path(temp.name)/'ledger.db'
        self.a='00123456789012345678'
        self.b='00123456789012345679'
        self.bill=dict(total='33.00',issueDate='2026-01-03',invoiceNo=self.a,rows=[],
                       sellerId='123456789012345678')
        ledger.record(self.db,self.bill)
        ledger.record(self.db,dict(self.bill,invoiceNo=self.b))

    def rows(self):
        return ledger.history(self.db)['records']

    def test_same_amount_and_move(self):
        raw=workbook(['a','b'])
        result,info=xl.transform(raw,self.rows())
        self.assertEqual(info['linked'],0)
        self.assertEqual(len(info['lines'][0]['choices']),2)
        with self.assertRaises(ValueError):
            xl.transform(result,self.rows(),{'6':self.a,'7':self.a})
        result,info=xl.transform(result,self.rows(),{'6':self.a,'7':self.b})
        self.assertEqual(info['linked'],2)
        self.assertEqual(xl.transform(result,self.rows())[0],result)
        with ZipFile(BytesIO(result)) as z:
            self.assertEqual(z.read('xl/vbaProject.bin'),b'preserve')
            s=ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
            notes=[xl.cell_text(s.find(".//{*}c[@r='E%d']"%i),[]) for i in (6,7)]
            self.assertTrue(notes[0].startswith('a【票号'+self.a))
            self.assertEqual(xl.cell_text(s.find(".//{*}c[@r='M6']"),[]),'一季度')
        ledger.save_work(self.db,dict(invoiceNo=self.a,work=dict(state='已退回',reason='补材料')))
        moved,info=xl.transform(workbook(notes[::-1]),self.rows())
        self.assertEqual(info['lines'][1]['no'],self.a)
        with ZipFile(BytesIO(moved)) as z:
            self.assertIn('已收票·已退回',z.read('xl/worksheets/sheet1.xml').decode())
        _,info=xl.transform(moved,self.rows(),{'7':''})
        self.assertEqual(info['linked'],1)

    def test_exact_no_and_duplicate_reference(self):
        for notes,linked in [(['发票号码：'+self.a,'其他'],1),(['票号'+self.a]*2,0)]:
            _,info=xl.transform(workbook(notes),self.rows())
            self.assertEqual(info['linked'],linked)

    def test_mismatch_is_not_a_replacement(self):
        ledger.record(self.db,self.bill.copy())
        for edit in [dict(total='900'),dict(issueDate='2026-01-02'),dict(sellerId='999999999999999999')]:
            item=dict(self.bill,**edit)
            ledger.record(self.db,item)
            self.assertIn('entryConflict',item)
        r=self.rows()
        self.assertEqual((len(r),sum(x['fen'] for x in r),sum(x['times'] for x in r)),(2,6600,3))

    def test_auto_status_idempotence_and_manual_opt_out(self):
        bill=self.rows()[:1]
        raw=workbook(['设备'])
        empty,info=xl.transform(raw,[])
        self.assertEqual(info['lines'][0]['status'],'发票未收入')
        updated,info=xl.transform(empty,bill)
        self.assertEqual(info['linked'],1)
        self.assertEqual(info['lines'][0]['status'],'发票已申报')
        self.assertEqual(xl.transform(updated,bill+bill)[0],updated)
        with ZipFile(BytesIO(updated)) as z:
            root=ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
            self.assertEqual(xl.cell_text(root.find(".//{*}c[@r='N5']"),[]),'发票状态')
            self.assertEqual(xl.cell_text(root.find(".//{*}c[@r='N6']"),[]),'发票已申报')
            self.assertEqual(len(root.findall('.//{*}row')),2)
        removed,info=xl.transform(updated,[])
        self.assertEqual(info['lines'][0]['status'],'发票未收入')
        self.assertEqual(xl.transform(removed,bill)[1]['linked'],1)
        paused,info=xl.transform(updated,bill,{'6':''})
        self.assertEqual(xl.transform(paused,bill)[1]['linked'],0)
        self.assertEqual(xl.transform(paused,bill,{'6':bill[0]['invoiceNo']})[1]['linked'],1)

    def test_same_amount_requires_unique_evidence(self):
        bills=self.rows()
        bills[0]['items']=[{'name':'护目镜'}]
        bills[1]['items']=[{'name':'扎带'}]
        self.assertEqual(xl.transform(workbook(['a','b']),bills[:1])[1]['linked'],0)
        self.assertEqual(xl.transform(workbook(['a']),bills)[1]['linked'],0)
        paired,info=xl.transform(workbook(['买扎带','护目镜']),bills)
        self.assertEqual([r['no'] for r in info['lines']],[b['invoiceNo'] for b in reversed(bills)])
        self.assertEqual(xl.transform(paired,bills)[0],paired)
        for overrides in [dict(credit=True),dict(claimOnly=True),dict(fen=3301),dict(issueDate='')]:
            self.assertEqual(xl.transform(workbook(['a']),[dict(bills[0],**overrides)])[1]['linked'],0)

    def test_project_conflict_and_occupied_status_column(self):
        bill=self.rows()[0]
        bill['work']['fund']='A01'
        raw=workbook(['设备'])
        def with_cell(col,text):
            out=BytesIO()
            with ZipFile(BytesIO(raw)) as z, ZipFile(out,'w') as dest:
                for name in z.namelist():
                    data=z.read(name)
                    if name.endswith('/sheet1.xml'):
                        root=ET.fromstring(data)
                        row=root.find(".//{*}row[@r='6']")
                        xl.set_text(ET.SubElement(row,xl.MAIN+'c',r=col+'6'),text)
                        data=xl.xml(root)
                    dest.writestr(name,data)
            return out.getvalue()
        self.assertEqual(xl.transform(with_cell('K','B02'),[bill])[1]['linked'],0)
        self.assertEqual(xl.transform(with_cell('K','A01'),[bill])[1]['linked'],1)
        with self.assertRaisesRegex(ValueError,'N 列'):
            xl.transform(with_cell('N','个人备注'),[bill])

    def test_backup_lock_and_revision(self):
        path=self.db.with_suffix('.xlsm')
        raw=workbook(['a'])
        path.write_bytes(raw)
        (path.parent/'excel-link.json').write_text(json.dumps(dict(path=str(path))),encoding='utf-8')
        preview=xl.run(self.db,{})
        enable=dict(action='enable',version=preview['version'])
        lock=path.with_name('~$'+path.name)
        lock.touch()
        with self.assertRaises(ValueError):
            xl.run(self.db,enable)
        lock.unlink()
        path.write_bytes(workbook(['changed']))
        with self.assertRaises(ValueError):
            xl.run(self.db,enable)
        path.write_bytes(raw)
        self.assertTrue(xl.run(self.db,enable)['written'])
        self.assertFalse(xl.run(self.db,dict(action='auto'))['changed'])
        backups=list((path.parent/'excel-backups').glob('*'))
        self.assertEqual(len(backups),1)
        self.assertEqual(backups[0].read_bytes(),raw)
        xl.run(self.db,dict(action='off'))
        self.assertFalse(xl.run(self.db,dict(action='auto'))['enabled'])

    def test_generic_xlsx_auto_inspect_mapping_and_sync(self):
        # Build a generic .xlsx with custom sheet name and row 2 headers
        raw = xl._build_simple_xlsx(
            '经费流水',
            ['支出日期', '经办人', '支出金额', '摘要说明', '课题名称', '经费编号'],
            [14, 12, 14, 30, 20, 16],
            [['2026-01-03', '张三', '33.00', '采购耗材', '光学课题', 'KY-01']],
            numeric_cols=(2,),
        )
        info = xl.inspect_workbook(raw)
        self.assertFalse(info['legacy'])
        self.assertEqual(len(info['sheets']), 1)
        s0 = info['sheets'][0]
        self.assertEqual(s0['name'], '经费流水')
        self.assertEqual(s0['headerRow'], 1)
        self.assertEqual(s0['suggested']['amount'], 'C')
        self.assertEqual(s0['suggested']['note'], 'D')
        self.assertEqual(s0['suggested']['status'], 'G')

        # Save .xlsx to temp path and run full pick/configure/enable workflow
        path = self.db.with_suffix('.xlsx')
        path.write_bytes(raw)
        (path.parent / 'excel-link.json').write_text(json.dumps(dict(path=str(path))), encoding='utf-8')
        preview = xl.run(self.db, dict(action='preview'))
        self.assertTrue(preview['needsMapping'])

        mapping = dict(sheet='经费流水', headerRow=1, legacy=False, cols=s0['suggested'])
        configured = xl.run(self.db, dict(action='configure', mapping=mapping))
        self.assertFalse(configured.get('needsMapping'))
        self.assertEqual(len(configured['lines']), 1)

        # Pair with first invoice (only 1 bill -> unique auto match)
        bill_single = self.rows()[:1]
        updated, t_info = xl.transform(raw, bill_single, mapping=mapping)
        self.assertEqual(t_info['linked'], 1)
        self.assertEqual(t_info['lines'][0]['status'], '发票已申报')
        with ZipFile(BytesIO(updated)) as z:
            root = ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
            self.assertEqual(xl.cell_text(root.find(".//{*}c[@r='G1']"), []), '发票状态')
            self.assertEqual(xl.cell_text(root.find(".//{*}c[@r='G2']"), []), '发票已申报')
            self.assertIn('【票号', xl.cell_text(root.find(".//{*}c[@r='D2']"), []))

    def test_blank_workbook_and_ledger_export_xlsx_csv(self):
        blank_raw = xl.blank_workbook_bytes()
        info = xl.inspect_workbook(blank_raw)
        self.assertEqual(info['sheets'][0]['name'], '报销明细')
        self.assertEqual(info['sheets'][0]['suggested']['amount'], 'D')
        self.assertEqual(info['sheets'][0]['suggested']['note'], 'E')

        ledger.record(self.db, dict(
            self.bill, invoiceNo=self.a,
            rows=[dict(slot='0', name='化学试剂', model='', unit='瓶', qty='1', amount='33.00', suggested='化学试剂')],
        ))
        ledger.record(self.db, dict(
            self.bill, invoiceNo=self.b,
            rows=[dict(slot='0', name='普通零件', model='', unit='个', qty='1', amount='33.00', suggested='普通材料')],
        ))
        # Update work metadata for export verification
        ledger.save_work(self.db, dict(
            invoiceNo=self.a,
            work=dict(state='已提交', claim='BX-2026-01', project='光学项目', fund='KY-01', note='优先报销'),
        ))
        csv_bytes = xl.export_ledger(self.db, query='光学', kind='化学试剂', state='已提交', month='2026-01', fmt='csv')
        self.assertTrue(csv_bytes.startswith(b'\xef\xbb\xbf'))
        csv_text = csv_bytes.decode('utf-8-sig')
        self.assertIn('发票号码,开票日期,销售方名称', csv_text)
        self.assertIn(self.a, csv_text)
        self.assertNotIn(self.b, csv_text)
        self.assertIn('BX-2026-01', csv_text)
        self.assertIn('优先报销', csv_text)

        csv_mat = xl.export_ledger(self.db, kind='普通材料', fmt='csv').decode('utf-8-sig')
        self.assertIn(self.b, csv_mat)
        self.assertNotIn(self.a, csv_mat)

        xlsx_bytes = xl.export_ledger(self.db, query='', state='', month='', fmt='xlsx')
        with ZipFile(BytesIO(xlsx_bytes)) as z:
            root = ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
            rows = root.findall('.//{*}row')
            self.assertEqual(len(rows), 3)  # 1 header + 2 invoices
            self.assertEqual(xl.cell_text(root.find(".//{*}c[@r='A1']"), []), '发票号码')
            self.assertEqual(xl.cell_text(root.find(".//{*}c[@r='E2']"), []), '33.00')

