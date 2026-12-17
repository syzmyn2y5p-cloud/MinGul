"""Visible embedded pictures in supporting Office/HWPX files, in document order."""
import io
import posixpath
import re
from pathlib import PurePosixPath
from zipfile import ZipFile, is_zipfile
from openpyxl import load_workbook
from PIL import Image
from reader import _safe_zip,_zipxml,MAX_ZIP_ITEM


def _raster(z,name,warnings):
    if name not in z.namelist() or z.getinfo(name).file_size>MAX_ZIP_ITEM:
        warnings.append('내장 그림 원본 또는 크기 확인 필요')
        return None
    data=z.read(name)
    try:
        with Image.open(io.BytesIO(data)) as pic:pic.verify()
        return data
    except Exception:
        warnings.append('내장 그림 형식 확인 필요 · '+PurePosixPath(name).name)
        return None


def _office(path,warnings):
    if not is_zipfile(path):return
    with ZipFile(path) as z:
        _safe_zip(z);names=set(z.namelist())
        if 'Contents/content.hpf' in names:
            manifest={}
            for node in _zipxml(z,'Contents/content.hpf').iter():
                item=node.get('id');href=node.get('href','')
                norm=posixpath.normpath(href)
                if item and (norm.startswith('BinData/') or norm.startswith('../BinData/')):
                    resolved=norm if norm.startswith('BinData/') else posixpath.normpath(posixpath.join('Contents',norm))
                    if resolved in names:manifest[item]=resolved
            parts=sorted((n for n in names if re.fullmatch(r'Contents/section\d+\.xml',n)),key=lambda n:int(re.search(r'(\d+)\.xml',n)[1]))
            for idx,part in enumerate(parts,1):
                for node in _zipxml(z,part).iter():
                    ref=node.get('binaryItemIDRef')
                    if ref and ref in manifest:
                        raw=_raster(z,manifest[ref],warnings)
                        if raw:yield f'본문 {idx}구역 · {ref}',raw
        elif 'word/document.xml' in names and 'word/_rels/document.xml.rels' in names:
            refs={}
            for r in _zipxml(z,'word/_rels/document.xml.rels'):
                if r.get('TargetMode')=='External' or not r.get('Type','').endswith('/image'):continue
                dest=r.get('Target','');part=posixpath.normpath(dest.lstrip('/') if dest.startswith('/') else posixpath.join('word',dest))
                if part.startswith('word/media/'):refs[r.get('Id')]=part
            for node in _zipxml(z,'word/document.xml').iter():
                local=node.tag.rsplit('}',1)[-1]
                if local not in ('blip','imagedata'):continue
                ref=next((v for k,v in node.attrib.items() if k.rsplit('}',1)[-1] in ('embed','id')),None)
                if ref in refs:
                    raw=_raster(z,refs[ref],warnings)
                    if raw:yield '본문 그림 '+ref,raw


def pictures(path,warnings):
    ext=path.suffix.lower()
    if ext in ('.docx','.hwpx','.hwp'):
        yield from _office(path,warnings)
    elif ext in ('.xlsx','.xlsm'):
        if not is_zipfile(path):return
        with ZipFile(path) as z:_safe_zip(z)
        wb=load_workbook(path,data_only=True,keep_links=False)
        try:
            for ws in wb:
                if ws.sheet_state!='visible':continue
                for image in ws._images:
                    anchor=getattr(image.anchor,'_from',None)
                    label=ws.title+(f' · {anchor.row+1}행' if anchor is not None else '')
                    yield label,image._data()
        finally:wb.close()
    elif ext=='.xls':
        import xlrd
        from cert_legacy import _drawing_stream,_records,_bitmap,_shapes
        book=xlrd.open_workbook(str(path),on_demand=True,formatting_info=True,logfile=io.StringIO())
        try:
            drawings=_drawing_stream(book.mem,book.base,0x00eb)
            store=[bse for kind,_,bse in _records(drawings) if kind==0xf007]
            for i,name in enumerate(book.sheet_names()):
                if book.sheet_by_index(i).visibility:continue
                items=_drawing_stream(book.mem,book._sh_abs_posn[i],0x00ec)
                for idx,(row,col,last_row,last_col) in _shapes(items):
                    raw=_bitmap(store[idx-1]) if 0<idx<=len(store) else None
                    if raw:yield f'{name} · {row+1}행',raw
                    else:warnings.append(f'{name} {row+1}행 · 외부 연결 또는 표시 불가 그림')
        finally:book.release_resources()
