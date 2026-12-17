import sys, tempfile, json, os
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from mui import autodraft333 as A, pipeline
ok=[]
def check(name, cond, got=''):
    ok.append(bool(cond)); print(('PASS' if cond else 'FAIL'), name, got if not cond else '')
tmp=Path(tempfile.mkdtemp())
base=tmp/'자동작성'; store=tmp/'보관함'; store.mkdir()
col=base/'수집신고'; (base/'증명신청').mkdir(parents=True); (base/'작성결과').mkdir()
def put(p, text='x'):
    p.parent.mkdir(parents=True, exist_ok=True); p.write_text(text)
s1='전주원목/미이용산림바이오매스 수집신고 - [고창군] 고창읍 석정리 산102'
s2='전주원목/미이용산림바이오매스 수집신고 - [무주군] 적상면 사산리 산35'
put(col/s1/'공문 및 신고수리증 - 석정리 산102.pdf'); put(col/s1/'기초자료 - 석정리 산102.xls')
put(col/s2/'공문 - 사산리 산35.pdf'); put(col/s2/'기초자료(1) 깨짐.xlsx'); put(col/s2/'메모 다른현장.txt')
d1='미이용산림바이오매스 수집신고 - [임실군] 청웅면 옥석리 산221'
put(col/d1/'공문 - 옥석리.pdf'); put(col/d1/'하위'/'기초자료.pdf')
(col/'빈현장 산1').mkdir()
put(col/'폴더밖파일.pdf')
D=A.Drafts(base, store, lambda o:o)
b=D.board()
names={r['name']:r for r in b['rows']}
check('묶음 폴더 안 현장을 따로 봄', s1 in names and s2 in names and '전주원목' not in names, list(names))
check('바로 넣은 현장 폴더(하위 폴더 포함)는 한 현장', d1 in names and names[d1]['count']==2, names.get(d1))
check('처음엔 작성 대기', names[s1]['state']=='queued')
check('빈 폴더 표시', names['빈현장 산1']['state']=='empty')
check('폴더 밖 파일 알림', b['loose']==['수집신고 / 폴더밖파일.pdf'], b['loose'])
D.tick(); D.tick()
b=D.board(); names={r['name']:r for r in b['rows']}
check('현장마다 따로 작성(3번 호출)', len(pipeline.CALLS)==3, len(pipeline.CALLS))
check('현장 파일이 섞이지 않음', all(len({r.split('/')[1] if r.startswith('전주원목/') else r.split('/')[0] for r in c})==1 for c in pipeline.CALLS), pipeline.CALLS)
check('작성 완료 상태·내려받기 id', names[s1]['state']=='ready' and names[s1].get('id') and names[s1]['pdf'], names[s1])
check('결과 폴더가 업체/현장 아래', (base/'작성결과'/'수집신고'/s1).is_dir() and names[s1]['output'].startswith('작성결과/수집신고/'+s1))
f=names[s1]['files']
check('파일별 자료 종류', {x['name']:x['role'] for x in f}=={'공문 및 신고수리증 - 석정리 산102.pdf':'허가·승인 공문','기초자료 - 석정리 산102.xls':'재적·소반·조사서'} and all(x['used'] for x in f), f)
check('실패 사유 표시', names[s2]['state']=='error' and '수량을 찾지 못했습니다' in names[s2]['message'] and names[s2].get('retryAt'), names[s2])
f2={x['name']:x for x in names[s2]['files']}
check('실패해도 파일별 판독 표시·제외 사유', f2['메모 다른현장.txt']['used'] is False and '제외' in f2['메모 다른현장.txt']['note'], f2)
check('마지막 확인 시각', bool(b['checked']))
check('건수 요약', b['counts'].get('ready')==2 and b['counts'].get('error')==1 and b['counts'].get('empty')==1, b['counts'])
n=len(pipeline.CALLS); D.tick(); D.tick()
check('같은 자료는 다시 작성하지 않음', len(pipeline.CALLS)==n)
put(col/s1/'추가 공문.pdf','new')
check('자료 바뀌면 다시 작성 대기 표시', {r['name']:r for r in D.board()['rows']}[s1]['state']=='queued')
D.tick(); D.tick()
check('바뀐 현장만 다시 작성', len(pipeline.CALLS)==n+1 and len(pipeline.CALLS[-1])==3, pipeline.CALLS[-1])
r=D.retry('collect', s1)
check('묶음 안 현장 다시 작성 버튼', r['ok'] and 'board' in r['status'])
for bad in ('../x','a/b/c','전주원목/..','C:/x','a\\b',''):
    try: D.retry('collect', bad); check('잘못된 폴더 이름 거절 '+repr(bad), False)
    except ValueError: check('잘못된 폴더 이름 거절 '+repr(bad), True)
st=D.status()
check('기존 status 형식 유지', {'enabled','items','waiting','warning','active'}<=set(st) and all('name' in x for x in st['items']))
# 예전 방식으로 만들어진 기록(업체 폴더 통째)은 현황에 나오지 않음
data=json.loads((store/'_자동작성333'/'현장.json').read_text('utf8')); data['collect/전주원목']=dict(mode='collect',name='전주원목',state='check',at='2026-12-14 15:56:57',message='엑셀',count=44)
(store/'_자동작성333'/'현장.json').write_text(json.dumps(data,ensure_ascii=False),'utf8')
D.tick()
check('예전 통째 기록은 숨김', all(x['name']!='전주원목' for x in D.status()['items']) and all(r['name']!='전주원목' for r in D.board()['rows']))
print(sum(ok),'/',len(ok)); sys.exit(0 if all(ok) else 1)
