"""설치 버전과 로컬 업데이트 파일을 구분한다. 설치 파일은 실행하거나 풀지 않는다."""
import json
import re
from pathlib import Path
from zipfile import ZipFile, BadZipFile

_VERSION=r'[0-9]{1,3}\.[0-9]{1,3}(?:\.[0-9]{1,3})?'
_NAME=re.compile(r'에코에너지원_루미무이_통합OS_('+_VERSION+r')_업데이트(?: \(\d+\)|_[0-9a-f]{12})?\.cmd',re.I)

def _update_version(path):
    m=_NAME.fullmatch(path.name)
    if not m or path.is_symlink() or not path.is_file() or path.stat().st_size>8*1024**2:
        return
    with ZipFile(path) as f:
        data=f.getinfo('manifest.json')
        if not 0 < data.file_size <= 512*1024 or data.flag_bits & 1:
            return
        info=json.loads(f.read(data))
        if not isinstance(info,dict) or info.get('version')!=m[1]:
            return
        if not (info.get('plans') or info.get('files')):
            return
        return m[1]

def status(root,running,locations=None):
    root=Path(root)
    run=running.rsplit(' ',1)[-1]
    installed=None
    try:
        v=json.loads((root/'버전.json').read_text('utf-8-sig')).get('version')
        if isinstance(v,str) and re.fullmatch(_VERSION,v):
            installed=v
    except (OSError,ValueError,AttributeError):
        pass
    home=Path.home()
    paths=locations if locations is not None else [(home/'Downloads','다운로드'),(home/'OneDrive/Desktop','바탕화면')]
    if locations is None and root.parent.name=='LUMI_16':
        paths.append((root.parent.parent,'에코에너지원'))
    unread=0
    found=[]
    for folder,label in paths:
        try:
            for p in folder.iterdir():
                if not _NAME.fullmatch(p.name):
                    continue
                try:
                    version=_update_version(p)
                    if version:
                        found.append((version,label))
                    else:
                        unread+=1
                except (OSError,ValueError,BadZipFile,KeyError,RuntimeError,NotImplementedError,RecursionError):
                    unread+=1
        except OSError:
            unread+=1
    key=lambda v: tuple(map(int,v.split('.')))
    newest=max((v for v,l in found),key=key,default=None)
    return dict(running=run, installed=installed, package=newest,
                where=[l for v,l in found if v==newest],
                pending=bool(newest and installed and key(newest)>key(installed)),unread=unread)
