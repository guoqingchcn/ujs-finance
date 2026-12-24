"""Create a fresh distribution from the application allowlist, never a used workspace.

Supports:
  --edition ujs      Bundled Jiangsu University preset (default, backward compatible)
  --edition generic  Neutral generic university edition (no UJS copyrighted PDF or template)
"""
import argparse
from io import BytesIO
import json
import os
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from xml.etree import ElementTree as ET

BASE = Path(__file__).resolve().parent.parent
PROGRAM_FILES = [
    "app.py", "archive.py", "excel_link.py", "excel_link.js", "applications.py",
    "portal.js", "portal.css", "reader.py", "import.js", "ingest.py",
    "invoices.py", "offline_ocr.py", "forms.py", "ledger.py", "guide.js",
    "guide_reader.js", "onboarding.js", "quicklook.js", "review.js",
    "workflow.js", "workspace.css", "index.html", "sponsor.jpg", "self_check.py",
    "updater.py", "version.json", "prepare_runtime.py", "prepare.cmd", "requirements-win64.lock",
]
UJS_DOCUMENTS = ['使用说明.md', '江苏大学日常业务报销指南.pdf', '江苏大学材料出入库模板.docx']
GENERIC_DOCUMENTS = ['使用说明.md']
PREFIX = 'reimbursement-tool/'


def edition_files(edition):
    if edition == 'ujs':
        docs = [d for d in UJS_DOCUMENTS if (BASE / 'docs' / d).is_file()]
    else:
        docs = GENERIC_DOCUMENTS
    return (['启动填表.cmd', '环境自检.cmd', '检查更新.cmd']
            + ['app/' + n for n in PROGRAM_FILES]
            + ['docs/' + n for n in docs])


def template(data):
    output = BytesIO()
    with ZipFile(BytesIO(data)) as source, ZipFile(output, 'w', ZIP_DEFLATED) as target:
        for item in source.namelist():
            content = source.read(item)
            if item == 'docProps/core.xml':
                props = ET.fromstring(content)
                for child in list(props):
                    if child.tag.split('}')[-1] in ('creator', 'lastModifiedBy', 'lastPrinted'):
                        props.remove(child)
                content = ET.tostring(props, encoding='utf-8', xml_declaration=True)
            target.writestr(item, content)
    return output.getvalue()


def package(out, offline, edition='ujs'):
    if edition not in ('ujs', 'generic'):
        raise ValueError(f'未知发行版类型：{edition}')
    root = BASE / 'app' / 'runtime'
    kind = '离线版' if offline else '源码版'
    edition_tag = '通用版-' if edition == 'generic' else ''
    dest = out / (f'报销工具-{edition_tag}Windows-x64-{kind}.zip')
    if offline and not (root / 'ready.txt').is_file():
        raise RuntimeError('请先通过自检并完成环境安装')

    files = edition_files(edition)
    with ZipFile(dest, 'w', ZIP_DEFLATED, compresslevel=5) as z:
        for name in files:
            raw = (BASE / name).read_bytes()
            if name.endswith('.docx'):
                raw = template(raw)
            z.writestr(PREFIX + name, raw)
        z.writestr(
            PREFIX + 'docs/edition.json',
            json.dumps({'edition': edition}, ensure_ascii=False, indent=2).encode('utf-8'),
        )
        if offline:
            for p in sorted(root.rglob('*')):
                rel = p.relative_to(root)
                if (not p.is_file() or p.suffix in ('.pyc', '.pyo') or p.name == 'direct_url.json'
                        or '__pycache__' in rel.parts or rel.parts[:2] in [('packages', 'bin'), ('packages', 'Scripts')]):
                    continue
                z.write(p, PREFIX + 'app/runtime/' + rel.as_posix())
            license_file = next((root / 'packages').rglob('LICENSE.APACHE'))
            z.writestr(PREFIX + 'docs/third-party-licenses/Apache-2.0.txt', license_file.read_bytes())
            z.writestr(PREFIX + 'docs/third-party-licenses/NOTICE.txt', (
                'RapidOCR (SWHL, https://github.com/RapidAI/RapidOCR) 和 ZXing-C++ (ZXing-C++ Community, https://github.com/zxing-cpp/zxing-cpp) 使用 Apache License 2.0。\n'
                'Python 许可证见 app/runtime/LICENSE.txt。其余依赖的许可与来源信息见 app/runtime/packages 下各项目与 dist-info 目录。\n').encode('utf8'))

    with ZipFile(dest) as z:
        assert z.testzip() is None
        names = z.namelist()
        assert all(
            n.startswith(PREFIX)
            and not n.startswith(PREFIX + 'docs/data/')
            and not n.startswith(PREFIX + 'data/')
            and '/本机数据/' not in n
            and '/发票/' not in n
            and '/school-config/' not in n
            and not n.lower().endswith(('.sqlite3', '.db', '.jfif', '.xlsm', '.xlsx'))
            for n in names
        )
        if edition == 'generic':
            non_rt = [n for n in names if not n.startswith(PREFIX + 'app/runtime/')]
            assert not any('江苏大学' in n for n in non_rt), '中性通用版不得包含特定高校文件'
            assert not any(n.lower().endswith('.pdf') for n in non_rt), '中性通用版不得包含高校版权 PDF'
            assert not any(n.lower().endswith('.docx') for n in non_rt), '中性通用版不得包含特定高校专属模板'
        user_tag = os.environ.get('USERNAME', '').strip().lower().encode('utf-8')
        for n in names:
            if not n.endswith(('.py', '.cmd', '.md', '.js', '.html', 'RECORD', '._pth')):
                continue
            blob = z.read(n).lower().replace(b'c:\\users\\runneradmin', b'')
            assert b'c:\\users\\' not in blob and b'/users/' not in blob, f'检测到本机路径泄漏：{n}'
            if user_tag and len(user_tag) >= 3:
                sanitized = blob.replace(b'github.com/guoqingchcn/ujs-finance', b'')
                assert user_tag not in sanitized, f'检测到本机用户名泄漏：{n}'
    print(dest.name, round(dest.stat().st_size / 1048576, 2), 'MiB', flush=True)
    return dest


def main(argv=None):
    parser = argparse.ArgumentParser(description='打包干净的本地报销工具发行版')
    parser.add_argument('output', help='输出目录')
    parser.add_argument('--edition', choices=('ujs', 'generic'), default='ujs',
                        help='发行版类型：ujs（江苏大学预置版）或 generic（通用中性版）')
    parser.add_argument('--source-only', action='store_true', help='仅打包源码版（跳过离线运行环境）')
    args = parser.parse_args(argv)
    folder = Path(args.output).resolve()
    folder.mkdir(exist_ok=True, parents=True)
    package(folder, False, edition=args.edition)
    if not args.source_only:
        package(folder, True, edition=args.edition)


if __name__ == '__main__':
    main()
