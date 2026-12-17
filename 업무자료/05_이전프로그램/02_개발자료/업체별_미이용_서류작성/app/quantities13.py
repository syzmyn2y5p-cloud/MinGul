"""Retain a current field workbook's measured plot, species summary and internal formulas."""
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile

from lxml import etree
from openpyxl.formula import Tokenizer
from openpyxl.formula.translate import Translator
from openpyxl.formula.tokenizer import TokenizerError
from openpyxl.formula.translate import TranslatorError
from openpyxl.utils import get_column_letter
from xlrd.biffh import XLRDError

from collectfill import Sheet, X, R, xml
from collect_original import relative_target
from extract import parcel_anchor

PLOT_NAME = re.compile(r'수량표(?:\s*\(\d+\))?$')
CELL = re.compile(r'(\$?[A-Z]{1,3})(\$?)([1-9]\d*)$')
EMPTY = (None, '')
SAFE_FUNCTIONS = {'SUM','SUMIF','COUNT','COUNTIF','ROUND','ROUNDUP','ROUNDDOWN','IF','IFERROR',
                  'ISNUMBER','MIN','MAX','AVERAGE','ABS','OR','AND','SUMPRODUCT'}
ADMIN = re.compile(r'(?:^|\s)([가-힣]{2,10}(?:군|시|구|면|읍))(?=\s|$)')


@dataclass(frozen=True)
class Cell:
    value: object
    formula: str = ''


def number(v):
    if isinstance(v, bool) or v is None: return None
    try:
        result = Decimal(str(v).replace(',', ''))
        return result if result.is_finite() else None
    except InvalidOperation:
        return None


def compact(v):
    return re.sub(r'\s+', '', str(v or ''))


def same_site(a, b):
    a, b = str(a or ''), str(b or '')
    if not parcel_anchor(a) or parcel_anchor(a) != parcel_anchor(b):
        return False
    def cited_parcels(address):
        return {re.sub(r'\s+','',v) for v in re.findall(r'산\s*\d+(?:\s*-\s*\d+)?',address)}
    if cited_parcels(a) != cited_parcels(b):
        return False
    for suffix in ('시','군','구','면','읍'):
        left = {v for v in ADMIN.findall(a) if v.endswith(suffix)}
        right = {v for v in ADMIN.findall(b) if v.endswith(suffix)}
        if left and right and left.isdisjoint(right):
            return False
    return True


def _included(n):
    return n in ('집계표','허가신청서','미이용예정수량조사서') or PLOT_NAME.fullmatch(n)


def _xlsx(path):
    out = {}
    with ZipFile(path) as z:
        if sum(i.file_size for i in z.infolist()) > 440*1024*1024:
            raise ValueError('수량 원본의 압축 해제 크기를 확인하세요.')
        wb = xml(z.read('xl/workbook.xml'))
        rels = {e.get('Id'):e.get('Target') for e in xml(z.read('xl/_rels/workbook.xml.rels'))}
        ss = [''.join((t.text or '') for t in a.iter(X+'t')) for a in xml(z.read('xl/sharedStrings.xml'))] if 'xl/sharedStrings.xml' in z.namelist() else []
        for sheet in wb.find(X+'sheets'):
            name = sheet.get('name')
            if not _included(name) or sheet.get('state','visible')!='visible': continue
            part = relative_target('xl/workbook.xml',rels[sheet.get(R+'id')])
            rows = xml(z.read(part))
            values, masters = {}, {}
            for c in rows.iter(X+'c'):
                addr = c.get('r'); m = CELL.fullmatch(addr or '')
                if not m or len(m[1])>1 or m[1]>'W' or int(m[3])>1200: continue
                typ = c.get('t','n')
                if typ in ('b','e','d'): continue
                raw = c.findtext(X+'v')
                if typ=='inlineStr': value = ''.join(t.text or '' for t in c.iter(X+'t'))
                elif typ=='s' and raw is not None: value = ss[int(raw)]
                elif typ=='str': value = raw
                else: value = number(raw)
                f = c.find(X+'f'); expr = ''
                if f is not None:
                    expr = f.text or ''
                    if f.get('t')=='shared':
                        key = f.get('si')
                        if expr: masters[key] = Translator('='+expr,origin=addr)
                        elif key in masters:
                            try: expr = masters[key].translate_formula(addr)[1:]
                            except (TokenizerError,TranslatorError,ValueError): pass
                if value not in EMPTY: values[addr] = Cell(value,expr)
            out[name] = values
    return out


def _xls(path):
    import xlrd
    wb = xlrd.open_workbook(str(path),on_demand=True)
    try:
        out = {}
        for name in wb.sheet_names():
            if not _included(name): continue
            sh = wb.sheet_by_name(name)
            if sh.visibility: continue
            cells = {}
            for r in range(min(sh.nrows,1200)):
                for c in range(min(sh.ncols,23)):
                    cell = sh.cell(r,c)
                    if cell.ctype==xlrd.XL_CELL_NUMBER: value = number(cell.value)
                    elif cell.ctype==xlrd.XL_CELL_TEXT: value = cell.value.strip()
                    else: continue
                    if value not in EMPTY: cells[get_column_letter(c+1)+str(r+1)] = Cell(value)
            out[name] = cells
        return out
    finally:
        wb.release_resources()


def _value(table,addr):
    cell = table.get(addr)
    return cell.value if cell else None


def _heading(values):
    return next((int(a[1:]) for a in values if re.fullmatch('E[0-9]+',a)
                 and '수량요약표' in compact(_value(values,a))),0)


def _site(book):
    table=book.get('허가신청서',{})
    for a,c in table.items():
        if re.fullmatch('B[0-9]+',a) and compact(c.value)=='임산물소재지':
            return _value(table,'D'+a[1:])
    return None


def _valid_plot(t,h,site):
    if not h or [compact(_value(t,c+'2')) for c in 'EFGH']!=['수종','흉고','수고','본수']: return False
    for r in (h+8,h+9):
        candidate=_value(t,f'I{r}')
        if parcel_anchor(candidate) and not same_site(candidate,site):return False
    seen = []
    for r in range(4,h-2):
        sp = _value(t,f'E{r}')
        if not sp: continue
        values=[number(_value(t,f'{c}{r}')) for c in 'FGH']
        if not isinstance(sp,str) or any(v is None or v<=0 for v in values): return False
        seen.append(values[2])
    target=number(_value(t,'H'+str(h-2)))
    return bool(seen and target is not None and sum(seen)==target)


def _source(attachments,site,notes):
    candidates, seen = [],set()
    for item in attachments or ():
        if any(item.get(x) for x in ('referenceReason','attachmentHold','container')):continue
        path=Path(item.get('path',''))
        if path.suffix.lower() not in ('.xls','.xlsx','.xlsm') or not path.is_file():continue
        name = item.get('name') or path.name
        if re.search('샘플|견본|서식모음|양식모음',name):continue
        digest=item.get('hash') or str(path.resolve())
        if digest in seen:continue
        seen.add(digest)
        try: book = _xls(path) if path.suffix.lower()=='.xls' else _xlsx(path)
        except (OSError, KeyError, ValueError, IndexError, BadZipFile, XLRDError, etree.XMLSyntaxError) as e:
            if item.get('kind') in ('수집 신청서','수집예정수량조사서'):
                notes.append(name+' · 수량표 판독 확인 필요 ('+type(e).__name__+').')
            continue
        source_site = _site(book)
        plot_names=[n for n,t in book.items() if PLOT_NAME.fullmatch(n) and _heading(t)]
        if not source_site:
            plot_sites=[_value(book[n],'I'+str(_heading(book[n])+k)) for n in plot_names for k in (8,9)]
            source_site=next((v for v in plot_sites if parcel_anchor(v)),None)
        if not same_site(site,source_site):continue
        selected={n:book[n] for n in plot_names if _valid_plot(book[n],_heading(book[n]),site)}
        if selected:
            summary=book.get('집계표',{})
            if compact(_value(summary,'C10'))=='수종' and compact(_value(summary,'D11')).lower()=='kg':
                selected['집계표']=summary
            candidates.append((name,selected))
    if candidates and all(x[1]==candidates[0][1] for x in candidates[1:]):return candidates[0]
    if len(candidates)>1:notes.append('이번 현장 수량표 작성본이 여러 개이고 측정행 또는 산식이 서로 다릅니다. 적용할 작성본을 한 개만 첨부하세요.')
    return None


def _target_row(row,src,dst):
    if row>=src-2:return row+dst-src
    if row<=dst-3:return row
    raise ValueError('선택한 양식의 수량표 행 수를 초과합니다.')


def _mapped_formula(expr,local,mapping):
    if not expr or re.search(r'\[|\]|#REF!|https?:|\\|\|',expr,re.I):return ''
    try:
        terms=[]
        for t in Tokenizer('='+expr).items:
            if t.type=='FUNC' and t.subtype=='OPEN' and t.value[:-1].upper() not in SAFE_FUNCTIONS:return ''
            if t.type!='OPERAND' or t.subtype!='RANGE':
                terms.append(t.value);continue
            sheet,sep,ref=t.value.rpartition('!')
            name=sheet.strip("'").replace("''","'") if sep else local
            if name not in mapping:return ''
            target,src,dst=mapping[name]
            new=[]
            for a in ref.split(':'):
                m=CELL.fullmatch(a)
                if not m:return ''
                row=int(m[3]);row=_target_row(row,src,dst) if src else row
                new.append(m[1]+m[2]+str(row))
            prefix=("'"+target.replace("'","''")+"'!") if sep else ''
            terms.append(prefix+':'.join(new))
        return ''.join(terms)
    except (ValueError,TokenizerError,IndexError):return ''


def _write(dest,coord,cell,source_name,mapping):
    expr=_mapped_formula(cell.formula,source_name,mapping)
    if expr:
        Sheet.formula(dest,coord,expr,cell.value)
    else:
        Sheet.put(dest,coord,cell.value)


def _volume_lookup(dest, sheets, table, row):
    """Keep a live single-tree volume lookup when the selected local species table agrees."""
    src=table.get(f'I{row}')
    if not src or 'INDIRECT(' not in src.formula.upper() or 'OFFSET(' not in src.formula.upper():
        return
    species=_value(table,f'A{row}')
    if not isinstance(species,str) or species not in sheets or not re.fullmatch('[가-힣A-Za-z0-9 ]{1,30}',species):
        return
    dbh=number(_value(table,f'F{row}'));height=number(_value(table,f'G{row}'))
    if dbh is None or height is None or dbh!=int(dbh) or height!=int(height) or not (6<=dbh<=130 and 3<=height<=100):
        return
    local=number(sheets[species].value(get_column_letter(int(dbh)-4)+str(int(height))))
    if local is None or number(src.value) is None or abs(local-number(src.value))>Decimal('0.00000001'):return
    f,g=f'F{row}',f'G{row}'
    # Point directly to the verified local sheet. A change of lookup species invalidates this row.
    index=f"INDEX('{species}'!$B$3:$DV$100,{g}-2,{f}-5)"
    valid=f'AND(A{row}="{species}",COUNT({f},{g})=2,{f}=INT({f}),{g}=INT({g}),{f}>=6,{f}<=130,{g}>=3,{g}<=100)'
    expr=f'IFERROR(IF({valid},IF(COUNT({index})=1,{index},""),""),"")'
    Sheet.formula(dest,f'I{row}',expr,src.value)


def _target_heading(sh):
    return next((int(a[1:]) for a in sh.cs if re.fullmatch('E[0-9]+',a)
                 and '수량요약표' in compact(sh.value(a))),0)


def _body_columns(source,h,row):
    if 4<=row<h-2 and isinstance(_value(source,'E'+str(row)),str):
        return 'ABCDEFGHIJKLMNOPQRSTUVW'
    if row==h-2:return 'HJLOPRSTUVW'
    if h+2<=row<=h+9:return 'GK'
    if h+14<=row<h+20 and isinstance(_value(source,'H'+str(row)),str):return 'HIJKLMNOPQRST'
    if row==h+20:return 'IJKLMNOPQRST'
    return ''


def _discrepancy(table,h,display,notes):
    inputs=[number(_value(table,c+str(row))) for c,row in [('H',h-2),('G',h+2),('G',h+3),('K',h+3)]]
    count,ha,sample,recorded=inputs
    if None in inputs or not sample or not ha:return
    proportional=(count*ha*10000/sample).quantize(Decimal(1),rounding=ROUND_HALF_UP)
    if recorded!=proportional:
        notes.append(f'{display} · 표본 {count:g}본 × {ha:g}ha × 10,000 ÷ {sample:g}㎡ = {proportional:,}본. 원본 수량요약표 K{h+3}의 전체본수 {recorded:,}본과 {abs(recorded-proportional):,}본 차이입니다. 원본 기재값을 유지했습니다.')


def _fallback_summary(sheets,notes):
    summary=sheets['집계표']
    # An existing species summary is the official document; only fill its missing results here.
    grouped=defaultdict(lambda:defaultdict(list));areas={}
    for name,sh in sheets.items():
        if not PLOT_NAME.fullmatch(name):continue
        h=_target_heading(sh)
        if not h:continue
        species=[(str(sh.value('H'+str(r))),r) for r in range(h+14,h+20) if sh.value('H'+str(r))]
        if not species:continue
        areas[name]=number(sh.value('G'+str(h+2)))
        for sp,r in species:
            for source,dest in zip('IJKLMNOPQRST','DEFGHIJKLMNO'):
                value=number(sh.value(source+str(r)))
                grouped[sp][dest].append((name,value))
    if not grouped or len(grouped)>6:return
    known={str(summary.value('C'+str(r))):r for r in range(12,18) if summary.value('C'+str(r))}
    if set(known)-set(grouped):return
    free=iter(r for r in range(12,18) if r not in known.values())
    new=0
    for sp,cols in grouped.items():
        row=known.get(sp)
        if row is None:row=next(free);Sheet.put(summary,'C'+str(row),sp)
        for c,items in cols.items():
            a=c+str(row)
            if summary.value(a) or any(v is None for n,v in items):continue
            if len(areas)>1 and c in 'HIJK':
                if any(not area for area in areas.values()):continue
                v=sum(v*areas[n] for n,v in items)/sum(areas.values())
            else:v=sum(v for n,v in items)
            Sheet.put(summary,a,v);new+=1
    if new:
        for c in 'DEFGHIJKLMNO':
            values=[number(summary.value(c+str(r))) for r in range(12,18) if summary.value('C'+str(r))]
            if values and None not in values and not summary.value(c+'18'):
                Sheet.formula(summary,c+'18',f'SUM({c}12:{c}17)',sum(values))
        notes.append('집계표의 빈 수종별 수량을 이번 현장의 수량표 하단에서 집계했습니다. 단위는 kg·㎥이며 여러 소반의 ha당 값은 소반 면적을 반영했습니다.')


def restore(sheets,data,attachments,notes):
    site=data.get('site')
    if not parcel_anchor(site):return
    source=_source(attachments,site,notes)
    if not source:
        if not data.get('_collectionQtyConflict'):_fallback_summary(sheets,notes)
        return
    name,book=source
    plots=[n for n in book if n!='집계표']
    targets=[n for n in sheets if PLOT_NAME.fullmatch(n)]
    mapping={'집계표':('집계표',0,0),'허가신청서':('허가신청서',0,0)}
    if len(plots)>len(targets):return
    for n,target in zip(plots,targets):
        src,dst=_heading(book[n]),_target_heading(sheets[target])
        if not dst or any(_value(book[n],'E'+str(r)) for r in range(dst-2,src-2)):
            notes.append(name+' · 수량표 측정행이 지정 양식보다 많아 초과 행은 같은 현장 원본 측정명세를 확인하세요.');return
        mapping[n]=(target,src,dst)
    total_rows=0
    for n in plots:
        target,src,dst=mapping[n];sh=sheets[target];table=book[n]
        for a,cell in table.items():
            m=CELL.fullmatch(a);r=int(m[3]);c=m[1]
            if c not in _body_columns(table,src,r):continue
            if c=='E' and 4<=r<src-2:total_rows+=1
            addr=c+str(_target_row(r,src,dst))
            _write(sh,addr,cell,n,mapping)
            if c=='I' and 4<=r<src-2:_volume_lookup(sh,sheets,table,r)
        _discrepancy(table,src,name+' · '+n,notes)
    if '집계표' in book:
        table=book['집계표'];sh=sheets['집계표']
        for row in range(12,19):
            if row<18 and not isinstance(_value(table,'C'+str(row)),str):continue
            for c in 'CDEFGHIJKLMNO':
                addr=c+str(row);cell=table.get(addr)
                if cell is not None:_write(sh,addr,cell,'집계표',mapping)
    else:_fallback_summary(sheets,notes)
    notes.append(f'{name} · {site} 현장 수량표 {len(plots)}장·측정 {total_rows}행을 원본과 대조했습니다. 내부 산식과 저장값을 반영하고 외부 연결 계수는 해당 원본에 저장된 값을 사용했습니다.')
    return len(plots)
