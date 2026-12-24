"""Fill university material stock-in/out or acceptance DOCX forms.

Supports:
1. Legacy 2-table 10-column template (100% backward compatible).
2. Flexible generic templates: 1-table or 2-table, 6 to 10 columns with automatic
   header keyword mapping, and {{placeholder}} substitution in paragraphs/cells.
"""
from copy import deepcopy
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
import re
from zipfile import ZipFile, BadZipFile
from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT, WD_ROW_HEIGHT_RULE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt
from docx.table import _Cell
from docx.text.paragraph import Paragraph
from invoices import validate

DEFAULT_TEMPLATE = Path(__file__).resolve().parent.parent / "docs" / "江苏大学材料出入库模板.docx"

PLACEHOLDER_RE = re.compile(r"\{\{\s*(school|project|date|dateIn|dateOut|total|totalUpper)\s*\}\}")

HEADER_KEYWORDS = {
    "seq": ("序号", "编号", "项号", "行号", "项次"),
    "name": ("材料名称", "物品名称", "货物名称", "商品名称", "物资名称", "耗材名称", "实验材料", "品名", "名称"),
    "model": ("规格型号", "型号规格", "规格", "型号"),
    "unit": ("计量单位", "单位"),
    "stock_qty": ("库存数量", "结余数量", "结存数量"),
    "stock_price": ("库存单价", "结余单价", "结存单价"),
    "stock_amount": ("库存金额", "结余金额", "结存金额"),
    "qty": ("入库数量", "出库数量", "领用数量", "验收数量", "购置数量", "数量"),
    "price": ("含税单价", "入库单价", "出库单价", "单价"),
    "amount": ("价税合计", "含税金额", "入库金额", "出库金额", "总金额", "总价", "金额", "合价", "小计"),
}

FOOTER_KEYWORDS = (
    "合计", "总计", "大写", "签字", "签名", "保管", "采购", "领用",
    "验收", "经办", "审核", "主管", "负责人", "制单", "备注",
)


def uppercase(total):
    digits = "零壹贰叁肆伍陆柒捌玖"
    cents = int(total * 100)
    whole, fraction = divmod(cents, 100)
    if whole >= 10**16:
        raise ValueError("合计超出大写金额范围")
    result = ""
    pending = False
    for level in (3, 2, 1, 0):
        block = whole // 10000**level % 10000
        if not block:
            pending = bool(result)
            continue
        if result and (pending or block < 1000):
            result += "零"
        pending = False
        for power in (3, 2, 1, 0):
            n = block // 10**power % 10
            if n:
                if pending:
                    result += "零"
                result += digits[n] + ("", "拾", "佰", "仟")[power]
                pending = False
            elif block >= 10**power:
                pending = True
        result += ("", "万", "亿", "万亿")[level]
        pending = False
    result = (result or "零") + "元"
    j, f = divmod(fraction, 10)
    if j:
        result += digits[j] + "角"
    if f:
        return result + ("零" if whole and not j else "") + digits[f] + "分"
    return result + "整"


def write(p, text, size=10, bold=False, centered=False):
    p.alignment = 1 if centered else 0
    fmt = p.paragraph_format
    fmt.space_before = fmt.space_after = Pt(0)
    fmt.line_spacing = 1.12
    r = p.add_run(text)
    r.bold = bold
    r.font.name = "Times New Roman"
    r.font.size = Pt(size)
    r._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")


def blank(school="江苏大学"):
    """Built-in 2-table 10-column template (legacy compatible)."""
    school_prefix = (school or "").strip()
    doc = Document()
    s = doc.sections[0]
    s.page_width, s.page_height = Mm(210), Mm(297)
    s.left_margin = s.right_margin = Mm(18)
    s.top_margin = s.bottom_margin = Mm(22)
    for incoming, capacity in [(True, 14), (False, 8)]:
        label = "入库" if incoming else "出库"
        title = doc.add_paragraph()
        if not incoming:
            title.paragraph_format.page_break_before = True
        write(title, school_prefix + "材料" + label + "单", 17, True, True)
        title.paragraph_format.space_after = Pt(16)
        for field in ["项目名称：", "日期："]:
            p = doc.add_paragraph()
            write(p, field, 12, True)
            p.paragraph_format.left_indent = Mm(10)
            p.paragraph_format.space_after = Pt(6)
        t = doc.add_table(rows=capacity + 3 + int(incoming), cols=10)
        t.autofit = False
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.style = "Table Grid"
        widths = [10, 40, 19, 11, 12, 17, 18, 12, 17, 18]
        for col, width in zip(t.columns, widths):
            col.width = Mm(width)
            for cell in col.cells:
                cell.width = Mm(width)
        margins = OxmlElement("w:tblCellMar")
        for side in ("left", "right"):
            m = OxmlElement("w:" + side)
            m.set(qn("w:w"), "25")
            m.set(qn("w:type"), "dxa")
            margins.append(m)
        t._tbl.tblPr.append(margins)
        for j, label0 in enumerate(["编号", "材料名称", "型号", "单位"]):
            write(t.cell(0, j).merge(t.cell(1, j)).paragraphs[0], label0, 10, True, True)
        for j, label1 in [(4, label), (7, "库存")]:
            write(t.cell(0, j).merge(t.cell(0, j + 2)).paragraphs[0], label1, 10, True, True)
            for k, label2 in enumerate(["数量", "单价", "金额"]):
                write(t.cell(1, j + k).paragraphs[0], label2, 10, True, True)
        for i, row in enumerate(t.rows):
            row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
            row.height = Mm(7 if i < 2 else 10 if i < capacity + 2 else 12)
            row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            for cell in row.cells:
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                if 2 <= i < capacity + 2:
                    write(cell.paragraphs[0], "", 9, False, True)
        if incoming:
            write(t.cell(-2, 0).merge(t.cell(-2, 9)).paragraphs[0], " 金额合计（大写）：", 11, True)
        write(t.cell(-1, 0).merge(t.cell(-1, 3)).paragraphs[0],
              " 采购人（签字）：" if incoming else " 领用人签字：", 11, True)
        write(t.cell(-1, 4).merge(t.cell(-1, 9)).paragraphs[0],
              " 保管员（签字）：" if incoming else " 保管员签字：", 11, True)
        t.rows[-1].height = Mm(17)
    return doc


def generic_blank_bytes():
    """Create a clean 7-column generic blank DOCX template using {{placeholders}} for any university."""
    doc = Document()
    s = doc.sections[0]
    s.page_width, s.page_height = Mm(210), Mm(297)
    s.left_margin = s.right_margin = Mm(18)
    s.top_margin = s.bottom_margin = Mm(20)
    for incoming, capacity in [(True, 10), (False, 8)]:
        label = "入库" if incoming else "出库"
        date_tag = "{{dateIn}}" if incoming else "{{dateOut}}"
        title = doc.add_paragraph()
        if not incoming:
            title.paragraph_format.page_break_before = True
        write(title, "{{school}}材料" + label + "单", 17, True, True)
        title.paragraph_format.space_after = Pt(14)
        p_proj = doc.add_paragraph()
        write(p_proj, "项目名称：{{project}}", 11.5, True)
        p_proj.paragraph_format.left_indent = Mm(6)
        p_proj.paragraph_format.space_after = Pt(5)
        p_date = doc.add_paragraph()
        write(p_date, "日期：" + date_tag, 11.5, True)
        p_date.paragraph_format.left_indent = Mm(6)
        p_date.paragraph_format.space_after = Pt(8)

        t = doc.add_table(rows=capacity + 3, cols=7)
        t.autofit = False
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.style = "Table Grid"
        widths = [14, 56, 28, 14, 18, 22, 22]
        for col, width in zip(t.columns, widths):
            col.width = Mm(width)
            for cell in col.cells:
                cell.width = Mm(width)
        headers = ["序号", "材料名称", "规格型号", "单位", "数量", "单价", "金额"]
        for j, h in enumerate(headers):
            write(t.cell(0, j).paragraphs[0], h, 10, True, True)
        for i, row in enumerate(t.rows):
            row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
            row.height = Mm(8 if i == 0 else 10 if i <= capacity else 13)
            row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            for cell in row.cells:
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                if 1 <= i <= capacity:
                    write(cell.paragraphs[0], "", 9.5, False, True)
        write(
            t.cell(-2, 0).merge(t.cell(-2, 6)).paragraphs[0],
            " 金额合计（大写）：{{totalUpper}}    （小写：¥ {{total}}）",
            10.5, True,
        )
        write(
            t.cell(-1, 0).merge(t.cell(-1, 2)).paragraphs[0],
            " 采购人（签字）：" if incoming else " 领用人（签字）：",
            10.5, True,
        )
        write(
            t.cell(-1, 3).merge(t.cell(-1, 6)).paragraphs[0],
            " 验收 / 保管员（签字）：",
            10.5, True,
        )
        t.rows[-1].height = Mm(16)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def replace(p, value):
    runs = p.runs
    if not runs:
        p.add_run(value)
        return
    runs[0].text = value
    for r in runs[1:]:
        r.text = ""


def replace_placeholders_in_paragraph(p, ctx):
    text = p.text
    if "{{" not in text or not PLACEHOLDER_RE.search(text):
        return False
    updated = PLACEHOLDER_RE.sub(lambda m: ctx.get(m.group(1), ""), text)
    if updated != text:
        replace(p, updated)
    return True


def set_cell(cell, value):
    replace(cell.paragraphs[0], value)
    for p in cell.paragraphs[1:]:
        replace(p, "")


def physical_cells(row):
    # row.cells repeats a merged cell once per Word grid column.
    return [_Cell(tc, row.table) for tc in row._tr.tc_lst]


def balance_columns(table, items):
    """Share spare name width with long model codes without moving the unit column."""
    if not items or max(len(item[0]) for item in items) > 9 or not any(len(item[1]) > 10 for item in items):
        return
    widths = [c.width for c in table.columns]
    if not all(widths) or len(table.rows) <= 2 or len(table.rows[2]._tr.tc_lst) < 3:
        return
    if table.rows[2]._tr.tc_lst[1].grid_span != 1:
        return
    end = 2 + table.rows[2]._tr.tc_lst[2].grid_span
    shift = min(widths[1] - Mm(30), Mm(36) - sum(widths[2:end]))
    if shift <= 0:
        return
    widths[1] -= shift
    widths[2] += shift
    table.columns[1].width = widths[1]
    table.columns[2].width = widths[2]
    for row in table.rows:
        start = 0
        for cell in physical_cells(row):
            stop = start + cell._tc.grid_span
            if start == 2 or stop == 2:
                cell.width = sum(widths[start:stop])
            start = stop


def fill_detail(row, values, role_map=None):
    row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
    pr = row._tr.get_or_add_trPr()
    if pr.find(qn("w:cantSplit")) is None:
        pr.append(OxmlElement("w:cantSplit"))
    for j, (cell, value) in enumerate(zip(physical_cells(row), values, strict=True)):
        set_cell(cell, value)
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        if not value:
            continue
        p = cell.paragraphs[0]
        fmt = p.paragraph_format
        fmt.space_before = fmt.space_after = Pt(0)
        fmt.line_spacing = Pt(11.5)
        role = role_map[j] if role_map and j < len(role_map) else None
        size = 10
        if role in ("name", "model") or (role is None and j in (1, 2)):
            is_name = role == "name" or (role is None and j == 1)
            if len(value) > (10 if is_name else 5):
                size = 8.5
            # Permit wrapping inside long product codes.
            wrap = OxmlElement("w:wordWrap")
            wrap.set(qn("w:val"), "0")
            p._p.get_or_add_pPr().append(wrap)
        elif role in ("qty", "price", "amount", "stock_qty", "stock_price", "stock_amount") or (role is None and j >= 4):
            size = 9 if len(value) < 6 else 8
        p.runs[0].font.size = Pt(size)
        p.runs[0].bold = False
        p.runs[0].font.name = "Times New Roman"
        p.runs[0]._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")


def format_date_cn(day):
    if not day:
        return "____ 年 __ 月 __ 日"
    return f"{day.year} 年 {day.month} 月 {day.day} 日"


def set_date(p, day):
    digits = [r for r in p.runs if re.fullmatch(r"\d+|_+", r.text.strip())]
    parts = (str(day.year), str(day.month), str(day.day)) if day else ("____", "__", "__")
    if len(digits) == 3 and "".join(p.text.split()).rstrip().endswith("日"):
        for run, value in zip(digits, parts):
            run.text = value
    else:
        replace(p, "日期：{} 年 {} 月 {} 日".format(*parts))


def set_project(p, project):
    if len(p.runs) > 1 and p.runs[0].text.strip() in ("项目名称：", "项目名称:", "课题名称：", "课题名称:"):
        p.runs[1].text = project or " " * 40
        p.runs[1].underline = True
        for run in p.runs[2:]:
            run.text = ""
    else:
        prefix = "课题名称：" if "".join(p.text.split()).startswith("课题名称") else "项目名称："
        replace(p, prefix + (project or "_______________________________"))


def read_form(template, school="江苏大学"):
    if template is None:
        if school != "江苏大学" or not DEFAULT_TEMPLATE.exists():
            return blank(school)
        template = DEFAULT_TEMPLATE.read_bytes()
    try:
        with ZipFile(BytesIO(template)) as z:
            if sum(f.file_size for f in z.infolist()) > 32_000_000:
                raise ValueError("模板文件解压后超过 32 MB，请压缩或精简后再上传")
            if any("vbaProject" in n or "embeddings/" in n for n in z.namelist()):
                raise ValueError("请使用无宏、无嵌入对象的普通 .docx 模板")
            for name in z.namelist():
                if name.endswith((".xml", ".rels")):
                    raw = z.read(name)
                    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
                        raise ValueError("模板 XML 包含不安全的外部实体声明，已拒绝读取")
    except BadZipFile as exc:
        raise ValueError("模板不是有效的 .docx 文件，请重新另存为 Word 文档") from exc
    return Document(BytesIO(template))


def _is_legacy_two_table(doc):
    """Detect whether the document strictly matches the legacy 2-table 10-column layout."""
    if len(doc.tables) != 2:
        return False
    for index, (table, label) in enumerate(zip(doc.tables, ["入库", "出库"])):
        rows = table.rows
        capacity = len(rows) - (4 if index == 0 else 3)
        if capacity < 1:
            return False
        header = "".join("".join(c.text.split()) for r in rows[:2] for c in r.cells)
        if (label not in header or "库存" not in header or "材料名称" not in header
                or "保管" not in "".join(c.text for c in rows[-1].cells)
                or (index == 0 and "合计" not in rows[-2].cells[0].text)
                or any(len(r._tr.tc_lst) != 10 for r in rows[2:2 + capacity])):
            return False
        prev = []
        for p in table._tbl.itersiblings(preceding=True):
            if p.tag == qn("w:tbl"):
                break
            if p.tag == qn("w:p"):
                prev.append(Paragraph(p, doc))
        has_proj = any("".join(p.text.split()).startswith("项目名称") for p in prev)
        has_date = any("".join(p.text.split()).startswith("日期") for p in prev)
        has_title = any((label + "单") in "".join(p.text.split()) for p in prev)
        if not (has_proj and has_date and has_title):
            return False
    return True


def _fill_legacy_two_table(doc, items, project, dates):
    """Exact legacy filling behavior for the 2-table 10-column template."""
    for index, (table, label) in enumerate(zip(doc.tables, ["入库", "出库"])):
        prev = []
        for p in table._tbl.itersiblings(preceding=True):
            if p.tag == qn("w:tbl"):
                break
            if p.tag == qn("w:p"):
                prev.append(Paragraph(p, doc))
        day = date.fromisoformat(dates[index]) if dates[index] else None
        for p in prev:
            key = "".join(p.text.split())
            if key.startswith("项目名称"):
                set_project(p, project)
            elif key.startswith("日期"):
                set_date(p, day)
        rows = table.rows
        capacity = len(rows) - (4 if index == 0 else 3)
        title = next((j for j, p in enumerate(prev) if label + "单" in "".join(p.text.split())), None)
        if title is None:
            raise ValueError(f"未找到“{label}单”标题段落")
        title_p = prev[title]
        for br in title_p._p.xpath('.//w:br[@w:type="page"]|.//w:lastRenderedPageBreak'):
            br.getparent().remove(br)
        title_p.paragraph_format.page_break_before = bool(index)
        balance_columns(table, items)
        for r in rows[:2]:
            pr = r._tr.get_or_add_trPr()
            if pr.find(qn("w:tblHeader")) is None:
                pr.append(OxmlElement("w:tblHeader"))
        count = len(items) or capacity
        details = rows[2:2 + capacity]
        footer = rows[2 + capacity]._tr
        for r in details[count:]:
            table._tbl.remove(r._tr)
        for _ in range(count - capacity):
            clone = deepcopy(details[-1]._tr)
            for p in clone.xpath(".//w:p"):
                for key in list(p.attrib):
                    if key.endswith(("}paraId", "}textId")):
                        del p.attrib[key]
            footer.addprevious(clone)
        for j, r in enumerate(table.rows[2:2 + count]):
            values = [""] * 10
            if items:
                line = items[j]
                values = [str(j + 1)] + line + (line[-3:] if index == 0 else ["0"] * 3)
                if count >= 15:
                    r.height = Mm(9 if count <= 16 else 8)
            fill_detail(r, values)
            if j == count - 1:
                for c in physical_cells(r):
                    c.paragraphs[0].paragraph_format.keep_with_next = True
        if index == 0:
            amount = sum(Decimal(line[-1]) for line in items)
            set_cell(table.rows[-2].cells[0], " 金额合计（大写）：" + (uppercase(amount) if items else ""))
            table.rows[-2].cells[0].paragraphs[0].paragraph_format.keep_with_next = True


def _clean_text(s):
    return "".join(str(s or "").split())


def _expand_row_texts(row):
    """Return grid-expanded cell texts for a Word table row (handling horizontal gridSpan)."""
    texts = []
    for tc in row._tr.tc_lst:
        cell = _Cell(tc, row.table)
        t = _clean_text(cell.text)
        span = tc.grid_span or 1
        texts.extend([t] * span)
    return texts


def _match_column_role(top_text, sub_text, assigned_roles):
    combined = (top_text + sub_text) if sub_text and sub_text != top_text else top_text
    is_stock_group = any(k in top_text for k in ("库存", "结余", "结存"))
    # First check explicit stock headers.
    for role in ("stock_qty", "stock_price", "stock_amount"):
        if role not in assigned_roles and any(k in combined for k in HEADER_KEYWORDS[role]):
            return role
    if is_stock_group:
        if any(k in sub_text for k in HEADER_KEYWORDS["qty"]) and "stock_qty" not in assigned_roles:
            return "stock_qty"
        if any(k in sub_text for k in HEADER_KEYWORDS["price"]) and "stock_price" not in assigned_roles:
            return "stock_price"
        if any(k in sub_text for k in HEADER_KEYWORDS["amount"]) and "stock_amount" not in assigned_roles:
            return "stock_amount"
    # Standard columns (if qty/price/amount already assigned once, a second occurrence maps to stock_*).
    for role in ("seq", "name", "model", "unit", "qty", "price", "amount"):
        if any(k in sub_text or k in combined for k in HEADER_KEYWORDS[role]):
            if role not in assigned_roles:
                return role
            if role in ("qty", "price", "amount") and ("stock_" + role) not in assigned_roles:
                return "stock_" + role
    return None


def _inspect_generic_table(table, table_idx):
    rows = table.rows
    if len(rows) < 2:
        raise ValueError(f"第 {table_idx + 1} 张表格行数不足，至少需要表头行和 1 行明细")
    r0 = _expand_row_texts(rows[0])
    r1 = _expand_row_texts(rows[1]) if len(rows) > 1 else []

    # Determine whether this is a 2-row header (e.g. merged group row + sub-header with 数量/单价/金额)
    has_two_row_header = False
    if len(rows) >= 3 and r1:
        r1_joined = "".join(r1)
        if any(k in r1_joined for k in ("数量", "单价", "金额", "材料名称", "规格")) and (
            len(rows[0]._tr.tc_lst) < len(r0)
            or any(k in "".join(r0) for k in ("入库", "出库", "库存", "领用", "验收"))
        ):
            has_two_row_header = True

    header_rows = 2 if has_two_row_header else 1
    top_texts = r0
    sub_texts = r1 if has_two_row_header else r0

    # Identify trailing footer rows (summary / signatures / merged trailing rows).
    # First find reference detail physical column count from the first row after headers.
    if header_rows >= len(rows):
        raise ValueError(f"第 {table_idx + 1} 张表格缺少可用于填写明细的空白数据行，请在表头与表尾之间保留至少 1 行")
    ref_ncols = len(rows[header_rows]._tr.tc_lst)
    footer_rows = 0
    for r in reversed(rows[header_rows:]):
        tcs = r._tr.tc_lst
        txt = _clean_text("".join(_Cell(tc, table).text for tc in tcs))
        if len(tcs) < ref_ncols or any(k in txt for k in FOOTER_KEYWORDS) or "{{" in txt:
            footer_rows += 1
        else:
            break

    detail_end = len(rows) - footer_rows
    details = rows[header_rows:detail_end]
    if not details:
        raise ValueError(f"第 {table_idx + 1} 张表格缺少可用于填写明细的空白数据行，请在表头与表尾之间保留至少 1 行")
    ncols = len(details[0]._tr.tc_lst)
    if not 6 <= ncols <= 10:
        raise ValueError(f"第 {table_idx + 1} 张表格列数为 {ncols} 列，通用模板支持 6 至 10 列明细")
    if any(len(r._tr.tc_lst) != ncols for r in details):
        raise ValueError(f"第 {table_idx + 1} 张表格明细行存在合并单元格（期望每行 {ncols} 列），请拆分明细行合并")

    # Map each physical column in the detail row to its grid position in the header rows.
    role_map = []
    assigned = set()
    grid_pos = 0
    for tc in details[0]._tr.tc_lst:
        span = tc.grid_span or 1
        t0 = top_texts[grid_pos] if grid_pos < len(top_texts) else ""
        t1 = sub_texts[grid_pos] if grid_pos < len(sub_texts) else ""
        role = _match_column_role(t0, t1, assigned)
        if role:
            assigned.add(role)
        role_map.append(role)
        grid_pos += span

    missing_required = []
    if "name" not in assigned:
        missing_required.append("“材料名称 / 品名”")
    if "amount" not in assigned:
        missing_required.append("“金额 / 总价”")
    if missing_required:
        raise ValueError(f"未在第 {table_idx + 1} 张表格表头找到{'或'.join(missing_required)}列，请检查表头名称")

    header_text = "".join(top_texts) + "".join(sub_texts)
    is_outgoing = "出库" in header_text or ("领用" in header_text and "入库" not in header_text)
    return dict(
        header_rows=header_rows,
        footer_rows=footer_rows,
        ncols=ncols,
        role_map=role_map,
        is_outgoing=is_outgoing,
    )


def _fill_generic_form(doc, items, project, dates, school):
    if not 1 <= len(doc.tables) <= 2:
        raise ValueError(f"模板包含 {len(doc.tables)} 张表格，仅支持 1 张单表（如入库/验收单）或 2 张双表（入库+出库）")

    amount = sum((Decimal(line[-1]) for line in items), Decimal("0.00"))
    amount_str = format(amount, ".2f") if items else ""
    amount_upper = uppercase(amount) if items else ""
    d_in = date.fromisoformat(dates[0]) if dates and dates[0] else None
    d_out = date.fromisoformat(dates[1]) if dates and len(dates) > 1 and dates[1] else d_in

    base_ctx = {
        "school": (school or "").strip(),
        "project": project,
        "date": format_date_cn(d_in),
        "dateIn": format_date_cn(d_in),
        "dateOut": format_date_cn(d_out),
        "total": amount_str,
        "totalUpper": amount_upper,
    }

    # Inspect all tables first before mutating anything so validation errors are clean.
    specs = [_inspect_generic_table(table, idx) for idx, table in enumerate(doc.tables)]

    for index, (table, spec) in enumerate(zip(doc.tables, specs)):
        is_out = spec["is_outgoing"] or (len(doc.tables) == 2 and index == 1)
        day = d_out if is_out else d_in
        ctx = {**base_ctx, "date": format_date_cn(day)}

        # Process paragraphs preceding this table.
        prev = []
        for p in table._tbl.itersiblings(preceding=True):
            if p.tag == qn("w:tbl"):
                break
            if p.tag == qn("w:p"):
                prev.append(Paragraph(p, doc))
        for p in prev:
            replaced = replace_placeholders_in_paragraph(p, ctx)
            if not replaced:
                key = _clean_text(p.text)
                if key.startswith(("项目名称", "课题名称")):
                    set_project(p, project)
                elif key.startswith(("日期", "入库日期", "出库日期", "验收日期", "填表日期")):
                    set_date(p, day)

        # Ensure table header repeats across page breaks.
        rows = table.rows
        header_rows = spec["header_rows"]
        footer_rows = spec["footer_rows"]
        role_map = spec["role_map"]
        ncols = spec["ncols"]
        for r in rows[:header_rows]:
            pr = r._tr.get_or_add_trPr()
            if pr.find(qn("w:tblHeader")) is None:
                pr.append(OxmlElement("w:tblHeader"))

        capacity = len(rows) - header_rows - footer_rows
        count = len(items) or capacity
        details = rows[header_rows:header_rows + capacity]
        if footer_rows > 0:
            anchor = rows[header_rows + capacity]._tr
            for r in details[count:]:
                table._tbl.remove(r._tr)
            for _ in range(count - capacity):
                clone = deepcopy(details[-1]._tr)
                for p in clone.xpath(".//w:p"):
                    for k in list(p.attrib):
                        if k.endswith(("}paraId", "}textId")):
                            del p.attrib[k]
                anchor.addprevious(clone)
        else:
            for r in details[count:]:
                table._tbl.remove(r._tr)
            for _ in range(count - capacity):
                clone = deepcopy(details[-1]._tr)
                for p in clone.xpath(".//w:p"):
                    for k in list(p.attrib):
                        if k.endswith(("}paraId", "}textId")):
                            del p.attrib[k]
                table._tbl.append(clone)

        for j, r in enumerate(table.rows[header_rows:header_rows + count]):
            values = [""] * ncols
            if items:
                line = items[j]  # [name, model, unit, qty, unit_price, amount]
                field_values = {
                    "seq": str(j + 1),
                    "name": line[0],
                    "model": line[1],
                    "unit": line[2],
                    "qty": line[3],
                    "price": line[4],
                    "amount": line[5],
                    "stock_qty": "0" if is_out else line[3],
                    "stock_price": "0" if is_out else line[4],
                    "stock_amount": "0" if is_out else line[5],
                }
                values = [field_values.get(role, "") for role in role_map]
                if count >= 15:
                    r.height = Mm(9 if count <= 16 else 8)
            fill_detail(r, values, role_map=role_map)
            if j == count - 1 and footer_rows > 0:
                for c in physical_cells(r):
                    c.paragraphs[0].paragraph_format.keep_with_next = True

        # Replace placeholders in header/footer rows, and auto-fill traditional total row if present without placeholder.
        for r in table.rows[:header_rows] + table.rows[header_rows + count:]:
            cells = physical_cells(r)
            for cell in cells:
                had_ph = False
                for p in cell.paragraphs:
                    if replace_placeholders_in_paragraph(p, ctx):
                        had_ph = True
                if not had_ph:
                    txt = _clean_text(cell.text)
                    if ("合计" in txt or "总计" in txt) and ("大写" in txt or len(cells) == 1):
                        if not is_out or len(doc.tables) == 1:
                            label_part = cell.text.split("：")[0].split(":")[0]
                            sep = "：" if "：" in cell.text else (":" if ":" in cell.text else "：")
                            set_cell(cell, label_part + sep + (amount_upper if items else ""))
                            cell.paragraphs[0].paragraph_format.keep_with_next = True

    # Also replace placeholders in any trailing paragraphs after the last table (e.g. footer notes).
    last_tbl = doc.tables[-1]._tbl
    for p in last_tbl.itersiblings(preceding=False):
        if p.tag == qn("w:p"):
            replace_placeholders_in_paragraph(Paragraph(p, doc), base_ctx)


def validate_template(template_bytes, school="通用高校"):
    """Validate that an uploaded DOCX template is safe and compatible with the form engine."""
    sample = [["测试材料", "M-1", "个", "2", "10.00", "20.00"]]
    fill_form(sample, "示例项目", ["2026-01-01", "2026-01-01"], template_bytes, school)
    return True


def generate(bills, project, dates, template=None, school="江苏大学", include_all=False):
    return fill_form(validate(bills, include_all=include_all), project, dates, template, school)


def fill_form(items, project, dates, template, school="江苏大学"):
    doc = read_form(template, school)
    project = (project or "").strip()
    if _is_legacy_two_table(doc):
        _fill_legacy_two_table(doc, items, project, dates)
    else:
        _fill_generic_form(doc, items, project, dates, school)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()
