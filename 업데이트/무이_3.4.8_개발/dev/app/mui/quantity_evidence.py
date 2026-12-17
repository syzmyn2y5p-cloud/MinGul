"""수량 검증에서만 쓰는 읽기 전용 원문 확인. 원장과 원본을 수정하지 않는다."""
from collections import Counter, defaultdict
from decimal import Decimal
from functools import lru_cache
import hashlib
from pathlib import Path
import re
from . import balance_source as bs, records

# 텍스트가 없는 수집허가 문서의 스캔 판독값은 원문 전체 SHA-256이 같을 때만 사용.
_SCAN_G = {
    '1e8788c73450e9b71fda4cb9faa597c7aa821c74be0e39bbfb394782f071d1b3': 256470000,
    'f4c0661cf012934f0c745b83452c3db972740b0dc4b661ff3d2b2efd659dd3de': 68940000,
    '6797bade2735e142826c8ab9dd4748a27d83fc970991a7fc40b4f1d01b0c405f': 3852730000,
    '92bf8a93accd556a770cf3cfb0259f3f7eed59ad7feb4cab31650fb14bdeaa1f': 11792820000,
    bs._AMENDMENT[1]: 2388700000,
}


@lru_cache(maxsize=224)
def _read(path, members, stamp, size):
    name,blob=bs._read_source(path,members)
    digest=hashlib.sha256(blob).hexdigest()
    if digest in _SCAN_G:
        return digest,''
    pages=bs._read_pages(name,blob)
    return digest,bs._compact(' '.join(pages)).replace(',','')


def grant(row):
    """일치는 공문 내 수치 표기, 수종별 합산 또는 보관 스캔의 재확인 범위로 한정."""
    if row.get('permitG') is None:
        return None,'단위·수량 미확인'
    try:
        path,members=bs._location(row['source'])
        f=bs._safe(bs._paths(None,None)[0],path)
        if not f:
            return None,'허가 원문 없음'
        st=f.stat()
        digest,txt=_read(f,members,st.st_mtime_ns,st.st_size)
        if digest in _SCAN_G:
            return Decimal(_SCAN_G[digest])/1000000,('변경허가증 추가 · ' if row.get('registrySource') else '')+'스캔 판독 원문 동일'
        q=Decimal(row['permitG'])/1000000
        note=row.get('note','').replace(',','')
        if note.startswith('수종별 명시 톤 합산'):
            terms=re.findall(r'\d+\.\d{2}',note.split('. ')[0])
        elif note.startswith('공문 침엽수'):
            terms=re.findall(r'(\d+\.\d{2})t',note[:60])
        else:
            terms=[]
        if len(terms)>1 and all(txt.count(t)>=c for t,c in Counter(terms).items()):
            return sum(map(Decimal,terms)),'원문 수종별 합산 · '+' + '.join(terms)
        # 표 추출 시 인접 열의 숫자가 붙을 수 있다. 숫자 일치는 단위나 권리 확인을 뜻하지 않는다.
        if ('.' in format(q,'f') and format(q,'f') in txt) or format(q,'f')+'.0' in txt:
            return q,'원문 수치 표기'
        if re.search(re.escape(format(q,'f'))+r'(?:\.0+)?(?:톤|[Tt])',txt):
            return q,'원문 수치 표기'
        return None,'원문 수치 재확인'
    except Exception:
        return None,'원문 수치 판독 보류'


@lru_cache(maxsize=3)
def _tickets(filepath, mtime, size):
    from xlrd import open_workbook
    if size>96*1024*1024 or filepath.suffix.lower()!='.xls':
        raise ValueError('계량 원장 형식 확인')
    book=open_workbook(str(filepath),on_demand=True)
    try:
        table=book.sheet_by_name('Sheet1')
        columns=['계량일자','1차중량','2차중량','감량','실중량','납품업체','대분류','납품품목']
        ix=[table.row_values(0).index(name) for name in columns]
        return {i+1:tuple(table.cell_value(i,n) for n in ix) for i in range(1,table.nrows)}
    finally:
        book.release_resources()


def _numbers(evidence,last):
    s=re.fullmatch(r'Sheet1\s+([\d, \-–]+)행',evidence)
    if not s:
        raise ValueError('입고 전표 근거 위치 확인')
    ids=[]
    for part in s[1].split(','):
        pair=re.fullmatch(r'(\d+)(?:[–-](\d+))?',part.strip())
        if not pair:
            raise ValueError('입고 전표 범위 확인')
        a=int(pair[1])
        b=int(pair[2] or a)
        if not 2<=a<=b<=last or len(ids)+b-a+1>last:
            raise ValueError('입고 전표 행 번호 확인')
        ids.extend(range(a,b+1))
    return ids


def receipt_rows(items):
    """대분류, 거래처, 연월, 전표행 중복, 실중량 및 입고 방향을 원장 원본에서 재검사."""
    files=defaultdict(list)
    for r in items:
        if r.get('counted'):
            files[r['path']].append(r)
    result={}
    info=[]
    for file,rs in files.items():
        try:
            f=records.original(file)
            stat=f.stat()
            rows=_tickets(f,stat.st_mtime_ns,stat.st_size)
            by_item={r['key']:_numbers(r['details']['근거'],len(rows)+1) for r in rs}
            seen=Counter(i for ids in by_item.values() for i in ids)
            for r in rs:
                ids=by_item[r['key']]
                label=r['title'].split('·')[0].strip()
                correct=bool(ids) and len(ids)==r['details']['전표(건)']
                kg=Decimal(0)
                for i in ids:
                    day,gross,tare,cut,net,company,group,kind=rows[i]
                    if (seen[i]!=1 or not str(day).startswith(r['date']) or group!=label or company!=r['company'] or
                        '반품' in str(kind) or net<=0 or gross-tare-cut!=net):
                        correct=False
                    kg+=Decimal(str(net))
                result[r['key']]=(kg/1000, correct, '계량 원본 실중량·방향·중복' if correct else '계량 전표의 날짜·거래처·품목·중복·방향 확인')
            # 원장의 상세 범위에 따라 미배정 전표를 별도로 보여주고 입고에 자동 합산하지 않는다.
            gaps=defaultdict(list)
            for i,(day,gross,tare,cut,net,company,group,kind) in rows.items():
                if i in seen or group not in ('미이용','연료용','연료용펠릿') or str(day)[:4]<'2026':
                    continue
                bucket='반품' if '반품' in str(kind) else '방향 확인' if gross<tare else '미배정 확인'
                gaps[(group,bucket)].append((i,net))
            for (group,bucket),other in gaps.items():
                info.append((group+' '+bucket,len(other),sum(q for i,q in other)/1000,
                    Path(file).name+' · Sheet1 '+', '.join(str(i) for i,q in other[:12])+'행'+(' 등' if len(other)>12 else '')))
        except Exception:
            for r in rs:
                result[r['key']]=(None,False,'계량 원본·전표 연결 확인')
    return result,info

