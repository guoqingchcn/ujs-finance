"""Automatically organize selected invoice files by date and expense category."""
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import hashlib
import os
from pathlib import Path
import re
import shutil

from invoices import KINDS, is_pdf, page_count

ARCHIVE_ROOT = Path(__file__).resolve().parent.parent / "发票"
ALLOWED_EXTS = {".pdf", ".jpg", ".jpeg", ".jfif", ".png", ".webp", ".bmp"}
WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def detect_extension(original_name, data):
    ext = Path(original_name or "").suffix.lower()
    if ext in ALLOWED_EXTS:
        return ext
    if is_pdf(data):
        return ".pdf"
    if data[:2] == b"\xff\xd8":
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:2] == b"BM":
        return ".bmp"
    return ".bin"


def sanitize_segment(text, limit=80, fallback="未命名"):
    cleaned = INVALID_CHARS.sub("_", (text or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if not cleaned:
        cleaned = fallback
    if len(cleaned) > limit:
        cleaned = cleaned[:limit].rstrip(" .") or fallback
    if cleaned.upper() in WINDOWS_RESERVED:
        cleaned = "_" + cleaned
    return cleaned


def _amount_fen(value):
    try:
        text = str(value or "").strip().replace(",", "")
        if not text:
            return 0
        return abs(int(Decimal(text) * 100))
    except (InvalidOperation, ValueError):
        return 0


def bill_category(bill, work_kinds=None):
    """Determine the primary expense category for a single invoice."""
    work_kinds = work_kinds or {}
    items = list(bill.get("rows") or []) + list(bill.get("fees") or [])
    if not items:
        items = list(bill.get("items") or [])
    totals = defaultdict(int)
    order = []
    for item in items:
        slot = str(item.get("slot", ""))
        kind = work_kinds.get(slot) or item.get("rememberedKind") or item.get("suggested") or "普通材料"
        if kind not in KINDS:
            kind = "普通材料"
        if kind not in order:
            order.append(kind)
        totals[kind] += _amount_fen(item.get("amount"))
    if not order:
        return "待核对"
    non_delivery = [k for k in order if k != "运费配送"]
    candidates = non_delivery or order
    if len(candidates) == 1:
        return candidates[0]
    best = max(candidates, key=lambda k: (totals[k], -candidates.index(k)))
    return best


def resolve_category(results, work_kinds=None):
    """Determine the folder category for a whole uploaded file (1 or many pages)."""
    bills = [r for r in results if not r.get("attachment")]
    if not bills:
        return "附件与未识别"
    categories = [bill_category(b, work_kinds if len(bills) == 1 else None) for b in bills]
    unique = list(dict.fromkeys(categories))
    if len(unique) == 1:
        return unique[0]
    if len(bills) > 1:
        # Multi-invoice merged PDF containing different expense types.
        non_pending = [c for c in unique if c != "待核对"]
        if len(non_pending) == 1:
            return non_pending[0]
        return "多票合并"
    return unique[0]


def build_filename(original_name, results, data):
    ext = detect_extension(original_name, data)
    orig_stem = Path(original_name or "").stem
    bills = [r for r in results if not r.get("attachment")]
    if not bills:
        stem = sanitize_segment(orig_stem, 80, "附件")
        return stem + ext
    if len(bills) > 1:
        stem = sanitize_segment(orig_stem, 68, "合并发票")
        return f"{stem}_{len(bills)}张票{ext}"
    bill = bills[0]
    parts = []
    invoice_no = str(bill.get("invoiceNo") or "").strip()
    if invoice_no:
        parts.append(invoice_no)
    rows = bill.get("rows") or []
    first_item = next((r.get("name", "").strip() for r in rows if r.get("name", "").strip()), "")
    if not first_item:
        fees = bill.get("fees") or []
        first_item = next((r.get("name", "").strip() for r in fees if r.get("name", "").strip()), "")
    label = first_item or str(bill.get("sellerName") or "").strip()
    if label:
        parts.append(sanitize_segment(label, 28, ""))
    total = str(bill.get("total") or "").strip()
    if total:
        parts.append(f"{total}元")
    if parts:
        stem = sanitize_segment("_".join(p for p in parts if p), 80, "发票")
    else:
        stem = sanitize_segment(orig_stem, 80, "发票")
    return stem + ext


def day_folder(root, day):
    """Build <root>/<YYYY>年/<M>.<D> matching the workspace convention."""
    return Path(root) / f"{day.year}年" / f"{day.month}.{day.day}"


def _resolve_within(root, rel_path):
    base = Path(root).resolve()
    target = (base / rel_path).resolve()
    if not target.is_relative_to(base):
        raise ValueError("归档路径超出允许目录")
    return target


def _unique_target(folder, filename, digest):
    candidate = folder / filename
    stem, ext = Path(filename).stem, Path(filename).suffix
    seq = 2
    while candidate.exists():
        if candidate.is_file() and not candidate.is_symlink():
            try:
                if hashlib.sha256(candidate.read_bytes()).hexdigest() == digest:
                    return candidate, True
            except OSError:
                pass
        candidate = folder / f"{stem}-{seq}{ext}"
        seq += 1
    return candidate, False


def _cleanup_empty_parents(path, stop_at):
    stop = Path(stop_at).resolve()
    current = Path(path).resolve()
    while current != stop and current.is_relative_to(stop):
        try:
            current.rmdir()
        except OSError:
            break
        current = current.parent


def _write_atomic(target, data):
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(data)
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)


def store_file(db_module, db_path, data, original_name, results, root=None, today=None, pages=None):
    """Archive raw bytes under 发票/<YYYY>年/<M>.<D>/<名目>/ and record metadata."""
    root = (Path(root) if root is not None else ARCHIVE_ROOT).resolve()
    root.mkdir(parents=True, exist_ok=True)
    day = today if isinstance(today, date) else date.today()
    digest = hashlib.sha256(data).hexdigest()
    category = sanitize_segment(resolve_category(results), 30, "待核对")
    filename = build_filename(original_name, results, data)
    if pages is None:
        try:
            pages = max(1, page_count(data))
        except Exception:
            pages = max(1, len(results) if results else 1)

    existing = db_module.get_archive(db_path, digest)
    if existing:
        try:
            old_target = _resolve_within(root, existing["path"])
        except ValueError:
            old_target = None
        if old_target is not None and old_target.is_file() and not old_target.is_symlink():
            # Keep existing archived copy; upgrade category folder if previously uncategorized.
            old_cat = existing.get("category", "")
            if old_cat in ("附件与未识别", "待核对") and category not in ("附件与未识别", "待核对"):
                old_day = date.fromisoformat(existing["day"]) if existing.get("day") else day
                dest_dir = day_folder(root, old_day) / category
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest, same = _unique_target(dest_dir, filename, digest)
                if not same and dest != old_target:
                    shutil.move(str(old_target), str(dest))
                    _cleanup_empty_parents(old_target.parent, root)
                elif same and dest != old_target:
                    old_target.unlink(missing_ok=True)
                    _cleanup_empty_parents(old_target.parent, root)
                rel = dest.resolve().relative_to(root).as_posix()
                db_module.save_archive(
                    db_path, digest, rel, original_name or existing["name"],
                    category, old_day.isoformat(), max(pages, existing.get("pages", 1))
                )
                return dict(digest=digest, path=rel, category=category,
                            pages=max(pages, existing.get("pages", 1)), reused=True)
            return dict(digest=digest, path=existing["path"], category=old_cat or category,
                        pages=existing.get("pages", pages), reused=True)

    dest_dir = day_folder(root, day) / category
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest, same = _unique_target(dest_dir, filename, digest)
    if not same:
        _write_atomic(dest, data)
    rel = dest.resolve().relative_to(root).as_posix()
    db_module.save_archive(
        db_path, digest, rel, original_name or dest.name, category, day.isoformat(), pages
    )
    return dict(digest=digest, path=rel, category=category, pages=pages, reused=False)


def recategorize_invoice(db_module, db_path, invoice_no, work, root=None):
    """Move an archived single-invoice file when the user changes its category."""
    root = (Path(root) if root is not None else ARCHIVE_ROOT).resolve()
    info = db_module.invoice_archive_context(db_path, invoice_no)
    if not info or not info.get("single") or not info.get("archive"):
        return None
    arch = info["archive"]
    new_cat = sanitize_segment(bill_category(info["bill"], work.get("kinds") or {}), 30, "待核对")
    if new_cat == arch["category"]:
        return arch["path"]
    try:
        old_target = _resolve_within(root, arch["path"])
    except ValueError:
        return None
    if not old_target.is_file() or old_target.is_symlink():
        return None
    try:
        arch_day = date.fromisoformat(arch["day"])
    except ValueError:
        arch_day = date.today()
    dest_dir = day_folder(root, arch_day) / new_cat
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest, same = _unique_target(dest_dir, old_target.name, arch["digest"])
    if not same and dest != old_target:
        shutil.move(str(old_target), str(dest))
        _cleanup_empty_parents(old_target.parent, root)
    elif same and dest != old_target:
        old_target.unlink(missing_ok=True)
        _cleanup_empty_parents(old_target.parent, root)
    rel = dest.resolve().relative_to(root).as_posix()
    db_module.save_archive(
        db_path, arch["digest"], rel, arch["name"], new_cat, arch_day.isoformat(), arch["pages"]
    )
    return rel


def read_archived_bytes(db_module, db_path, digest, root=None):
    """Safely load archived file bytes by digest."""
    if not re.fullmatch(r"[0-9a-f]{64}", str(digest or "")):
        raise ValueError("无效的归档文件标识")
    arch = db_module.get_archive(db_path, digest)
    if not arch:
        raise ValueError("该记录尚未归档原票文件")
    root = Path(root) if root is not None else ARCHIVE_ROOT
    target = _resolve_within(root, arch["path"])
    if not target.is_file() or target.is_symlink():
        raise ValueError("归档原票文件不存在或已被移动：" + arch["path"])
    return target.read_bytes(), arch
