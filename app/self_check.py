"""Run entirely offline. Does not load the user's database or files."""
import io
import os
from pathlib import Path
import sys


def main():
    from PIL import Image, ImageDraw, ImageFont
    from offline_ocr import recognize
    from invoices import page_count
    from forms import generate, DEFAULT_TEMPLATE, generic_blank_bytes, validate_template
    import zxingcpp
    import app
    import sqlite3
    from docx import Document

    root = Path(__file__).resolve().parent
    required = [
        'applications.py', 'archive.py', 'excel_link.js', 'excel_link.py',
        'forms.py', 'guide.js', 'guide_reader.js', 'index.html', 'ingest.py',
        'ledger.py', 'onboarding.js', 'portal.js', 'quicklook.js',
        'review.js', 'workflow.js', 'workspace.css',
    ]
    if not all((root / f).is_file() for f in required):
        raise RuntimeError('程序文件不完整')

    neutral_sim = os.environ.get('REIMB_EDITION') == 'generic'
    guide = app.guide_path()
    if not neutral_sim and guide.is_file():
        print('PDF 指南', page_count(guide.read_bytes()), '页')
    else:
        print('PDF 指南：未内置（中性通用版，请点顶部“学校配置”上传本校报销指南 PDF）')

    with sqlite3.connect(':memory:') as db:
        db.execute('SELECT 1')

    sample = Image.new('RGB', (620, 160), 'white')
    ImageDraw.Draw(sample).text((50, 35), '1234567890', font=ImageFont.load_default(size=66), fill='black')
    text = ''.join(t for t, *_ in recognize(sample)).replace(' ', '')
    if '1234567890' not in text:
        raise RuntimeError('OCR 模型测试未通过')
    zxingcpp.read_barcodes(sample)
    print('本地识别模型、二维码和 SQLite 正常')

    row = dict(name='测试材料', model='M-1', unit='个', qty='2', amount='20.00')
    bill = dict(confirmed=True, rows=[row], total='20.00')
    school_name = '通用高校' if (neutral_sim or not DEFAULT_TEMPLATE.exists()) else '江苏大学'
    output = generate([bill], '测试课题', ['2026-01-01', '2026-01-01'], None, school_name)
    if len(Document(io.BytesIO(output)).tables) != 2:
        raise RuntimeError('内置模板测试未通过')
    validate_template(generic_blank_bytes(), '通用高校')
    print('Word 填表正常。环境自检完成。')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('自检失败', type(exc).__name__, str(exc))
        print('请确认已完整解压 Windows x64 离线包，系统支持媒体组件。')
        sys.exit(1)
