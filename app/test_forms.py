"""Unit tests for legacy and flexible generic Word form templates."""
from io import BytesIO
import unittest
from zipfile import ZipFile
from docx import Document

import forms


def make_docx_bytes(doc):
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


class FormTemplateTests(unittest.TestCase):
    def setUp(self):
        self.items = [
            ["高精度电阻", "R-0805", "盒", "2", "15.00", "30.00"],
            ["杜邦线", "20cm", "包", "3", "10.00", "30.00"],
        ]

    def test_legacy_two_table_default_template(self):
        out = forms.fill_form(self.items, "智能传感课题", ["2026-03-01", "2026-03-02"], None, "江苏大学")
        doc = Document(BytesIO(out))
        self.assertEqual(len(doc.tables), 2)
        in_table, out_table = doc.tables
        self.assertEqual(forms.physical_cells(in_table.rows[2])[1].text.strip(), "高精度电阻")
        self.assertEqual(forms.physical_cells(in_table.rows[2])[9].text.strip(), "30.00")
        self.assertEqual(forms.physical_cells(out_table.rows[2])[9].text.strip(), "0")
        self.assertIn("陆拾元整", in_table.rows[-2].cells[0].text)

    def test_generic_blank_template_download_and_fill(self):
        tpl = forms.generic_blank_bytes()
        self.assertTrue(forms.validate_template(tpl, "南京理工大学"))
        out = forms.fill_form(self.items, "机器人控制", ["2026-04-10", "2026-04-12"], tpl, "南京理工大学")
        doc = Document(BytesIO(out))
        self.assertEqual(len(doc.tables), 2)
        texts = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("南京理工大学材料入库单", texts)
        self.assertIn("南京理工大学材料出库单", texts)
        self.assertIn("项目名称：机器人控制", texts)
        self.assertIn("2026 年 4 月 10 日", texts)
        self.assertIn("2026 年 4 月 12 日", texts)
        t_in = doc.tables[0]
        self.assertEqual(t_in.cell(1, 0).text.strip(), "1")
        self.assertEqual(t_in.cell(1, 1).text.strip(), "高精度电阻")
        self.assertEqual(t_in.cell(2, 6).text.strip(), "30.00")
        self.assertIn("陆拾元整", t_in.rows[-2].cells[0].text)
        self.assertIn("60.00", t_in.rows[-2].cells[0].text)

    def test_single_table_six_column_with_split_placeholders(self):
        doc = Document()
        # Simulate Word splitting {{school}} across multiple runs.
        p_title = doc.add_paragraph()
        p_title.add_run("{{sch")
        p_title.add_run("ool}}")
        p_title.add_run("低值易耗品验收单")
        doc.add_paragraph("课题：{{project}}  日期：{{date}}")
        t = doc.add_table(rows=4, cols=6)
        for j, h in enumerate(["物品名称", "规格", "计量单位", "验收数量", "含税单价", "总价"]):
            t.cell(0, j).text = h
        # 1 detail row (row 1), 2 footer rows (row 2 total, row 3 signature)
        t.cell(2, 0).merge(t.cell(2, 5)).text = "合计：{{totalUpper}} / {{total}}"
        t.cell(3, 0).merge(t.cell(3, 5)).text = "验收人签字："
        tpl = make_docx_bytes(doc)

        out = forms.fill_form(self.items, "光学实验", ["2026-05-20", "2026-05-20"], tpl, "东南大学")
        res = Document(BytesIO(out))
        self.assertEqual(len(res.tables), 1)
        self.assertEqual(res.paragraphs[0].text, "东南大学低值易耗品验收单")
        self.assertEqual(res.paragraphs[1].text, "课题：光学实验  日期：2026 年 5 月 20 日")
        rt = res.tables[0]
        # 1 header + 2 items + 2 footer = 5 rows
        self.assertEqual(len(rt.rows), 5)
        self.assertEqual(rt.cell(1, 0).text.strip(), "高精度电阻")
        self.assertEqual(rt.cell(2, 0).text.strip(), "杜邦线")
        self.assertEqual(rt.cell(2, 5).text.strip(), "30.00")
        self.assertEqual(rt.cell(3, 0).text.strip(), "合计：陆拾元整 / 60.00")

    def test_validation_errors_are_specific_and_safe(self):
        # Missing required columns
        doc = Document()
        t = doc.add_table(rows=3, cols=6)
        for j, h in enumerate(["序号", "型号", "单位", "数量", "单价", "备注"]):
            t.cell(0, j).text = h
        with self.assertRaises(ValueError) as cm:
            forms.validate_template(make_docx_bytes(doc))
        msg = str(cm.exception)
        self.assertNotIn("图二", msg)
        self.assertIn("材料名称", msg)
        self.assertIn("金额", msg)

        # Too few columns
        doc2 = Document()
        t2 = doc2.add_table(rows=3, cols=4)
        for j, h in enumerate(["材料名称", "数量", "单价", "金额"]):
            t2.cell(0, j).text = h
        with self.assertRaisesRegex(ValueError, "6 至 10 列"):
            forms.validate_template(make_docx_bytes(doc2))

        # Macro / embedding / XXE rejection
        base = forms.generic_blank_bytes()
        for bad_entry, bad_content, pat in [
            ("word/vbaProject.bin", b"macro", "无宏"),
            ("word/embeddings/obj.bin", b"embed", "无嵌入对象"),
            ("word/extra.xml", b"<!DOCTYPE foo><x/>", "外部实体"),
        ]:
            buf = BytesIO()
            with ZipFile(BytesIO(base)) as src, ZipFile(buf, "w") as dst:
                for n in src.namelist():
                    dst.writestr(n, src.read(n))
                dst.writestr(bad_entry, bad_content)
            with self.assertRaisesRegex(ValueError, pat):
                forms.read_form(buf.getvalue())


if __name__ == "__main__":
    unittest.main()
