"""Safe allowlist-based local updater for the reimbursement tool.

Supports:
  - Online update from GitHub main branch zip (default when run with no args)
  - Offline update from a local .zip file (drag-and-drop onto 检查更新.cmd or pass path)
  - --check: inspect remote/local package without modifying local files
  - --rollback: restore the most recent pre-update backup

Strictly updates ONLY allowlisted program files. NEVER touches user data:
  docs/data/, docs/school-config/, 发票/, *.xlsm, *.xlsx, excel-link.json, app/runtime/.
"""
import argparse
from datetime import datetime
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from zipfile import ZipFile, BadZipFile

APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent
BACKUP_DIR = APP_DIR / ".update-backup"
MAX_BACKUPS = 3
DEFAULT_ZIP_URL = "https://github.com/guoqingchcn/ujs-finance/archive/refs/heads/main.zip"
DEFAULT_REPO_URL = "https://github.com/guoqingchcn/ujs-finance"

UPDATABLE_FILES = {
    "启动填表.cmd",
    "环境自检.cmd",
    "检查更新.cmd",
    "docs/使用说明.md",
    "app/app.py",
    "app/archive.py",
    "app/excel_link.py",
    "app/excel_link.js",
    "app/applications.py",
    "app/portal.js",
    "app/portal.css",
    "app/reader.py",
    "app/import.js",
    "app/ingest.py",
    "app/invoices.py",
    "app/offline_ocr.py",
    "app/forms.py",
    "app/ledger.py",
    "app/guide.js",
    "app/guide_reader.js",
    "app/onboarding.js",
    "app/quicklook.js",
    "app/review.js",
    "app/workflow.js",
    "app/workspace.css",
    "app/index.html",
    "app/sponsor.jpg",
    "app/self_check.py",
    "app/updater.py",
    "app/version.json",
    "app/prepare_runtime.py",
    "app/prepare.cmd",
    "app/requirements-win64.lock",
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def load_version_info(root_dir=ROOT_DIR):
    path = Path(root_dir) / "app" / "version.json"
    info = {
        "version": "unknown",
        "updated": "",
        "repo": DEFAULT_REPO_URL,
        "zipUrl": DEFAULT_ZIP_URL,
    }
    if path.is_file():
        try:
            loaded = json.loads(path.read_text("utf-8"))
            if isinstance(loaded, dict):
                info.update({k: v for k, v in loaded.items() if v})
        except Exception:
            pass
    return info


def detect_zip_prefix(names):
    """Find the common prefix inside a GitHub archive or release zip."""
    markers = ("app/app.py", "app/index.html")
    for name in names:
        norm = name.replace("\\", "/")
        for marker in markers:
            if norm == marker:
                return ""
            if norm.endswith("/" + marker):
                return norm[: -len(marker)]
    raise ValueError("压缩包不是有效的报销工具程序包（未找到 app/app.py）")


def extract_allowlisted(zip_bytes):
    """Read only allowlisted program files from zip bytes."""
    try:
        zf = ZipFile(io.BytesIO(zip_bytes))
    except BadZipFile as exc:
        raise ValueError("更新包不是有效的 .zip 文件") from exc
    with zf:
        names = [n.replace("\\", "/") for n in zf.namelist()]
        prefix = detect_zip_prefix(names)
        payload = {}
        for raw_name in zf.namelist():
            norm = raw_name.replace("\\", "/")
            if norm.endswith("/") or not norm.startswith(prefix):
                continue
            rel = norm[len(prefix):]
            if rel in UPDATABLE_FILES:
                payload[rel] = zf.read(raw_name)
    if "app/app.py" not in payload or "app/index.html" not in payload:
        raise ValueError("更新包缺少核心程序文件，已中止更新")
    return payload


def download_zip(url, timeout=30):
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "ujs-finance-updater/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def prune_backups(backup_dir, keep=MAX_BACKUPS):
    if not backup_dir.is_dir():
        return
    dirs = sorted(
        [p for p in backup_dir.iterdir() if p.is_dir()],
        key=lambda p: p.name,
        reverse=True,
    )
    for old in dirs[keep:]:
        shutil.rmtree(old, ignore_errors=True)


def write_atomic(target, data):
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".updating")
    tmp.write_bytes(data)
    os.replace(tmp, target)


def restore_backup(backup_path, root_dir=ROOT_DIR):
    """Restore files recorded in a backup manifest (and remove newly added files)."""
    root_dir = Path(root_dir)
    backup_path = Path(backup_path)
    manifest_file = backup_path / "manifest.json"
    if not manifest_file.is_file():
        raise ValueError(f"备份清单缺失：{manifest_file}")
    manifest = json.loads(manifest_file.read_text("utf-8"))
    for rel in manifest.get("added", []):
        p = root_dir / rel
        if p.is_file():
            p.unlink(missing_ok=True)
    for rel in manifest.get("updated", []):
        src = backup_path / rel
        if src.is_file():
            write_atomic(root_dir / rel, src.read_bytes())
    return manifest


def latest_backup(root_dir=ROOT_DIR):
    bdir = Path(root_dir) / "app" / ".update-backup"
    if not bdir.is_dir():
        return None
    dirs = sorted(
        [p for p in bdir.iterdir() if p.is_dir() and (p / "manifest.json").is_file()],
        key=lambda p: p.name,
        reverse=True,
    )
    return dirs[0] if dirs else None


def run_self_check(root_dir=ROOT_DIR, python_exe=None):
    root_dir = Path(root_dir)
    py = python_exe or sys.executable
    script = root_dir / "app" / "self_check.py"
    res = subprocess.run(
        [str(py), "-X", "utf8", "-B", str(script)],
        cwd=str(root_dir / "app"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return res.returncode == 0, (res.stdout + "\n" + res.stderr).strip()


def apply_update(zip_bytes, root_dir=ROOT_DIR, check_only=False, verify_fn=run_self_check):
    """Apply allowlisted updates from zip_bytes with backup, self-check, and rollback."""
    root_dir = Path(root_dir)
    payload = extract_allowlisted(zip_bytes)

    added, updated, unchanged = [], [], []
    for rel, data in sorted(payload.items()):
        target = root_dir / rel
        if not target.is_file():
            added.append(rel)
        elif sha256(target.read_bytes()) != sha256(data):
            updated.append(rel)
        else:
            unchanged.append(rel)

    new_ver = None
    if "app/version.json" in payload:
        try:
            new_ver = json.loads(payload["app/version.json"].decode("utf-8"))
        except Exception:
            new_ver = None

    lock_changed = "app/requirements-win64.lock" in updated or "app/requirements-win64.lock" in added
    summary = {
        "added": added,
        "updated": updated,
        "unchanged": unchanged,
        "newVersion": new_ver,
        "lockChanged": lock_changed,
        "backup": None,
        "rolledBack": False,
    }
    if check_only or (not added and not updated):
        return summary

    bdir = root_dir / "app" / ".update-backup"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_path = bdir / stamp
    suffix = 1
    while backup_path.exists():
        backup_path = bdir / f"{stamp}-{suffix}"
        suffix += 1
    backup_path.mkdir(parents=True, exist_ok=True)

    for rel in updated:
        src = root_dir / rel
        dst = backup_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    (backup_path / "manifest.json").write_text(
        json.dumps({"stamp": backup_path.name, "added": added, "updated": updated}, ensure_ascii=False, indent=2),
        "utf-8",
    )
    summary["backup"] = str(backup_path)

    try:
        for rel in added + updated:
            write_atomic(root_dir / rel, payload[rel])
        if verify_fn is not None:
            ok, log = verify_fn(root_dir)
            if not ok:
                restore_backup(backup_path, root_dir)
                summary["rolledBack"] = True
                raise RuntimeError(f"更新后自检未通过，已自动回滚到更新前版本：\n{log}")
    except Exception:
        if not summary["rolledBack"]:
            restore_backup(backup_path, root_dir)
            summary["rolledBack"] = True
        raise

    prune_backups(bdir, MAX_BACKUPS)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description="安全更新本地报销工具程序文件（不触碰台账、发票和学校配置）")
    parser.add_argument("source", nargs="?", help="可选：本地 .zip 更新包路径（留空则联网从 GitHub 获取最新包）")
    parser.add_argument("--url", help="自定义远程 .zip 下载地址")
    parser.add_argument("--check", action="store_true", help="仅检查差异，不写入本地文件")
    parser.add_argument("--rollback", action="store_true", help="回滚到最近一次更新前的程序版本")
    args = parser.parse_args(argv)

    info = load_version_info(ROOT_DIR)
    print(f"当前本地版本：v{info['version']}" + (f"（{info['updated']}）" if info.get("updated") else ""))

    if args.rollback:
        bp = latest_backup(ROOT_DIR)
        if not bp:
            print("未找到可回滚的历史备份。")
            return 1
        manifest = restore_backup(bp, ROOT_DIR)
        print(f"已回滚至备份 {bp.name}（恢复 {len(manifest.get('updated', []))} 个文件，移除 {len(manifest.get('added', []))} 个新增文件）。")
        return 0

    if args.source:
        src_path = Path(args.source).expanduser()
        if not src_path.is_file():
            print(f"找不到指定的更新包：{src_path}")
            return 1
        print(f"正在读取本地更新包：{src_path.name}")
        zip_bytes = src_path.read_bytes()
    else:
        url = args.url or info.get("zipUrl") or DEFAULT_ZIP_URL
        print(f"正在从 GitHub 获取最新版本：{url}")
        try:
            zip_bytes = download_zip(url)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            print(f"\n下载失败：{exc}")
            print("可能因校园网或网络环境无法直连 GitHub。")
            print(f"离线更新方法：用浏览器打开 {info.get('repo', DEFAULT_REPO_URL)} -> Code -> Download ZIP，")
            print("然后把下载好的 .zip 文件直接拖到「检查更新.cmd」图标上即可安全更新！")
            return 1

    try:
        res = apply_update(zip_bytes, ROOT_DIR, check_only=args.check)
    except Exception as exc:
        print(f"\n更新未完成：{exc}")
        return 1

    nv = res.get("newVersion")
    if nv and nv.get("version"):
        print(f"更新包版本：v{nv['version']}" + (f"（{nv.get('updated', '')}）" if nv.get("updated") else ""))

    added, updated, unchanged = res["added"], res["updated"], res["unchanged"]
    if not added and not updated:
        print(f"当前已是最新版本（已核对 {len(unchanged)} 个程序文件，全部一致），无需更新。")
        return 0

    if args.check:
        print(f"发现可用更新：新增 {len(added)} 个、更新 {len(updated)} 个、未变化 {len(unchanged)} 个。")
        for f in added:
            print("  + " + f)
        for f in updated:
            print("  ~ " + f)
        print("（当前为仅检查模式，未修改任何本地文件。）")
        return 0

    print(f"\n更新完成并已通过环境自检！新增 {len(added)} 个、更新 {len(updated)} 个、未变化 {len(unchanged)} 个。")
    print("您的本机台账（docs/data）、学校配置（docs/school-config）、归档发票（发票/）和 Excel 清单均未受影响。")
    if res["backup"]:
        print(f"旧版程序已自动备份至：{res['backup']}（如需恢复可运行 updater.py --rollback）")
    if res["lockChanged"]:
        print("\n注意：检测到 Python 依赖锁定文件（requirements-win64.lock）有更新。")
        print("如重启后提示缺少模块，请在联网状态下双击 app\\prepare.cmd 更新运行时依赖。")
    print("\n请关闭旧的「启动填表.cmd」窗口并重新双击「启动填表.cmd」以使用最新版本。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
