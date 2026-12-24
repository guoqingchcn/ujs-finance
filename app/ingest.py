"""Read mixed reimbursement folders without booking supporting documents as invoices."""
import hashlib
from io import BytesIO

import pdfplumber

from invoices import finish_bill, is_pdf, parse, scan_image, scan_page, txt, lines

APPLICATION_NO_KEYWORDS = ('流程单号', '预约单号', '报销单号', '业务单号', '单据编号', '申请单号')
APPLICATION_TITLE_KEYWORDS = ('报销单', '报销申请', '预约报销', '网上报销', '报销汇总')
APPLICATION_META_KEYWORDS = ('申请时间', '申请日期', '填报日期', '制单日期', '报销金额', '发票汇总金额', '金额合计', '审批信息')


def is_application_cover(text):
    """Detect whether the first page of a multi-page PDF is a university reimbursement form."""
    if not text:
        return False
    has_no = any(k in text for k in APPLICATION_NO_KEYWORDS)
    has_title = any(k in text for k in APPLICATION_TITLE_KEYWORDS)
    has_meta = any(k in text for k in APPLICATION_META_KEYWORDS)
    return has_no and has_title and has_meta


def supporting(text):
    if '价税合计' in text or '电子客票号' in text:
        return ''
    if any(word in text for word in (
        '预约报销单', '日常报销单', '差旅报销单', '资产报销单', '费用报销单', '网上报销单',
        '审批信息', '本次预约', '发票类别开票日期', '费用项报销金额', '发票汇总金额', '报销审批单',
    )):
        return '报销单或审批附件'
    if is_application_cover(text):
        return '报销单或审批附件'
    if any(word in text for word in ('材料入库单', '材料出库单', '保管员签字', '资产编号', '领用人签字', '低值易耗品')):
        return '出入库或资产附件'
    if '发票号码' not in text and any(word in text for word in ('订单号', '交易单号', '付款方式', '支付成功', '交易时间', '收款收据')):
        return '付款或订单附件'
    if '运单号' in text and '开票总额' in text:
        return '运单明细'
    return ''


def pdf_sheet(data, page, index):
    boxes = [(c["text"], c["x0"], c["top"], c["width"], c["height"])
             for c in page.dedupe_chars().chars if c["text"].strip()]
    content = ''.join(map(txt, lines(boxes)))
    reason = supporting(content)
    if reason:
        return {'attachment': reason}
    if len(content) > 60 and '(cid:' not in content and '发票' not in content and '价税' not in content and '票价' not in content and '票据号码' not in content and not page.images:
        return {'attachment': '未发现发票表头，请核对'}
    meta = {}
    rows, total, alerts, no = parse(boxes, meta)
    if not rows:
        with scan_image(data, index, page) as image:
            found, amount, notes, number = scan_page(image, meta)
        rows, total, alerts, no = found, total or amount, notes, no or number
        alerts.insert(0, '扫描识别，请逐项核对')
    if not (rows or no or total) and not meta.get('qrRead'):
        return {'attachment': meta.get('attachment') or '未识别为发票，请核对'}
    return finish_bill(1, rows, [total] if total else [], alerts, {no} if no else set(), meta)


def document_pages(data, single, progress=None):
    """Keep the original file intact. Each page gets an independent identity and preview."""
    digest = hashlib.sha256(data).hexdigest()
    if not is_pdf(data):
        result = single(data)
        result['digest'] = digest
        return [result]
    with pdfplumber.open(BytesIO(data)) as doc:
        count = len(doc.pages)
        if count > 1:
            first = ''.join((doc.pages[0].extract_text() or '').split())
            if is_application_cover(first):
                return [dict(attachment='含报销申请单，请在“报销申请”导入，已跳过随附原票', digest=digest)]
        results = []
        for i, page in enumerate(doc.pages):
            if progress and count > 1:
                progress(i + 1, count)
            try:
                result = pdf_sheet(data, page, i)
            except Exception:
                result = {'attachment': '页面无法识别，请查看原件'}
            finally:
                page.close()
            result['digest'] = digest if count == 1 else digest + '-' + str(i + 1)
            if count > 1:
                result.update(sourcePage=i + 1, sourcePages=count)
                if 'attachment' not in result:
                    result['confirmed'] = False
                    result['warnings'].insert(0, '合并文件按页识别，请确认本页是一张完整发票，注意核对跨页明细')
            results.append(result)
        return results
