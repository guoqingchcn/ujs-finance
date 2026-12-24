import unittest
import tempfile
import ledger
from pathlib import Path
from io import BytesIO
from decimal import Decimal as D
from docx import Document
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from invoices import extract, validate, unit_price, parse, prepare_materials, material_name
from forms import blank, generate, uppercase, physical_cells, read_form
import app


def wrapped_boxes(discount=False):
    boxes = []
    def field(s, x, y, width=9):
        boxes.append((s, x, y, width*len(s), 9))
    for x, s in [(45,'项目名称'),(119,'规格型号'),(194,'单位'),(268,'数量'),
                 (339,'单价'),(411,'金额'),(450,'税率/征收率'),(555,'税额')]:
        field(s,x,0)
    field('*电力电子元器件*继电器',13,14,8.25)
    field('开关',13,28)
    if not discount:
        field('GK5D6124+RXG-Z',119,14,4.6)
        field('E1S-35M',119,28,4.6)
        field('只',198,14)
    for x,s in [(286,'3'),(295,'15.929203539823'),(411,'47.79'),(461,'13%'),(564,'6.21')]:
        field(s,x,14,4.5)
    if discount:
        field('*电力电子元器件*继电器',13,42,8.25)
        field('开关',13,56)
        for x,s in [(411,'-1.31'),(461,'13%'),(560,'-0.17')]:
            field(s,x,42,4.5)
    field('合计',40,84)
    return boxes

def sample(mismatch=False, missing=False):
    pdfmetrics.registerFont(UnicodeCIDFont('STSong-Light'))
    buf=BytesIO()
    pdf=canvas.Canvas(buf,pagesize=(950,570))
    pdf.setFont('STSong-Light',16)
    pdf.drawString(600,500,"发票号码：12345678901234567890")
    for x, field in zip([85,209,318,440,559,679,763,920],
                        ["项 目 名 称","规格型号","单 位","数 量","单 价","金 额","税率/征收率","税 额"]):
        pdf.drawCentredString(x,380,field)
    for y, row in [(355,["*塑料制品*收纳箱","" if missing else "A5","个","2","44.950495049505","89.90","1%","0.90"]),
                   (330,["*文具*文件夹","A4","个","3","10.00","30.00","13%","3.90"])]:
        pdf.drawString(3,y,row[0])
        pdf.drawCentredString(209,y,row[1])
        pdf.drawCentredString(318,y,row[2])
        pdf.setFont('Helvetica',14)
        for x,value in zip([463,581,701,775,944],row[3:]):
            pdf.drawRightString(x,y,value)
        pdf.setFont('STSong-Light',16)
    pdf.drawString(65,190,"合 计")
    pdf.drawString(65,160,"价税合计（大写）")
    pdf.drawString(660,160,"（小写）")
    pdf.setFont('Helvetica',16)
    pdf.drawString(725,160,"125.70" if mismatch else "124.70")
    pdf.save()
    return buf.getvalue()

class LocalTest(unittest.TestCase):
    def test_school_profile_and_form_title(self):
        with tempfile.TemporaryDirectory() as folder:
            db=Path(folder)/"test.sqlite3"
            self.assertEqual(ledger.school(db)["name"],"江苏大学")
            self.assertEqual(ledger.school(db)["rules"]["thresholdFen"],100000)
            ledger.save_school(db,{"name":"东南大学"})
            self.assertEqual(ledger.school(db)["name"],"东南大学")
            ledger.save_school(db,{"rules":{"thresholdFen":50000,"chemicalWarning":False,"builtinRules":False}})
            profile=ledger.school(db)
            self.assertEqual((profile["name"],profile["rules"]["thresholdFen"],
                              profile["rules"]["chemicalWarning"],profile["rules"]["builtinRules"]),
                             ("东南大学",50000,False,False))
            ledger.save_school(db,{"rules":{"thresholdFen":0}})
            self.assertEqual(ledger.school(db)["rules"]["thresholdFen"],0)
            with self.assertRaises(ValueError):
                ledger.save_school(db,{"rules":{"thresholdFen":-1}})
            with self.assertRaises(ValueError):
                ledger.save_school(db,{"rules":{"chemicalWarning":"是"}})
            ledger.save_school(db,{"rules":{"requiredDocs":{"普通材料":["购货清单","材料出入库单"]}}})
            self.assertEqual(ledger.school(db)["rules"]["requiredDocs"]["普通材料"],
                             ["购货清单","材料出入库单"])
            with self.assertRaises(ValueError):
                ledger.save_school(db,{"rules":{"unknownRule":1}})
            with self.assertRaises(ValueError):
                ledger.save_school(db,{"rules":{"requiredDocs":{"普通材料":"购货清单"}}})
            with self.assertRaises(ValueError):
                ledger.save_school(db,{"name":"  "})
        doc=read_form(None,"东南大学")
        self.assertIn("东南大学材料入库单",doc.paragraphs[0].text)

    def test_guide_rules_and_school_bundle(self):
        old_guide=app.CUSTOM_GUIDE
        old_db=ledger.DATABASE
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            app.CUSTOM_GUIDE=root/"报销指南.pdf"
            app.CUSTOM_TEMPLATE=root/"材料出入库模板.docx"
            app.CUSTOM_GUIDE.write_bytes(sample())
            rules=app.guide_rules()
            self.assertIsInstance(rules,dict)
        app.CUSTOM_GUIDE=old_guide
        app.CUSTOM_TEMPLATE=old_guide.with_name("材料出入库模板.docx")
        ledger.DATABASE=old_db
    def test_image_ocr(self):
        from unittest.mock import patch
        from PIL import Image
        from invoices import render, page_count
        fields=wrapped_boxes()
        fields.extend([("发票号码·.12345678901234567890",400,-40,118,9),
                       ("小写￥54.00",400,105,70,9)])
        fields=[("计￥47.79" if s=="合计" else s,*args) for s,*args in fields]
        for fmt in ('PNG','JPEG','WEBP','BMP','PDF'):
            buf=BytesIO()
            Image.new('RGB',(900,600),'white').save(buf,fmt)
            data=buf.getvalue()
            with patch('invoices.ocr',return_value=fields):
                b=extract(data)
            self.assertTrue(b['scanned'])
            self.assertFalse(b['confirmed'])
            self.assertEqual(len(b['rows']),1)
            self.assertEqual(b['invoiceNo'],'12345678901234567890')
            self.assertEqual(b['total'],'54.00')
            self.assertEqual(page_count(data),1)
            with render(data,0,900) as preview:
                self.assertEqual(preview.size,(900,600))

    def test_no_ocr(self):
        from unittest.mock import patch
        from PIL import Image
        from invoices import render
        buf=BytesIO()
        im=Image.new('RGB',(300,500),'white')
        exif=im.getexif()
        exif[274]=6
        im.save(buf,'JPEG',exif=exif)
        with patch('invoices.ocr',side_effect=RuntimeError('no OCR')):
            b=extract(buf.getvalue())
        self.assertTrue(b['manual'])
        self.assertFalse(b['confirmed'])
        self.assertEqual(b['rows'][0]['amount'],'')
        with render(buf.getvalue(),0,900) as preview:
            self.assertEqual(preview.size,(500,300))

    def test_header_and_raw_project(self):
        meta={}
        boxes=wrapped_boxes()
        boxes.extend([("开票日期：2026年03月28日",416,-40,119,9),
                      ("纳税人识别号：000000000000000001",22,-24,225,9),
                      ("纳税人识别号：00TEST000000000001",318,-24,225,9)])
        boxes=[(s.replace('电力电子元器件','化学合成材料'),*args) for s,*args in boxes]
        rows,_,_,_=parse(boxes,meta)
        self.assertEqual(meta["buyerId"],"000000000000000001")
        self.assertEqual(meta["sellerId"],"00TEST000000000001")
        self.assertEqual(meta["issueDate"],"2026-03-28")
        self.assertIn("化学",meta["chemicalNames"][0])
        self.assertNotIn("化学",rows[0]["name"])

    def test_persistent_ledger(self):
        with tempfile.TemporaryDirectory() as folder:
            db=Path(folder)/"test.sqlite3"
            b=dict(invoiceNo="00123456789012345678",total="1000.01",issueDate="2026-03-28",sellerId="00TEST000000000001")
            first=ledger.record(db,b)
            self.assertEqual(ledger.history(db,[first])["records"][0]["prior"],0)
            second=ledger.record(db,b)
            r=ledger.history(db,[second])["records"][0]
            self.assertEqual((r["times"],r["prior"],r["priorFen"]),(2,1,100001))
            self.assertEqual(ledger.history(db,[first,second])["records"][0]["prior"],0)
            ledger.record(db,dict(b,entry=second,invoiceNo="00123456789012345679"))
            self.assertEqual([r["times"] for r in ledger.history(db)["records"]],[1,1])
            ledger.save_buyer(db,"123456789012345678")
            self.assertEqual(ledger.history(db)["buyer"],"123456789012345678")

    def test_wrap_and_empty_unit(self):
        rows,_,_,_=parse(wrapped_boxes())
        self.assertEqual(rows, [dict(name="继电器开关",model="GK5D6124+RXG-ZE1S-35M",
                                     unit="只",qty="3",amount="54.00")])
        rows,_,alerts,_=parse(wrapped_boxes(True))
        self.assertTrue(any('折扣 1.48' in w for w in alerts))
        b=dict(rows=rows,confirmed=True,total='52.52')
        self.assertEqual(validate([b]),[['继电器开关','','','3','17.507','52.52']])

    def test_delete_and_template(self):
        b=extract(sample())
        b['rows'].pop()
        with self.assertRaises(ValueError):
            validate([b])
        b.update(excluded='33.90',deletedAmounts=['33.90'])
        result=generate([b],'合并列测试',['2026-01-01','2026-03-10'])
        doc=Document(BytesIO(result))
        for table in doc.tables:
            cells=[c.text for c in physical_cells(table.rows[2])]
            self.assertEqual(cells[:7],['1','收纳箱','A5','个','2','45.40','90.80'])
            self.assertLess(len(physical_cells(table.rows[3])),10)
        b['deletedAmounts']=['32.90']
        with self.assertRaises(ValueError):
            validate([b])

    def test_pdf(self):
        b=extract(sample())
        self.assertTrue(b["confirmed"], b)
        self.assertEqual(b["numbers"],["12345678901234567890"])
        self.assertEqual(validate([b]), [
            ['收纳箱','A5','个','2','45.40','90.80'],
            ['文件夹','A4','个','3','11.30','33.90']])

    def test_alerts(self):
        self.assertFalse(extract(sample(missing=True))["confirmed"])
        b=extract(sample(mismatch=True))
        self.assertFalse(b["confirmed"])
        b["confirmed"]=True
        with self.assertRaises(ValueError):
            validate([b])
        b["total"]="124.70"
        b["rows"][0]["qty"]="0"
        with self.assertRaises(ValueError):
            validate([b])

    def test_amounts(self):
        self.assertEqual(uppercase(D('3318.00')),'叁仟叁佰壹拾捌元整')
        self.assertEqual(uppercase(D('10001.01')),'壹万零壹元零壹分')
        self.assertEqual(unit_price(D(10),D(3)),'3.333')

    def test_word(self):
        template=BytesIO()
        blank().save(template)
        b=extract(sample())
        data=generate([b]*8,"测试课题",["2026-11-29","2026-12-01"],template.getvalue())
        doc=Document(BytesIO(data))
        self.assertEqual(len(doc.tables),2)
        for t in doc.tables:
            self.assertEqual([r.cells[0].text for r in t.rows[2:18]],list(map(str,range(1,17))))
        self.assertEqual(doc.tables[0].cell(16,9).text,"90.80")
        self.assertEqual(doc.tables[1].cell(16,9).text,"0")
        self.assertIn("玖佰玖拾柒元陆角整",doc.tables[0].cell(-2,0).text)
        self.assertEqual(sum("测试课题" in p.text for p in doc.paragraphs),2)

    def test_materials(self):
        self.assertEqual(material_name("霍尼韦尔护目镜防冲击防飞溅"),"护目镜")
        self.assertEqual(material_name("新型实验用专用器材"),"新型实验用专用器材")
        fee=dict(name='配送服务费',amount='8.50',qty='',unit='',model='')
        goods=dict(name='【优惠价】绿林自锁尼龙扎带塑料',qty='2',unit='件',model='200',amount='11.70')
        b=prepare_materials(dict(rows=[goods.copy(),fee],total='20.20',confirmed=True))
        self.assertEqual(b['rows'][0]['originalName'],goods['name'])
        self.assertEqual(validate([b]),[['尼龙扎带','200','件','2','5.85','11.70']])
        b['rows'][0]['name']='自锁尼龙扎带'
        delivery=prepare_materials(dict(rows=[fee],total='8.50',confirmed=False))
        self.assertEqual(validate([delivery,b]),[['自锁尼龙扎带','200','件','2','5.85','11.70']])
        with self.assertRaises(ValueError):
            validate([delivery])
        b['total']='11.70'
        with self.assertRaises(ValueError):
            validate([b])

if __name__=="__main__":
    unittest.main()
