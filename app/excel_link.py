"""Link the local invoice ledger to .xlsx/.xlsm workbooks without executing VBA,
and export filtered local ledgers to generic .xlsx / UTF-8 BOM CSV files.
"""
from collections import Counter, defaultdict
import csv
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
import hashlib
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import posixpath
import re
import subprocess
from tempfile import NamedTemporaryFile
import threading
from zipfile import ZipFile, ZIP_DEFLATED, BadZipFile

from lxml import etree as ET
import ledger

LOCK = threading.Lock()
MAIN = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
RID = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
PKG = '{http://schemas.openxmlformats.org/package/2006/relationships}'
BOOK = 'xl/workbook.xml'
RELS = 'xl/_rels/workbook.xml.rels'
TYPES = '[Content_Types].xml'
TITLE = '发票跟踪'
LEGACY_SHEET = '课题组账目明细'
COLUMNS = ['发票号码', '收票状态', '报销状态', '开票日期', '价税合计（元）', '销售方', '发票项目', '流程单号', '关联支出']
TAG = re.compile(r'【票号([0-9]{8,20})｜[^】]*】')
NUMBER = re.compile(r'(?:发票号码?|票号)\s*[:：]?\s*([0-9]{8,20})(?!\d)')
SIGN = '本机发票跟踪-v1-'

LEGACY_MAPPING = {
    'sheet': LEGACY_SHEET,
    'headerRow': 5,
    'legacy': True,
    'cols': {
        'date': 'A',
        'amount': 'C',
        'note': 'E',
        'reimbursable': 'F',
        'category': 'G',
        'person': 'H',
        'fund': 'K',
        'project': 'L',
        'batch': 'M',
        'status': 'N',
    },
}

HEADER_HINTS = {
    'date': ('日期', '支出日期', '发生日期', '报销日期', '时间'),
    'amount': ('支出', '支出金额', '报销金额', '价税合计', '金额', '费用金额', '付款金额', '含税金额'),
    'note': ('备注', '说明', '票号备注', '摘要', '用途', '明细'),
    'reimbursable': ('是否报销', '可否报销', '能否报销'),
    'category': ('类别', '费用分类', '分类', '名目', '科目', '费用类别'),
    'person': ('人员', '经办人', '报销人', '垫付人', '采购人', '姓名'),
    'fund': ('经费号', '经费编号', '项目编号', '经费卡号', '经费代码'),
    'project': ('项目名称', '课题名称', '项目', '课题'),
    'status': ('发票状态', '收票状态', '状态'),
}

LEDGER_EXPORT_COLUMNS = [
    ('发票号码', 24),
    ('开票日期', 14),
    ('销售方名称', 30),
    ('销售方税号', 22),
    ('价税合计（元）', 15),
    ('费用分类', 18),
    ('报销状态', 12),
    ('流程单号', 22),
    ('课题名称', 24),
    ('经费编号', 16),
    ('归档路径', 36),
    ('备注', 28),
]


def col_to_num(col):
    n = 0
    for ch in col.upper():
        n = n * 26 + (ord(ch) - 64)
    return n


def num_to_col(n):
    out = ''
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


def cell_col(ref):
    return ref.rstrip('0123456789')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def signature(rows):
    return SIGN + digest(json.dumps(rows, ensure_ascii=False).encode())


def xml(root):
    return ET.tostring(root, encoding='UTF-8', xml_declaration=True, standalone=True)


def money(fen):
    return format(Decimal(fen) / 100, '.2f')


def cell_text(c, strings):
    if c is None:
        return ''
    v = c.findtext(MAIN + 'v', '')
    if c.get('t') == 's':
        return strings[int(v)]
    if c.get('t') == 'inlineStr':
        return ''.join(c.itertext())
    return v


def set_text(c, value):
    if len(value) > 32767:
        raise ValueError('单元格内容过长，请缩短备注。')
    for child in list(c):
        c.remove(child)
    c.set('t', 'inlineStr')
    t = ET.SubElement(ET.SubElement(c, MAIN + 'is'), MAIN + 't')
    t.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
    t.text = value


def _build_simple_xlsx(sheet_name, headers, widths, data_rows, numeric_cols=()):
    """Create a clean standalone .xlsx workbook without external dependencies."""
    s = ET.Element(MAIN + 'worksheet', nsmap={None: MAIN[1:-1]})
    view = ET.SubElement(ET.SubElement(s, MAIN + 'sheetViews'), MAIN + 'sheetView', workbookViewId='0')
    ET.SubElement(view, MAIN + 'pane', ySplit='1', topLeftCell='A2', activePane='bottomLeft', state='frozen')
    cols = ET.SubElement(s, MAIN + 'cols')
    for i, width in enumerate(widths, 1):
        ET.SubElement(cols, MAIN + 'col', min=str(i), max=str(i), width=str(width), customWidth='1')
    sheet_data = ET.SubElement(s, MAIN + 'sheetData')
    all_rows = [headers] + list(data_rows)
    for r_idx, values in enumerate(all_rows, 1):
        row = ET.SubElement(sheet_data, MAIN + 'row', r=str(r_idx), ht='22', customHeight='1')
        for c_idx, value in enumerate(values, 1):
            if value == '' or value is None:
                continue
            ref = num_to_col(c_idx) + str(r_idx)
            c = ET.SubElement(row, MAIN + 'c', r=ref)
            if r_idx > 1 and (c_idx - 1) in numeric_cols:
                ET.SubElement(c, MAIN + 'v').text = str(value)
            else:
                set_text(c, str(value))
    last_col = num_to_col(len(headers))
    ET.SubElement(s, MAIN + 'autoFilter', ref=f'A1:{last_col}{max(len(all_rows), 2)}')

    buf = BytesIO()
    with ZipFile(buf, 'w', compression=ZIP_DEFLATED) as z:
        z.writestr(
            TYPES,
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '</Types>',
        )
        z.writestr(
            '_rels/.rels',
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{PKG[1:-1]}">'
            f'<Relationship Id="rId1" Type="{RID[1:-1]}/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>',
        )
        z.writestr(
            BOOK,
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<workbook xmlns="{MAIN[1:-1]}" xmlns:r="{RID[1:-1]}">'
            f'<sheets><sheet name="{sheet_name}" sheetId="1" r:id="rId1"/></sheets>'
            '</workbook>',
        )
        z.writestr(
            RELS,
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{PKG[1:-1]}">'
            f'<Relationship Id="rId1" Type="{RID[1:-1]}/worksheet" Target="worksheets/sheet1.xml"/>'
            '</Relationships>',
        )
        z.writestr('xl/worksheets/sheet1.xml', xml(s))
    return buf.getvalue()


def blank_workbook_bytes():
    """Generate a ready-to-use blank generic reimbursement workbook (.xlsx)."""
    headers = ['日期', '人员', '类别', '金额', '备注', '项目', '经费号', '是否报销', '发票状态']
    widths = [14, 12, 14, 14, 34, 22, 16, 12, 16]
    return _build_simple_xlsx('报销明细', headers, widths, [], numeric_cols=(3,))


def _record_kinds(r):
    work = r.get('work') or {}
    kinds_map = work.get('kinds') or {}
    items = r.get('items') or []
    kinds = []
    for it in items:
        k = kinds_map.get(it.get('slot')) or it.get('rememberedKind') or it.get('suggested') or '普通材料'
        if k not in kinds:
            kinds.append(k)
    return kinds


def _filter_ledger_rows(records, query='', kind='', state='', month=''):
    q = str(query or '').strip().upper()
    kd = str(kind or '').strip()
    st = str(state or '').strip()
    m = str(month or '').strip()
    out = []
    for r in records:
        work = r.get('work') or {}
        if kd:
            if kd == '待补原票':
                if not r.get('claimOnly'):
                    continue
            elif kd not in _record_kinds(r):
                continue
        r_state = work.get('state') or ledger.STATES[0]
        if st and r_state != st:
            continue
        if m and not str(r.get('issueDate') or '').startswith(m):
            continue
        if q:
            hay = ' '.join([
                str(r.get('invoiceNo') or ''),
                str(r.get('sellerId') or ''),
                str(r.get('sellerName') or ''),
                *[str(v or '') for v in work.values() if not isinstance(v, (dict, list))],
            ]).upper()
            if q not in hay:
                continue
        out.append(r)
    return out


def _format_ledger_export_rows(records):
    rows = []
    for r in records:
        work = r.get('work') or {}
        kinds = _record_kinds(r)
        note_parts = [work.get('note') or '', work.get('reason') or '']
        note = ' / '.join(p for p in note_parts if p)
        arch = ('发票/' + r['archivePath']) if r.get('archivePath') else ''
        rows.append([
            r.get('invoiceNo') or '',
            r.get('issueDate') or '',
            r.get('sellerName') or '',
            r.get('sellerId') or '',
            money(r.get('fen') or 0),
            '、'.join(kinds) if kinds else ('待补原票' if r.get('claimOnly') else ''),
            work.get('state') or ledger.STATES[0],
            work.get('claim') or '',
            work.get('project') or '',
            work.get('fund') or '',
            arch,
            note,
        ])
    return rows


def export_ledger(db, query='', kind='', state='', month='', fmt='xlsx'):
    """Export filtered local ledger records to .xlsx or UTF-8 BOM CSV bytes."""
    records = ledger.history(db)['records']
    filtered = _filter_ledger_rows(records, query=query, kind=kind, state=state, month=month)
    rows = _format_ledger_export_rows(filtered)
    headers = [c[0] for c in LEDGER_EXPORT_COLUMNS]
    widths = [c[1] for c in LEDGER_EXPORT_COLUMNS]
    if fmt == 'csv':
        buf = StringIO()
        writer = csv.writer(buf, lineterminator='\r\n')
        writer.writerow(headers)
        for row in rows:
            writer.writerow(row)
        return ('\ufeff' + buf.getvalue()).encode('utf-8')
    if fmt == 'xlsx':
        return _build_simple_xlsx('发票台账', headers, widths, rows, numeric_cols=(4,))
    raise ValueError('仅支持导出 xlsx 或 csv 格式')


def tracking(rows):
    s = ET.Element(MAIN + 'worksheet', nsmap={None: MAIN[1:-1]})
    view = ET.SubElement(ET.SubElement(s, MAIN + 'sheetViews'), MAIN + 'sheetView', workbookViewId='0')
    ET.SubElement(view, MAIN + 'pane', ySplit='1', topLeftCell='A2', activePane='bottom' + 'Left', state='frozen')
    cols = ET.SubElement(s, MAIN + 'cols')
    for i, width in enumerate([26, 14, 14, 16, 19, 38, 42, 25, 24, 1], 1):
        col = ET.SubElement(cols, MAIN + 'col', min=str(i), max=str(i), width=str(width), customWidth='1')
        if i == 10:
            col.set('hidden', '1')
    data = ET.SubElement(s, MAIN + 'sheetData')
    for i, values in enumerate([COLUMNS + [signature(rows)]] + rows, 1):
        row = ET.SubElement(data, MAIN + 'row', r=str(i), ht='23', customHeight='1')
        for k, value in enumerate(values):
            if not value:
                continue
            c = ET.SubElement(row, MAIN + 'c', r=chr(65 + k) + str(i))
            if i > 1 and k == 4:
                ET.SubElement(c, MAIN + 'v').text = value
            else:
                set_text(c, value)
    ET.SubElement(s, MAIN + 'autoFilter', ref='A1:I' + str(max(len(rows) + 1, 2)))
    return xml(s)


def read_tracking(sheet, strings):
    rows = []
    stamp = ''
    for row in sheet.findall(MAIN + 'sheetData/' + MAIN + 'row'):
        values = [''] * 10
        for c in row.findall(MAIN + 'c'):
            col = cell_col(c.get('r'))
            if c.find(MAIN + 'f') is not None or len(col) != 1 or col > 'J':
                raise ValueError('跟踪页含额外内容，请先备份并将此页改名，再重新同步。')
            values[ord(col) - 65] = cell_text(c, strings)
        if row.get('r') == '1':
            if values[:9] == COLUMNS:
                stamp = values[9]
        elif any(values):
            if values[9]:
                raise ValueError('跟踪页已被修改，请先核对。')
            if values[4]:
                values[4] = format(Decimal(values[4]), '.2f')
            rows.append(values[:9])
    if stamp != signature(sorted(rows, key=lambda r: r[0])):
        raise ValueError('已有同名工作表或跟踪页被手动修改。请将原页改名保留，再同步。')
    return sorted(rows, key=lambda r: r[0])


def expense_date(value):
    if value.isdigit() and 0 < int(value) < 100000:
        return str(date(1899, 12, 30) + timedelta(days=int(value)))
    return value


def _read_xml(z, part):
    node = ET.fromstring(z.read(part), parser=ET.XMLParser(resolve_entities=False, no_network=True))
    if node.getroottree().docinfo.doctype:
        raise ValueError('清单结构异常。')
    return node


def _load_shared_strings(z):
    if 'xl/sharedStrings.xml' not in z.namelist():
        return [], set()
    items = _read_xml(z, 'xl/sharedStrings.xml').findall(MAIN + 'si')
    rich = {i for i, s in enumerate(items) if s.find(MAIN + 'r') is not None}
    strings = [''.join(t.text or '' for t in s.iter(MAIN + 't')) for s in items]
    return strings, rich


def _row_cells(row):
    return {cell_col(c.get('r')): c for c in row.findall(MAIN + 'c')}


def _is_legacy_sheet(sheet, strings):
    data = sheet.find(MAIN + 'sheetData')
    if data is None:
        return False
    head = data.find(MAIN + "row[@r='5']")
    if head is None:
        return False
    f = _row_cells(head)
    return [cell_text(f.get(k), strings) for k in 'ACEFM'] == ['日期', '支出', '备注', '是否报销', '报销批次']


def _detect_sheet_headers(sheet, strings):
    """Scan the first 15 rows to locate the best header row and suggest column roles."""
    data = sheet.find(MAIN + 'sheetData')
    best = None
    if data is None:
        return dict(headerRow=1, headers={}, suggested={})
    for row in data.findall(MAIN + 'row'):
        idx = int(row.get('r'))
        if idx > 15:
            break
        cells = _row_cells(row)
        headers = {}
        for col, c in cells.items():
            txt = ''.join(cell_text(c, strings).split())
            if txt:
                headers[col] = txt
        if not headers:
            continue
        suggested = {}
        score = 0
        # Exact match first, then substring match.
        for role, hints in HEADER_HINTS.items():
            for col, txt in headers.items():
                if col in suggested.values():
                    continue
                if txt in hints:
                    suggested[role] = col
                    score += 3
                    break
        for role, hints in HEADER_HINTS.items():
            if role in suggested:
                continue
            for col, txt in headers.items():
                if col in suggested.values():
                    continue
                if any(h in txt for h in hints):
                    suggested[role] = col
                    score += 1
                    break
        if best is None or score > best[0]:
            best = (score, idx, headers, suggested)
    if best is None:
        return dict(headerRow=1, headers={}, suggested={})
    _, header_row, headers, suggested = best
    if 'status' not in suggested and headers:
        max_col = max(col_to_num(c) for c in headers)
        suggested['status'] = num_to_col(max_col + 1)
    return dict(headerRow=header_row, headers=headers, suggested=suggested)


def inspect_workbook(raw):
    """Inspect a workbook's sheets and suggest column mappings."""
    with ZipFile(BytesIO(raw)) as z:
        book = _read_xml(z, BOOK)
        rels = _read_xml(z, RELS)
        sheets_el = book.find(MAIN + 'sheets')
        targets = {r.get('Id'): posixpath.normpath(posixpath.join('xl', r.get('Target'))).lstrip('/')
                   for r in rels if r.get('Type', '').endswith('/worksheet')}
        strings, _ = _load_shared_strings(z)
        sheets = []
        legacy_detected = False
        for s in sheets_el:
            name = s.get('name')
            if name == TITLE:
                continue
            part = targets.get(s.get(RID + 'id'))
            if not part or part not in z.namelist():
                continue
            node = _read_xml(z, part)
            if name == LEGACY_SHEET and _is_legacy_sheet(node, strings):
                legacy_detected = True
                sheets.append(dict(
                    name=name,
                    legacy=True,
                    headerRow=5,
                    headers={'A': '日期', 'C': '支出', 'E': '备注', 'F': '是否报销', 'G': '类别', 'H': '人员', 'K': '项目编号', 'L': '项目名称', 'M': '报销批次', 'N': '发票状态'},
                    suggested=dict(LEGACY_MAPPING['cols']),
                ))
            else:
                info = _detect_sheet_headers(node, strings)
                sheets.append(dict(name=name, legacy=False, **info))
        return dict(legacy=legacy_detected, sheets=sheets)


def clean_mapping(raw_mapping):
    if not isinstance(raw_mapping, dict):
        raise ValueError('列映射格式错误。')
    sheet_name = str(raw_mapping.get('sheet') or '').strip()
    if not sheet_name or sheet_name == TITLE:
        raise ValueError('请选择有效的明细工作表。')
    try:
        header_row = int(raw_mapping.get('headerRow', 1))
    except (TypeError, ValueError) as exc:
        raise ValueError('表头行号需为正整数。') from exc
    if not 1 <= header_row <= 50:
        raise ValueError('表头行号需在 1 至 50 之间。')
    cols = raw_mapping.get('cols') or {}
    if not isinstance(cols, dict):
        raise ValueError('列映射格式错误。')
    cleaned = {}
    for key in ('date', 'amount', 'note', 'reimbursable', 'category', 'person', 'fund', 'project', 'status'):
        val = str(cols.get(key) or '').strip().upper()
        if val:
            if not re.fullmatch(r'[A-Z]{1,3}', val):
                raise ValueError(f'列标无效：{val}')
            cleaned[key] = val
    if not cleaned.get('amount') or not cleaned.get('note'):
        raise ValueError('请至少指定“支出/金额”列和“备注”列。')
    if cleaned['amount'] == cleaned['note']:
        raise ValueError('“金额”列与“备注”列不能为同一列。')
    if cleaned.get('status') and cleaned['status'] in (cleaned['amount'], cleaned['note']):
        raise ValueError('“发票状态”列不能与金额或备注列重叠。')
    return dict(sheet=sheet_name, headerRow=header_row, legacy=bool(raw_mapping.get('legacy')), cols=cleaned)


def expenses(sheet, strings, rich, mapping=None):
    data = sheet.find(MAIN + 'sheetData')
    if sheet.find(MAIN + 'sheetProtection') is not None:
        raise ValueError('账目明细处于保护状态。')
    is_legacy = mapping is None or mapping.get('legacy')
    if is_legacy:
        head = data.find(MAIN + "row[@r='5']")
        if head is None or [cell_text(_row_cells(head).get(k), strings) for k in 'ACEFM'] != ['日期', '支出', '备注', '是否报销', '报销批次']:
            raise ValueError('请使用含“课题组账目明细”的原版清单，检查第 5 行表头。')
        header_row = 5
        cols = LEGACY_MAPPING['cols']
    else:
        header_row = mapping['headerRow']
        cols = mapping['cols']

    amt_col = cols['amount']
    note_col = cols['note']
    date_col = cols.get('date', '')
    reimb_col = cols.get('reimbursable', '')
    cat_col = cols.get('category', '')
    person_col = cols.get('person', '')
    fund_col = cols.get('fund', '')
    proj_col = cols.get('project', '')

    for row in data.findall(MAIN + 'row'):
        idx = int(row.get('r'))
        if idx <= header_row:
            continue
        cells = _row_cells(row)

        def get(k):
            return cell_text(cells.get(k), strings) if k else ''

        note = get(note_col)
        amt_text = get(amt_col)
        if not amt_text and not TAG.search(note):
            continue
        try:
            amount = Decimal(amt_text.replace(',', '').replace('￥', '').replace('¥', '').strip()) * 100
            fen = int(amount) if amount == int(amount) else 0
        except (ValueError, InvalidOperation, OverflowError):
            fen = 0
        numbers = NUMBER.findall(note)
        if re.fullmatch('[0-9]{8,20}', note.strip()):
            numbers.append(note.strip())
        c = cells.get(note_col)
        editable = c is None or (
            c.find(MAIN + 'f') is None
            and (not note or c.get('t', 's') in ('s', 'inlineStr'))
            and c.find('.//' + MAIN + 'r') is None
            and not (c.get('t') == 's' and int(c.findtext(MAIN + 'v')) in rich)
        )
        reason = ''
        if not editable or cells.get(amt_col) is None or cells[amt_col].find(MAIN + 'f') is not None:
            reason = '公式或特殊格式，请手动核对'
        elif len(set(numbers)) > 1 or len(TAG.findall(note)) > 1:
            reason = '备注包含多个票号'
        elif (reimb_col and get(reimb_col).strip() == '否') or fen <= 0:
            reason = '不可报销或金额无效'
        elif '【票号' in note and not TAG.search(note):
            reason = '备注中的关联标记不完整'
        yield dict(
            index=idx, day=expense_date(get(date_col)), person=get(person_col), category=get(cat_col),
            fund=get(fund_col), project=get(proj_col), numbers=numbers,
            note=TAG.sub('', note).strip(), fen=fen, no=numbers[0] if numbers else '',
            reason=reason, tagged=bool(TAG.search(note)), row=row, cell=c, original=note,
        )


def receipt(r):
    if r.get('claimOnly'):
        return '待补原票'
    if r.get('credit') or r['fen'] < 0 or r['work'].get('state') == '已红冲':
        return '红冲核对'
    if not r['issueDate'] or not r['fen']:
        return '待核对'
    return '已收票'


PAUSE = '【暂不自动配对】'
UNRECEIVED = '发票未收入'
DECLARED = '发票已申报'


def auto_pairs(lines, bills):
    """Require a unique match in both directions, including already paired rows."""
    def norm(v):
        return ''.join(str(v or '').upper().split())

    by_amount = defaultdict(list)
    for no, r in bills.items():
        if receipt(r) == '已收票':
            by_amount[r['fen']].append(no)
    proposals = {}
    amount_count = Counter(line['fen'] for line in lines if not line['reason'])
    for line in lines:
        if line['reason'] and not line['no']:
            continue
        candidates = by_amount[line['fen']]
        note = norm(line['note'].replace(PAUSE, ''))
        project, fund = norm(line['project']), norm(line['fund'])
        evidence = []
        project_matches = []
        eligible = []
        for no in candidates:
            r = bills[no]
            w = r['work']
            f, p = norm(w.get('fund')), norm(w.get('project'))
            if (f and fund and f != fund) or (p and project and p != project):
                continue
            eligible.append(no)
            terms = [r.get('sellerName')] + [i.get('name') for i in r.get('items', [])]
            if (f and f == fund) or (p and p == project):
                project_matches.append(no)
            if any(len(norm(t)) >= 2 and norm(t) in note for t in terms):
                evidence.append(no)
        if line['no']:
            proposals[line['index']] = [line['no']]
        elif evidence or project_matches:
            common = set(evidence).intersection(project_matches)
            proposals[line['index']] = sorted(common or set(evidence + project_matches))
        elif len(candidates) == 1 and eligible and amount_count[line['fen']] == 1:
            proposals[line['index']] = eligible
    uses = Counter(no for options in proposals.values() for no in options)
    return {i: options[0] for i, options in proposals.items()
            if len(options) == 1 and uses[options[0]] == 1}


def match(sheet, strings, records, selection, rich, mapping=None):
    bills = {r['invoiceNo']: r for r in records}
    lines = list(expenses(sheet, strings, rich, mapping=mapping))
    counts = Counter(n for line in lines for n in set(line.pop('numbers')))
    pairs = auto_pairs(lines, bills)
    manual = set(selection.values())
    reserved = set(counts)
    links = {}
    changed = False
    pending = dict(selection)
    note_col = (mapping['cols']['note'] if mapping else 'E')
    note_col_num = col_to_num(note_col)

    for line in lines:
        idx = line['index']
        no = line['no']
        choice = pending.pop(str(idx), None)
        remove = choice == '' and line['tagged']
        line['status'] = UNRECEIVED
        if not no and choice is None and PAUSE not in line['note']:
            candidate = pairs.get(idx)
            if candidate and candidate not in reserved and candidate not in manual:
                choice = candidate
        if choice is not None and not remove:
            if no or choice in reserved or choice not in bills or line['reason']:
                raise ValueError('此支出或发票已有对应记录，请重新检查。')
            line['no'] = no = choice
            reserved.add(no)
        r = bills.get(no)
        if not line['reason'] and no:
            if counts[no] > 1:
                line['reason'] = '同一票号出现在多笔支出'
            elif not r:
                line['reason'] = '台账暂无此票'
            elif r['fen'] != line['fen']:
                line['reason'] = '票号相同，金额不符'
            elif receipt(r) in ('待核对', '红冲核对'):
                line['reason'] = receipt(r)
        if choice is not None and not remove and (line['reason'] or receipt(r) != '已收票'):
            raise ValueError('发票状态或金额不符，请重新核对。')
        base = TAG.sub('', line['original'])
        if remove:
            if line['reason'] in ('公式或特殊格式，请手动核对', '备注包含多个票号') or NUMBER.search(base) or base.strip() == no:
                raise ValueError('请在 Excel 原备注中核对并删除票号。')
            value = base + PAUSE
        elif no and not line['reason']:
            base = base.replace(PAUSE, '')
            if receipt(r) == '已收票':
                line['status'] = DECLARED
            state = r['work'].get('state', '待整理')
            value = base + '【票号' + no + '｜' + receipt(r) + '·' + state + '】'
            links[no] = '明细第 ' + str(idx) + ' 行'
        elif line['tagged'] and line['reason'] not in ('公式或特殊格式，请手动核对', '备注包含多个票号'):
            value = base + '【票号' + no + '｜待核对】'
        else:
            continue
        if value != line['original']:
            changed = True
            cell = line['cell']
            if cell is None:
                row = line['row']
                cell = ET.Element(MAIN + 'c', r=note_col + str(idx))
                pos = sum(col_to_num(cell_col(c.get('r', ''))) < note_col_num for c in row if c.get('r'))
                row.insert(pos, cell)
            set_text(cell, value)
    if pending:
        raise ValueError('支出行已变化，请刷新。')
    options = defaultdict(list)
    for no, r in bills.items():
        if no not in reserved and receipt(r) == '已收票':
            options[r['fen']].append(no)
    for line in lines:
        for key in ('row', 'cell', 'original'):
            del line[key]
        line['choices'] = [] if line['no'] or line['reason'] else options[line['fen']]
    rows = []
    for no, r in sorted(bills.items()):
        w = r['work']
        items = '、'.join(i.get('name', '') for i in r.get('items', []))
        rows.append([no, receipt(r), w.get('state', '待整理'), r['issueDate'], money(r['fen']),
                     r.get('sellerName', ''), items, w.get('claim', ''), links.get(no, '待核对' if no in reserved else '未关联')])
    return lines, rows, changed


METADATA = 'xl/metadata.xml'
DYNAMIC = b'''<metadata xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
 xmlns:xda="http://schemas.microsoft.com/office/spreadsheetml/2017/dynamicarray">
<metadataTypes count="1"><metadataType name="XLDAPR" minSupportedVersion="120000"
 copy="1" pasteAll="1" pasteValues="1" merge="1" splitFirst="1" rowColShift="1"
 clearFormats="1" clearComments="1" assign="1" coerce="1" cellMeta="1"/></metadataTypes>
<futureMetadata name="XLDAPR" count="1"><bk><extLst>
<ext uri="{bdbb8cdc-fa1e-496e-a857-3c3f30c029c3}"><xda:dynamicArrayProperties fDynamic="1" fCollapsed="0"/></ext>
</extLst></bk></futureMetadata>
<cellMetadata count="1"><bk><rc t="1" v="0"/></bk></cellMetadata></metadata>'''


def _resolve_status_col(sheet, mapping):
    if not mapping or mapping.get('legacy'):
        return 'N'
    if mapping['cols'].get('status'):
        return mapping['cols']['status']
    data = sheet.find(MAIN + 'sheetData')
    max_num = max(col_to_num(v) for v in mapping['cols'].values())
    head = data.find(MAIN + f"row[@r='{mapping['headerRow']}']")
    if head is not None:
        for c in head.findall(MAIN + 'c'):
            if c.get('r'):
                max_num = max(max_num, col_to_num(cell_col(c.get('r'))))
    return num_to_col(max_num + 1)


def status_column(sheet, strings, lines, mapping=None):
    data = sheet.find(MAIN + 'sheetData')
    rows = {int(r.get('r')): r for r in data.findall(MAIN + 'row')}
    is_legacy = not mapping or mapping.get('legacy')
    header_row = 5 if is_legacy else mapping['headerRow']
    start_row = header_row + 1
    amt_col = 'C' if is_legacy else mapping['cols']['amount']
    note_col = 'E' if is_legacy else mapping['cols']['note']
    status_col = _resolve_status_col(sheet, mapping)
    status_col_num = col_to_num(status_col)
    prev_col = num_to_col(max(1, status_col_num - 1))
    style_data_col = 'F' if is_legacy else amt_col

    def cell(i):
        return rows[i].find(MAIN + f"c[@r='{status_col}{i}']") if i in rows else None

    header = cell(header_row)
    first = cell(start_row)
    existing = cell_text(header, strings)
    formula = first.findtext(MAIN + 'f', '') if first is not None else ''
    owned = existing == '发票状态' and DECLARED in formula and UNRECEIVED in formula
    header_only_empty = existing == '发票状态' and all(
        cell(i) is None or (cell(i).find(MAIN + 'f') is None and cell_text(cell(i), strings) in ('', DECLARED, UNRECEIVED))
        for i in rows if i >= start_row
    )
    last = max(start_row + 1, max(rows) if rows else start_row + 1)
    if last > 100000:
        raise ValueError('明细行数异常，请先检查清单末行。')
    for i in rows:
        if i < header_row:
            continue
        c = cell(i)
        if c is None:
            continue
        if (owned or header_only_empty) and (i in (header_row, start_row) or (
                c.find(MAIN + 'f') is None and cell_text(c, strings) in ('', DECLARED, UNRECEIVED))):
            continue
        if len(c):
            raise ValueError(f'明细 {status_col} 列已有其他内容，请先移到空列或调整“发票状态”列映射并保留备份。')
    changed = False

    def ensure(i, style_col):
        nonlocal changed
        if i not in rows:
            row = ET.Element(MAIN + 'row', r=str(i))
            data.insert(sum(k < i for k in rows), row)
            rows[i] = row
        row = rows[i]
        c = cell(i)
        if c is None:
            changed = True
            c = ET.Element(MAIN + 'c', r=status_col + str(i))
            pos = sum(col_to_num(cell_col(k.get('r', ''))) < status_col_num for k in row if k.get('r'))
            row.insert(pos, c)
            row.attrib.pop('spans', None)
            style = row.find(MAIN + f"c[@r='{style_col}{i}']")
            if style is not None and style.get('s'):
                c.set('s', style.get('s'))
        return c

    if not owned:
        if existing != '发票状态':
            set_text(ensure(header_row, prev_col), '发票状态')
            changed = True
        cols = sheet.find(MAIN + 'cols')
        if cols is None:
            cols = ET.Element(MAIN + 'cols')
            sheet.insert(sheet.index(data), cols)
        for col in list(cols):
            lo, hi = int(col.get('min')), int(col.get('max'))
            if lo <= status_col_num <= hi:
                pos = cols.index(col)
                cols.remove(col)
                for a, b in [(lo, status_col_num - 1), (status_col_num + 1, hi)]:
                    if a <= b:
                        cols.insert(pos, ET.Element(MAIN + 'col', dict(col.attrib, min=str(a), max=str(b))))
                        pos += 1
        cols.insert(sum(int(c.get('min')) < status_col_num for c in cols),
                    ET.Element(MAIN + 'col', min=str(status_col_num), max=str(status_col_num), width='18', customWidth='1'))
        dim = sheet.find(MAIN + 'dimension')
        if dim is not None and is_legacy and re.fullmatch(r'A1:[A-M]\d+', dim.get('ref', '')):
            dim.set('ref', 'A1:N' + str(last))
        af = sheet.find(MAIN + 'autoFilter')
        if af is not None and is_legacy and re.fullmatch(r'A5:M\d+', af.get('ref', '')):
            af.set('ref', af.get('ref').replace(':M', ':N'))

    status = {line['index']: line['status'] for line in lines if line['fen'] > 0}
    anchor = ensure(start_row, style_data_col)
    f = anchor.find(MAIN + 'f')
    target_ref = f'{status_col}{start_row}:{status_col}{last}'
    if f is None or f.get('ref') != target_ref:
        changed = True
        if f is None:
            f = ET.Element(MAIN + 'f')
            anchor.insert(0, f)
        f.set('t', 'array')
        f.set('ref', target_ref)
        anchor.set('cm', '1')
        f.text = (
            f'IF(IFERROR(({amt_col}{start_row}:{amt_col}{last}>0)*ISNUMBER({amt_col}{start_row}:{amt_col}{last}),0),'
            f'IF(ISNUMBER(SEARCH("【票号*｜已收票·*】",{note_col}{start_row}:{note_col}{last})),"{DECLARED}","{UNRECEIVED}"),"")'
        )
    for i in sorted(rows):
        if i < start_row:
            continue
        c = ensure(i, style_data_col)
        value = status.get(i, '')
        if c.get('t') != 'str' or cell_text(c, strings) != value:
            changed = True
            c.set('t', 'str')
            for node in list(c):
                if node.tag != MAIN + 'f':
                    c.remove(node)
            ET.SubElement(c, MAIN + 'v').text = value
    return changed


def transform(raw, records, selection=None, mapping=None):
    with ZipFile(BytesIO(raw)) as z:
        if sum(x.file_size for x in z.infolist()) > 100 * 1024**2 or len(set(z.namelist())) != len(z.namelist()):
            raise ValueError('清单过大或结构异常。')
        if any(p.startswith('_xmlsignatures/') for p in z.namelist()):
            raise ValueError('清单带数字签名，无法安全改写。')
        book = _read_xml(z, BOOK)
        rels = _read_xml(z, RELS)
        sheets = book.find(MAIN + 'sheets')
        if book.find(MAIN + 'workbookProtection') is not None:
            raise ValueError('清单工作簿已保护。')
        targets = {r.get('Id'): posixpath.normpath(posixpath.join('xl', r.get('Target'))).lstrip('/')
                   for r in rels if r.get('Type', '').endswith('/worksheet')}
        paths = {s.get('name'): targets.get(s.get(RID + 'id')) for s in sheets}

        if mapping:
            active_mapping = clean_mapping(mapping)
            detail = paths.get(active_mapping['sheet'])
            if not detail:
                raise ValueError(f'找不到工作表“{active_mapping["sheet"]}”，请重新检查列映射。')
        else:
            detail = paths.get(LEGACY_SHEET)
            if not detail:
                raise ValueError('找不到“课题组账目明细”，请选择明细工作表并配置列映射。')
            active_mapping = None

        strings, rich = _load_shared_strings(z)
        sheet = _read_xml(z, detail)
        lines, rows, changed = match(sheet, strings, records, selection or {}, rich, mapping=active_mapping)
        changed = status_column(sheet, strings, lines, mapping=active_mapping) or changed
        removed = 0
        parts = {}
        if changed:
            parts[detail] = xml(sheet)
        if TITLE in paths:
            part = paths[TITLE]
            old = _read_xml(z, part)
            if old.find(MAIN + 'sheetProtection') is not None or old.find(MAIN + 'drawing') is not None:
                raise ValueError('跟踪页有保护或图形，请先改名保留。')
            before = read_tracking(old, strings)
            removed = len({r[0] for r in before} - {r[0] for r in rows})
            if before != rows:
                parts[part] = tracking(rows)
        else:
            i = max(int(s.get('sheetId')) for s in sheets) + 1
            while 'xl/worksheets/sheet%d.xml' % i in z.namelist():
                i += 1
            rid = 'rId' + str(1 + max([int(n[3:]) for n in (r.get('Id') for r in rels) if re.fullmatch('rId[0-9]+', n)] + [0]))
            part = 'xl/worksheets/sheet%d.xml' % i
            ET.SubElement(sheets, MAIN + 'sheet', name=TITLE, sheetId=str(i)).set(RID + 'id', rid)
            ET.SubElement(rels, PKG + 'Relationship', Id=rid, Type=RID[1:-1] + '/worksheet', Target=part[3:])
            types = _read_xml(z, TYPES)
            ET.SubElement(types, types.tag.replace('}Types', '}Override'), PartName='/' + part,
                          ContentType='application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml')
            parts.update({BOOK: xml(book), RELS: xml(rels), TYPES: xml(types), part: tracking(rows)})
        if METADATA not in z.namelist():
            if any(r.get('Type', '').endswith('/sheetMetadata') for r in rels):
                raise ValueError('清单的动态数组元数据异常，请先核对。')
            types = ET.fromstring(parts[TYPES]) if TYPES in parts else _read_xml(z, TYPES)
            rid = 'rId' + str(1 + max([int(n[3:]) for n in (r.get('Id') for r in rels)
                                 if re.fullmatch('rId[0-9]+', n)] + [0]))
            ET.SubElement(rels, PKG + 'Relationship', Id=rid, Type=RID[1:-1] + '/sheetMetadata', Target='metadata.xml')
            ET.SubElement(types, types.tag.replace('}Types', '}Override'), PartName='/' + METADATA,
                          ContentType='application/vnd.openxmlformats-officedocument.spreadsheetml.sheetMetadata+xml')
            parts.update({METADATA: DYNAMIC, RELS: xml(rels), TYPES: xml(types)})
        else:
            meta = _read_xml(z, METADATA)
            typ = meta.find('./{*}metadataTypes/{*}metadataType')
            rc = meta.find('./{*}cellMetadata/{*}bk/{*}rc')
            if typ is None or typ.get('name') != 'XLDAPR' or rc is None or rc.get('t') != '1':
                raise ValueError('清单已有其他类型的单元格元数据，未覆盖原件。')
        info = dict(
            lines=lines, count=len(rows), received=sum(r[1] == '已收票' for r in rows),
            linked=sum(r[8].startswith('明细') for r in rows), removed=removed, changed=bool(parts),
            mapping=active_mapping or LEGACY_MAPPING,
        )
        if not parts:
            return raw, info
        out = BytesIO()
        with ZipFile(out, 'w', compression=ZIP_DEFLATED) as dest:
            for name in z.namelist():
                if name not in parts:
                    dest.writestr(name, z.read(name))
            for name, content in parts.items():
                dest.writestr(name, content)
        return out.getvalue(), info


def available(path):
    if path.suffix.lower() not in ('.xlsx', '.xlsm') or path.name.startswith('~$') or not path.is_file() or path.is_symlink():
        raise ValueError('找不到有效的 .xlsx 或 .xlsm 文件，请重新选择。')
    if path.with_name('~$' + path.name).exists():
        raise ValueError('Excel 正在使用清单，请保存并关闭后点“立即同步”。')
    if path.stat().st_size > 25 * 1024**2:
        raise ValueError('清单超过 25 MB，请检查。')


def replace(path, base, raw, updated):
    backup = base / 'excel-backups'
    backup.mkdir(exist_ok=True)
    name = datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '-' + path.name
    with (backup / name).open('xb') as f:
        f.write(raw)
    temp = NamedTemporaryFile(dir=path.parent, prefix='~xl-', suffix='.tmp', delete=False)
    try:
        with temp:
            temp.write(updated)
            temp.flush()
            os.fsync(temp.fileno())
        available(path)
        if path.read_bytes() != raw:
            raise ValueError('Excel 清单刚被改动，已停止写入。请重新核对。')
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def choose():
    # Native picker only. Never accept a filesystem path from HTTP.
    script = r"""
Add-Type -AssemblyName System.Windows.Forms
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$box=New-Object System.Windows.Forms.OpenFileDialog
$box.Filter='Excel (*.xlsx;*.xlsm)|*.xlsx;*.xlsm'
if($box.ShowDialog() -eq 'OK'){[Console]::Write($box.FileName)}
"""
    exe = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    result = subprocess.run([str(exe), '-NoProfile', '-STA', '-Command', script], check=True,
                            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    return result.stdout.decode('utf-8-sig').strip()


def choose_save_blank():
    script = r"""
Add-Type -AssemblyName System.Windows.Forms
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$box=New-Object System.Windows.Forms.SaveFileDialog
$box.Filter='Excel (*.xlsx)|*.xlsx'
$box.FileName='通用课题组报销清单.xlsx'
if($box.ShowDialog() -eq 'OK'){[Console]::Write($box.FileName)}
"""
    exe = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    result = subprocess.run([str(exe), '-NoProfile', '-STA', '-Command', script], check=True,
                            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    return result.stdout.decode('utf-8-sig').strip()


def run(db, request):
    config = Path(db).parent / 'excel-link.json'
    legacy_config = Path(db).parent / '清单关联.json'
    action = request.get('action', 'preview')
    picked = ''
    if action == 'pick':
        picked = choose()
        if not picked:
            return dict(cancelled=True)
    elif action == 'create_blank':
        picked = choose_save_blank()
        if not picked:
            return dict(cancelled=True)
        target = Path(picked)
        if target.suffix.lower() != '.xlsx':
            target = target.with_suffix('.xlsx')
        target.write_bytes(blank_workbook_bytes())
        picked = str(target)
    with LOCK:
        if not config.is_file() and legacy_config.is_file():
            settings = json.loads(legacy_config.read_text('utf-8-sig'))
        else:
            settings = json.loads(config.read_text('utf-8-sig')) if config.is_file() else {}

        def save(data):
            tmp = config.with_suffix('.tmp')
            tmp.write_text(json.dumps(data, ensure_ascii=False), 'utf-8')
            tmp.replace(config)

        if action == 'off':
            save({})
            return dict(enabled=False)
        if action == 'pick':
            settings = dict(path=picked, enabled=False)
        elif action == 'create_blank':
            settings = dict(
                path=picked,
                enabled=False,
                mapping={
                    'sheet': '报销明细',
                    'headerRow': 1,
                    'legacy': False,
                    'cols': {
                        'date': 'A', 'person': 'B', 'category': 'C', 'amount': 'D',
                        'note': 'E', 'project': 'F', 'fund': 'G', 'reimbursable': 'H', 'status': 'I',
                    },
                },
            )
            save(settings)
        elif action == 'configure':
            if not settings.get('path'):
                raise ValueError('请先选择 Excel 清单文件。')
            settings['mapping'] = clean_mapping(request.get('mapping'))
            save(settings)

        enabled = settings.get('enabled', False)
        if not settings.get('path') or (action == 'auto' and not enabled):
            return dict(enabled=False)
        path = Path(settings['path'])
        available(path)
        raw = path.read_bytes()
        inspected = inspect_workbook(raw)
        mapping = settings.get('mapping')

        # Auto-select legacy mode if workbook contains the original sheet and no custom mapping was saved.
        if mapping is None and not inspected['legacy']:
            if action == 'pick':
                save(settings)
            if action == 'auto':
                return dict(enabled=False, needsMapping=True, path=str(path))
            return dict(
                enabled=False,
                needsMapping=True,
                path=str(path),
                sheets=inspected['sheets'],
                lines=[],
                count=0,
                received=0,
                linked=0,
                changed=False,
            )

        records = ledger.history(db)['records']
        version = digest(raw + json.dumps(records, sort_keys=True).encode() + json.dumps(mapping or {}, sort_keys=True).encode())
        if action in ('enable', 'match') and version != request.get('version'):
            raise ValueError('清单或台账已变化，请刷新后重新核对。')
        if enabled and action in ('auto', 'sync', 'match') and settings.get('tracked'):
            with ZipFile(BytesIO(raw)) as z:
                if TITLE.encode() not in z.read(BOOK) and settings.get('last') != digest(raw):
                    raise ValueError('原跟踪页已丢失或文件被替换，请断开后重新选择清单。')
        selection = request.get('selection') if action == 'match' else None
        updated, info = transform(raw, records, selection, mapping=mapping)
        if action == 'enable' and info.get('removed'):
            raise ValueError('原跟踪页有本机台账以外的票号。请先在 Excel 将旧页改名保留，再刷新启用。')
        if action == 'pick':
            save(settings)
        if action == 'enable' or (enabled and action in ('auto', 'sync', 'match')):
            if updated != raw:
                # Reopen the new workbook before touching the original.
                verified, details = transform(updated, records, mapping=mapping)
                if verified != updated:
                    raise ValueError('清单写入校验失败，原文件未改动。')
                replace(path, config.parent, raw, updated)
                info = details
                info['written'] = True
            enabled = True
            saved_state = dict(path=str(path), enabled=True, tracked=True, last=digest(updated))
            if mapping:
                saved_state['mapping'] = mapping
            if not settings.get('tracked') or settings.get('last') != digest(updated) or settings.get('mapping') != mapping:
                save(saved_state)
            version = digest(updated + json.dumps(records, sort_keys=True).encode() + json.dumps(mapping or {}, sort_keys=True).encode())
        if action == 'auto':
            info.pop('lines')
        return dict(info, enabled=enabled, path=str(path), version=version, sheets=inspected['sheets'])
