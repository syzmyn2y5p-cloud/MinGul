"""Native collection workbooks. Current case evidence is written onto the selected layout."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path
import hashlib
import json
import os
import posixpath
import re
from zipfile import ZipFile
from lxml import etree as ET
from PIL import Image

HERE = Path(__file__).resolve().parent
X = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
PK = '{http://schemas.openxmlformats.org/package/2006/relationships}'
A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
ORIGINAL_FOLDER = '12.미이용 수집 샘플'


@lru_cache(maxsize=24)
def _digest(path, size, stamp):
    with open(path, 'rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def digest(path):
    path = Path(path)
    stat = path.stat()
    return _digest(str(path.resolve()), stat.st_size, stat.st_mtime_ns)


def resolve(template, data):
    from vendors import desktops
    provided = Path(template)
    mapped = json.loads((HERE / 'collection_layout.json').read_text('utf-8'))
    submitted = data.get('_collectionSourcePath')
    key = None
    if submitted:
        selected = Path(submitted)
        if not selected.is_file():
            raise ValueError('고른 수집 원본 파일을 열 수 없습니다.')
        fingerprint = digest(selected)
        for name, record in mapped.items():
            if fingerprint == record['original']:
                return selected, '선택한 원본'
            if fingerprint == record.get('portable'):
                return selected, '선택한 원본 기반 기본 서식'
        previous = json.loads((HERE/'sample_signatures.json').read_text('utf-8'))['collect']
        key = next((name for name in previous.get(fingerprint,[]) if name in mapped),None)
        if key is None:
            raise ValueError('고른 수집 원본을 등록된 샘플 3종과 대조할 수 없습니다.')
    if key is None:
        key = next((name for name, record in mapped.items()
                    if provided.name == record['file'] or digest(provided) in (record['original'],record.get('portable'))), None)
    if key is None:
        raise ValueError('선택한 엑셀의 수집신고 원본을 식별할 수 없습니다.')
    record = mapped[key]
    if digest(provided) == record['original']:
        return provided, '선택한 원본'
    for root in desktops():
        for filename in dict.fromkeys((record['file'], record['sourceName'])):
            candidate = root / ORIGINAL_FOLDER / filename
            if candidate.is_file() and digest(candidate) == record['original']:
                return candidate, '바탕화면 원본'
    if digest(provided) == record.get('portable'):
        return provided, '원본에서 과거 실적·서명을 비운 기본 서식'
    candidate = HERE.parent / '양식원본' / '수집' / record['file']
    if candidate.is_file() and digest(candidate) == record.get('portable'):
        return candidate, '원본에서 과거 실적·서명을 비운 기본 서식'
    raise ValueError('기본 양식 파일을 확인할 수 없습니다. 원본 샘플을 다시 선택하세요.')


def relfile(part):
    return posixpath.join(posixpath.dirname(part), '_rels', posixpath.basename(part) + '.rels')


def relative_target(part, target):
    return target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join(posixpath.dirname(part), target))


def replace_old_evidence(parts, workbook, relationships, content_types, sheets, portable):
    """Keep pictures and page setup in position, but remove old certificates, seals and caches."""
    from collectfill import xml, dump
    for name in list(parts):
        if name.startswith('xl/media/'):
            fmt = Path(name).suffix.lower()
            with Image.open(BytesIO(parts[name])) as image:
                form = image.format
            transparent = fmt == '.png'
            replacement = Image.new('RGBA' if transparent else 'RGB', (1, 1),
                                    (255,255,255,0) if transparent else (255,255,255))
            buf = BytesIO()
            replacement.save(buf, format=form)
            parts[name] = buf.getvalue()
        elif name.startswith('xl/drawings/') and name.endswith('.xml') and '/_rels/' not in name:
            root = xml(parts[name])
            for picture in root.iter('{*}pic'):
                for blip in picture.iter(A + 'blip'):
                    if not any(n.tag == A+'alphaModFix' and n.get('amt')=='0' for n in blip):
                        ET.SubElement(blip, A + 'alphaModFix', amt='0')
                for prop in picture.iter('{*}cNvPr'):
                    for attr in ('descr', 'title'):
                        prop.attrib.pop(attr,None)
                    prop.set('name', '원본 그림 자리 '+prop.get('id',''))
            parts[name] = dump(root)
        elif name.startswith('xl/externalLinks/') and name.endswith('.xml'):
            # External books contain historic case values in their sheetDataSet.
            root = xml(parts[name])
            for book in root.iter(X + 'externalBook'):
                for child in list(book):
                    if child.tag in {X+'sheetDataSet', X+'definedNames'}:
                        book.remove(child)
            parts[name] = dump(root)
        elif (portable and name.startswith('xl/externalLinks/_rels/') and name.endswith('.rels')):
            root = xml(parts[name])
            seq = re.search(r'(\d+)\.xml', name).group(1)
            for rel in root:
                if rel.get('TargetMode')=='External':
                    rel.set('Target', 'original-ref-'+seq+'.xlsx')
            parts[name] = dump(root)
    pr = workbook.find(X+'workbookPr')
    if pr is None:
        pr = ET.Element(X+'workbookPr')
        before=next((c for c in workbook if c.tag not in (X+'fileVersion',X+'fileSharing')),None)
        workbook.insert(workbook.index(before) if before is not None else len(workbook),pr)
    pr.set('updateLinks','never')
    # A recalculation chain is only valid for the formula locations from which it was built.
    parts.pop('xl/calcChain.xml',None)
    for rel in list(relationships):
        if rel.get('Type','').endswith('/calcChain'):
            relationships.remove(rel)
    for item in list(content_types):
        if item.get('PartName')=='/xl/calcChain.xml':
            content_types.remove(item)
    if portable:
        # Preserve historic names and internal cell/range references structurally. Redact literal
        # strings/file-system paths embedded in names that are not used to calculate a form.
        for name in workbook.iter(X+'definedName'):
            value = name.text or ''
            if ('\\' in value or 'file:' in value.lower() or (value.startswith('"') and value.endswith('"'))):
                name.text = '""'
    return None


def merge_preview(parts, worksheet, sheetpath, fresh_root, fresh_relationships, dump, xml):
    """Put new proof above the original (emptied) picture frames on their original sheet."""
    drawing = worksheet.find(X+'drawing')
    if drawing is None:
        return False
    sheetrels = xml(parts[relfile(sheetpath)])
    link = next(r for r in sheetrels if r.get('Id')==drawing.get(R+'id'))
    part = relative_target(sheetpath,link.get('Target'))
    root = xml(parts[part])
    relpath = relfile(part)
    rels = xml(parts[relpath]) if relpath in parts else ET.Element(PK+'Relationships',nsmap={None:PK[1:-1]})
    ids = {r.get('Id') for r in rels}
    mapping = {}
    for rel in fresh_relationships:
        n = len(ids)+1
        while 'rIdCase'+str(n) in ids:
            n += 1
        rid = 'rIdCase'+str(n)
        mapping[rel.get('Id')] = rid
        rel.set('Id',rid)
        ids.add(rid)
        rels.append(rel)
    number = max([int(p.get('id','0')) for p in root.iter('{*}cNvPr')]+[0])
    for anchor in list(fresh_root):
        for blip in anchor.iter(A+'blip'):
            blip.set(R+'embed',mapping[blip.get(R+'embed')])
        for prop in anchor.iter('{*}cNvPr'):
            number += 1
            prop.set('id',str(number))
        root.append(anchor)
    parts[part] = dump(root)
    parts[relpath] = dump(rels)
    return True


def use_original_formulas(base):
    """Preserve qualified native calculations while keeping missing evidence genuinely blank."""
    from collectfill import clear, has
    from openpyxl.formula.tokenizer import Tokenizer
    @lru_cache(maxsize=8192)
    def guarded(native):
        """Guard the actual native dependencies, including local sheet-qualified ranges."""
        if re.search(r'\[\d+\]|#REF!',native,re.I):
            return None
        refs=[]
        for token in Tokenizer('='+native).items:
            if token.type!='OPERAND' or token.subtype!='RANGE':
                continue
            ref=token.value
            if not re.fullmatch(r"(?:(?:'[^']+'|[\w가-힣]+)!)?\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?",ref,re.I):
                continue
            condition=f'COUNT({ref})>0' if ':' in ref else f'{ref}<>""'
            if condition not in refs:
                refs.append(condition)
        if not refs:
            return None
        condition=refs[0] if len(refs)==1 else 'AND('+','.join(refs)+')'
        return f'IF({condition},IFERROR({native},""),"")'
    class NativeSheet(base):
        def __init__(self, root, shared, name, seed=False):
            super().__init__(root, shared)
            self.name = name
            self.seed = seed
            self.native = {a: c.find(X+'f') for a,c in self.cs.items() if c.find(X+'f') is not None}
            self.lookups = bool(re.fullmatch(r'수량표(?: \(\d+\))?',name))
            self.native_text = {}
            self.row_end = 0
            if self.lookups and not self.seed:
                # Master/shared formulas must expand from their native origin before inserting a guard.
                from openpyxl.formula.translate import Translator
                masters = {}
                for addr,f in self.native.items():
                    expr=f.text or ''
                    if f.get('t')=='shared':
                        key=f.get('si')
                        if expr:
                            masters[key]=Translator('='+expr,origin=addr)
                        elif key in masters:
                            expr=masters[key].translate_formula(addr)[1:]
                    if expr:
                        self.native_text[addr]=expr
                heading=next((int(a.lstrip('E')) for a in self.cs if re.fullmatch(r'E[0-9]+',a)
                              and '수량요약표' in re.sub(r'\s+','',self.value(a))),0)
                self.row_end=heading-3

        def reset(self, keep):
            # Do not touch formulas/cells in reference tables. For case forms, drop previous literal
            # values and caches. Their verified replacements are written by the form mapping.
            for addr,cell in self.cs.items():
                if keep(addr,cell):
                    continue
                if self.seed and addr in self.native:
                    cache=cell.find(X+'v')
                    if cache is not None:
                        cell.remove(cache)
                    cell.attrib.pop('t',None)
                else:
                    clear(cell)
            if self.lookups and not self.seed:
                for addr,expr in self.native_text.items():
                    formula=guarded(expr)
                    if formula:
                        base.formula(self,addr,formula)

        def put(self,addr,value):
            if self.seed and addr in self.native:
                return
            if self.lookups and not has(value) and addr in self.native_text:
                # The original external coefficient books are not present case evidence.
                # Leave a real input cell for a verified coefficient, and keep internal
                # references live if they can calculate from the current workbook itself.
                formula=guarded(self.native_text[addr])
                if formula:
                    base.formula(self,addr,formula)
                    return
            base.put(self,addr,value)

        def formula(self,addr,expr,cached=None):
            original=self.native.get(addr)
            if self.seed:
                return
            native=(original.text or '') if original is not None else ''
            if self.lookups and addr in self.native_text:
                native=self.native_text[addr]
                col=addr.rstrip('0123456789')
                row=addr[len(col):]
                if 4<=int(row)<=self.row_end and col in ('J','L','O','P','R','S','T','U','V','W'):
                    # Original arithmetic with the evidence/empty-input guard. This includes
                    # the sample's actual rounding and nested IF expressions.
                    guard=re.match(r'IF\((COUNT\([^)]*\)=\d+),',expr)
                    if guard:
                        base.formula(self,addr,f'IF({guard[1]},IFERROR({native},""),"")',cached)
                        return
                if int(row)>self.row_end and self.row_end>0:
                    if int(row)==self.row_end+1 and re.fullmatch(r'SUM\([^()]+\)',native,re.I):
                        # The controlled form rejects a partial row total rather than summing missing input as 0.
                        before,sep,tail=expr.rpartition('SUM(')
                        if sep:
                            base.formula(self,addr,before+native+')',cached)
                            return
                    if 'SUMIF(' in native.upper():
                        # Both the species and its source total must be available.
                        before,sep,tail=expr.partition(',"",SUMIF(')
                        if sep:
                            base.formula(self,addr,before+',"",IFERROR('+native+',""))',cached)
                            return
                    formula=guarded(native)
                    if formula:
                        base.formula(self,addr,formula,cached)
                        return
            base.formula(self,addr,expr,cached)
    return NativeSheet
