import base64
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import zipfile
from reader import Reader
from applications import read_application
import io
import json
import secrets
import threading
import webbrowser
import re
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pypdfium2 as pdfium

import archive as invoice_archive
from invoices import render, page_count
from forms import generate, read_form, validate_template, generic_blank_bytes
import ledger
import excel_link

ROOT = Path(__file__).resolve().parent
DEFAULT_GUIDE = ROOT.parent / "docs" / "江苏大学日常业务报销指南.pdf"
SCHOOL_DIR = ROOT.parent / "docs" / "school-config"
CUSTOM_GUIDE = SCHOOL_DIR / "报销指南.pdf"
CUSTOM_TEMPLATE = SCHOOL_DIR / "材料出入库模板.docx"
CUSTOM_TOC = SCHOOL_DIR / "toc.json"
TOKEN = secrets.token_urlsafe(24)
pdf_lock = threading.Lock()
reader = Reader()


def guide_path():
    """Prefer the school's own uploaded guide over the bundled default."""
    return CUSTOM_GUIDE if CUSTOM_GUIDE.is_file() else DEFAULT_GUIDE


def load_custom_toc():
    if not CUSTOM_TOC.is_file():
        return None
    try:
        return ledger.clean_toc(json.loads(CUSTOM_TOC.read_text("utf-8")))
    except Exception:
        return None


def _find_zip_member(bundle, filename):
    """Find a target file at the root of a config zip or inside a single top-level folder."""
    names = bundle.namelist()
    if filename in names:
        return filename
    for n in names:
        if n.endswith("/" + filename) and n.count("/") == 1:
            return n
    return None


def import_school_bundle(archive_bytes, db_path=None, school_dir=None):
    """Import a school config .zip bundle forgivingly; missing optional items never break the app."""
    db_path = db_path or ledger.DATABASE
    school_dir = Path(school_dir) if school_dir is not None else SCHOOL_DIR
    custom_guide = school_dir / "报销指南.pdf"
    custom_template = school_dir / "材料出入库模板.docx"
    custom_toc = school_dir / "toc.json"

    if len(archive_bytes) > 100 * 1024 * 1024:
        raise ValueError("配置包超过 100 MB")
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as bundle:
        school_member = _find_zip_member(bundle, "school.json")
        if not school_member:
            raise ValueError("配置包缺少 school.json")
        data = json.loads(bundle.read(school_member).decode("utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("配置包格式错误")

        guide_member = _find_zip_member(bundle, "报销指南.pdf")
        tpl_member = _find_zip_member(bundle, "材料出入库模板.docx")
        toc_member = _find_zip_member(bundle, "toc.json")

        guide = bundle.read(guide_member) if guide_member else None
        template = bundle.read(tpl_member) if tpl_member else None
        toc_raw = json.loads(bundle.read(toc_member).decode("utf-8-sig")) if toc_member else data.get("guideToc")
        toc = ledger.clean_toc(toc_raw) if toc_raw is not None else None

        if guide is not None and page_count(guide) < 1:
            raise ValueError("配置包中的指南无法读取")
        if template is not None:
            validate_template(template, data.get("name") or "校验")

        # Sanitize partial/AI-generated school.json: ignore unknown/null rule fields safely.
        clean_data = {}
        if data.get("name") is not None:
            clean_data["name"] = str(data.get("name") or "").strip()
        if data.get("buyerAliases") is not None:
            clean_data["buyerAliases"] = data["buyerAliases"]
        if data.get("guideUrl") is not None:
            clean_data["guideUrl"] = data["guideUrl"]
        raw_rules = data.get("rules")
        if isinstance(raw_rules, dict):
            sanitized_rules = {}
            for k, v in raw_rules.items():
                if k not in ledger.DEFAULT_RULES or v is None:
                    continue
                sanitized_rules[k] = v
            clean_data["rules"] = sanitized_rules

        buyer_raw = str(data.get("buyer") or "").strip().upper()
        if buyer_raw:
            ledger.save_buyer(db_path, buyer_raw)
        ledger.save_school(db_path, clean_data)

        school_dir.mkdir(parents=True, exist_ok=True)
        if guide is not None:
            temp = custom_guide.with_suffix(".tmp")
            temp.write_bytes(guide)
            temp.replace(custom_guide)
        else:
            custom_guide.unlink(missing_ok=True)
        if template is not None:
            temp = custom_template.with_suffix(".tmp")
            temp.write_bytes(template)
            temp.replace(custom_template)
        else:
            custom_template.unlink(missing_ok=True)
        if toc is not None:
            temp = custom_toc.with_suffix(".tmp")
            temp.write_text(json.dumps(toc, ensure_ascii=False, indent=2), "utf-8")
            temp.replace(custom_toc)
        else:
            custom_toc.unlink(missing_ok=True)
        guide_text.cache_clear()

    profile = ledger.school(db_path)
    missing = []
    if not buyer_raw:
        missing.append("标准购买方税号（未填时暂不做税号一致性红警）")
    if guide is None:
        missing.append("本校报销指南 PDF（不影响导票与填表）")
    if template is None:
        missing.append("本校出入库单模板 .docx（将使用内置通用模板）")
    if guide is not None and toc is None:
        missing.append("指南目录 toc.json（仍支持翻页与全文搜索）")
    if not profile.get("guideUrl"):
        missing.append("财务处官网链接")
    if not profile["rules"].get("requiredDocs"):
        missing.append("按费用分类自定义附件清单（requiredDocs）")
    return profile, missing


def school_response(profile=None):
    profile = profile or ledger.school(ledger.DATABASE)
    return dict(
        name=profile["name"],
        buyer=profile["buyer"],
        buyerAliases=profile["buyerAliases"],
        guideUrl=profile["guideUrl"],
        edition=profile["edition"],
        rules=profile["rules"],
        guide=CUSTOM_GUIDE.is_file(),
        hasDefaultGuide=DEFAULT_GUIDE.is_file(),
        template=CUSTOM_TEMPLATE.is_file(),
        guideToc=load_custom_toc(),
    )


@lru_cache(maxsize=1)
def guide_text():
    """Index the bundled guide only. The caller holds pdf_lock."""
    doc = pdfium.PdfDocument(str(guide_path()))
    try:
        pages = []
        for page in doc:
            try:
                pages.append(page.get_textpage().get_text_range())
            finally:
                page.close()
        return pages
    finally:
        doc.close()


_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_SMALL_UNITS = {"十": 10, "百": 100, "千": 1000}


def parse_cn_number(raw):
    """Parse Arabic (with commas/decimals) or common Chinese numerals into Decimal."""
    text = re.sub(r"[\s,，]", "", str(raw or ""))
    if not text:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        try:
            return Decimal(text)
        except InvalidOperation:
            return None
    if re.fullmatch(r"\d+(?:\.\d+)?万", text):
        try:
            return Decimal(text[:-1]) * Decimal(10000)
        except InvalidOperation:
            return None
    if not re.fullmatch(r"[零一二两三四五六七八九十百千万]+", text):
        return None

    def parse_section(sec):
        total = 0
        num = 0
        has_num = False
        for ch in sec:
            if ch in _CN_DIGITS:
                num = _CN_DIGITS[ch]
                has_num = True
            elif ch in _CN_SMALL_UNITS:
                unit = _CN_SMALL_UNITS[ch]
                if not has_num and ch == "十":
                    num = 1
                elif not has_num:
                    return None
                total += num * unit
                num = 0
                has_num = False
            else:
                return None
        if has_num:
            total += num
        return total

    if "万" in text:
        parts = text.split("万")
        if len(parts) != 2 or not parts[0]:
            return None
        high = parse_section(parts[0])
        low = parse_section(parts[1]) if parts[1] else 0
        if high is None or low is None:
            return None
        return Decimal(high * 10000 + low)
    val = parse_section(text)
    return Decimal(val) if val is not None else None


def parse_amount_fen(raw):
    """Parse an amount phrase (e.g. '1,000.00元', '一千元', '两万元', '2.5万') to integer fen."""
    text = re.sub(r"\s+", "", str(raw or "")).replace("￥", "").replace("¥", "")
    if text.endswith("元"):
        text = text[:-1]
    val = parse_cn_number(text)
    if val is None or val < 0:
        return None
    fen = int((val * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return fen if 0 <= fen <= 100_000_000 else None


def parse_duration_months(raw):
    """Parse a duration phrase (e.g. '一年', '半年', '三个月', '6个月') to integer months."""
    text = re.sub(r"\s+", "", str(raw or ""))
    if text == "半年":
        return 6
    m = re.fullmatch(r"([0-9]+|[零一二两三四五六七八九十]+)(年|个月)", text)
    if not m:
        return None
    num = parse_cn_number(m.group(1))
    if num is None or num != int(num):
        return None
    months = int(num) * (12 if m.group(2) == "年" else 1)
    return months if 1 <= months <= 24 else None


def extract_guide_rules_from_text(text):
    """Extract conservative rule suggestions from plain guide text without guessing policy."""
    text = str(text or "").replace("\u3000", " ")
    compact = re.sub(r"\s+", "", text)
    suggestions = {}
    num_token = r"(?:[0-9][0-9,，]*(?:\.[0-9]{1,2})?万?|[零一二两三四五六七八九十百千万]+)"
    dur_token = r"(?:半年|(?:[0-9]{1,2}|[零一二两三四五六七八九十]+)(?:个月|年))"

    m_thresh = re.search(rf"(?:结算起点|单笔支付金额|单笔金额|起点)(?:在|为|达到|满)?\s*({num_token})\s*元", text)
    if m_thresh:
        fen = parse_amount_fen(m_thresh.group(1) + "元")
        if fen is not None and 100 <= fen <= 100_000_000:
            suggestions["thresholdFen"] = fen

    dur_patterns = {
        "invoiceDeadlineMonths": rf"(?:发票|票据)(?:自|从)?开票(?:之日)?(?:起|后)?(?:有效期(?:为)?)?\s*({dur_token})",
        "eventDeadlineMonths": rf"(?:会议|培训|活动|接待)(?:结束|完毕)?(?:之日)?(?:起|后)?\s*({dur_token})",
        "travelHardDeadlineMonths": rf"(?:出差|差旅)(?:结束|归校)?(?:之日起)?(?:最迟|最长|不超过)\s*({dur_token})",
    }
    for key, pattern in dur_patterns.items():
        match = re.search(pattern, text)
        if not match:
            continue
        months = parse_duration_months(match.group(1))
        if months is not None:
            suggestions[key] = months

    docs = {}
    doc_patterns = {
        "普通材料": ["购货清单", "材料出入库单", "入库单", "出库单"],
        "化学试剂": ["危险化学品", "化学品", "出入库单"],
        "测试加工": ["测试报告", "化验报告", "加工清单"],
        "委托业务": ["委托业务明细", "委托合同"],
        "仪器设备": ["固定资产入库单", "设备验收单"],
        "维修服务": ["维修明细", "维修验收"],
        "差旅交通": ["差旅审批", "住宿清单", "行程"],
        "会议": ["会议审批", "会议通知", "签到表"],
        "培训": ["培训审批", "培训通知", "签到表"],
        "餐饮": ["接待清单", "用餐审批", "人员名单"],
    }
    for kind, labels in doc_patterns.items():
        found = [label for label in labels if label.replace(" ", "") in compact]
        if found:
            docs[kind] = found[:8]
    if docs:
        suggestions["requiredDocs"] = docs
    return suggestions


def guide_rules():
    """Extract conservative suggestions from the active guide without guessing policy."""
    with pdf_lock:
        pages = guide_text()
    return extract_guide_rules_from_text("\n".join(pages))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_data(self, body, mime="application/json", status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                         "connect-src 'self'; img-src 'self' blob: data:; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Host") != self.server.host:
            return self.send_error(404)
        if self.path == "/guide.pdf":
            guide = guide_path()
            if guide.is_file():
                return self.send_data(guide.read_bytes(), "application/pdf")
        if self.path == "/sponsor.jpg":
            img = ROOT / "sponsor.jpg"
            if img.is_file():
                return self.send_data(img.read_bytes(), "image/jpeg")
        if self.path != "/":
            return self.send_error(404)
        page = (ROOT / "index.html").read_text("utf-8").replace("__TOKEN__", TOKEN)
        page = page.replace("/* WORKSPACE_CSS */", (ROOT / "workspace.css").read_text("utf-8"))
        page = page.replace("/* REVIEW_RULES */", (ROOT / "review.js").read_text("utf-8"))
        page = page.replace("/* GUIDE_RULES */", (ROOT / "guide.js").read_text("utf-8"))
        page = page.replace("/* WORKFLOW_UI */", (ROOT / "workflow.js").read_text("utf-8"))
        page = page.replace("/* PORTAL */", (ROOT / "portal.js").read_text("utf-8"))
        page = page.replace("/* EXCEL_LINK */", (ROOT / "excel_link.js").read_text("utf-8"))
        page = page.replace("/* PORTAL_CSS */", (ROOT / "portal.css").read_text("utf-8"))
        page = page.replace("/* IMPORT_QUEUE */", (ROOT / "import.js").read_text("utf-8"))
        page = page.replace("/* GUIDE_READER */", (ROOT / "guide_reader.js").read_text("utf-8"))
        page = page.replace("/* QUICKLOOK */", (ROOT / "quicklook.js").read_text("utf-8"))
        page = page.replace("/* ONBOARDING */", (ROOT / "onboarding.js").read_text("utf-8"))
        self.send_data(page.encode(), "text/html; charset=utf-8")

    def do_POST(self):
        if (self.headers.get("Host") != self.server.host or
            self.headers.get("Origin") != "http://"+self.server.host or
                self.headers.get("X-Local") != TOKEN):
            return self.send_error(403)
        path = urlsplit(self.path)
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 100*1024*1024:
                raise ValueError("文件为空或超过 100 MB，请拆分后处理")
            body = self.rfile.read(size)
            if path.path in ("/guide/text", "/guide/page"):
                guide = guide_path()
                if not guide.is_file():
                    raise ValueError("请先点顶部“学校配置”上传本校报销指南 PDF")
                with pdf_lock:
                    pages = guide_text()
                    if path.path == "/guide/page":
                        index = json.loads(body)["index"]
                        if type(index) is not int or not 0 <= index < len(pages):
                            raise ValueError("指南页码超出范围")
                        image = render(guide.read_bytes(), index, 2100)
                if path.path == "/guide/text":
                    return self.send_data(json.dumps(pages, ensure_ascii=False).encode())
                with image, io.BytesIO() as buffer:
                    image.save(buffer, format="JPEG", quality=94)
                    return self.send_data(buffer.getvalue(), "image/jpeg")
            if path.path == "/excel":
                try:
                    req = json.loads(body)
                    if req.get("action") == "download_blank":
                        return self.send_data(
                            excel_link.blank_workbook_bytes(),
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        )
                    result = excel_link.run(ledger.DATABASE, req)
                except PermissionError as exc:
                    raise ValueError("无法写入清单，请保存并关闭 Excel，检查同步和写入权限后重试。") from exc
                except (OSError,KeyError,excel_link.BadZipFile) as exc:
                    raise ValueError("清单读取或备份失败，请检查文件是否完整、可用及磁盘空间。") from exc
                return self.send_data(json.dumps(result, ensure_ascii=False).encode())
            if path.path == "/export-ledger":
                req = json.loads(body)
                fmt = req.get("format", "xlsx")
                data = excel_link.export_ledger(
                    ledger.DATABASE,
                    query=req.get("query", ""),
                    kind=req.get("kind", ""),
                    state=req.get("state", ""),
                    month=req.get("month", ""),
                    fmt=fmt,
                )
                mime = ("text/csv; charset=utf-8" if fmt == "csv"
                        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                return self.send_data(data, mime)
            if path.path == "/application":
                try:
                    result = read_application(body)
                except Exception as exc:
                    if isinstance(exc,ValueError) and any("\u4e00" <= c <= "\u9fff" for c in str(exc)):
                        raise
                    raise ValueError("未读到完整申请单，请使用学校系统下载的日常报销单 PDF") from exc
                return self.send_data(json.dumps(result).encode())
            if path.path == "/apply":
                return self.send_data(json.dumps(ledger.apply_application(ledger.DATABASE,json.loads(body))).encode())
            if path.path == "/changes":
                return self.send_data(json.dumps(ledger.changes(ledger.DATABASE,json.loads(body)["invoiceNo"])).encode())
            if path.path == "/recycle":
                return self.send_data(json.dumps(ledger.recycle(ledger.DATABASE,json.loads(body))).encode())
            if path.path == "/history":
                result = ledger.history(ledger.DATABASE, json.loads(body).get("current", []))
                result["guide"] = CUSTOM_GUIDE.is_file()
                result["hasDefaultGuide"] = DEFAULT_GUIDE.is_file()
                result["template"] = CUSTOM_TEMPLATE.is_file()
                result["guideToc"] = load_custom_toc()
                return self.send_data(json.dumps(result, ensure_ascii=False).encode())
            if path.path == "/buyer":
                buyer = ledger.save_buyer(ledger.DATABASE, json.loads(body)["buyer"])
                return self.send_data(json.dumps(dict(buyer=buyer)).encode())
            if path.path == "/onboarding":
                req = json.loads(body)
                pref = ledger.save_onboarding(ledger.DATABASE, req.get("showOnStart"))
                return self.send_data(json.dumps(pref).encode())
            if path.path == "/school":
                request = json.loads(body)
                if request.get("action") == "generic_template":
                    return self.send_data(
                        generic_blank_bytes(),
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                if request.get("action") == "suggest":
                    if not guide_path().is_file():
                        raise ValueError("当前未上传报销指南 PDF，请先上传本校指南后再提取规则建议")
                    return self.send_data(json.dumps(dict(rules=guide_rules()),
                                                      ensure_ascii=False).encode())
                if request.get("action") == "export":
                    profile = ledger.school(ledger.DATABASE)
                    toc = load_custom_toc()
                    buf = io.BytesIO()
                    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
                        bundle.writestr("school.json", json.dumps({
                            "name": profile["name"],
                            "buyer": profile["buyer"],
                            "buyerAliases": profile["buyerAliases"],
                            "guideUrl": profile["guideUrl"],
                            "rules": profile["rules"],
                        }, ensure_ascii=False, indent=2))
                        if toc is not None:
                            bundle.writestr("toc.json", json.dumps(toc, ensure_ascii=False, indent=2))
                        if CUSTOM_GUIDE.is_file():
                            bundle.writestr("报销指南.pdf", CUSTOM_GUIDE.read_bytes())
                        if CUSTOM_TEMPLATE.is_file():
                            bundle.writestr("材料出入库模板.docx", CUSTOM_TEMPLATE.read_bytes())
                    return self.send_data(buf.getvalue(), "application/zip")
                if request.get("action") == "import":
                    archive = base64.b64decode(request["bundle"])
                    profile, missing = import_school_bundle(archive)
                    resp = school_response(profile)
                    resp["missing"] = missing
                    return self.send_data(json.dumps(resp, ensure_ascii=False).encode())
                if "guideToc" in request:
                    if request["guideToc"] is None:
                        CUSTOM_TOC.unlink(missing_ok=True)
                    else:
                        toc = ledger.clean_toc(request["guideToc"])
                        SCHOOL_DIR.mkdir(parents=True, exist_ok=True)
                        temp = CUSTOM_TOC.with_suffix(".tmp")
                        temp.write_text(json.dumps(toc, ensure_ascii=False, indent=2), "utf-8")
                        temp.replace(CUSTOM_TOC)
                if request.get("guide") is not None:
                    data = base64.b64decode(request["guide"]) if request["guide"] else b""
                    if data:
                        if len(data) > 50*1024*1024:
                            raise ValueError("指南超过 50 MB，请先压缩或拆分后再上传")
                        with pdf_lock:
                            if page_count(data) < 1:
                                raise ValueError("无法读取该 PDF，请确认未加密且未损坏")
                        SCHOOL_DIR.mkdir(parents=True, exist_ok=True)
                        temp = CUSTOM_GUIDE.with_suffix(".tmp")
                        temp.write_bytes(data)
                        temp.replace(CUSTOM_GUIDE)
                    else:
                        CUSTOM_GUIDE.unlink(missing_ok=True)
                    guide_text.cache_clear()
                if request.get("template") is not None:
                    data = base64.b64decode(request["template"]) if request["template"] else b""
                    if data:
                        if len(data) > 32*1024*1024:
                            raise ValueError("模板超过 32 MB，请检查文件内容")
                        validate_template(data, ledger.school(ledger.DATABASE)["name"] or "校验")
                        SCHOOL_DIR.mkdir(parents=True, exist_ok=True)
                        temp = CUSTOM_TEMPLATE.with_suffix(".tmp")
                        temp.write_bytes(data)
                        temp.replace(CUSTOM_TEMPLATE)
                    else:
                        CUSTOM_TEMPLATE.unlink(missing_ok=True)
                if any(request.get(k) is not None for k in ("name", "rules", "buyerAliases", "guideUrl")):
                    ledger.save_school(ledger.DATABASE, request)
                return self.send_data(json.dumps(school_response(), ensure_ascii=False).encode())
            if path.path == "/product-name":
                name = ledger.save_name(ledger.DATABASE, json.loads(body))
                return self.send_data(json.dumps(dict(name=name)).encode())
            if path.path == "/workflow":
                payload = json.loads(body)
                work = ledger.save_work(ledger.DATABASE, payload)
                try:
                    invoice_archive.recategorize_invoice(ledger, ledger.DATABASE, payload["invoiceNo"], work)
                except OSError:
                    pass
                return self.send_data(json.dumps(work).encode())
            if path.path == "/entry":
                bill = json.loads(body)
                entry = ledger.record(ledger.DATABASE, bill)
                return self.send_data(json.dumps(dict(entry=entry,entryConflict=bill.get("entryConflict",""))).encode())
            if path.path == "/word":
                request = json.loads(body)
                seen = set()
                current = {r["invoiceNo"]: r["work"].get("state") for r in ledger.history(ledger.DATABASE)["records"]}
                for b in request["bills"]:
                    no = b.get("invoiceNo")
                    if not no or no in seen or current.get(no) in ("已报销", "已红冲") or b.get("credit"):
                        raise ValueError("请核对缺失、重复、已报销或红冲的发票号码")
                    seen.add(no)
                template = base64.b64decode(request["template"]) if request.get("template") else None
                if template is None and CUSTOM_TEMPLATE.is_file():
                    template = CUSTOM_TEMPLATE.read_bytes()
                result = generate(
                    request["bills"], request["project"], request["dates"],
                    template, ledger.school(ledger.DATABASE)["name"],
                    include_all=bool(request.get("includeAll")),
                )
                return self.send_data(result, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
            if path.path == "/reference":
                with pdf_lock:
                    pages = page_count(body)
                digest = hashlib.sha256(body).hexdigest()
                orig_name = unquote(self.headers.get("X-File-Name", "")).strip()
                archived = invoice_archive.store_file(
                    ledger, ledger.DATABASE, body, orig_name, [], pages=pages
                )
                return self.send_data(json.dumps(dict(
                    pages=pages, digest=digest,
                    archiveDigest=archived["digest"], archivePath=archived["path"],
                    archiveCategory=archived["category"],
                ), ensure_ascii=False).encode())
            if path.path == "/archive/preview":
                req = json.loads(body)
                data, arch = invoice_archive.read_archived_bytes(ledger, ledger.DATABASE, req.get("digest", ""))
                page_idx = int(req.get("page", 0))
                if page_idx < 0 or page_idx >= max(1, arch.get("pages", 1)):
                    raise ValueError("预览页码超出范围")
                with pdf_lock:
                    im = render(data, page_idx, 1900)
                buf = io.BytesIO()
                im.save(buf, format="JPEG", quality=91)
                return self.send_data(buf.getvalue(), "image/jpeg")
            if path.path == "/preview":
                with pdf_lock:
                    im = render(body, int(path.query), 1900)
                buf = io.BytesIO()
                im.save(buf, format="JPEG", quality=91)
                return self.send_data(buf.getvalue(), "image/jpeg")
            if path.path == "/import-state":
                request = json.loads(body)
                state = reader.status(request["key"], request.get("cancel", False))
                return self.send_data(json.dumps(state).encode())
            if path.path == "/read":
                results = reader.read(body, path.query)
                if results is None:
                    return self.send_data(b'{"cancelled":true}')
                orig_name = unquote(self.headers.get("X-File-Name", "")).strip()
                with pdf_lock:
                    try:
                        total_pages = page_count(body)
                    except Exception:
                        total_pages = max(1, len(results))
                archived = invoice_archive.store_file(
                    ledger, ledger.DATABASE, body, orig_name, results, pages=total_pages
                )
                for item in results:
                    item["archiveDigest"] = archived["digest"]
                    item["archivePath"] = archived["path"]
                    item["archiveCategory"] = archived["category"]
                    item["archivePages"] = archived["pages"]
                    if not item.get('attachment'):
                        item["entry"] = ledger.record(ledger.DATABASE, item)
                return self.send_data(json.dumps({"pagesRead": results, "archived": archived}, ensure_ascii=False).encode())
            self.send_error(404)
        except ConnectionError:
            return
        except Exception as exc:
            msg = ("无法生成，请检查模板、日期及明细" if path.path == "/word" else
                   "无法读取此文件，请检查是否加密、损坏或格式不受支持")
            if isinstance(exc, ledger.sqlite3.Error) or path.path in ("/history", "/buyer", "/school", "/entry", "/workflow", "/product-name"):
                msg = "本地票号数据库读写失败，请检查文件权限和磁盘空间"
            if isinstance(exc, ValueError) and any("\u4e00" <= c <= "\u9fff" for c in str(exc)):
                msg = str(exc)
            self.send_data(msg.encode(), "text/plain; charset=utf-8", 400)


def serve():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.host = "127.0.0.1:"+str(server.server_port)
    url = "http://"+server.host+"/"
    print("本机发票填表工具已启动。请保持本窗口开启，完成后关闭即可退出。", flush=True)
    print(url, flush=True)
    webbrowser.open(url)
    server.serve_forever()


if __name__ == "__main__":
    serve()
