"""Disposable signing test only. Use installed Ubuntu packages, no registry or installation."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

import private_handoff
from test_offline_signer import Boundary


def files():
    paths={Path('/usr/bin/git'),Path(sys.executable).resolve(),
           Path('/usr/lib/x86_64-linux-gnu/libseccomp.so.2'),
           # Ubuntu's cryptography loads this provider dynamically after import.
           Path('/usr/lib/x86_64-linux-gnu/ossl-modules/legacy.so')}
    std=Path('/usr/lib/python%d.%d'%sys.version_info[:2])
    roots=[std]
    dist=Path('/usr/lib/python3/dist-packages')
    for pkg in ('requests','idna','cryptography','urllib3','charset_normalizer','chardet',
                'certifi','six.py','cffi','pycparser'):
        roots.append(dist/pkg)
    paths.update(dist.glob('_cffi_backend*.so'))
    for root in roots:
        if root.is_file():
            paths.add(root)
        elif root.is_dir():
            paths.update(p for p in root.rglob('*') if p.is_file() and
                         p.name!='sitecustomize.py' and p.suffix in ('.so','.py') and '__pycache__' not in p.parts)
    for binary in list(paths):
        if binary.suffix=='.so' or binary.parent==Path('/usr/bin'):
            deps=subprocess.check_output(['/usr/bin/ldd',binary],text=True)
            if 'not found' in deps:
                raise RuntimeError('missing shared library')
            paths.update(Path(p) for p in re.findall(r'(/[^\s]+) \(0x',deps))
    for path in paths:
        if not str(path.resolve()).startswith(('/usr/lib/','/usr/bin/','/usr/lib64/')):
            raise RuntimeError('unexpected file outside packages')
    return sorted(paths)


def image():
    with tempfile.TemporaryDirectory() as tmp:
        archive=Path(tmp)/'image.tar'
        with tarfile.open(archive,'w',dereference=True) as tar:
            for path in files():
                name='usr/bin/python3' if path==Path(sys.executable).resolve() else str(path)[1:]
                tar.add(path,name,recursive=False)
            for name in ('tmp','nonexistent'):
                entry=tarfile.TarInfo(name)
                entry.type=tarfile.DIRTYPE
                entry.mode=0o755
                tar.addfile(entry)
        return subprocess.check_output(['/usr/bin/docker','import',archive],text=True).strip()


def preflight(image_id, checkout, trust, inputs, out):
    """Synthetic checkout only. Diagnose startup before creating any seed pipe."""
    cmd=private_handoff.seal_session.command(image_id,checkout,trust,inputs,out)
    probe="""
import sys, traceback, stat, os
print("FIFO",stat.S_ISFIFO(os.fstat(0).st_mode),flush=True)
from pathlib import Path
sys.path.insert(0,'/reviewed/ops')
try:
    import offline_signer as signer
    class Probe:
        def __init__(self,*args): pass
        def __enter__(self):
            print('Validated preflight',flush=True)
            raise SystemExit(0)
    signer.KeyPipe=Probe
    signer.run(Path('/policy'),Path('/input'),Path('/output'))
    raise RuntimeError('unexpected preflight return')
except Exception as error:
    for frame in traceback.extract_tb(error.__traceback__):
        print(Path(frame.filename).name,frame.name,frame.lineno)
    print(type(error).__name__,getattr(error,'errno',None))
    if isinstance(error,ImportError): print('missing module',error.name)
    if isinstance(error,OSError): print('file',error.filename)
    raise SystemExit(1)
"""
    subprocess.run(cmd[:cmd.index('-IB')]+['-IB','-c',probe],check=True,input=b"",
                   timeout=45,env={'PATH':'/usr/bin:/bin'})


def rehearsal():
    fixture=Boundary()
    try:
        fixture.setUp()
        b=fixture
        inputs=b.fx.root/'inputs'
        inputs.mkdir()
        for name in ('baseline.json','approval.json','candidate.zip'):
            shutil.copyfile(b.fx.root/name,inputs/name)
        preflight(image_id,b.checkout,b.trust,inputs,b.out)
        r,w=os.pipe()
        with os.fdopen(w,'wb') as writer:
            writer.write(b.fx.key.private_bytes_raw())
        digest=private_handoff.seal(image_id,b.checkout,b.trust,inputs,b.out,r)
        record=private_handoff.verify_pending(b.out,b.fx.pin,b.approval.read_bytes(),b.policy)
        if private_handoff.parse(record)['pending']!=digest:
            raise RuntimeError('container handoff mismatch')
        print('Verified disposable Docker signing and independent initial database reconstruction.')
    finally:
        fixture.doCleanups()


if __name__=='__main__':
    image_id=image()
    rehearsal()
