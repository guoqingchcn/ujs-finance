"""Install the pinned Windows wheels into the private embedded interpreter."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
RUNTIME = Path(sys.executable).resolve().parent
PIP_HASH = '9655943313a94722b7774661c21049070f6bbb0a1516bf02f7c8d5d9201514cd'


def download_pip(target):
    with urlopen('https://pypi.org/pypi/pip/25.3/json', timeout=45) as page:
        url = next(x['url'] for x in json.load(page)['urls'] if x['filename']==target.name)
    if not url.startswith('https://files.pythonhosted.org/'):
        raise ValueError('Unexpected pip host')
    with urlopen(url, timeout=90) as response:
        target.write_bytes(response.read())


def main():
    if RUNTIME.name!='runtime' or RUNTIME.parent!=ROOT:
        raise RuntimeError('Use the project runtime to run this script')
    packages=RUNTIME/'packages'
    with TemporaryDirectory(dir=ROOT) as scratch:
        wheel=Path(scratch)/'pip-25.3-py3-none-any.whl'
        if '--offline' in sys.argv:
            shutil.copy2(ROOT/'.build'/wheel.name,wheel)
            source=['--no-index','--find-links',str(ROOT/'.build/wheels'),'--find-links',str(ROOT/'.build')]
        else:
            download_pip(wheel)
            source=['--index-url','https://pypi.org/simple']
        if hashlib.sha256(wheel.read_bytes()).hexdigest()!=PIP_HASH:
            raise ValueError('pip download failed hash check')
        with zipfile.ZipFile(wheel) as package:
            package.extractall(scratch)
        bootstrap="import runpy,sys;sys.path.insert(0,sys.argv.pop(1));runpy.run_module('pip',run_name='__main__')"
        subprocess.run([sys.executable,'-B','-X','utf8','-c',bootstrap,scratch,'--isolated',
                        '--disable-pip-version-check','install','--no-compile','--no-deps',
                        '--only-binary=:all:','--require-hashes','--no-warn-script-location',
                        '--upgrade','--target',str(packages),*source,'-r',str(ROOT/'requirements-win64.lock')],check=True)
    for name in ('msvcp140.dll','msvcp140_1.dll'):
        shutil.copy2(packages/name,RUNTIME/name)
    subprocess.run([sys.executable,'-B','-X','utf8',str(ROOT/'self_check.py')],check=True)
    (RUNTIME/'ready.txt').write_text('win64-ocr-1\n',encoding='ascii')


if __name__=='__main__':
    main()
