"""Read Excel image anchors for the local case preview."""
import mimetypes
import posixpath
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile
from openpyxl.utils.cell import get_column_letter

R='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
M='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
D='http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing'
A='http://schemas.openxmlformats.org/drawingml/2006/main'

def rels(z,part):
    folder,name=posixpath.split(part)
    try: root=ET.fromstring(z.read(f'{folder}/_rels/{name}.rels'))
    except KeyError:return {}
    targets={}
    for link in root:
        if link.get('TargetMode')=='External':continue
        target=link.get('Target','')
        dest=posixpath.normpath(target.lstrip('/') if target.startswith('/') else posixpath.join(folder,target))
        if dest.startswith('xl/'):
            targets[link.get('Id')]=dest
    return targets

@lru_cache(maxsize=24)
def index(path,mtime,size):
    result=[]
    with ZipFile(path) as z:
        members=set(z.namelist())
        workbook='xl/workbook.xml'
        srels=rels(z,workbook)
        for s in ET.fromstring(z.read(workbook)).iter(f'{{{M}}}sheet'):
            part=srels.get(s.get(f'{{{R}}}id'))
            if not part or part not in members:continue
            dparts={v for v in rels(z,part).values() if v.startswith('xl/drawings/') and v.endswith('.xml')}
            for drawing in sorted(dparts & members):
                images=rels(z,drawing)
                for anc in ET.fromstring(z.read(drawing)):
                    start=anc.find(f'{{{D}}}from')
                    anchor=''
                    if start is not None:
                        row=int(start.findtext(f'{{{D}}}row','0'))+1
                        col=int(start.findtext(f'{{{D}}}col','0'))+1
                        anchor=f'{get_column_letter(col)}{row}'
                    for blip in anc.iter(f'{{{A}}}blip'):
                        member=images.get(blip.get(f'{{{R}}}embed'),'')
                        mime=mimetypes.guess_type(member)[0]
                        if member in members and member.startswith('xl/media/') and mime in ('image/jpeg','image/png','image/gif','image/webp') and z.getinfo(member).file_size<=40*1024**2:
                            result.append((s.get('name'),anchor,member,mime))
    return tuple(result)

def contents(path):
    st=path.stat()
    return index(str(path),st.st_mtime_ns,st.st_size)

def previews(path,base):
    found=defaultdict(list)
    for i,(sheet,anchor,_,_) in enumerate(contents(path)):
        found[sheet].append(dict(url=f'{base}/{i}',anchor=anchor))
    return found

def read_image(path,ordinal):
    if Path(path).suffix.lower()!='.xlsx' or not ordinal.isdecimal():raise ValueError('그림 번호를 확인하세요.')
    entries=contents(path)
    if int(ordinal)>=len(entries):raise ValueError('그림을 찾을 수 없습니다.')
    _,_,member,mime=entries[int(ordinal)]
    with ZipFile(path) as z:return z.read(member),mime
