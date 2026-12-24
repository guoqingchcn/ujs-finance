"""Offline CPU invoice recognition. No OCR service or external model downloads."""
from datetime import datetime
from decimal import Decimal
from functools import lru_cache
import re
import unicodedata


@lru_cache(maxsize=1)
def engine():
    import onnxruntime
    onnxruntime.disable_telemetry_events()
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR(intra_op_num_threads=3, inter_op_num_threads=1)


def normalize(value):
    return ''.join(unicodedata.normalize("NFKC", value).split())


def qr_fields(text):
    """Only accept a structured digital VAT invoice. Never follow QR links."""
    fields = text.strip().split(',')
    if len(fields) < 6 or fields[0] != '01' or fields[1] not in ('31', '32') or fields[2]:
        return None
    no, total, day = fields[3:6]
    if not re.fullmatch(r'[0-9]{20}', no) or not re.fullmatch(r'-?[0-9]{1,10}\.[0-9]{2}', total):
        return None
    if not re.fullmatch(r'20[0-9]{6}', day):
        return None
    try:
        issued = datetime.strptime(day, '%Y%m%d').date().isoformat()
    except ValueError:
        return None
    return no, total, issued


def read_qr(image):
    import zxingcpp
    codes = zxingcpp.read_barcodes(image, formats=zxingcpp.BarcodeFormat.QRCode)
    return {fields for code in codes if (fields := qr_fields(code.text))}


def reconcile(codes, meta, no, total, alerts):
    if len(codes) > 1:
        alerts.append('图片中有多个发票二维码，请分开导入')
        return '', ''
    if not codes:
        return no, total
    qr_no, qr_total, day = next(iter(codes))
    meta['qrRead'] = True
    if no and no != qr_no:
        alerts.append('二维码与票面发票号码不一致，请对照原件填写票号')
        no = ''
    else:
        no = qr_no
    if total and Decimal(total) != Decimal(qr_total):
        alerts.append('二维码与票面价税合计不一致，请对照原件核实')
        meta['qrAmountConflict'] = True
    else:
        total = qr_total
    if meta.get('issueDate') and meta['issueDate'] != day:
        alerts.append('二维码与票面开票日期不一致，请核实日期')
        meta['issueDate'] = ''
    else:
        meta['issueDate'] = day
    return no, total


def separate_cells(image, boxes, reader):
    """Read both sides again when a single detector box spans two printed columns."""
    import numpy as np
    labels = {normalize(s): (x+w/2, y+h/2, h) for s,x,y,w,h in boxes
              if normalize(s) in ('项目名称','规格型号','单位','数量','单价','金额')}
    if not all(k in labels for k in ('规格型号','金额','项目名称')):
        return boxes
    name, model, net = (labels[k][0] for k in ('项目名称','规格型号','金额'))
    if not name < model < net:
        return boxes
    header = labels['规格型号'][1]
    unit = labels.get('单位', (model+(net-model)*109/470,))[0]
    qty = labels.get('数量', (model+(net-model)*231/470,))[0]
    price = labels.get('单价', (model+(net-model)*350/470,))[0]
    if not model < unit < qty < price < net:
        return boxes
    boundaries = [model-.30*(model-name),unit-.23*(unit-model),qty+.21*(price-qty)]
    end = min((y for s,x,y,w,h in boxes if y>header and
               re.match(r'^(合计|价税合计|合$|计$)',normalize(s))),default=image.height)
    # The detector pads adjacent text boxes. Keep the last character of a
    # separately detected item name on its side of the model boundary.
    edge = round(boundaries[0])
    for i,(s,x,y,w,h) in enumerate(boxes):
        if (header < y+h/2 < end and edge-h <= x < edge < x+w/2 < unit
                and any(a < name and edge-h <= a+c <= edge+h and
                        abs(b+d/2-y-h/2)<h*.55 for _,a,b,c,d in boxes)):
            boxes[i] = (s,edge,y,x+w-edge,h)
            continue
        if not (header < y+h/2 < end and x < name and edge < x+w <= edge+h):
            continue
        if any(edge-h*.25 <= a <= edge+h and a+c/2 < unit and
               abs(b+d/2-y-h/2)<h*.55 for _,a,b,c,d in boxes):
            boxes[i] = (s,x,y,edge-x,h)
    parts, crops = [], []
    for i,(s,x,y,w,h) in enumerate(boxes):
        if y+h/2 <= header+.52*labels['规格型号'][2] or y>=end:
            continue
        cuts = [round(c) for c in boundaries if x+h*.3 < c < x+w-h*.3]
        if not cuts:
            continue
        edges = [x,*cuts,x+w]
        for left,right in zip(edges,edges[1:]):
            crops.append(np.asarray(image.crop((left,y,right,y+h)))[:,:,::-1].copy())
        parts.append((i,edges))
    rec = iter(reader.text_rec(crops)[0]) if crops else iter(())
    changes = []
    for i,edges in parts:
        original,x,y,w,h = boxes[i]
        cells = [next(rec) for _ in edges[1:]]
        texts = [normalize(text) for text,score in cells]
        whole = normalize(original)
        if len(texts)==2 and ''.join(texts)!=whole:
            if cells[0][1]>.94 and texts[0] and whole.startswith(texts[0]):
                texts[1]=whole[len(texts[0]):]
            elif cells[1][1]>.94 and texts[1] and whole.endswith(texts[1]):
                texts[0]=whole[:-len(texts[1])]
        if not all(texts) or ''.join(texts)!=whole:
            continue
        changes.append((i,[(s,l,y,r-l,h) for s,l,r in zip(texts,edges,edges[1:])]))
    for i,cells in reversed(changes):
        boxes[i:i+1] = cells
    # Single digits often escape detection. Read the actual pixels twice, never
    # fill a missing quantity with a default or compute it from the grand total.
    right=round(boundaries[-1])
    for s,x,y,w,h in list(boxes):
        if not (header < y < end and abs(x+w/2-net)<(net-price)*.45 and
                re.fullmatch(r'\d+\.\d{2}',normalize(s))):
            continue
        nearby=[(t,a,c) for t,a,b,c,d in boxes if abs(b+d/2-y-h/2)<h*.55]
        if any(unit+(qty-unit)/2 < a+c/2 < right for t,a,c in nearby):
            continue
        prices=[normalize(t) for t,a,c in nearby if right<a+c/2<price+.32*(net-price)]
        if len(prices)!=1 or not re.fullmatch(r'\d{1,10}(?:\.\d{1,16})?',prices[0]):
            continue
        samples=[np.asarray(image.crop((right-round(scale*h),y-1,right,y+h+1)))[:,:,::-1].copy()
                 for scale in (1.45,2.1)]
        first,second=reader.text_rec(samples)[0]
        if (first[0]==second[0] and min(first[1],second[1])>.9 and
                re.fullmatch(r'[1-9]\d{0,3}',first[0]) and
                abs(Decimal(first[0])*Decimal(prices[0])-Decimal(normalize(s)))<=Decimal('.005')):
            boxes.append((first[0],right-h,y,h,h))
    return boxes


def recognize(image):
    reader = engine()
    if max(image.size)>1800:
        image = image.copy()
        image.thumbnail((1800,1800))
    results,_ = reader(image,use_cls=False)
    boxes = []
    for corners,text,score in results or []:
        xs,ys = zip(*corners)
        x,y = max(0,round(min(xs))),max(0,round(min(ys)))
        w,h = round(max(xs))-x,round(max(ys))-y
        if normalize(text).startswith("金额税率"):
            middle=round(w*.39)
            boxes.append(("金额",x,y,middle,h))
            boxes.append((normalize(text)[2:],x+middle,y,w-middle,h))
        elif w>0 and h>0 and text.strip():
            boxes.append((text,x,y,w,h))
    return separate_cells(image,boxes,reader)
