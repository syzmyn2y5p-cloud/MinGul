"""완성된 신청서를 근거파일·현장·업체·차수별로 찾는다. 작성본은 원본 SHA가 맞을 때만 사용한다."""
from functools import lru_cache
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import threading
import zipfile

from . import parcel, filecatalog as fc

DATA = Path(__file__).resolve().parents[1]/'data'/'archives'
BASE = DATA/'site_cases.json'
DELTA = DATA/'site_updates.json'
_LOCK = threading.Lock()


def norm(path):
    return str(path).replace('\\','/').casefold()


@lru_cache(maxsize=4)
def _read(path, version):
    return json.loads(path.read_text('utf-8-sig'))


def _json(path, empty):
    return _read(path,path.stat().st_mtime_ns) if path.is_file() else empty


def token(row):
    data=[row['sha'],row.get('batch',''),row.get('vendor'),row.get('site')]
    return hashlib.sha256(json.dumps(data,ensure_ascii=False).encode()).hexdigest()[:24]


def catalog():
    delta=_json(DELTA,{})
    rows=[]
    seen=set()
    for item in _json(BASE,[]):
        if norm(item['path']) in delta:
            copy=next((x for x in item.get('copies',[]) if x['sha']==item['sha']
                       and norm(x['path']) not in delta),None)
            if not copy:
                continue
            item={**item,'path':copy['path'],'member':copy.get('member','')}
        rows.append(item)
    # 같은 사본은 파일 나열 순서보다 명시된 차수의 원문을 우선한다.
    additions=[item for changes in delta.values() for item in changes]
    rows.extend(sorted(additions,key=lambda item:(not item.get('batch'),item['path'])))
    semantic=set()
    for item in rows:
        fields=item['fields']
        sig=(item['sha'],item.get('batch') or '')
        if sig in seen or item.get('status') in ('중복','양식'):
            continue
        seen.add(sig)
        close=(item.get('vendor'),re.sub(r'\s+','',item['site']),item.get('batch') or '1차',
               item.get('permit'),item.get('term'),item.get('date'),
               *(round(fields.get(k),6) if isinstance(fields.get(k),(int,float)) else None
                 for k in ('tons','volume','collectArea','conifer','broadleaf')))
        if item.get('permit') and item.get('vendor') and fields.get('tons'):
            if close in semantic and str(item['id']).startswith('auto-'):
                continue
            semantic.add(close)
        yield item


def selectable(row):
    fields=row['fields']
    return (row.get('usable',True) and row.get('status') not in ('양식','중복','참고본') and row.get('site')
            and isinstance(fields.get('tons'),(int,float)) and fields['tons']>0 and row.get('sha')
            and (row.get('member') or row['path']).lower().endswith(('.xls','.xlsx','.xlsm')))


def public(row):
    f=row['fields']
    approval=row.get('approval') or {}
    return dict(recovered=bool(row.get('recovered')),approval={k:approval.get(k) for k in ('tons','volume','document','term','area','date')} if approval else None,
                key=token(row),site=row['site'],company=row['vendor'],batch=row.get('batch') or '',
                permit=row.get('permit',''),date=row.get('date',''),area=f.get('collectArea'),
                tons=f.get('tons'),volume=f.get('volume'),con=f.get('conifer'),broad=f.get('broadleaf'),
                ref=row.get('refs',{}).get('tons',''),status=row.get('status',''),
                name=Path(row.get('member') or row['path']).name)


def choices():
    return [public(row) for row in catalog() if selectable(row)]


def chosen(key):
    for row in catalog():
        if token(row)==key and selectable(row):
            return row
    raise ValueError('신청서가 바뀌었습니다. 현장을 다시 선택해 주세요.')


def original(row):
    from . import records
    path=records.original(row['path'])
    if not row.get('member'):
        return path
    with zipfile.ZipFile(path) as z:
        for entry in z.infolist():
            name=entry.filename
            if not entry.flag_bits & 0x800:
                try:
                    name=name.encode('cp437').decode('cp949')
                except UnicodeError:
                    pass
            if norm(row['member']) in (norm(name),norm(entry.filename)) and entry.file_size<=150*1024*1024:
                data=z.read(entry)
                if hashlib.sha256(data).hexdigest()!=row['sha']:
                    break
                dest=DATA.parent.parent.parent/'작업임시'/'원본참조'/token(row)
                dest.mkdir(parents=True,exist_ok=True)
                target=dest/('원본'+Path(row['member']).suffix.lower())
                if not target.is_file() or digest(target)!=row['sha']:
                    import tempfile
                    with tempfile.NamedTemporaryFile(dir=dest,delete=False) as f:
                        f.write(data)
                    os.replace(f.name,target)
                return target
    raise ValueError('압축파일 안의 작성본이 변경되었습니다. 파일 목록을 갱신해 주세요.')


def digest(path):
    with path.open('rb') as src:
        return hashlib.file_digest(src,'sha256').hexdigest()


def verified(row):
    path=original(row)
    if digest(path)!=row['sha']:
        raise ValueError('작성본이 수정되었습니다. 목록 갱신 후 새 판본을 불러오세요.')
    return path


def match(docs, vendor, target, batch):
    """문서명이나 지번 단독으로 가져오지 않는다. 수량 근거의 내용이 같아야 한다."""
    keys={d.sha256 for d in docs}
    if not keys:
        return None
    hits=[]
    for row in catalog():
        if not selectable(row):
            continue
        roles=row.get('sources',{})
        if not keys.issubset(roles):
            continue
        kinds={roles[k] for k in keys}
        if not kinds.intersection(('design','both')):
            continue
        if len(keys)==1 and 'both' not in kinds:
            if not target or not any(parcel.same(target,p) for d in docs for p in d.parcels):
                continue
        if vendor and vendor!='auto' and row['vendor']!=vendor:
            continue
        if batch and (row.get('batch') or '1차')!=batch:
            continue
        p=parcel.parse(row['site'])
        if not p or (target and not parcel.same(target,p)):
            continue
        if any(parcel.filename_parcels(d.name) and not any(parcel.same(a,p) for a in parcel.filename_parcels(d.name)) for d in docs):
            continue
        hits.append((row,p))
    if len(hits)!=1:
        return None
    row,p=hits[0]
    try:
        path=verified(row)
    except (ValueError,OSError,zipfile.BadZipFile):
        return None
    roles={d.sha256:(row['sources'][d.sha256] if row['sources'][d.sha256] !='unknown'
                      else 'design' if d.sheets else 'permit') for d in docs}
    return dict(workbookPath=str(path),workbookName=Path(row.get('member') or row['path']).name,
                workbookSha256=row['sha'],site=p.display(),vendor=row['vendor'],batch=row.get('batch') or '',
                parcelKey=list(p.key),origin='기존 수집허가',evidenceHashes=sorted(keys),roles=roles,prior=row)


def for_workbook(doc, batch=''):
    return next((x for x in catalog() if x['sha']==doc.sha256 and selectable(x)
                 and (not batch or (x.get('batch') or '1차')==batch)),None)



def restore_quantity(source, dest, item):
    """수량표에서 다시 산출한 항목만 제출 서식의 해당 주소에 수식과 표시값으로 쓴다."""
    from .xlsxbook import Book
    from . import readers
    if Path(source).suffix.lower() not in ('.xlsx','.xlsm'):
        raise ValueError('기존 XLS에 수량이 비었습니다. 새 신청 방식으로 계산하세요.')
    book=Book(source)
    title=item['sheet']
    sheet=book[title]
    layout=item.get('layout') or title
    if layout=='허가신청서':
        old='수허가자' in re.sub(r'\s+','',str(sheet.read('B15')[0]))
        cells=('E26','I26','J26','L26') if old else ('E29','H29','J29','L29')
    elif layout=='신청서':
        cells=('E25','F25','G25','I25') if item['refs']['site'].endswith('D14') else ('E29','F29','G29','I29')
    else:
        raise ValueError('기존 신청서의 수량란을 확인하세요.')
    written={}
    for key,ref in zip(('volume','tons','conifer','broadleaf'),cells):
        if key not in item['recovered']:
            continue
        if item['refs'][key]=='산입 대상 없음':
            sheet.set(ref,0)
            continue
        tab,_,refs=item['refs'][key].rpartition('!')
        if not book.has_sheet(tab) or not re.fullmatch(r'[LMNO]\d+(?:,[LMNO]\d+)*',refs):
            raise ValueError('집계표의 수량 주소를 확인하세요.')
        label="'"+tab.replace("'","''")+"'!"
        formula='+'.join(label+c for c in refs.split(','))
        if key!='volume':
            if refs[0] in 'MO':
                from .site_reader import volume_terms
                parts=list(volume_terms(item['species'], key))
                if ','.join(c for c,_,_ in parts)!=refs or any(rate is None for _,_,rate in parts):
                    raise ValueError('수종별 재적 환산 근거를 확인하세요.')
                formula='+'.join(label+c+'*'+rate for c,_,rate in parts)
            else:
                # Legacy records carry explicit kg references.
                formula='('+formula+')/1000'
        if len(formula)>8000:
            raise ValueError('수종별 합산 수식 길이를 확인하세요.')
        written[ref]=item['fields'][key]
        sheet.set(ref,written[ref],formula='='+formula)
    if not written:
        raise ValueError('재계산 근거가 없습니다.')
    book.save(dest)
    grid=readers.workbook_sheets(dest)[title]['cells']
    if not all(abs(grid[ref][0]-v)<1e-7 and grid[ref][1] for ref,v in written.items()):
        raise ValueError('수량 수식 또는 표시값 저장을 확인하세요.')


def _as_record(row):
    f=row['fields']
    info={'원본 번호':row['id'],'계산 구분':{'all':'산불피해목','pine':'재선충','none':'일반'}.get(row.get('rule'),'구분 보류'),
          '허가번호':row.get('permit'),'차수':row.get('batch'),'기존 신청량(t)':f.get('tons'),
          '기존 수집재적(㎥)':f.get('volume'),'수집면적(㎡)':f.get('collectArea'),
          '침엽수(t)':f.get('conifer'),'활엽수(t)':f.get('broadleaf'),
          '중량 출처':row.get('refs',{}).get('tons'),'확인 항목':' · '.join(row.get('issues',[]))}
    verified_totals=row.get('status')=='일치' and not row.get('issues')
    return dict(title=row['site'],company=row['vendor'],date=row.get('date') or '',batch=row.get('batch') or '',
                status='일치' if verified_totals else '검토 필요', path=row['path'],tons=f.get('tons'),
                counted=bool(verified_totals),review=not verified_totals,details={k:v for k,v in info.items() if v not in (None,'')},
                sourceKey=token(row),dynamic=True)


def overlay(kind, base):
    from . import rounds
    if kind=='cert':
        return rounds.archive_rows(kind,base)
    current=list(catalog())
    indexed={str(x['id']):x for x in current}
    replaced=_json(DELTA,{})
    rows=[]
    for row in base:
        item=indexed.get(str(row['details'].get('원본 번호')))
        if norm(row['path']) in replaced:
            if not item or norm(item['path']) in replaced:
                continue
            row=dict(row,path=item['path'])
        if item and selectable(item):
            fields=item['fields']
            details={'기존 신청량(t)':fields.get('tons'),'기존 수집재적(㎥)':fields.get('volume'),**row['details']}
            if item.get('approval'):
                approved=item['approval']
                details.update({'승인 공문':approved.get('document'), '승인 수량(t)':approved.get('tons'),
                                '공문 수집기간':approved.get('term')})
            row=dict(row,sourceKey=token(item),details=details)
            if item.get('batch'):
                row['batch']=item['batch']
        rows.append(row)
    rows.extend(_as_record(x) for x in current if str(x['id']).startswith('auto-') and selectable(x))
    return rounds.archive_rows(kind,rows)


def _written(value):
    """신청서에서 일·월이 비어 있으면 원문에 적힌 정밀도만 유지한다."""
    if isinstance(value,(dt.date,dt.datetime)):
        return value.isoformat()[:10]
    s=re.sub(r'\s+', '', str(value or ''))
    stamp=re.fullmatch(r'(20\d{2})년(\d{0,2})월(\d{0,2})일',s)
    if not stamp:
        stamp=re.fullmatch(r'(20\d{2})[./-](\d{1,2})[./-](\d{1,2})\.?',s)
    if not stamp:
        return ''
    year,month,day=stamp.groups()
    if not month:
        return year if not day else ''
    if not 1<=int(month)<=12:
        return ''
    if not day:
        return f'{year}-{int(month):02}'
    try:
        return dt.date(int(year),int(month),int(day)).isoformat()
    except ValueError:
        return ''


def _from_cells(cells):
    """허가신청서와 증명신청서의 양식 차이를 반영한다."""
    result={}
    for row in range(1,45):
        label=re.sub(r'\s+','',str(cells.get('B'+str(row)) or ''))
        if label.startswith('성명(업체명)'):
            result['applicant']=cells.get('D'+str(row))
        elif label.startswith('공급처'):
            result['supplier']=cells.get('D'+str(row+1))
        if row>=24:
            date=_written(cells.get('A'+str(row)))
            if date:
                result['date']=date
    return result


@lru_cache(maxsize=1024)
def _cover(path,sheet,mtime,size):
    """현장 통계용 표지 몇 칸만 읽고 파일이 바뀌면 갱신한다."""
    if path.suffix.lower()=='.xls':
        import xlrd
        book=xlrd.open_workbook(str(path),on_demand=True)
        try:
            tab=book.sheet_by_name(sheet)
            cells={}
            for r in range(min(tab.nrows,44)):
                for c in (0,1,3):
                    if c>=tab.ncols:
                        continue
                    cell=tab.cell(r,c)
                    if cell.ctype==xlrd.XL_CELL_DATE:
                        value=xlrd.xldate.xldate_as_datetime(cell.value,book.datemode)
                    else:
                        value=cell.value
                    cells[chr(65+c)+str(r+1)]=value
        finally:
            book.release_resources()
    else:
        from . import library
        refs={c+str(n):c+str(n) for c in 'ABD' for n in range(1,45)}
        cells=library._cells(path,{sheet:refs,'위임장 ':{'delegate':'J19'}})
    fields=_from_cells(cells)
    if cells.get('delegate'):
        fields['delegate']=cells['delegate']
    return fields


def _stat_cover(row,sheet):
    values=dict(row.get('cover') or {})
    if not row.get('member'):
        try:
            from . import records
            path=records.original(row['path'])
            info=path.stat()
            if fc.local_source(row['path'],info.st_size,info.st_mtime_ns):
                values.update(_cover(path,sheet,info.st_mtime_ns,info.st_size))
        except Exception:
            # 잠긴 원문의 작성일을 허가일·파일 수정일로 대체하지 않는다.
            pass
    date=values.get('date') or ''
    values['dateBasis']={10:'작성일',7:'작성월',4:'작성연도'}.get(len(date),'작성일 미상')
    values['date']=date
    return values


def stats_rows():
    """현장 통계에서 원장과 자료폴더가 같은 파일을 각각 합산하지 않도록 경로를 제공한다."""
    from . import records, rounds
    for row in catalog():
        if not selectable(row):
            continue
        f=row['fields']
        cover=_stat_cover(row,row.get('sheet') or '허가신청서')
        yield dict(source='과거 제출본',kind='수집허가 신청',path=row['path'],site=row['site'],
                   vendor=row['vendor'],permitNo=row.get('permit'),holder=f.get('holder'),
                   areaM2=f.get('area'), volume=f.get('volume'), totalT=f.get('tons'),
                   coniferT=f.get('conifer'), broadleafT=f.get('broadleaf'),
                   batch=row.get('batch') or '', period=row.get('term'), **cover)
    for row in rounds.archive_rows('cert',records._base('cert')):
        if not row.get('counted'):
            continue
        d=row['details']
        cover=_stat_cover(row,row.get('sheet') or '1.발급신청서')
        yield dict(source='과거 제출본',kind='증명신청',path=row['path'],
                   site=d.get('신청서 기재 소재지') or row['title'],vendor=row['company'],
                   batch=rounds.batch(d.get('차수')),permitNo=d.get('수집 승인번호'),
                   approvedT=d.get('예정량 (t)'),weighT=d.get('계측 합계 (t)'),
                   weighCount=d.get('계측 전표 수'),period=d.get('기간'), **cover)


def superseded(path):
    if not path:
        return False
    key=norm(path).removeprefix('//?/')
    root=norm(fc.DESKTOP).rstrip('/')+'/'
    return key.removeprefix(root) in _json(DELTA,{})


def sync(changes):
    """한 건이 잠겨 있어도 나머지 신청서를 반영하고 실패한 파일만 재시도한다."""
    from . import records, rounds, site_reader
    retry=[]
    certs=[x for x in changes if x['folder']==15]
    if certs:
        try:
            rounds.sync_certificates([x['path'] for x in certs])
        except OSError:
            retry.extend(x['id'] for x in certs)
    affected=[x for x in changes if x['folder']==13 and Path(x['path']).suffix.lower() in ('.xls','.xlsx','.xlsm','.zip')]
    if not affected:
        return retry
    with _LOCK:
        existing=_json(DELTA,{})
        current=dict(existing)
        for change in affected:
            rel=change['path']
            key=norm(rel)
            if change['action']=='removed':
                current[key]=[]
                continue
            try:
                path=records.original(rel)
                stamp=path.stat()
                contents=site_reader.parse(path,rel)
                latest=path.stat()
                if (stamp.st_mtime_ns,stamp.st_size)!=(latest.st_mtime_ns,latest.st_size):
                    raise OSError('작성 중인 신청서')
            except Exception:
                # 동일 이름의 변경 중인 원본에는 이전 수량을 다시 붙이지 않는다.
                current[key]=[]
                retry.append(change['id'])
                continue
            previous=[x for x in _json(BASE,[]) if norm(x['path'])==key]
            if previous and {x['sha'] for x in previous}=={x['sha'] for x in contents}:
                current.pop(key,None)
            else:
                current[key]=contents
        if current!=existing:
            tmp=DELTA.with_suffix('.tmp')
            tmp.write_text(json.dumps(current,ensure_ascii=False,allow_nan=False),'utf8')
            os.replace(tmp,DELTA)
    return retry
