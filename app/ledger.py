"""Offline history of invoice entries. Amounts are stored as integer fen."""
from contextlib import contextmanager
from datetime import date, datetime
import os
from pathlib import Path
import re
import sqlite3
import json
import unicodedata
from uuid import uuid4

from invoices import number, KINDS, classify, is_delivery

STATES = ("待整理", "待补材料", "待提交", "已提交", "已报销", "已退回", "已红冲")

DATABASE = Path(__file__).resolve().parent.parent / "docs" / "data" / "invoices.sqlite3"
DEFAULT_BUYER = ""
DEFAULT_SCHOOL = "江苏大学"
RULE_AMOUNTS = {
    "thresholdFen": 100000,
    "invoiceDeadlineMonths": 12,
    "eventDeadlineMonths": 3,
    "travelHardDeadlineMonths": 6,
    "directApprovalFen": 200000,
    "contractFen": 2000000,
    "researchContractFen": 5000000,
    "researchMandatoryContractFen": 20000000,
    "instrumentContractFen": 50000000,
    "researchApprovalFen": 10000000,
    "horizontalLaborApprovalFen": 3000000,
    "rentalContractFen": 500000,
    "businessReceptionApprovalFen": 500000,
    "softwareAssetFen": 1000000,
    "furnitureAssetFen": 2000000,
    "overtimeMealFen": 4000,
    "officialMealFen": 12000,
    "localOfficialMealFen": 8000,
    "businessMealFen": 15000,
    "localBusinessMealFen": 10000,
    "simpleMealFen": 10000,
    "meetingDayFen": 55000,
    "meetingLodgingDeductionFen": 34000,
    "meetingMealDeductionFen": 13000,
}
RULE_FLAGS = {"chemicalWarning": True, "builtinRules": True}
RULE_LISTS = {
    "researchFundPrefixes": ["16", "17", "18", "81", "82", "83", "84", "85"],
    "centralFundPrefixes": ["160", "161", "162", "81"],
}
DEFAULT_RULES = {**RULE_AMOUNTS, **RULE_FLAGS, **{k: list(v) for k, v in RULE_LISTS.items()}, "requiredDocs": {}}
DEFAULT_GUIDE_URL = "https://cwc.ujs.edu.cn/content.jsp?urltype=news.NewsContentUrl&wbtreeid=1094&wbnewsid=6469"


def _default_edition_is_generic():
    """Detect whether the current installation is a neutral generic distribution."""
    env_edition = os.environ.get("REIMB_EDITION", "").strip().lower()
    if env_edition == "generic":
        return True
    if env_edition == "ujs":
        return False
    docs_dir = Path(__file__).resolve().parent.parent / "docs"
    return (docs_dir / "edition.json").is_file() and _read_edition_mode(docs_dir) == "generic"


def _read_edition_mode(docs_dir):
    try:
        info = json.loads((docs_dir / "edition.json").read_text("utf-8"))
        return info.get("edition", "")
    except Exception:
        return ""


def default_profile_values():
    """Return neutral defaults in generic edition, or UJS defaults in standard edition."""
    if _default_edition_is_generic():
        rules = {**RULE_AMOUNTS, "chemicalWarning": True, "builtinRules": False,
                 "researchFundPrefixes": [], "centralFundPrefixes": [], "requiredDocs": {}}
        return dict(name="", buyer="", buyerAliases=[], guideUrl="", rules=rules, edition="generic")
    rules = {**RULE_AMOUNTS, **RULE_FLAGS,
             "researchFundPrefixes": list(RULE_LISTS["researchFundPrefixes"]),
             "centralFundPrefixes": list(RULE_LISTS["centralFundPrefixes"]),
             "requiredDocs": {}}
    return dict(name=DEFAULT_SCHOOL, buyer=DEFAULT_BUYER, buyerAliases=[], guideUrl=DEFAULT_GUIDE_URL,
                rules=rules, edition="ujs")


def _clean_str_list(items, max_items=30, max_len=60):
    if not isinstance(items, list):
        raise ValueError("列表字段格式错误")
    out = []
    seen = set()
    for raw in items:
        if not isinstance(raw, str):
            raise ValueError("列表项需为文本")
        val = raw.strip()[:max_len]
        if val and val not in seen:
            seen.add(val)
            out.append(val)
    return out[:max_items]


def _clean_url(value):
    url = str(value or "").strip()
    if not url:
        return ""
    if len(url) > 500 or not re.match(r"^https?://", url, re.IGNORECASE):
        raise ValueError("官网链接需以 http:// 或 https:// 开头")
    return url


def clean_toc(raw):
    """Validate optional guide TOC and printed page offset structure."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("指南目录 toc.json 格式错误")
    offset = raw.get("pageOffset", 0)
    if isinstance(offset, bool) or not isinstance(offset, int) or not -50 <= offset <= 50:
        raise ValueError("指南页码偏移需为 -50 至 50 的整数")
    chapters = raw.get("chapters", [])
    if not isinstance(chapters, list) or len(chapters) > 200:
        raise ValueError("指南章节列表格式错误")
    clean_chapters = []
    for entry in chapters:
        if (not isinstance(entry, (list, tuple)) or len(entry) != 2
                or isinstance(entry[0], bool) or not isinstance(entry[0], int)
                or entry[0] < 0 or entry[0] > 5000
                or not isinstance(entry[1], str) or not entry[1].strip()):
            raise ValueError("指南章节条目需为 [页码索引, 章节标题]")
        clean_chapters.append([entry[0], entry[1].strip()[:80]])
    return dict(pageOffset=offset, chapters=clean_chapters)


@contextmanager
def connect(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=12)
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS changes (id INTEGER PRIMARY KEY,invoice TEXT,stamp TEXT,info TEXT);
                CREATE TABLE IF NOT EXISTS recycle (id INTEGER PRIMARY KEY AUTOINCREMENT,invoice TEXT,stamp TEXT,info TEXT);
                CREATE TABLE IF NOT EXISTS entries (
                    id INTEGER PRIMARY KEY, token TEXT UNIQUE NOT NULL,
                    invoice TEXT NOT NULL, issued TEXT NOT NULL,
                    seller TEXT NOT NULL, fen INTEGER NOT NULL, entered TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS by_invoice ON entries(invoice);
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS details (
                    token TEXT PRIMARY KEY, info TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS workflow (
                    invoice TEXT PRIMARY KEY, info TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS products (
                    product TEXT PRIMARY KEY, alias TEXT, kind TEXT
                );
                CREATE TABLE IF NOT EXISTS archives (
                    digest TEXT PRIMARY KEY,
                    path TEXT NOT NULL,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL,
                    day TEXT NOT NULL,
                    pages INTEGER NOT NULL DEFAULT 1,
                    updated TEXT NOT NULL
                );
            """)
            yield db
    finally:
        db.close()


def save_archive(path, digest, rel_path, name, category, day, pages):
    now = datetime.now().isoformat(timespec="seconds")
    with connect(path) as db:
        db.execute(
            """INSERT INTO archives(digest,path,name,category,day,pages,updated)
               VALUES (?,?,?,?,?,?,?)
               ON CONFLICT(digest) DO UPDATE SET
               path=excluded.path,name=excluded.name,category=excluded.category,
               day=excluded.day,pages=excluded.pages,updated=excluded.updated""",
            (digest, rel_path, name, category, day, int(pages or 1), now),
        )


def get_archive(path, digest):
    with connect(path) as db:
        row = db.execute(
            "SELECT digest,path,name,category,day,pages,updated FROM archives WHERE digest=?",
            (digest,),
        ).fetchone()
    return dict(row) if row else None


def invoice_archive_context(path, invoice_no):
    """Return archive metadata and whether this archived file belongs to a single invoice."""
    with connect(path) as db:
        row = db.execute(
            """SELECT e.token, d.info FROM entries e
               LEFT JOIN details d ON d.token=e.token
               WHERE e.invoice=? ORDER BY e.id DESC LIMIT 1""",
            (invoice_no,),
        ).fetchone()
        if not row or not row[1]:
            return None
        detail = json.loads(row[1])
        digest = detail.get("archiveDigest")
        if not digest:
            return None
        arch = db.execute(
            "SELECT digest,path,name,category,day,pages,updated FROM archives WHERE digest=?",
            (digest,),
        ).fetchone()
        if not arch:
            return None
        others = db.execute(
            """SELECT DISTINCT e.invoice FROM entries e
               JOIN details d ON d.token=e.token
               WHERE d.info LIKE ?""",
            (f'%"archiveDigest": "{digest}"%',),
        ).fetchall()
        invoices = {r[0] for r in others}
        single = len(invoices) <= 1 and not detail.get("sourcePages")
        return dict(archive=dict(arch), bill=detail, single=single)


def get_onboarding(path):
    """Persisted preference for whether the step-by-step guide auto-opens on startup."""
    with connect(path) as db:
        row = db.execute("SELECT value FROM settings WHERE key='onboarding'").fetchone()
    if not row:
        return dict(showOnStart=True)
    try:
        data = json.loads(row[0])
    except ValueError:
        return dict(showOnStart=True)
    return dict(showOnStart=bool(data.get("showOnStart", True)))


def save_onboarding(path, show_on_start):
    if not isinstance(show_on_start, bool):
        raise ValueError("引导说明选项需为是或否")
    payload = dict(showOnStart=show_on_start)
    with connect(path) as db:
        db.execute(
            "INSERT OR REPLACE INTO settings VALUES ('onboarding',?)",
            (json.dumps(payload),),
        )
    return payload


def save_buyer(path, value):
    value = (value or "").strip().upper()
    if value and not re.fullmatch(r"[A-Z0-9]{15,20}", value):
        raise ValueError("请填写 15 至 20 位的购买方标准税号")
    if not value and not _default_edition_is_generic():
        raise ValueError("请填写 15 至 20 位的购买方标准税号")
    with connect(path) as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES ('buyer',?)", (value,))
    return value


def school(path):
    """Active school profile. The buyer tax id stays a separate setting."""
    with connect(path) as db:
        row = db.execute("SELECT value FROM settings WHERE key='school'").fetchone()
        buyer = db.execute("SELECT value FROM settings WHERE key='buyer'").fetchone()
    defaults = default_profile_values()
    profile = dict(
        name=defaults["name"],
        buyerAliases=list(defaults["buyerAliases"]),
        guideUrl=defaults["guideUrl"],
        rules=json.loads(json.dumps(defaults["rules"])),
        edition=defaults["edition"],
    )
    if row:
        try:
            data = json.loads(row[0])
        except ValueError:
            data = {}
        if isinstance(data.get("name"), str):
            trimmed = data["name"].strip()[:30]
            if trimmed or defaults["edition"] == "generic":
                profile["name"] = trimmed
        if isinstance(data.get("buyerAliases"), list):
            profile["buyerAliases"] = [str(x).strip()[:60] for x in data["buyerAliases"] if isinstance(x, str) and x.strip()][:30]
        if isinstance(data.get("guideUrl"), str):
            url = data["guideUrl"].strip()
            if not url or re.match(r"^https?://", url, re.IGNORECASE):
                profile["guideUrl"] = url
        rules = data.get("rules") if isinstance(data.get("rules"), dict) else {}
        for key in DEFAULT_RULES:
            if key not in rules:
                continue
            if key == "requiredDocs" and isinstance(rules[key], dict):
                profile["rules"][key] = rules[key]
            elif key in RULE_LISTS and isinstance(rules[key], list):
                profile["rules"][key] = [str(x).strip()[:20] for x in rules[key] if isinstance(x, str) and x.strip()][:50]
            elif key in RULE_AMOUNTS or key in RULE_FLAGS:
                profile["rules"][key] = rules[key]
    profile["buyer"] = buyer[0] if buyer else defaults["buyer"]
    return profile


def save_school(path, data):
    previous = school(path)
    name = (data.get("name") if data.get("name") is not None else previous["name"]).strip()
    if not 1 <= len(name) <= 30:
        raise ValueError("请填写 1 至 30 个字的学校名称")
    buyer_aliases = previous["buyerAliases"]
    if data.get("buyerAliases") is not None:
        buyer_aliases = _clean_str_list(data["buyerAliases"], max_items=30, max_len=60)
    guide_url = previous["guideUrl"]
    if data.get("guideUrl") is not None:
        guide_url = _clean_url(data["guideUrl"])
    rules = json.loads(json.dumps(previous["rules"]))
    supplied = data.get("rules")
    if supplied is not None:
        if not isinstance(supplied, dict):
            raise ValueError("报销规则格式错误")
        for key, value in supplied.items():
            if key == "requiredDocs":
                if not isinstance(value, dict):
                    raise ValueError("附件清单格式错误")
                clean = {}
                for kind, labels in value.items():
                    if not isinstance(kind, str) or not isinstance(labels, list) or \
                       not all(isinstance(label, str) and label.strip() for label in labels):
                        raise ValueError("附件清单格式错误")
                    if kind.strip() and labels:
                        clean[kind.strip()] = [label.strip()[:80] for label in labels][:30]
                rules[key] = clean
            elif key in RULE_LISTS:
                rules[key] = _clean_str_list(value, max_items=50, max_len=20)
            elif key in RULE_AMOUNTS:
                if isinstance(value, bool):
                    raise ValueError("金额或期限规则需为数字")
                try:
                    amount = int(value)
                except (TypeError, ValueError):
                    raise ValueError("金额或期限规则需为数字")
                if not 0 <= amount <= 100_000_000:
                    raise ValueError("金额或期限规则超出允许范围")
                rules[key] = amount
            elif key in RULE_FLAGS:
                if not isinstance(value, bool):
                    raise ValueError("规则开关需为是或否")
                rules[key] = value
            else:
                raise ValueError("包含未知报销规则：" + key)
    payload = {
        "name": name,
        "buyerAliases": buyer_aliases,
        "guideUrl": guide_url,
        "rules": rules,
    }
    with connect(path) as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES ('school',?)",
                   (json.dumps(payload, ensure_ascii=False),))
    return dict(name=name, buyerAliases=buyer_aliases, guideUrl=guide_url, rules=rules)


def product_key(row):
    """Match only the full original item and its printed specification."""
    def normal(text):
        return "".join(unicodedata.normalize("NFKC", text).casefold().split())
    name = normal(row.get("originalName") or row["name"])
    if not name or is_delivery(name) or "�" in name or "(cid:" in name:
        return None
    return json.dumps([name, normal(row.get("model", ""))], ensure_ascii=False)


def save_name(path, data):
    alias = data["name"].strip()
    if not alias or len(alias) > 500:
        raise ValueError("材料名称不能为空或超过 500 字")
    with connect(path) as db:
        info = db.execute("SELECT info FROM details WHERE token=?", (data["entry"],)).fetchone()
        items = json.loads(info[0]).get("items", []) if info else []
        item = next((r for r in items if r["slot"] == data["slot"]), None)
        key = product_key(item) if item else None
        if not key:
            raise ValueError("没有可匹配的原始商品，名称只用于本次填表")
        db.execute("""INSERT INTO products(product,alias) VALUES (?,?)
                      ON CONFLICT(product) DO UPDATE SET alias=excluded.alias""", (key, alias))
    return alias


def remember_kinds(db, no, entry, kinds):
    old = db.execute("SELECT info FROM workflow WHERE invoice=?", (no,)).fetchone()
    previous = json.loads(old[0]).get("kinds", {}) if old else {}
    source = db.execute("""SELECT d.info FROM entries e JOIN details d ON d.token=e.token
                           WHERE invoice=? AND (? IS NULL OR e.token=?) ORDER BY e.id DESC LIMIT 1""",
                        (no, entry, entry)).fetchone()
    if not source:
        return
    for item in json.loads(source[0]).get("items", []):
        slot = item["slot"]
        if slot not in kinds or kinds[slot] == previous.get(slot):
            continue
        key = product_key(item)
        if key:
            db.execute("""INSERT INTO products(product,kind) VALUES (?,?)
                          ON CONFLICT(product) DO UPDATE SET kind=excluded.kind""", (key, kinds[slot]))


def apply_products(db, bill):
    for row in bill["rows"]:
        key = product_key(row)
        if not key:
            continue
        row["productName"] = row.get("originalName") or row["name"]
        saved = db.execute("SELECT alias,kind FROM products WHERE product=?", (key,)).fetchone()
        if not saved:
            continue
        if saved["alias"]:
            row["originalName"] = row["productName"]
            row["name"] = row["rememberedName"] = saved["alias"]
        if saved["kind"]:
            row["rememberedKind"] = saved["kind"]
        bill["confirmed"] = False


def save_work(path, data):
    no = data["invoiceNo"]
    work = data["work"]
    if not re.fullmatch(r"\d{8,20}", no) or work.get("state") not in STATES:
        raise ValueError("请先核对发票号码和报销状态")
    if not all(k in KINDS for k in work.get("kinds", {}).values()):
        raise ValueError("未知的费用分类")
    if work["state"] == "已退回" and not work.get("reason", "").strip():
        raise ValueError("请填写退回原因")
    payload = json.dumps(work, ensure_ascii=False)
    if len(payload) > 50000:
        raise ValueError("台账信息过长")
    with connect(path) as db:
        if not db.execute("SELECT 1 FROM entries WHERE invoice=?", (no,)).fetchone():
            raise ValueError("请先登记有效票号")
        old=db.execute("SELECT info FROM workflow WHERE invoice=?",(no,)).fetchone()
        log_change(db,no,json.loads(old[0]) if old else {},work)
        remember_kinds(db, no, data.get("entry"), work.get("kinds", {}))
        db.execute("INSERT OR REPLACE INTO workflow VALUES (?,?)", (no, payload))
    return work


def record(path, bill):
    """One token per import. Correcting metadata must not increment its count."""
    token = bill.get("entry") or uuid4().hex
    no = bill.get("invoiceNo", "").strip()
    day = bill.get("issueDate", "")
    seller = bill.get("sellerId", "").strip().upper()
    try:
        day = date.fromisoformat(day).isoformat()
    except ValueError:
        day = ""
    if not re.fullmatch(r"[0-9A-Z]{15,20}", seller):
        seller = ""
    try:
        value = str(bill.get("total", "")).strip()
        fen = int(number(value.removeprefix("-"))*100) * (-1 if value.startswith("-") else 1)
    except ValueError:
        fen = 0
    with connect(path) as db:
        db.execute('BEGIN IMMEDIATE')
        bill.pop('entryConflict',None)
        existing=db.execute("SELECT invoice,issued,fen,seller FROM entries WHERE token=?",(token,)).fetchone()
        # Submitted entries and claim-only placeholders must retain their original identity.
        if existing:
            profile=db.execute("SELECT info FROM workflow WHERE invoice=?",(existing[0],)).fetchone()
            work=json.loads(profile[0]) if profile else {}
            if (work.get('claim') or work.get('state') in ('已报销','已红冲','已提交')) and (
                existing[0]!=no or existing[1]!=day or existing[2]!=fen or (existing[3] and existing[3]!=seller)):
                bill['entryConflict']='原票已关联报销记录，票号、日期、金额或销售方改动未保存。请恢复原信息。'
                return token
        if re.fullmatch(r'[0-9]{8,20}',no):
            prior=db.execute("""SELECT issued,fen,seller,token FROM entries WHERE invoice=? AND token<>?
                                ORDER BY id DESC LIMIT 1""",(no,token)).fetchone()
            if prior:
                # Legacy callers may send only the amount. Never clear known fields on a repeat.
                if 'issueDate' not in bill:
                    day=prior[0]
                if 'sellerId' not in bill:
                    seller=prior[2]
                mismatch=[title for title,a,b in (('日期',prior[0],day),('价税合计',prior[1],fen),
                          ('销售方税号',prior[2],seller)) if a and a!=b]
                if mismatch:
                    bill['entryConflict']='同票号的'+'、'.join(mismatch)+'与台账不符。本次未写入，请核对原件或移除本票。'
                    return token
        if ("rows" in bill or bill.get('retryOriginal')) and no:
            # Upgrade a provisional application entry when its actual invoice arrives.
            stub=db.execute("SELECT token FROM entries WHERE invoice=? AND issued=? AND fen=? AND token LIKE 'claim-%'",(no,day,fen)).fetchone()
            if stub:
                db.execute("DELETE FROM details WHERE token=?",(stub[0],))
                db.execute("DELETE FROM entries WHERE token=?",(stub[0],))
        if "rows" in bill:
            if not bill.get("manual"):
                apply_products(db, bill)
            prev_row = db.execute("SELECT info FROM details WHERE token=?", (token,)).fetchone()
            prev_info = json.loads(prev_row[0]) if prev_row else {}
            info = dict(sellerName=bill.get("sellerName",""), buyerName=bill.get("buyerName",""),
                        ticket=bill.get("ticket",""),credit=bill.get("credit",False),
                        items=[dict(name=r.get("originalName") or r["name"], model=r["model"],
                                    source=r.get("source",""),unit=r.get("unit",""),
                                    qty=r.get("qty",""),amount=r.get("amount",""),
                                    suggested=r["suggested"], slot=r["slot"],
                                    rememberedKind=r.get("rememberedKind"))
                               for r in bill["rows"] + bill.get("fees", [])])
            for key in ("archiveDigest", "sourcePage", "sourcePages"):
                val = bill.get(key) if bill.get(key) is not None else prev_info.get(key)
                if val is not None and val != "":
                    info[key] = val
            db.execute("INSERT OR REPLACE INTO details VALUES (?,?)", (token, json.dumps(info)))
        if re.fullmatch(r"[0-9]{8,20}", no):
            if "rows" not in bill and "buyerName" in bill:
                old = db.execute("SELECT info FROM details WHERE token=?", (token,)).fetchone()
                info = json.loads(old[0]) if old else {}
                info.update(buyerName=bill.get("buyerName",""),sellerName=bill.get("sellerName",""))
                db.execute("INSERT OR REPLACE INTO details VALUES (?,?)", (token, json.dumps(info)))
            db.execute("""
                INSERT INTO entries(token,invoice,issued,seller,fen,entered) VALUES (?,?,?,?,?,?)
                ON CONFLICT(token) DO UPDATE SET
                invoice=excluded.invoice,issued=excluded.issued,seller=excluded.seller,fen=excluded.fen
            """, (token, no, day, seller, fen, datetime.now().isoformat(timespec="seconds")))
        elif bill.get("entry"):
            db.execute("DELETE FROM entries WHERE token=?", (token,))
    return token


def history(path, current=()):
    """Select the newest occurrence of each number outside the open batch."""
    with connect(path) as db:
        db.execute("CREATE TEMP TABLE active(token TEXT PRIMARY KEY)")
        db.executemany("INSERT OR IGNORE INTO active VALUES (?)", ((token,) for token in current if token))
        records = [dict(row) for row in db.execute("""
            WITH tally AS (
                SELECT invoice, count(*) AS times, min(entered) AS first,
                       max(id) AS latest, count(active.token) AS in_batch,
                       max(CASE WHEN active.token IS NULL THEN id END) AS previous
                FROM entries LEFT JOIN active USING(token) GROUP BY invoice
            )
            SELECT t.invoice AS invoiceNo, t.times, t.first, t.times-t.in_batch AS prior,
                   last.entered AS lastSeen, last.issued AS issueDate, last.seller AS sellerId, last.fen AS fen,
                   old.issued AS priorDay, old.seller AS priorSeller, old.fen AS priorFen,
                   old.entered AS priorTime, d.info AS detail, w.info AS profile
            FROM tally t JOIN entries last ON last.id=t.latest
            LEFT JOIN details d ON d.token=last.token
            LEFT JOIN workflow w ON w.invoice=t.invoice
            LEFT JOIN entries old ON old.id=t.previous ORDER BY last.id DESC
        """)]
        products = {
            r["product"]: r["alias"]
            for r in db.execute("SELECT product,alias FROM products WHERE alias IS NOT NULL AND alias<>''")
        }
        for row in records:
            row.update(json.loads(row.pop("detail") or "{}"))
            for item in row.get("items", []):
                if "数据采集卡" in item["name"] and item["suggested"] == "仪器设备":
                    item["suggested"] = classify(item["name"])
                key = product_key(item)
                alias = products.get(key) if key else None
                raw_name = item.get("name") or ""
                clean_name = re.sub(r"^\*[^*]+\*+", "", raw_name) or raw_name
                item["displayName"] = alias or clean_name
            row["work"] = json.loads(row.pop("profile") or "{}")
        archives = {
            r["digest"]: dict(r)
            for r in db.execute("SELECT digest,path,name,category,day,pages FROM archives")
        }
    import archive as arch_mod
    arch_root = Path(arch_mod.ARCHIVE_ROOT).resolve()
    for row in records:
        digest = row.get("archiveDigest")
        arch = archives.get(digest) if digest else None
        if arch:
            try:
                target = (arch_root / arch["path"]).resolve()
                exists = target.is_relative_to(arch_root) and target.is_file() and not target.is_symlink()
            except OSError:
                exists = False
            row["archivePath"] = arch["path"]
            row["archiveCategory"] = arch["category"]
            row["archiveName"] = arch["name"]
            row["archivePages"] = arch["pages"]
            sp = row.get("sourcePage")
            row["archivePage"] = (sp - 1) if isinstance(sp, int) and sp > 0 else 0
            row["hasArchive"] = exists
        else:
            row["hasArchive"] = False
    profile = school(path)
    return dict(
        buyer=profile["buyer"], school=profile["name"], buyerAliases=profile["buyerAliases"],
        guideUrl=profile["guideUrl"], edition=profile["edition"], rules=profile["rules"],
        onboarding=get_onboarding(path), records=records,
    )


def log_change(db, no, old, work):
    def snapshot(w):
        return {k:w.get(k,'') for k in ('claim','state','submitted','reason','note','project','fund','received')}
    if snapshot(old)==snapshot(work):
        return
    now=datetime.now().isoformat(timespec='seconds')
    db.execute('INSERT INTO changes(invoice,stamp,info) VALUES(?,?,?)',
               (no,now,json.dumps(dict(before=snapshot(old),after=snapshot(work)),ensure_ascii=False)))


def changes(path,no):
    with connect(path) as db:
        return [dict(stamp=row[0],**json.loads(row[1])) for row in db.execute(
            'SELECT stamp,info FROM changes WHERE invoice=? ORDER BY id DESC',(no,))]


def apply_application(path, data):
    keys=('claim','state','project','fund','owner','handler','submitted','reason')
    meta={k:str(data.get(k,'')).strip() for k in keys}
    if (not meta['claim'] or (not meta['submitted'] and not data.get('statusOnly')) or meta['state'] not in ('已提交','待提交','已退回','已报销')
            or any(len(s)>500 for s in meta.values())):
        raise ValueError('请检查流程单号、申请日期和状态')
    if meta['submitted']:
        date.fromisoformat(meta['submitted'])
    if meta['state']=='已退回' and not meta['reason']:
        raise ValueError('请填写退回原因')
    if meta['state']!='已退回':
        meta['reason']=''
    selected=data['rows']
    if not selected or len(set(r['invoiceNo'] for r in selected))!=len(selected):
        raise ValueError('请选择不重复的发票')
    created=updated=unchanged=0
    with connect(path) as db:
        db.execute('BEGIN IMMEDIATE')
        for row in selected:
            no,day,fen=row['invoiceNo'],row['issueDate'],row['fen']
            if not re.fullmatch(r'[0-9]{8,20}',no) or type(fen)!=int or not 0<fen<10**12:
                raise ValueError('请检查票号和金额')
            date.fromisoformat(day)
            prior=db.execute("""SELECT e.issued,e.fen,w.info,d.info FROM entries e
                 LEFT JOIN workflow w ON e.invoice=w.invoice LEFT JOIN details d ON e.token=d.token
                 WHERE e.invoice=? ORDER BY e.id DESC LIMIT 1""",(no,)).fetchone()
            old=json.loads(prior[2] or '{}') if prior else {}
            if (bool(prior)!=row['exists'] or old.get('state','待整理')!=row['previous']
                    or old.get('claim','')!=row['previousClaim']):
                raise ValueError('台账已变更，请重新核对匹配结果')
            if prior:
                if prior[0]!=day or prior[1]!=fen:
                    raise ValueError('票面日期或金额不一致，请核对票号尾号 '+no[-6:])
                if old.get('state') in ('已报销','已红冲') or json.loads(prior[3] or '{}').get('credit'):
                    raise ValueError('已报销或红冲的票据不可批量改写')
                if old.get('claim') and old['claim']!=meta['claim'] and not data.get('replace'):
                    raise ValueError('变更原单号前请先确认重新提交')
            else:
                if not data.get('create') or meta['state']!='已提交':
                    raise ValueError('请确认是否新增缺少原票的台账条目')
                token='claim-'+uuid4().hex
                db.execute('INSERT INTO entries(token,invoice,issued,seller,fen,entered) VALUES(?,?,?,?,?,?)',
                           (token,no,day,'',fen,datetime.now().isoformat(timespec='seconds')))
                db.execute('INSERT INTO details VALUES(?,?)',(token,json.dumps(dict(items=[],claimOnly=True,ticket=row.get('ticket','')))))
                created+=1
            if data.get('statusOnly'):
                if not prior or old.get('claim')!=meta['claim']:
                    raise ValueError('请按原流程单号更新状态')
                work=dict(old,state=meta['state'],reason=meta['reason'])
            else:
                work={**old,**{k:v for k,v in meta.items() if v or k=='reason'}}
            if work==old:
                unchanged+=1
                continue
            if old.get('received') and old['received']<work.get('submitted',''):
                raise ValueError('原到账日期早于本次申请，请先单独核对')
            log_change(db,no,old,work)
            db.execute('INSERT OR REPLACE INTO workflow VALUES (?,?)',(no,json.dumps(work,ensure_ascii=False)))
            updated+=1
    return dict(updated=updated,created=created,unchanged=unchanged)


def _delete_invoice_in_tx(db, no, times):
    entries=[list(r) for r in db.execute("""SELECT token,invoice,issued,seller,fen,entered,info
        FROM entries LEFT JOIN details USING(token) WHERE invoice=? ORDER BY id""",(no,))]
    if not entries or len(entries)!=times:
        raise ValueError('台账已变化，请刷新后再操作')
    work=db.execute('SELECT info FROM workflow WHERE invoice=?',(no,)).fetchone()
    logs=[list(r) for r in db.execute('SELECT invoice,stamp,info FROM changes WHERE invoice=? ORDER BY id',(no,))]
    saved=json.dumps([entries,work[0] if work else None,logs])
    db.execute('INSERT INTO recycle(invoice,stamp,info) VALUES (?,?,?)',(no,datetime.now().isoformat(timespec='seconds'),saved))
    db.execute('DELETE FROM details WHERE token IN (SELECT token FROM entries WHERE invoice=?)',(no,))
    for table in ('entries','workflow','changes'):
        db.execute('DELETE FROM '+table+' WHERE invoice=?',(no,))


def recycle(path, data):
    with connect(path) as db:
        db.execute('BEGIN IMMEDIATE')
        if data.get('action')=='delete':
            _delete_invoice_in_tx(db, data['invoiceNo'], data['times'])
        elif data.get('action')=='delete_batch':
            items=data.get('items') or []
            if not items or not isinstance(items,list):
                raise ValueError('请先勾选要删除的发票')
            seen=set()
            for item in items:
                no=item.get('invoiceNo')
                if not no or no in seen:
                    raise ValueError('选中的发票列表存在重复或无效票号')
                seen.add(no)
                _delete_invoice_in_tx(db, no, item.get('times'))
        elif data.get('action')=='restore':
            item=db.execute('SELECT invoice,info FROM recycle WHERE id=?',(data['id'],)).fetchone()
            if not item or db.execute('SELECT 1 FROM entries WHERE invoice=?',(item[0],)).fetchone():
                raise ValueError('记录已恢复或台账已有同号发票，未覆盖现有条目')
            entries,work,logs=json.loads(item[1])
            for *values,info in entries:
                db.execute('INSERT INTO entries(token,invoice,issued,seller,fen,entered) VALUES(?,?,?,?,?,?)',values)
                if info:
                    db.execute('INSERT INTO details VALUES(?,?)',(values[0],info))
            if work:
                db.execute('INSERT INTO workflow VALUES(?,?)',(item[0],work))
            db.executemany('INSERT INTO changes(invoice,stamp,info) VALUES(?,?,?)',logs)
            db.execute('DELETE FROM recycle WHERE id=?',(data['id'],))
        return [dict(r) for r in db.execute('SELECT id,invoice,stamp FROM recycle ORDER BY id DESC')]
