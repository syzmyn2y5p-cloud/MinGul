"""현장 단위 검색과 판독 보조. 원본은 사용자가 한 건을 고른 뒤에만 복사한다."""
import os,re,time,unicodedata
from pathlib import Path
from . import uploads

ROOTS={'cert':'15.미이용 인증서','collect':'13.미이용 수집신청서'}
def compact(s):
    return re.sub(r'[^0-9가-힣a-z-]','',unicodedata.normalize('NFC',s).casefold())
def tokens(s):
    s=re.sub(r'미이용|산림바이오매스|자료|현장|자동으로|자동검색|인증서|증명(?:신청)?서?|수집(?:신청서?|신고|허가증?)?|파일|찾아줘|불러와|검색해줘|보여줘|폴더',' ',s)
    return list(dict.fromkeys(t for t in map(compact,s.split()) if t))
def has(t,ref):
    if t[-1].isdigit():return bool(re.search(r'(?<![0-9])'+re.escape(t)+r'(?![\d-])',ref))
    return t in ref

def field_text(raw):
    # 산139-1_2차와 산139-12를 구별한다. 한글 사이의 띄어쓰기는 무시한다.
    pieces=' '.join(compact(e) for e in re.split(r'[/\\_\s.()\[\]]+',str(raw)))
    return re.sub(r'(?<!\d) +| +(?!\d)','',re.sub(' +',' ',pieces))

def find(mode,q,desktop=None):
    if mode not in ROOTS or not isinstance(q,str) or len(q)>90 or len(compact(q))<2:
        raise ValueError('리·동 이름이나 업체명, 지번을 두 글자 이상 입력하세요.')
    terms=tokens(q)
    if not terms or len(''.join(terms))<2:raise ValueError('찾을 소재지나 업체명을 입력하세요.')
    root=(desktop or Path.home()/'OneDrive'/'Desktop')/ROOTS[mode]
    if not root.is_dir() or root.resolve()!=root.absolute():raise ValueError('현장 자료 위치를 확인하세요. 폴더 선택으로도 넣을 수 있습니다.')
    rows=[]; denied=[]; total=0
    for base,dirs,files in os.walk(root,followlinks=False,onerror=lambda e:denied.append(e.errno)):
        path=Path(base)
        dirs[:]=[v for v in sorted(dirs) if not v.startswith(('0.서류작성 양식','0.업무 참고자료','~$','.'))
                 and not (path/v).is_symlink() and not getattr(path/v,'is_junction',lambda:False)()]
        if path==root:continue
        names=[f for f in files if not uploads.housekeeping(f) and Path(f).suffix.lower() in uploads.SUPPORTED|{'.zip'}]
        if not names:continue
        part=path.relative_to(root)
        title=field_text(part)
        score=sum(has(t,title) for t in terms)
        if score!=len(terms) and not any(all(has(t,title+' '+field_text(f)) for t in terms) for f in names):continue
        # 회사 단위나 완료 목록 전체를 한 신청으로 묶지 않는다.
        if len(part.parts)==1 or path.name.startswith('0.') or (dirs and len(dirs)>15):continue
        if path.resolve()!=path.absolute():continue
        total+=1
        mark='진행 자료'
        if any('완료' in k for k in part.parts):mark='완료 자료'
        if '수집신청자료' in part.parts:mark='신청 근거'
        rows.append((score,int('완료' not in mark),int('신청 근거' in mark),str(part),
            dict(label=part.as_posix().replace('/',' › '),path=str(path),count=len(names),
                 status=mark,files=' · '.join(k for k,pat in (
                    ('공문·허가증','공문|허가증|수리증'),('계량','계량|계근|계측'),('기초자료','기초자료|소반|재적|설계'),('공사계약','공사.*계약|도급계약')) if any(re.search(pat,f) for f in names)))))
    rows.sort(key=lambda r:r[:4],reverse=True)
    return dict(items=[r[-1] for r in rows[:35]],total=total,denied=len(denied))

# 제한된 어휘만으로 모호한 원문의 분류를 보조한다. 주소·번호·업체명·파일·분량은 보내지 않는다.
FEATURES={
 'permit':('수허가자','허가일','승인번호','발급기관','처리기관','수집기간','승인일','수리일','신고일','시행','수신','허가량','허가면적','수집면적','허가기간'),
 'design':('흉고','경급','수고','소반','표준지','재적','본수','벌채면적','조사구','조사면적','벌채량','수종','생장량','표본점'),
 'weigh':('차량번호','차번','공차','총중량','입차시간','출차시간','중량','계량','감량','입고량','적재량','거래일시','전표번호'),
 'contract':('공사명','착공일','준공일','발주처','도급인','수급인','계약금액','계약번호','발주자','공사기간','계약기간','계약상대자')}
def signals(d):
    text=re.sub(r'\s+','',d.search_text()[:30000])
    return {k:[w for w in values if w in text] for k,values in FEATURES.items()}
def choose(hints):
    from . import local_assist as local
    import json
    model=local.LOCAL_MODEL
    if model not in local.status()['models']:return None
    info=local._check(model)
    options=['none',*hints]
    body=dict(model=model,stream=False,format={'type':'object','properties':{'group':{'type':'string','enum':options}},'required':['group'],'additionalProperties':False},
              messages=[{'role':'system','content':'현장 자료에서 실제로 찾은 항목명만 보고 문서 종류를 고르세요. permit 허가 공문, design 수량 기초자료, weigh 계량표, contract 공사계약서. 애매하면 none.'},
                        {'role':'user','content':json.dumps(sorted({w for v in hints.values() for w in v}),ensure_ascii=False)}],
              options={'temperature':0,'num_predict':30,'num_ctx':2048})
    if 'thinking' in (info.get('capabilities') or []): body['think']=False
    if not local.CHAT_LOCK.acquire(blocking=False):return None
    try:out=local._call('chat',body,timeout=18)
    finally:local.CHAT_LOCK.release()
    if out.get('done') is not True:return None
    kind=json.loads(out['message']['content']).get('group')
    return kind if kind in hints else 'none'
def assist(docs,mode,notes,chooser=None):
    from .classify import GROUPS
    candidates={}
    for doc in docs:
        if (doc.group!='other' or doc.subtype or doc.requested in GROUPS or doc.error or
                not getattr(doc,'in_scope',False)):continue
        hits=signals(doc)
        hints={k:v for k,v in hits.items() if len(v)>=2 and (k!='contract' or mode=='collect')}
        if hints:candidates.setdefault(doc.sha256,(doc,hints))
    if not candidates:return
    online=True;start=time.monotonic()
    for doc,hints in candidates.values():
        name=getattr(doc,'name','첨부자료')
        if not hasattr(doc,'local341'):doc.local341={}
        group=doc.local341.get(mode)
        if not group and online and time.monotonic()-start<20:
            try:
                group=(chooser or choose)(hints)
                if group in hints or group=='none':doc.local341[mode]=group
                else:online=False
            except (ValueError,OSError,RuntimeError,KeyError,AttributeError,TypeError,ImportError):
                online=False
        if group in hints and len(hints[group])>=2:
            doc.group=group
            notes.append(f'{name} · 무루가 원문 항목으로 {GROUPS[group]} 분류를 보조했습니다. 수치는 원본에서만 읽습니다.')
        else:
            notes.append(f'{name} · 문서 종류 확인 필요. 원문에서 찾은 항목은 '+', '.join(sorted(set(sum(hints.values(),[]))))+'입니다.')
    if not online:notes.append('무루 연결 대기 · 나머지 자료는 원문 판독을 계속합니다.')

