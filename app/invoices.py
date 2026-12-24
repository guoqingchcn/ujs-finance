"""Local PDF/image extraction and offline OCR. Exported amounts are tax-inclusive."""
import io
import re
import unicodedata
from decimal import Decimal, ROUND_HALF_UP
from datetime import date
from statistics import median

import pdfplumber
import pypdfium2 as pdfium
from PIL import Image, ImageOps
from offline_ocr import recognize as ocr, read_qr, reconcile

D = Decimal
CENT = D("0.01")
EMPTY = dict(name="", model="", unit="", qty="", amount="")

# Prefer specific material types. Leave unfamiliar products intact for review.
MATERIAL_NAMES = (
    "尼龙扎带", "护目镜", "串口转换器", "空气开关", "插座转换器", "限位开关",
    "接线端子", "热缩管", "热电偶", "玻璃调料罐", "电路连接装置", "金属端子",
    "收纳盒", "收纳箱", "继电器", "断路器", "接线器", "压线钳", "绝缘胶带",
    "双面胶带", "防护眼镜", "丁腈手套", "乳胶手套", "离心管", "移液枪头",
    "固态硬盘", "移动硬盘", "无线网卡", "读卡器", "硬盘盒", "数据线", "六角螺母",
)


def material_name(original):
    clean = re.sub(r"^(?:【(?:优惠价|特价|促销|限时优惠)】\s*)+", "", original.strip())
    if len(clean) <= 6:
        return clean or original
    if "插簧插片" in clean:
        return "插簧插片"
    if "接线端子" in clean and "套装" in clean:
        return "接线端子套装"
    return next((name for name in MATERIAL_NAMES if name in clean), clean)


def is_delivery(name):
    return re.sub(r"\s+", "", name) in {"配送服务费", "配送费"}


# Classify individual items so a service on a mixed invoice never becomes stock.
EXPENSES = (
    ("维修服务", r"维修|修理费|检修费|维保服务"),
    ("差旅交通", r"客运服务|旅客运输|车票|机票|出租汽车|网约车|租车费|车辆租赁|交通费|燃油费|航空运输|铁路运输服务"),
    ("因公出境", r"签证费|出国手续"),
    ("差旅参会", r"会议注册费|参会注册费"),
    ("会议", r"会议费|会议服务|会务费|会务服务"),
    ("培训", r"培训费|培训服务"),
    ("劳务酬金", r"劳务费|专家咨询费|讲课费|评审费"),
    ("委托业务", r"委托业务|委托服务|视频制作|课件制作"),
    ("论文发表", r"论文发表|版面费|论文出版|论文处理费|文章处理费"),
    ("出版", r"出版费|出版服务"),
    ("印刷", r"印刷费|印刷服务|文印费|打印费|复印费"),
    ("图书", r"图书购置|书籍|图书\*|购书费"),
    ("知识产权及论文服务", r"专利|润色费|查重费|编审费|论文语法|文献检索"),
    ("软件", r"软件许可|软件使用费|应用软件|软件产品|软件购置"),
    ("家具", r"办公桌|办公椅|实验台$|文件柜|家具\*|书柜|会议桌"),
    ("餐饮", r"餐饮|餐费|用餐"),
    ("住宿", r"住宿|房费|宾馆服务"),
    ("运费配送", r"配送服务费|配送费|快递费|运费|运输服务"),
    ("测试加工", r"检测费|检测服务|测试费|测试服务|化验费|化验服务|加工费|加工服务|校准费|测试化验|检验检测"),
    ("化学试剂", r"化学|化工|制冷剂|化验试剂|实验试剂"),
    ("仪器设备", r"示波器|万用表|采集仪|分析仪|显微镜|笔记本电脑|打印机$"),
    ("其他费用", r"服务费|服务\*|咨询费|手续费"),
)
KINDS = {"普通材料", *(k for k, _ in EXPENSES)}


def classify(name):
    if "数据采集卡" in name and not re.search("维修|修理|检修|服务费|检测费|测试费", name):
        return "普通材料"
    return next((k for k, pattern in EXPENSES if re.search(pattern, name)), "普通材料")


def prepare_materials(bill):
    """Keep delivery charges for reconciliation, outside the editable material list."""
    rows, fees = [], []
    for row in bill["rows"]:
        if is_delivery(row["name"]):
            fees.append(row)
        else:
            short = material_name(row["name"])
            if short != row["name"]:
                row["originalName"], row["name"] = row["name"], short
            rows.append(row)
    bill.update(rows=rows, fees=fees)
    if fees and not rows and bill["total"] and all(f["amount"] for f in fees):
        if sum(D(f["amount"]) for f in fees) == D(bill["total"]):
            bill["confirmed"] = True
    return bill


def number(s, places=2):
    s = str(s).strip()
    if not re.fullmatch(r"\d{1,10}(?:\.\d{1," + str(places) + "})?", s):
        raise ValueError("请检查数量和金额的小数位及格式")
    return D(s)


def money(x):
    return str(x.quantize(CENT, rounding=ROUND_HALF_UP))


def unit_price(amount, qty):
    for places in range(2, 7):
        result = (amount / qty).quantize(D(1).scaleb(-places), rounding=ROUND_HALF_UP)
        if money(result * qty) == money(amount):
            break
    return str(result)


def validate(bills, include_all=False):
    items = []
    for bill in bills:
        if not bill.get("confirmed") or not (bill.get("rows") or bill.get("fees")):
            raise ValueError("请先核对待复核发票")
        total = D(0)
        for fee in bill.get("fees", []):
            if not is_delivery(fee["name"]):
                raise ValueError("请核对配送服务费")
            total += number(fee["amount"])
        for row in bill["rows"]:
            name, model, unit = (row[k].strip() for k in ("name", "model", "unit"))
            kind = row.get("kind", "普通材料")
            if kind != "普通材料":
                if kind not in KINDS:
                    raise ValueError("请核对费用分类")
                if not include_all:
                    total += number(row["amount"])
                    continue
            if is_delivery(name):
                total += number(row["amount"])
                continue
            raw_qty = row.get("qty", "").strip()
            if include_all and not raw_qty and kind != "普通材料":
                raw_qty = "1"
            qty, amount = number(raw_qty, 8), number(row["amount"])
            if not name or qty <= 0 or amount <= 0:
                raise ValueError("请填写材料名称、正数数量及含税金额")
            items.append([name, model, unit, str(qty), unit_price(amount, qty), money(amount)])
            total += amount
        if bill.get("excluded"):
            omitted = sum(number(a) for a in bill["deletedAmounts"] if a)
            if omitted <= 0 or number(bill["excluded"]) != omitted:
                raise ValueError("请核对已删明细与不导出金额")
            total += omitted
        if number(bill["total"]) != total:
            raise ValueError("明细合计与价税合计不一致，请按原票核对")
    if not items:
        raise ValueError("没有可导出的材料")
    return items


def is_pdf(data):
    return b"%PDF-" in data[:1024]


def photo(data, width):
    """Decode a single still image, applying phone orientation before OCR and preview."""
    with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP", "BMP")) as src:
        if src.width * src.height > 50_000_000:
            raise ValueError("图片超过 5000 万像素，请缩小后重试")
        if getattr(src, "n_frames", 1) != 1:
            raise ValueError("请将多帧图片拆成单张发票再导入")
        image = ImageOps.exif_transpose(src)
        image.thumbnail((width, 3300), Image.Resampling.LANCZOS)
        if "A" in image.getbands() or "transparency" in image.info:
            rgba = image.convert("RGBA")
            result = Image.new("RGB", rgba.size, "white")
            result.paste(rgba, mask=rgba.getchannel("A"))
            return result
        return image.convert("RGB")


def page_count(data):
    if not is_pdf(data):
        photo(data, 1900).close()
        return 1
    doc = pdfium.PdfDocument(data)
    try:
        return len(doc)
    finally:
        doc.close()


def render(data, index, width):
    if not is_pdf(data):
        if index != 0:
            raise ValueError("单张图片只有一页")
        return photo(data, width)
    doc = pdfium.PdfDocument(data)
    try:
        page = doc[index]
        w, h = page.get_size()
        bmp = page.render(scale=min(width/w, 3300/h))
        im = bmp.to_pil().convert("RGB")
        bmp.close()
        return im
    finally:
        doc.close()


def scan_image(data, index, page):
    # Keep native pixels when a page consists of one full-page scanned image.
    if len(page.images) == 1:
        image = page.images[0]
        if (image["width"] >= .95 * page.width and image["height"] >= .95 * page.height
                and 850 <= image["srcsize"][0] and max(image["srcsize"]) <= 3300):
            doc = pdfium.PdfDocument(data)
            try:
                source = doc[index]
                for obj in source.get_objects():
                    if isinstance(obj, pdfium.PdfImage):
                        bitmap = obj.get_bitmap()
                        # PDFium owns the source buffer. Keep it alive until the
                        # independent RGB copy is complete, then release the view.
                        with bitmap.to_pil() as view:
                            return view.convert("RGB")
            except Exception:
                pass
            finally:
                doc.close()
    return render(data, index, 2350)


def scan_page(image, metadata):
    metadata['scanned'] = True
    try:
        codes = read_qr(image)
    except Exception:
        codes = set()
    try:
        boxes=ocr(image)
        rows, total, alerts, no = parse(boxes, metadata)
        if not codes and not rows and not no:
            text=''.join(map(txt,lines(boxes)))
            if text and '价税合计' not in text and '电子客票号' not in text:
                metadata['attachment']='未发现发票明细，请核对'
    except Exception:
        rows, total, alerts, no = [], '', ['本地 OCR 不可用，请运行环境自检或手动录入'], ''
    no, total = reconcile(codes, metadata, no, total, alerts)
    return rows, total, alerts, no


def lines(boxes):
    chars = []
    for word, x, y, w, h in boxes:
        word = unicodedata.normalize("NFKC", word).strip()
        for i, c in enumerate(word):
            if not c.isspace():
                chars.append((x + (i + .5) * w/len(word), y+h/2, c, h))
    if not chars:
        return []
    height = median(c[3] for c in chars)
    # Legacy VAT forms shrink long names to ~4 pt, with two lines per row.
    legacy = '货物或应税劳务' in ''.join(c[2] for c in chars)
    if legacy:
        height = min(height, 7.0)
    groups = []
    for c in sorted(chars, key=lambda a: a[1]):
        if (not groups or c[1] - median(t[1] for t in groups[-1]) > height*.63
                or legacy and c[1] - groups[-1][0][1] > height*.72):
            groups.append([])
        groups[-1].append(c)
    return [sorted(g) for g in groups]


def txt(line):
    return "".join(c[2] for c in line)


def numeric(s):
    return s.replace(",", "").replace("·", ".").replace("。", ".").replace("−", "-").strip("¥￥Y ")


def split_quantity(q, price, net):
    """Only move an OCR cell boundary when the printed net supports one split."""
    combined=q+price
    if (not q or not price or not re.fullmatch(r'\d{1,10}\.\d{2}',net)
            or not re.fullmatch(r'[\d.]{3,34}',combined)):
        return q,price
    candidates=[]
    for offset in range(max(1,len(q)-2),min(len(combined),len(q)+3)):
        a,b=combined[:offset],combined[offset:]
        if not re.fullmatch(r'[1-9]\d{0,9}(?:\.\d{1,8})?',a):continue
        if not re.fullmatch(r'(?:0|[1-9]\d{0,9})(?:\.\d{1,16})?',b):continue
        if D(b)>0 and money(D(a)*D(b))==net:
            candidates.append((a,b))
    return candidates[0] if len(candidates)==1 else (q,price)


def detail_lines(groups, cuts, warnings):
    """Assemble wrapped text before removing category prefixes or matching discounts."""
    records = []
    for line in groups:
        text = txt(line)
        if text in ('已查验', '查验通过', '已验真'):
            continue
        if re.search(r"^(合计|合計|价税|备注|开票人|收款人|[合计計][¥￥])|小写", text):
            break
        if line[0][0] > cuts[4] and re.search("[¥￥Y]", text):
            break
        cells = [""] * 8
        for x, _, c, h in line:
            col = sum(x >= b for b in cuts)
            if col == 1 and cells[col] and x - prev > 1.15*h:
                cells[col] += " "
            cells[col] += c
            prev = x
        # An item or discount has numeric columns. A wrapped line may contain
        # both a material name and numbers in the model column.
        if records and not any(cells[3:]) and not cells[0].startswith("*"):
            for j in range(3):
                records[-1][j] += cells[j]
            if cells[2]:
                warnings.append("续行接近单位列，请核对型号和单位")
        else:
            records.append(cells)
    return records


def apply_discount(rows, fields, warnings):
    name, model, unit, q, price, net, rate, tax = fields
    if not net.startswith("-"):
        return False
    # Only merge an adjacent, matching no-quantity allowance. Do not allocate
    # invoice-wide discounts or credit notes to an arbitrary material.
    if rows and name and not q and not price and (tax.startswith("-") or tax in ("0", "0.00")):
        prev = rows[-1]
        if (prev["name"] == name and (not model or model == prev["model"])
                and (not unit or unit == prev["unit"]) and prev["amount"]):
            try:
                discount = number(net[1:]) + number(tax.removeprefix("-"))
                remaining = number(prev["amount"]) - discount
                if 0 < remaining < number(prev["amount"]):
                    prev["amount"] = money(remaining)
                    warnings.append(f"第 {len(rows)} 项已扣除含税折扣 {money(discount)} 元，请核对折后金额")
                    return True
            except ValueError:
                pass
    warnings.append("负数行与前项无法匹配，请核对折扣或红字发票")
    return False


def read_header(groups, metadata):
    # On e-invoices the buyer and seller labels may share a text line.
    # Anchor the tax number to its own label, even when the opposite one is blank.
    xs = [item[0] for line in groups for item in line]
    if not xs:
        return
    midpoint = (min(xs)+max(xs))/2
    for line in groups:
        text = txt(line).upper()
        if "红字" in text and "发票" in text:
            metadata["credit"] = True
        if "电子" in text and "发票" in text:
            metadata["ticket"] = "电子发票"
        if "规格型号" in text and "金额" in text:
            break
        for side, key in ((True, "buyerName"), (False, "sellerName")):
            part = "".join(c[2] for c in line if (c[0] < midpoint) == side)
            match = re.search(r"(?<!项目)(?<!账户)名称:(.+)", part)
            if match:
                value = re.split('下载次数[:：]?', match[1])[0].rstrip("销购")
                metadata.setdefault(key, value)
        match = re.search(r"开票日期:?(20\d\d)[年./-](\d{1,2})[月./-](\d{1,2})", text)
        if match:
            try:
                metadata.setdefault("issueDate", date(*map(int, match.groups())).isoformat())
            except ValueError:
                pass
        for m in re.finditer(r"(?:纳税人识别号|统一社会信用代码|税号):?([0-9A-Z]{10,24})", text):
            key = "buyerId" if line[m.start()][0] < midpoint else "sellerId"
            metadata.setdefault(key, m[1])


def parse(boxes, metadata=None):
    groups = lines(boxes)
    if metadata is not None:
        read_header(groups, metadata)
    warnings, rows, totals = [], [], []
    header = None
    bill_no = ""
    for i, line in enumerate(groups):
        s = txt(line).translate(str.maketrans("項規額稱寫計袼", "项规额称写计格"))
        match = re.search(r"发票号码[:：·.。]{0,3}(\d{8,20})(?!\d)", s)
        if match:
            bill_no = match[1]
        if "小写" in s or "价税合计" in s:
            part = s.split("小写")[-1]
            part = re.sub(r"(?<=\d)[,、](?=\d{2}$)", ".", part)
            values = re.findall(r"(?<![\d.])-?\d{1,10}\.\d{2}(?!\d)", numeric(part).replace("¥",""))
            if values:
                totals.append(values[-1])
        if ("项目名称" in s or "服务名称" in s or "货物或" in s) and "金额" in s:
            if header:
                warnings.append("同页有多个明细区，请拆分或手动核对")
            header = i, s
    total = totals[-1] if totals else ""
    if metadata is not None and not header:
        full = '\n'.join(map(txt, groups))
        if '电子客票号' in full and '铁路' in full:
            fare = re.search(r'票价:?[¥￥]?(\d+\.\d{2})', full)
            buyer = re.search(r'购买方名称:(.*?)统一社会信用代码:([A-Z0-9]{15,20})', full)
            if buyer:
                metadata.update(buyerName=buyer[1],buyerId=buyer[2])
            metadata['ticket']='交通客票'
            if fare:
                return [dict(EMPTY,name='铁路运输服务',amount=fare[1])],fare[1],['铁路电子客票，请核对行程和乘车人'],bill_no
    if not header:
        return [], total, ["未找到完整明细表头"], bill_no
    i, s = header
    head = groups[i]

    def center(label):
        start = s.index(label)
        return (head[start][0]+head[start + len(label)-1][0])/2

    left = center("规格型号") if "规格型号" in s else None
    amount_x = center("金额")
    if left is None and total and '旅客运输服务' in ''.join(map(txt,groups[:i])):
        names={m[1] for g in groups[i+1:] if (m:=re.match(r'^\*运输服务\*([^\d-]+)',txt(g)))}
        if len(names)==1:
            name=next(iter(names))
            return [dict(EMPTY,name=name,amount=total)],total,['旅客运输服务按含税合计汇总，请核对折扣及行程'],bill_no
    if left is None or left >= amount_x:
        return [], total, ["无法定位规格列，请手动录入"], bill_no
    # Anchor fallback column positions to two printed labels, independent of page margins.
    scale = (amount_x - left)/470
    def pos(v):
        return left + (v-209)*scale

    labels = ("单位", "数量", "单价", "税率", "税额")
    if not all(label in s for label in labels):
        warnings.append("部分表头缺失，按常见票面估计列位置")
    unit, qty, price, rate, tax = [center(k) if k in s else pos(x)
        for k, x in zip(labels, [318, 440, 559, 740, 920])]
    if not (left < unit < qty < price < amount_x < rate < tax):
        return [], total, ["列顺序不符合常见增值税发票"], bill_no
    # 数电票的名称和型号左对齐，单位居中。表头的中点会切断较长的字段。
    name_end = left - .30*(left-center("项目名称")) if "项目名称" in s else pos(172)
    cuts = [name_end, unit-.23*(unit-left), (unit+qty)/2, qty+.24*(price-qty),
            price+.32*(amount_x-price), amount_x+.52*(rate-amount_x), (rate+tax)/2]
    if '货物或' in s:
        cuts[3]=qty+.55*(price-qty)
        cuts[4]=price+.60*(amount_x-price)
        cuts[5]=amount_x+.86*(rate-amount_x)
        if metadata is not None:
            tail = '\n'.join(map(txt,groups[i+1:])).partition('价税合计')[2]
            seller=re.search(r'名称:([^\n]+)',tail)
            tax_id=re.search(r'纳税人识别号:([A-Z0-9]{15,20})',tail)
            if seller:metadata['sellerName']=seller[1].rstrip('备')
            if tax_id:metadata['sellerId']=tax_id[1]
            if metadata.get('buyerName'):metadata['buyerName']=metadata['buyerName'].split('密')[0]
    elif '项目名称' in s and left-center('项目名称')>.33*(amount_x-left):
        cuts[0]=left-.22*(left-center('项目名称'))
    for name, model, u, q, price_raw, net, rate_raw, tax_raw in detail_lines(groups[i+1:], cuts, warnings):
        raw = name
        if metadata is not None and re.search("化学|化工", name):
            metadata.setdefault("chemicalNames", []).append(name)
        name = re.sub(r"^\*[^*]+\*+", "", name) or name
        if not name.startswith("*") and re.match(r"^[\u4e00-\u9fff]+(制品|服务|设备|器件)\*", name):
            name = name.split("*", 1)[1]
        q, net, tax_raw, price_raw = map(numeric, [q, net, tax_raw, price_raw])
        if metadata is not None and metadata.get('scanned'):
            corrected=split_quantity(q,price_raw,net)
            if corrected!=(q,price_raw):
                q,price_raw=corrected
                warnings.append('数量与单价相连，已按未税金额拆分，请核对')
        if apply_discount(rows, (name, model, u, q, price_raw, net, rate_raw, tax_raw), warnings):
            continue
        if not name or name.startswith("*") or any(c in name+model+u for c in ["�", "(cid:"]):
            warnings.append("名称缺失或文字可能有误")
        if len(u) > 3 or re.search(r"[\d*+\-]", u):
            warnings.append("单位可能混入型号，请核对")
        if not model:
            warnings.append("规格型号为空，票面没有可留空")
        gross = ""
        try:
            quantity = number(q, 8)
            if quantity <= 0:
                raise ValueError
        except ValueError:
            warnings.append("数量无效")
            quantity = None
        try:
            base = number(net)
            if rate_raw in ("免税", "不征税", "0%", "零税率") and tax_raw in ("", "***", "**", "*"):
                tax_raw = "0"
            vat = number(tax_raw)
            gross = money(base+vat)
            if re.fullmatch(r"\d+(\.\d+)?%", rate_raw):
                if abs(base*D(rate_raw[:-1])/100 - vat) > CENT:
                    warnings.append("税率与税额不符")
            elif rate_raw not in ("免税", "不征税", "零税率"):
                warnings.append("请核对税率与税额")
            if quantity and (not re.fullmatch(r"\d+(\.\d+)?", price_raw)
                             or abs(quantity*D(price_raw)-base) > CENT):
                warnings.append("票面单价与数量、未税金额不符")
        except ValueError:
            warnings.append("金额或税额未识别，折扣及负数请人工核算")
        if metadata is not None:
            metadata.setdefault("sources", []).append(raw)
        rows.append(dict(name=name, model=model, unit=u, qty=q, amount=gross))
    return rows, total, warnings, bill_no


def extract(data):
    rows, totals, warnings, numbers = [], [], [], set()
    metadata = {}
    if not is_pdf(data):
        with photo(data, 3000) as image:
            try:
                rows, total, warnings, no = scan_page(image, metadata)
            except Exception:
                warnings.append("本机中文 OCR 未成功，请对照图片手动填写")
            else:
                if total:
                    totals.append(total)
                if no:
                    numbers.add(no)
        metadata["scanned"] = True
        warnings.insert(0, "图片识别结果需逐项核对" if rows else "未识别出明细，请对照原图手动录入")
        return finish_bill(1, rows, totals, warnings, numbers, metadata)
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        pages = len(pdf.pages)
        for index, page in enumerate(pdf.pages):
            try:
                boxes = [(c["text"], c["x0"], c["top"], c["width"], c["height"])
                         for c in page.dedupe_chars().chars if c["text"].strip()]
                found, total, alerts, no = parse(boxes, metadata)
                if not found or not boxes:
                    metadata["scanned"] = True
                    warnings.append(f"第 {index+1} 页使用扫描识别，请逐项核对")
                    try:
                        with scan_image(data, index, page) as image:
                            result = scan_page(image, metadata)
                        found, total, alerts, no = result[0], total or result[1], result[2], no or result[3]
                    except Exception:
                        alerts.append("本机中文 OCR 未成功，请手动填写")
                if no:
                    numbers.add(no)
                if total:
                    totals.append(total)
                warnings.extend(alerts)
                if not found:
                    warnings.append(f"第 {index+1} 页没有可用明细")
                rows.extend(found)
            except Exception:
                warnings.append(f"第 {index+1} 页解析失败，请手动核对")
            finally:
                page.close()
    return finish_bill(pages, rows, totals, warnings, numbers, metadata)


def finish_bill(pages, rows, totals, warnings, numbers, metadata):
    if not rows:
        metadata["manual"] = True
    if pages != 1:
        warnings.append("多页文件，请核对是否包含多张发票或重复明细")
    total = totals[0] if len(totals) == 1 else ""
    if not total:
        warnings.append("请手填整份文件的价税合计")
    if (len(rows) == 1 and not rows[0]["amount"] and total and pages == 1
            and not any("负数行" in w for w in warnings)):
        rows[0]["amount"] = total
        warnings.append("暂用整票合计，请确认只有一项且无折扣")
    bill = dict(rows=rows or [EMPTY.copy()], total=total, pages=pages, numbers=sorted(numbers), confirmed=True)
    bill.update(metadata)
    bill["invoiceNo"] = next(iter(numbers)) if len(numbers) == 1 else ""
    for field in ("buyerId", "sellerId", "issueDate"):
        bill.setdefault(field, "")
    if len(numbers) > 1:
        warnings.append("发现多个发票号码，请拆分文件后重新导入查重")
    try:
        validate([bill])
    except ValueError as e:
        warnings.append(str(e))
    bill.update(warnings=list(dict.fromkeys(warnings)), confirmed=not warnings)
    for i, row in enumerate(bill["rows"]):
        sources = metadata.get("sources", [])
        row["source"] = sources[i] if i < len(sources) else row["name"]
        row["suggested"] = classify(row["source"])
        row["slot"] = str(i)
    prepare_materials(bill)
    if bill.get("scanned"):
        bill["confirmed"] = False
    return bill
