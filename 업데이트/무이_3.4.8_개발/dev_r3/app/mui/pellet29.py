"""펠릿 시험성적서. 거래처별/시료별 단위와 성적서 원본의 연결을 유지한다."""
from __future__ import annotations
import os,re,hashlib,time,zipfile,io,threading,copy,unicodedata
from pathlib import Path
from datetime import datetime
from collections import defaultdict
from . import filecatalog
DESK = Path('\\\\?\\'+str(filecatalog.DESKTOP)) if os.name=='nt' else filecatalog.DESKTOP
COMPANIES = ['한국남동발전','SGC에너지','한화에너지','한국남부발전','CGN대산전력','한국서부발전','한국중부발전']
LABS=('대덕분석기술연구원','인터텍','한국SGS')
_LOCK=threading.Lock()
_READY=threading.Event()
_DB=None
_ACTIVE=False
_UPDATED=0
_FILES={}
_CACHE={}
_FAILED=''
_MAX=84*1024*1024
RELEVANT=re.compile(r'(?:SGS[- _]?B?|한국에스지에스|에스지에스|eCertificate|[DKF][- _]?2\d[- _]?\d{4,6}|KR\s*\d{2,3}[- _]|성적|분석보고서|사후\s*검사|인터텍|Intertek|대덕(?:분석|기연)|Daedeok|DARI|발열량|중금속|[Tt]est[ _-]?[Rr]esult|검사결과|규격확인서|품질검사|검정증|성분검사|시험보고|분석증명|입고분.*샘플)',re.I)
NOT_REPORT=re.compile(r'EstimatePaper|샘플링 *리포트|품질비교표|비교표|[IT]-.+?\d{6}\(|TEST FEE|KVA|변압기|수질검사|목재칩|우드칩|톱밥|임업진흥원|계산서|수입신고필증|[Ii]ntertek [Ss]tandard|자석보고서|샘플보고서|견적서|시험의뢰서|시험분석의뢰|신청서|통장사본|운송비|영수증|사업자등록|검사수수료|세금계산|공급계약서|청구서류목록|품질기준|인감증명|거래명세|^\s*[IT]-.+-(?:2\d){3}\(',re.I)
STRONG=re.compile(r'SGS[- _]?B\d\d[- _]?\d{4,6}|(?<![a-z0-9])[DKF][- _]?2\d[- _]?\d{4,6}|KR\s*\d{2,3}[- _][0-9UE].*(?:분석보고서|성적서|[.]pdf$)|시험성적서|성분검사서|성적서[. ]|시험보고서',re.I)
# 원본에서 품목을 확인한 비펠릿 시험. 내용이 바뀌면 다시 판독한다.
_OTHER={
    'ad66c5d30ac0cdff851366eca42a3074f4e95b4cdb602a747a284b5260c2c7ba':'토양',
    '506688faf6acfa4c8c72863839c88bc0a6458c4c27249571ce9da26df123ae6c':'폐합성수지',
    '7270e63f384f5cc038e55086b32e949ab44e724b96261074d911d1c462f99b85':'폐합성수지',
    'cf6ba0933c424d34ebcb26d0d15dccfb432a655e060870862c9ae4c845152c20':'목재칩',
    'e98ff2e73b911e131020ca0f000790ca34d41656f7f80fe7ebb4676fe4948fb9':'목재칩',
}
def _hash(data):
    return hashlib.sha256(data).hexdigest()
def _label(s):
    return unicodedata.normalize('NFC',str(s)).replace('\\','/')
def _member(info):
    s=info.filename
    if not (info.flag_bits&0x800):
        try:s=s.encode('cp437').decode('cp949')
        except UnicodeError:pass
    return _label(s)
def _roots():
    if DESK.is_dir():
        for d in sorted(DESK.iterdir(),key=lambda x: (x.name.startswith('1.'),x.name)):
            if d.is_dir() and re.fullmatch(r'(?:(?:[1-9]|10|11|19|23)\..+|SCAN)',d.name,re.I):yield d
    for name in ('문서','Documents'):
        p=DESK.parent/name/'ChatGPT'/'에코에너지원'
        if p.is_dir():yield p
def _ok_file(p,root):
    try:return p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(root.resolve()) and not filecatalog.EXCLUDE.search(str(p.relative_to(root)))
    except OSError:return False
def _files():
    for d in _roots():
        for folder,sub,names in os.walk(d,followlinks=False):
            sub[:]=[s for s in sub if not s.startswith(('.','~')) and s not in ('LUMI_16','업데이트백업','작업임시','보관함','node_modules') and not filecatalog.EXCLUDE.search(s) and not os.path.islink(os.path.join(folder,s))]
            for n in sorted(names):
                if n.startswith(('~','.')) or not n.lower().endswith(('.pdf','.zip')):continue
                f=Path(folder)/n
                if not _ok_file(f,d):continue
                yield d,f,_label(f.relative_to(d.parent))
def _candidate(path):
    name=re.split(r'[/!]',path)[-1]
    if not name.lower().endswith('.pdf') or filecatalog.EXCLUDE.search(name):return False
    if re.search(r'SGS[- _]?B\d{2}[- _]?\d{4,6}',name,re.I):return True
    if NOT_REPORT.search(name):return False
    if RELEVANT.search(name) or re.match(r'(?:\d+|[0-9._ -]+)\.pdf$',name,re.I):return True
    if re.search('(?i)SGS|에스지에스|사전검사|사후검사|시험성적|샘플링|품질성적|성분검사|분석보고서|대덕분석|인터텍|대금청구|[Ss]ample|성적서',path):return True
    if re.match(r'(?:[56789]|10|23)\.',path):return True
    return False
def _read_chain(f,chain):
    if not chain:
        if f.stat().st_size>_MAX:raise ValueError()
        return f.read_bytes()
    data=f
    for index,crc in chain:
        with zipfile.ZipFile(data) as z:
            info=z.infolist()[index]
            if info.CRC!=crc or info.file_size>_MAX:raise ValueError()
            b=z.read(info)
            data=io.BytesIO(b)
    return b
def _zip(data,path,chain=()):
    with zipfile.ZipFile(data) as z:
        for i,x in enumerate(z.infolist()):
            if x.is_dir() or x.file_size>_MAX or x.flag_bits&1:continue
            name=_member(x)
            if filecatalog.EXCLUDE.search(name):continue
            s=path+'!'+name
            key=chain+((i,x.CRC),)
            if name.lower().endswith('.zip') and len(chain)<2:
                try:yield from _zip(io.BytesIO(z.read(x)),s,key)
                except Exception:continue
            elif _candidate(s):
                yield s,key,lambda x=x:z.read(x)
def _rank(r):
    path=r['path']
    return (r['status']=='확인','DRAFT' not in path.upper(),r.get('company')!='미지정','!' not in path,len(r.get('values',{})),-len(path))
def _key(r):
    return (r.get('lab'),str(r.get('no') or r['id']).replace(' ','').upper())
def _merge(rows,pending):
    unique={};dup=0
    revised=set()
    for r in rows:
        if r['status']=='확인' and r.get('supersedes'):
            revised.add((r['lab'],r['supersedes']))
            revised.add((r['lab'],r['supersedes'].split('/M')[0]))
    for r in sorted(rows,key=_rank,reverse=True):
        k=_key(r)
        if k in revised:dup+=1;continue
        if k not in unique:
            unique[k]=r
            continue
        a=unique[k]
        if r['id']==a['id'] or r['status']=='초안' or a['status']!='초안' and r['values']==a['values'] and r['units']==a['units'] and r['bases']==a['bases']:
            dup+=1
            if a['company']=='미지정' and r['company']!='미지정':a['company']=r['company']
            elif r['status']=='확인' and a['company']!=r['company'] and r['company']!='미지정':
                a['company']='미지정'; a['status']='보류';a['note']='같은 성적서의 거래처가 여러 곳에 연결됩니다.'
            continue
        if a['status']=='확인' and r['status']=='보류':
            pending.append(dict(id=r['id'],filename=r['filename'],reason='동일 번호의 다른 파일 · 판독 보류'))
            continue
        for item in (r,a):
            item['status']='보류';item['note']='같은 성적서 번호의 측정값이 다릅니다.'
        unique[k+(r['id'],)]=r
    out=list(unique.values())
    # 같은 시료의 중복 항목만 제한한다. 검출한계와 수치 0을 구분한다.
    groups=defaultdict(list)
    for r in out:
        if r.get('sampleGroup') and r['status']=='확인':
            for m,v in r['values'].items():
                groups[r['lab'],r['company'],r['sampleGroup'],m,r['units'].get(m,''),r['bases'].get(m,'')].append(r)
    for k,items in groups.items():
        if len(items)<2:continue
        items.sort(key=lambda x:(-len(x['values']),x['no']))
        same=len(set(x['values'][k[3]] for x in items))==1
        for r in items[1 if same else 0:]:
            if k[3] not in r['omitAvg']:r['omitAvg'].append(k[3])
            msg='같은 시료의 공통 항목은 평균에 한 번 반영' if same else '동일 시료의 값이 달라 해당 항목은 평균 보류'
            if msg not in r['note']:r['note']=(r['note']+' · '+msg).strip(' ·')
    return sorted(out,key=lambda r:(r.get('month',''),r['date'],r['no']),reverse=True),dup
def _scan():
    global _CACHE
    from . import intertek29,daedeok29,sgs30
    from .pellet_book29 import origin
    rows=[];pending=[];paths={};used={};seen=set();extra=set();skipped=0
    def visit(root,f,path,chain,get,stamp):
        nonlocal skipped
        key=(str(f),stamp,chain)
        name=re.split('[/!]',path)[-1]
        try:
            if key in _CACHE:
                digest,parsed=_CACHE[key]
            else:
                blob=get()
                if len(blob)>_MAX or not blob.startswith(b'%PDF'):return
                digest=_hash(blob)
                parsed=[]
                for reader in (sgs30,daedeok29,intertek29):
                    if parsed:break
                    if reader is intertek29 and (parsed or re.search(r'[DKF]-2\d-\d{4,6}',name,re.I)):continue
                    try:parsed.extend(reader.parse(blob,path) or [])
                    except Exception:
                        if STRONG.search(name):skipped+=1
                used[key]=(digest,parsed)
            used[key]=(digest,parsed)
            if not parsed:
                if digest in _OTHER:return
                if (STRONG.search(name) or re.search('한국SGS|SGS[- _]?B|에스지에스',name,re.I)) and not re.search('DRAFT|금액|정산|양식|기준표|송장|계약서|샘플사진|표준|운송|시료채취|제출목록',name,re.I):
                    if digest not in seen:
                        pending.append(dict(id=digest,filename=name,reason=('앞장 없음 · F-22-10107 계열과 19항목 일치, 발급번호·귀속 미확인' if digest=='8ebad619e7f5c52936e7d9df9887a7c5c70ca6880a30d9e25834aba0fe4edb66' else '검사 결과 또는 시료 확인 필요')))
                        seen.add(digest); paths[digest]=(root,f,chain,name)
                return
            if digest not in paths or not chain:paths[digest]=(root,f,chain,name)
            for orig in parsed:
                r=copy.deepcopy(orig)
                for field in ('company','date','basis','month','purpose','contract','supplier','kind','no','sample','page','note'):
                    r[field]=str(r.get(field) or '')
                r['company']=r['company'] or '미지정'
                if not r['purpose']:r['purpose']=r['kind']
                for obj in ('values','bases','units'):
                    if '크로뮴' in r.get(obj,{}) and '크롬' not in r[obj]:
                        r[obj]['크롬']=r[obj].pop('크로뮴')
                if r['company'] not in COMPANIES:extra.add(r['company'])
                r.update(path=path,filename=name,id=digest,originGroup=origin(r))
                r.setdefault('bases',{});r.setdefault('units',{});r.setdefault('values',{});r.setdefault('omitAvg',[])
                r.setdefault('status','확인')
                if re.search('DRAFT|초안',name,re.I):r['status']='초안'
                if not r['no'] or not r['values']:r['status']='보류'
                rows.append(r)
        except Exception:skipped+=1
    for root,f,path in _files():
        try:
            st=f.stat(); stamp=(st.st_size,st.st_mtime_ns)
            if f.suffix.lower()=='.zip':
                for sp,chain,get in _zip(f,path):visit(root,f,sp,chain,get,stamp)
            elif _candidate(path) and st.st_size<=_MAX:visit(root,f,path,(),f.read_bytes,stamp)
        except Exception:skipped+=1
    out,dup=_merge(rows,pending)
    from .limits30 import note
    for item in out:
        if item['lab']=='인터텍':
            info=note(item)
            if info and info not in item.get('note',''):
                item['note']=' · '.join(filter(None,[item.get('note',''),info]))
    nos={r['no'] for r in out}
    # 보류된 한국SGS 자료는 기존 번호와 파일명이 같아도 원문이 다르면 그대로 남긴다.
    pending=[x for x in pending if re.search('SGS|에스지에스',x['filename'],re.I) or not any(re.search(re.escape(n)+r'(?![\d-])',x['filename'],re.I) for n in nos)]
    # 파일명에 남원공장이 적힌 뒷면은 SNC ENERGY F-22-10107/M1 2쪽과 텍스트 및 렌더가 같다.
    back='8ebad619e7f5c52936e7d9df9887a7c5c70ca6880a30d9e25834aba0fe4edb66'
    if any(x['id']==back for x in pending) and 'F-22-10107/M2' in nos:
        pending=[x for x in pending if x['id']!=back]
        dup+=1
        target=next(r for r in out if r['no']=='F-22-10107/M2')
        target['note']=(target.get('note','')+' · 남원공장 I2 파일은 M1 뒷장과 동일. 별도 국내산 실적으로 집계하지 않음').strip(' ·')

    valid={r['id'] for r in out}
    pending=[p for p in pending if p['id'] not in valid]
    _CACHE=used
    return dict(rows=out,pending=pending,companies=COMPANIES+sorted(extra-{'미지정'})+['미지정'],duplicates=dup,skipped=skipped,checked=len(used),
                updated=datetime.now().strftime('%Y-%m-%d %H:%M')),paths
def _update():
    global _ACTIVE,_DB,_UPDATED,_FILES,_FAILED
    try:
        data,paths=_scan()
        with _LOCK:_DB,_FILES,_UPDATED,_FAILED=data,paths,time.monotonic(),''
    except Exception:
        with _LOCK:_FAILED='검사 원본을 다시 읽지 못했습니다. 새로 읽기를 눌러 주세요.'
    finally:
        with _LOCK:_ACTIVE=False;_READY.set()
def snapshot(refresh=False,wait=False):
    global _ACTIVE
    with _LOCK:
        if not _ACTIVE and (refresh or not _FAILED and (not _DB or time.monotonic()-_UPDATED>120)):
            _ACTIVE=True;_READY.clear()
            threading.Thread(target=_update,daemon=True).start()
    if wait and not _READY.wait(230):raise ValueError('검사 자료 확인 중입니다. 잠시 후 다시 시도하세요.')
    with _LOCK:
        if _FAILED and not _ACTIVE:raise ValueError(_FAILED)
        return dict(_DB or dict(rows=[],companies=COMPANIES,pending=[],duplicates=0,updated=''),scanning=_ACTIVE)
def filtered(data,q):
    # 발급월 조회에서도 시료월/대금청구월 자체는 따로 보존한다.
    def period(r):
        if q.get('by')!='issued':return r
        month=str(r.get('date',''))[:7]
        if not re.fullmatch(r'20\d{2}-(?:0[1-9]|1[012])',month):month=''
        note='원래 기준 '+str(r.get('month',''))+' '+str(r.get('basis',''))
        return dict(r,month=month,basis='발급월',note=' · '.join(x for x in (note,r.get('note')) if x))
    def match(r):
        for k in ('company','kind','lab','year','month','origin'):
            value=q.get(k,'')
            if not value:continue
            actual={'origin':r.get('originGroup','미확인'),'year':r.get('month','')[:4],'month':r.get('month','')[5:]}.get(k,r.get(k,''))
            if actual!=value:return False
        return True
    selected=[r for r in map(period,data['rows']) if match(r)]
    if not selected:raise ValueError('선택한 범위에 성적서가 없습니다.')
    return dict(data,rows=selected,filters={k:q[k] for k in ('year','month','company','kind','lab','origin','by') if q.get(k)})
def source(docid):
    with _LOCK:entry=_FILES.get(docid)
    if not entry:return None
    root,f,chain,name=entry
    try:
        if _ok_file(f,root):
            raw=_read_chain(f,chain)
            if _hash(raw)==docid and raw.startswith(b'%PDF'):return name,raw
    except Exception:pass
    return None

