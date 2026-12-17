"""루미 → 무이. 4.0.23 허가 배분 / 4.0.24 구매 대조 / 자동작성 시험.
사용법  python -B LumiOS_4024_check.py <시험 사본의 app 경로>
모의 전표만 만든다. 운영 DB 접속, 실적 변경, 파일 출력, 자동 신청서 작성은 하지 않는다.
시험 사본의 신뢰할 수 있는 기존 파이썬 모듈과 그 의존성이 필요하다.
비정상 종료 1은 확인할 조건이 남았다는 뜻이다. 4.0.23에 없는 정산은 건너뛴다.
"""
import sys
from pathlib import Path
from types import SimpleNamespace as Obj
sys.dont_write_bytecode = True
if len(sys.argv) != 2:
    raise SystemExit('Usage: python -B LumiOS_4024_check.py APP_DIRECTORY')
app=Path(sys.argv[1]).resolve()
if not (app/'mui'/'tally422.py').is_file():
    raise SystemExit('시험할 app 폴더를 지정하세요.')
sys.path.insert(0,str(app))
from mui import tally422 as t, autodraft333 as draft
fail=[]
def test(label, ok, observed):
    print('PASS' if ok else 'REVIEW', label, observed)
    if not ok: fail.append(label)
site='전북 고창군 고창읍 석정리 산102'
def permit(code,day,origin=site):
    return dict(id=code,permitNo=code,permitDate=day,site=origin,collector='시험공급',permitG=100000000)
def ticket(day,tons):
    return dict(supplier='시험공급',origin=site,cat1='미이용',date=day,acceptG=tons*1000000)
p1,p2=permit('A','2026-01-01'),permit('B','2026-07-01')
april,aug=ticket('2026-04-02',10),ticket('2026-08-02',20)

def alloc(tickets,permits):
    res=t.build(tickets,permits)
    total=res['total']
    if total['g']!=sum(x['acceptG'] for x in tickets) or total['linkedG']+total['looseG']!=total['g']:
        raise AssertionError('입고 수량 불일치')
    return [(x['month'],x['permitNo'],x['g']//1000) for x in res['months'] if x['permitNo']]
early=alloc([april],[p1,p2])
full=alloc([april,aug],[p1,p2])
test('조회 기간에 따라 4월 전표의 귀속이 바뀌지 않아야 함',early==[('2026-04','A',10000)] and sorted(full)==[('2026-04','A',10000),('2026-08','B',20000)],(early,full))
for label,other,perm in [
    ('미래 허가를 앞선 입고에 배정하지 않음',site,p2),
    ('다른 소반을 확정하지 않음',site+' 2소반',permit('C','2026-01-01',site+' 1소반')),
    ('다른 시군 분리','전북 임실군 임실읍 석정리 산102',p1),
    ('산 지번과 일반 지번 분리',site.replace('산102','102'),p1),
    ('부번 분리',site+'-1',p1)]:
    result=alloc([dict(april,origin=other)],[perm])
    test(label,not result,result)
if (app/'mui'/'purchase424.py').is_file():
    from mui import purchase424 as q
    x=dict(date=april['date'],row=2,kg=10000,supplier='시험공급',item='원목',site=site)
    a=dict(date=x['date'],id='A',netG=10000000,supplier=x['supplier'],item='파쇄칩',origin='전북 임실군 임실읍 석정리 산102')
    b=dict(a,id='B',origin=site,item='원목')
    for pool in [[a,b],[b,a],[a]]:
        row=x.copy()
        q.match([row],pool)
        ok=row['tickets']==['B'] if len(pool)==2 else row['how']!='같음'
        test('품목·현장 대조, 입력 순서 '+str([k['id'] for k in pool]),ok,(row['how'],row['tickets']))
else:
    print('NOT RUN purchase424.py 없음')
for n in (2,81):
    docs=[Obj(name=f'모의{i}.pdf',relative=f'자료/모의{i}.pdf',group='permit',subtype='',in_scope=True) for i in range(n)]
    out=draft.roles(dict(docs=docs,inputs=docs))
    test('파일 역할 목록 '+str(n)+'개 전부 확인',len(out)==n and len({i['name'] for i in out})==n,len(out))
print('REVIEW',len(fail))
sys.exit(1 if fail else 0)
