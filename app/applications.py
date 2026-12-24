"""Read printed reimbursement application PDFs via pluggable adapters.

Built-in adapters:
1. Jiangsu University (UJS) financial system table format (highest priority, 100% legacy compatible).
2. Generic university reimbursement application format (table header aliases + gridless line fallback).
"""
from datetime import date
from io import BytesIO
import re
import pdfplumber
from invoices import number


# Field label aliases for generic university reimbursement forms (Tiancai, Fuyi, Shenzhou Haotian, Yonyou, etc.)
CLAIM_LABELS = ('流程单号', '预约单号', '报销单号', '业务单号', '单据编号', '申请单号')
DATE_LABELS = ('申请时间', '申请日期', '填报日期', '制单日期', '报销日期', '预约日期')
FUND_LABELS = ('项目编号', '经费编号', '经费卡号', '项目代码', '经费代码', '经费号')
PROJECT_LABELS = ('项目名称', '课题名称', '经费名称')
HANDLER_LABELS = ('报销人', '经办人', '填报人', '申请人')
OWNER_LABELS = ('项目负责人', '经费负责人', '负责人')
SUMMARY_LABELS = ('发票汇总金额', '报销总金额', '报销金额', '金额合计', '合计金额', '实报金额', '总金额', '报销合计')

COL_ALIASES = {
    'invoiceNo': ('发票号码', '票号', '发票号', '电子发票号'),
    'issueDate': ('开票日期', '开票日', '发票日期'),
    'amount': ('发票金额', '价税合计', '含税金额', '报销金额', '票面金额', '金额'),
    'ticket': ('发票类别', '发票类型', '票据类型', '票种'),
}


def _compact(value):
    return ''.join(str(value or '').split())


def _norm_label(value):
    return _compact(value).rstrip(':：')


def _parse_date(raw):
    text = _compact(raw)
    if not text:
        return ''
    m = re.search(r'(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})日?', text)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
    m = re.fullmatch(r'(\d{4})(\d{2})(\d{2})', text[:8])
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
    return date.fromisoformat(text[:10]).isoformat()


def _parse_fen(raw):
    text = _compact(raw).replace('￥', '').replace('¥', '').replace(',', '').replace('元', '')
    if not text:
        raise ValueError('金额为空')
    return int(number(text) * 100)


class _AdapterMiss(Exception):
    """Raised when an adapter recognizes that the PDF does not match its specific template."""


def parse_ujs_application(pages_data):
    """High-priority built-in adapter for Jiangsu University reimbursement forms."""
    fields, rows, summaries = {}, [], []
    cols = None
    for page in pages_data:
        text = page['compact']
        if fields and '流程单号' in text and '申请时间' in text:
            raise ValueError('检测到多份申请单，请分开导入。')
        for table in page['tables']:
            for raw in table:
                cells = [_compact(v) for v in raw]
                pairs = [s for s in cells if s]
                if not pairs:
                    continue
                if pairs[0] in ('流程单号', '报销人工号', '项目编号', '附件明细'):
                    for k, v in zip(pairs[::2], pairs[1::2]):
                        if k in ('流程单号', '申请时间', '项目编号', '项目名称', '项目负责人', '报销人', '附件明细'):
                            fields[k] = v
                if '发票号码' in cells and '发票金额' in cells:
                    cols = {k: cells.index(k) for k in ('发票号码', '开票日期', '发票金额', '发票类别') if k in cells}
                    continue
                if cols and pairs[0].isdigit() and len(cells) > max(cols.values()):
                    item = {k: cells[i] for k, i in cols.items()}
                    if not re.fullmatch(r'\d{8,20}', item['发票号码']):
                        raise ValueError('申请单中有无法核对的票号，请核对原表。')
                    rows.append(dict(
                        invoiceNo=item['发票号码'],
                        issueDate=date.fromisoformat(item['开票日期']).isoformat(),
                        fen=int(number(item['发票金额'].replace(',', '')) * 100),
                        ticket='电子发票' if '电子' in item.get('发票类别', '') else '',
                    ))
                if '发票汇总金额' in pairs[0]:
                    cols = None
        summaries.extend(re.findall(r'(?:报销金额|发票汇总金额)[:：][￥¥]?([\d,]+\.\d{2})', text))
        if not fields:
            raise _AdapterMiss()
        if '发票汇总金额' in text:
            break
    if not fields.get('流程单号'):
        raise _AdapterMiss()
    expected = re.search(r'发票(\d+)张', fields.get('附件明细', ''))
    if not expected:
        if not fields.get('附件明细'):
            raise _AdapterMiss()
        raise ValueError('发票明细缺失、票数不符或存在重复票号，请检查原申请单。')
    if int(expected[1]) != len(rows) or not rows or len({r['invoiceNo'] for r in rows}) != len(rows):
        raise ValueError('发票明细缺失、票数不符或存在重复票号，请检查原申请单。')
    total = sum(r['fen'] for r in rows)
    if not summaries or any(int(number(x.replace(',', '')) * 100) != total for x in summaries):
        raise ValueError('申请单报销金额与发票合计不一致，请核对原件后逐票登记。')
    return dict(
        claim=fields['流程单号'],
        submitted=fields.get('申请时间', '')[:10],
        handler=fields.get('报销人', ''),
        owner=fields.get('项目负责人', ''),
        project=fields.get('项目名称', ''),
        fund=fields.get('项目编号', ''),
        rows=rows,
        total=total,
        adapter='ujs',
    )


def _match_field_label(cell_text):
    norm = _norm_label(cell_text)
    for field, aliases in (
        ('claim', CLAIM_LABELS),
        ('submitted', DATE_LABELS),
        ('fund', FUND_LABELS),
        ('project', PROJECT_LABELS),
        ('owner', OWNER_LABELS),
        ('handler', HANDLER_LABELS),
    ):
        if norm in aliases:
            return field
    return ''


def _match_col_header(cells):
    mapping = {}
    for idx, cell in enumerate(cells):
        norm = _norm_label(cell)
        if not norm:
            continue
        for key, aliases in COL_ALIASES.items():
            if key not in mapping and any(norm == a or a in norm for a in aliases):
                mapping[key] = idx
    if 'invoiceNo' in mapping and 'amount' in mapping:
        return mapping
    return None


def _extract_kv_from_text(lines, fields):
    """Extract header fields from plain text lines when grid lines are absent."""
    claim_pat = '|'.join(CLAIM_LABELS)
    date_pat = '|'.join(DATE_LABELS)
    fund_pat = '|'.join(FUND_LABELS)
    project_pat = '|'.join(PROJECT_LABELS)
    owner_pat = '|'.join(OWNER_LABELS)
    handler_pat = '|'.join(HANDLER_LABELS)
    all_labels = '|'.join(CLAIM_LABELS + DATE_LABELS + FUND_LABELS + PROJECT_LABELS + OWNER_LABELS + HANDLER_LABELS + ('报销人工号', '工号', '部门', '学院', '附件', '附件明细', '联系电话', '手机', '报销金额', '金额合计'))

    for line in lines:
        if not fields.get('claim'):
            m = re.search(rf'(?:{claim_pat})\s*[:：]\s*([A-Za-z0-9_-]{{4,40}})', line)
            if m:
                fields['claim'] = m.group(1).strip()
        if not fields.get('submitted'):
            m = re.search(rf'(?:{date_pat})\s*[:：]\s*(\d{{4}}[-/.年]\d{{1,2}}[-/.月]\d{{1,2}}日?)', line)
            if m:
                try:
                    fields['submitted'] = _parse_date(m.group(1))
                except ValueError:
                    pass
        if not fields.get('fund'):
            m = re.search(rf'(?:{fund_pat})\s*[:：]\s*([A-Za-z0-9_-]{{2,40}})', line)
            if m:
                fields['fund'] = m.group(1).strip()
        if not fields.get('project'):
            m = re.search(rf'(?:{project_pat})\s*[:：]\s*(.+?)(?=\s+(?:{all_labels})\s*[:：]|$)', line)
            if m and m.group(1).strip():
                fields['project'] = m.group(1).strip()[:120]
        if not fields.get('owner'):
            m = re.search(rf'(?:{owner_pat})\s*[:：]\s*([^\s:：]+)', line)
            if m:
                fields['owner'] = m.group(1).strip()[:40]
        if not fields.get('handler'):
            m = re.search(rf'(?:{handler_pat})\s*[:：]\s*([^\s:：]+)', line)
            if m:
                fields['handler'] = m.group(1).strip()[:40]


def _extract_rows_from_lines(lines):
    """Fallback invoice row extraction for borderless/gridless application PDFs."""
    rows = []
    seen = set()
    date_re = re.compile(r'(\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?)')
    no_re = re.compile(r'(?<!\d)(\d{8,20})(?!\d)')
    amt_re = re.compile(r'[￥¥]?(\d{1,3}(?:,\d{3})*\.\d{2}|\d+\.\d{2})(?!\d)')
    for line in lines:
        compact = _compact(line)
        if any(lbl in compact for lbl in SUMMARY_LABELS):
            continue
        if any(lbl in compact for lbl in CLAIM_LABELS + FUND_LABELS):
            # Avoid picking a claim/fund number as an invoice number on header lines.
            continue
        dm = date_re.search(line)
        if not dm:
            continue
        try:
            iso_day = _parse_date(dm.group(1))
        except ValueError:
            continue
        # Remove the date substring before searching for invoice numbers and amounts.
        rest = line[:dm.start()] + ' ' + line[dm.end():]
        nos = [n for n in no_re.findall(rest) if not re.fullmatch(r'20\d{6}', n)]
        amts = amt_re.findall(rest)
        if not nos or not amts:
            continue
        inv_no = nos[0]
        if inv_no in seen:
            raise ValueError('申请单中存在重复票号，请检查原申请单。')
        seen.add(inv_no)
        fen = _parse_fen(amts[-1])
        if fen <= 0:
            continue
        rows.append(dict(
            invoiceNo=inv_no,
            issueDate=iso_day,
            fen=fen,
            ticket='电子发票' if '电子' in line else '',
        ))
    return rows


def parse_generic_application(pages_data):
    """Generic university reimbursement application parser with alias mapping and gridless fallback."""
    fields = {}
    rows = []
    summaries = []
    expected_count = None
    cols = None
    summary_re = re.compile(r'(?:' + '|'.join(SUMMARY_LABELS) + r')\s*[:：]?\s*[￥¥]?\s*([\d,]+\.\d{2})')
    claim_in_page_re = re.compile(r'(?:' + '|'.join(CLAIM_LABELS) + r')\s*[:：]?\s*([A-Za-z0-9_-]{4,40})')

    for page_idx, page in enumerate(pages_data):
        compact = page['compact']
        lines = [ln.strip() for ln in (page['raw_text'] or '').splitlines() if ln.strip()]
        # Detect multiple applications in one PDF.
        if fields.get('claim') and page_idx > 0:
            m_claim = claim_in_page_re.search(page['raw_text'] or '')
            has_date_label = any(lbl in compact for lbl in DATE_LABELS)
            if m_claim and has_date_label:
                if m_claim.group(1) != fields['claim'] or any(lbl in compact for lbl in CLAIM_LABELS):
                    raise ValueError('检测到多份申请单，请分开导入。')

        # 1. Extract metadata and rows from tables when present.
        for table in page['tables']:
            for raw in table:
                cells = [_compact(v) for v in raw]
                non_empty = [s for s in cells if s]
                if not non_empty:
                    continue
                if any(lbl in non_empty[0] for lbl in SUMMARY_LABELS):
                    cols = None
                    # Check if the summary amount sits in another cell of this row.
                    for val in non_empty[1:]:
                        if re.fullmatch(r'[￥¥]?[\d,]+\.\d{2}元?', val):
                            summaries.append(val)
                    continue
                # Extract key/value pairs from table cells.
                for idx, cell in enumerate(cells):
                    key = _match_field_label(cell)
                    if key and idx + 1 < len(cells) and cells[idx + 1] and not fields.get(key):
                        val = cells[idx + 1]
                        if not _match_field_label(val):
                            if key == 'submitted':
                                try:
                                    fields[key] = _parse_date(val)
                                except ValueError:
                                    pass
                            else:
                                fields[key] = val
                # Check for invoice detail table header.
                matched = _match_col_header(cells)
                if matched:
                    cols = matched
                    continue
                if cols and len(cells) > max(cols.values()):
                    inv_no = cells[cols['invoiceNo']]
                    amt_raw = cells[cols['amount']]
                    if not inv_no and not amt_raw:
                        continue
                    if not re.fullmatch(r'\d{8,20}', inv_no):
                        # Skip non-data footer/subtotal rows inside the table.
                        if any(w in ''.join(non_empty) for w in ('合计', '小计', '总计', '备注', '签字', '审批')):
                            cols = None
                            continue
                        if re.search(r'\d{6,}', inv_no):
                            raise ValueError('申请单中有无法核对的票号，请核对原表。')
                        continue
                    day_raw = cells[cols['issueDate']] if 'issueDate' in cols else ''
                    try:
                        iso_day = _parse_date(day_raw) if day_raw else ''
                        fen = _parse_fen(amt_raw)
                    except ValueError as exc:
                        raise ValueError('申请单中有无法核对的日期或金额，请核对原表。') from exc
                    if not iso_day or fen <= 0:
                        raise ValueError('申请单中缺少有效的开票日期或金额，请核对原表。')
                    ticket_raw = cells[cols['ticket']] if 'ticket' in cols else ''
                    rows.append(dict(
                        invoiceNo=inv_no,
                        issueDate=iso_day,
                        fen=fen,
                        ticket='电子发票' if '电子' in ticket_raw else '',
                    ))

        # 2. Supplement header fields from plain text (handles gridless or hybrid layouts).
        _extract_kv_from_text(lines, fields)

        # 3. Extract declared totals and optional invoice count.
        summaries.extend(summary_re.findall(page['raw_text'] or ''))
        if expected_count is None:
            m_cnt = re.search(r'(?:发票|共|电子发票)\s*(\d+)\s*张', compact)
            if m_cnt:
                expected_count = int(m_cnt.group(1))

        # 4. If no rows came from tables on this page, try borderless line extraction.
        if not rows:
            line_rows = _extract_rows_from_lines(lines)
            if line_rows:
                rows.extend(line_rows)

        if any(lbl in compact for lbl in ('发票汇总金额', '报销总金额', '金额合计', '合计金额', '报销合计')) and rows:
            break

    if not fields.get('claim'):
        raise ValueError('未找到报销单号或流程单号，请确认是系统导出的文字版 PDF，或在“报销申请”使用“手动新建申请单”批量登记。')
    if not rows:
        raise ValueError('未识别到发票明细行，可能是扫描件或特殊版式，请在“报销申请”点击“手动新建申请单”批量登记。')
    if len({r['invoiceNo'] for r in rows}) != len(rows):
        raise ValueError('申请单中存在重复票号，请检查原申请单。')
    if expected_count is not None and expected_count != len(rows):
        raise ValueError(f'申请单标注发票 {expected_count} 张，实际识别 {len(rows)} 张，请核对原单或改用手动新建申请单。')
    total = sum(r['fen'] for r in rows)
    summary_fens = []
    for s in summaries:
        try:
            summary_fens.append(_parse_fen(s))
        except ValueError:
            pass
    if not summary_fens:
        raise ValueError('未在申请单中找到可核对的汇总金额，请核对原件后改用手动新建申请单。')
    if not any(f == total for f in summary_fens):
        raise ValueError('申请单汇总金额与发票明细合计不一致，请核对原件后改用手动新建申请单。')
    return dict(
        claim=fields['claim'],
        submitted=fields.get('submitted', ''),
        handler=fields.get('handler', ''),
        owner=fields.get('owner', ''),
        project=fields.get('project', ''),
        fund=fields.get('fund', ''),
        rows=rows,
        total=total,
        adapter='generic',
    )


ADAPTERS = (parse_ujs_application, parse_generic_application)


def read_application(data):
    pages_data = []
    with pdfplumber.open(BytesIO(data)) as doc:
        for page in doc.pages:
            raw_text = page.extract_text() or ''
            pages_data.append(dict(
                raw_text=raw_text,
                compact=_compact(raw_text),
                tables=page.extract_tables() or [],
            ))
    last_error = None
    for adapter in ADAPTERS:
        try:
            return adapter(pages_data)
        except _AdapterMiss:
            continue
        except ValueError as exc:
            last_error = exc
            # For UJS adapter, only fall through on structural miss; concrete errors like duplicate claims stop immediately.
            raise
    raise last_error or ValueError('未找到流程单号，请选择系统下载的报销申请单 PDF，或使用“手动新建申请单”批量登记。')
