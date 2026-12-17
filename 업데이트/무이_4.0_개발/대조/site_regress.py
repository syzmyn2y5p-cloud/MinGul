# -*- coding: utf-8 -*-
"""현장 폴더(공문 + 기초자료 + 실제 제출본)마다 앱으로 수집신청을 새로 만들고 제출본과 핵심 값을 대조한다.

개발 사본에서만 돌린다. 원본 폴더는 읽기만 하고, 만든 파일은 임시 폴더에 두었다가 지운다.
개인정보 칸(성명·주소·생년월일·연락처·업체)은 비교하지도 찍지도 않는다.
사용: python site_regress.py <앱 사본 폴더> <현장 폴더 모음> <결과.json> [--only 글자] [--limit N] [--library 폴더] [--opt k=v] [--keep 폴더] [--budget 초] [--allow-link]
기본은 같은 현장의 기존 작성본(연결 작성본)을 쓰지 않는다. --allow-link를 주면 설치본처럼 찾아 쓴다.
"""
import json
import os
import re
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import collect_rules  # noqa: E402
import corpus_extract  # noqa: E402

args = sys.argv[1:]
tree, root, out_json = Path(args[0]).resolve(), Path(args[1]).resolve(), Path(args[2]).resolve()
only, limit, library_dir, keep, budget = None, None, None, None, None
keys_file, DIAG = None, '--diag' in args
opts = {}
shard = None
i = 3
while i < len(args):
    a = args[i]
    if a == '--only':
        i += 1; only = args[i]
    elif a == '--limit':
        i += 1; limit = int(args[i])
    elif a == '--library':
        i += 1; library_dir = args[i]
    elif a == '--keep':
        i += 1; keep = Path(args[i]).resolve()
    elif a == '--budget':
        i += 1; budget = float(args[i])
    elif a == '--shard':
        i += 1; shard = tuple(int(x) for x in args[i].split('/'))
    elif a == '--keys':
        i += 1; keys_file = args[i]
    elif a == '--opt':
        i += 1; k, _, v = args[i].partition('='); opts[k] = v
    i += 1

SUB = re.compile(r'수집\s*(신고|신청|허가)')
SKIP_IN = re.compile(r'수집\s*(신고|신청|허가)|필증|증명서|인증서|계근|세금계산서|거래명세')
box = Path(tempfile.mkdtemp(prefix='mui-regress-'))
os.environ.setdefault('MUI_NO_BROWSER', '1')
os.environ['MUI_LIBRARY'] = str(Path(library_dir).resolve()) if library_dir else str(box / 'docs')
os.environ['LOCALAPPDATA'] = str(box / 'local')
os.environ['APPDATA'] = str(box / 'local')
os.environ['MUI_STORE'] = str(box / 'store0')
sys.dont_write_bytecode = True
sys.path.insert(0, str(tree / 'app'))
from mui import pipeline  # noqa: E402
from mui.store import Store  # noqa: E402

LINK_OFF = '--allow-link' not in args
if LINK_OFF:
    # 설치된 PC에서는 앱이 같은 현장의 기존 작성본(= 지금 대조하려는 제출본)을 찾아 그 값을 가져다 쓴다.
    # 그러면 제출본과 제출본을 대조하는 셈이라, 대조 시험에서는 새 현장처럼 기존 작성본 없이 만들게 한다.
    try:
        from mui import linked as _linked  # noqa: E402
        _linked.find = lambda *a, **k: (None, '대조 시험: 같은 현장의 기존 작성본을 쓰지 않음')
    except Exception:  # noqa: BLE001
        LINK_OFF = False


def extract_record(path):
    """통합문서를 값·수식 JSON으로 뽑아 제출본 기록(collect_rules 형식)으로 만든다."""
    p = Path(path)
    info = corpus_extract.xlsx_extract(str(p))
    info.update(rel=p.name, size=p.stat().st_size, mtime=p.stat().st_mtime)
    tmp = box / ('rec-%d.json' % time.time_ns())
    tmp.write_text(json.dumps(info, ensure_ascii=False), encoding='utf-8')
    try:
        return collect_rules.record(tmp, p.name, p.stat().st_size, p.stat().st_mtime)
    finally:
        tmp.unlink(missing_ok=True)


def squash(v):
    return re.sub(r'\s+', '', str(v)) if v is not None else ''


PROV = [('전북특별자치도', '전북'), ('전라북도', '전북'), ('전라남도', '전남'), ('전남광주통합특별시', '전남'), ('전남광주', '전남'),
        ('경상남도', '경남'), ('경상북도', '경북'), ('충청남도', '충남'), ('충청북도', '충북'), ('강원특별자치도', '강원'), ('경기도', '경기')]


def site_norm(v):
    t = squash(v)
    for long, short in PROV:
        if t.startswith(long):
            t = short + t[len(long):]
            break
    t = re.sub(r'^(전북|전남|경남|경북|충남|충북|강원|경기)', '', t)
    return t.replace('번지', '')


def num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(',', ''))
    except Exception:
        return None


def same_num(a, b, tol):
    a, b = num(a), num(b)
    return a is not None and b is not None and abs(a - b) <= tol


def same_text(a, b):
    return squash(a) == squash(b) and squash(a) != ''


def date_shape(v):
    """작성일: 연·월과 일(日)을 비웠는지만 본다."""
    t = squash(v)
    m = re.match(r'(\d{4})년(\d*)월(\d*)일', t)
    return ('blank-day' if m and not m.group(3) else 'full-day') if m else 'none'


def compare(gen, sub):
    """(항목, 같음 여부, 설명) 목록. 설명에는 숫자·서식만 담는다."""
    out = []

    def add(name, ok, note=''):
        out.append((name, bool(ok), note))

    ga, sa = gen.get('app') or {}, sub.get('app') or {}
    add('신청서 자치단체', same_text(ga.get('office'), sa.get('office')))
    add('신청서 허가번호', same_text(ga.get('permitNo'), sa.get('permitNo')), f"{squash(ga.get('permitNo'))[:16]} / {squash(sa.get('permitNo'))[:16]}")
    add('신청서 허가일자', same_text(ga.get('permitDate'), sa.get('permitDate')), f"{squash(ga.get('permitDate'))} / {squash(sa.get('permitDate'))}")
    add('신청서 허가기간', same_text(ga.get('permitPeriod'), sa.get('permitPeriod')), f"{squash(ga.get('permitPeriod'))} / {squash(sa.get('permitPeriod'))}")
    add('신청서 소재지', site_norm(ga.get('site')) == site_norm(sa.get('site')) != '', f"{squash(ga.get('site'))} / {squash(sa.get('site'))}")
    add('신청서 벌채목적', sorted(ga.get('purpose') or []) == sorted(sa.get('purpose') or []) != [], f"{ga.get('purpose')} / {sa.get('purpose')}")
    add('신청서 작업종', same_text(ga.get('workType'), sa.get('workType')), f"{squash(ga.get('workType'))} / {squash(sa.get('workType'))}")
    add('신청서 벌채면적', same_num(ga.get('fellArea'), sa.get('fellArea'), 0.5), f"{ga.get('fellArea')} / {sa.get('fellArea')}")
    add('신청서 벌채본수', same_num(ga.get('fellCount'), sa.get('fellCount'), 0.5), f"{ga.get('fellCount')} / {sa.get('fellCount')}")
    add('신청서 수집면적', same_num(ga.get('collectArea'), sa.get('collectArea'), 0.5))
    for key, lab in (('collectVol', '수집재적'), ('collectT', '수집중량'), ('coniferT', '침엽수'), ('broadT', '활엽수')):
        g, s = num(ga.get(key)), num(sa.get(key))
        note = f'{g:.2f} / {s:.2f}' if g is not None and s is not None else f'{g} / {s}'
        add('신청서 ' + lab, same_num(g, s, 0.006), note)
    add('신청서 수집기간', same_text(ga.get('collectPeriod'), sa.get('collectPeriod')), f"{squash(ga.get('collectPeriod'))[-10:]} / {squash(sa.get('collectPeriod'))[-10:]}")
    add('신청서 별도수집', same_text(ga.get('separate'), sa.get('separate')))
    add('신청서 작성일 형식', date_shape(ga.get('signDate')) == date_shape(sa.get('signDate')), f"{date_shape(ga.get('signDate'))} / {date_shape(sa.get('signDate'))}")

    gs, ss = gen.get('survey') or {}, sub.get('survey') or {}

    def rows(block):
        return [r for r in (block or []) if r.get('H') and num(r['H'][0]) is not None] if block else []

    gg, sg = rows(gs.get('general')), rows(ss.get('general'))
    add('조사서 일반현황 줄 수', len(gg) == len(sg) > 0, f'{len(gg)} / {len(sg)}')
    for k, (g, s) in enumerate(zip(gg, sg), 1):
        add(f'조사서 일반{k} 지목', same_text((g.get('F') or [None])[0], (s.get('F') or [None])[0]))
        add(f'조사서 일반{k} 면적', same_num((g.get('H') or [None])[0], (s.get('H') or [None])[0], 0.0051), f"{(g.get('H') or [None])[0]} / {(s.get('H') or [None])[0]}")
        for col, lab in (('J', '임령'), ('M', '지름'), ('Q', '수고')):
            add(f'조사서 일반{k} {lab}', same_text((g.get(col) or [None])[0], (s.get(col) or [None])[0]), f"{squash((g.get(col) or [None])[0])} / {squash((s.get(col) or [None])[0])}")
        add(f'조사서 일반{k} 본수', same_num((g.get('T') or [None])[0], (s.get('T') or [None])[0], 0.6), f"{(g.get('T') or [None])[0]} / {(s.get('T') or [None])[0]}")
        add(f'조사서 일반{k} 재적', same_num((g.get('V') or [None])[0], (s.get('V') or [None])[0], 0.011), f"{(g.get('V') or [None])[0]} / {(s.get('V') or [None])[0]}")

    def frows(block):
        return [r for r in (block or []) if r.get('E') and num(r['E'][0]) is not None] if block else []

    gf, sf = frows(gs.get('fell')), frows(ss.get('fell'))
    add('조사서 벌채예정 줄 수', len(gf) == len(sf) > 0, f'{len(gf)} / {len(sf)}')
    for k, (g, s) in enumerate(zip(gf, sf), 1):
        add(f'조사서 벌채{k} 면적', same_num(g['E'][0], s['E'][0], 0.5), f"{g['E'][0]} / {s['E'][0]}")
        add(f'조사서 벌채{k} 본수', same_num((g.get('H') or [None])[0], (s.get('H') or [None])[0], 0.6), f"{(g.get('H') or [None])[0]} / {(s.get('H') or [None])[0]}")
        add(f'조사서 벌채{k} 재적', same_num((g.get('K') or [None])[0], (s.get('K') or [None])[0], 0.011), f"{(g.get('K') or [None])[0]} / {(s.get('K') or [None])[0]}")
    add('조사서 작성일 형식', date_shape(gs.get('signDate')) == date_shape(ss.get('signDate')))

    gq = [q for q in gen.get('quantity') or [] if q.get('state') == 'visible']
    sq = [q for q in sub.get('quantity') or [] if q.get('state') == 'visible']
    add('수량표 장 수', len(gq) == len(sq) > 0, f'{len(gq)} / {len(sq)}')
    for k, (g, s) in enumerate(zip(gq, sq), 1):
        add(f'수량표{k} 전체면적', same_num(g.get('area'), s.get('area'), 0.0051), f"{g.get('area')} / {s.get('area')}")
        add(f'수량표{k} 표준지면적', same_num(g.get('plot'), s.get('plot'), 0.5), f"{g.get('plot')} / {s.get('plot')}")
        gr, sr_ = g.get('rows') or [], s.get('rows') or []
        gt = sum(num(r.get('count')) or 0 for r in gr) if gr and isinstance(gr[0], dict) else None
        st = sum(num(r.get('count')) or 0 for r in sr_) if sr_ and isinstance(sr_[0], dict) else None
        add(f'수량표{k} 측정 본수', gt is not None and st is not None and abs(gt - st) < 0.5, f'{gt} / {st} (줄 {len(gr)} / {len(sr_)})')
        add(f'수량표{k} 총 재적', same_num(g.get('totalVol'), s.get('totalVol'), 0.011), f"{num(g.get('totalVol'))} / {num(s.get('totalVol'))}")
        add(f'수량표{k} 전체본수', same_num(g.get('totalCnt'), s.get('totalCnt'), 0.6), f"{num(g.get('totalCnt'))} / {num(s.get('totalCnt'))}")
        add(f'수량표{k} 전체부산물', same_num(g.get('byTotal'), s.get('byTotal'), 0.011), f"{num(g.get('byTotal'))} / {num(s.get('byTotal'))}")
    return out


def diag_docs(a):
    out = []
    for d in a.get('inputs') or []:
        try:
            pages = len(getattr(d, 'pages', None) or [])
            try:
                chars = sum(len(t or '') for t in d.all_page_texts()) if pages else 0
            except Exception:  # noqa: BLE001
                chars = -1
            out.append(dict(ext=getattr(d, 'suffix', ''), group=getattr(d, 'group', ''), sub=getattr(d, 'subtype', ''), pages=pages, chars=chars,
                            sheets=len(getattr(d, 'sheets', None) or {}), scope=bool(getattr(d, 'in_scope', True)), err=str(getattr(d, 'error', '') or '')[:60],
                            kind=re.sub(r'[가-힣]{2,4}(?=\.\w+$)', '', re.sub(r'\d', '#', str(d.name)))[:40]))
        except Exception as exc:  # noqa: BLE001
            out.append(dict(err=type(exc).__name__))
    return out


def diag_ledger(L):
    def mask(t):
        t = re.sub(r'‘[가-힣]{2,4}’', '‘□’', str(t))
        t = re.sub(r'01\d[- ]?\d{3,4}[- ]?\d{4}', '□', t)
        return t[:200]
    PERSONAL = re.compile(r'holder|Name|name|address|Address|birth|Birth|phone|rep|Rep|delegat|owner|applicant')
    facts = {}
    for k, f in (getattr(L, 'facts', {}) or {}).items():
        v = getattr(f, 'value', None)
        if PERSONAL.search(k):
            v = None if v in (None, '') else '(있음)'
        facts[k] = [None if v is None else str(v)[:40], str(getattr(f, 'status', ''))]
    notes = []
    for item in getattr(L, 'notes', []) or []:
        try:
            notes.append('[%s] %s' % (item[0], mask(item[1])))
        except Exception:  # noqa: BLE001
            notes.append(mask(item))
    return facts, notes[:60]


def find_sites():
    sites = []
    for d, _dirs, files in os.walk(root, followlinks=True):
        files = [f for f in files if not f.startswith('~$')]
        subs = [f for f in files if f.lower().endswith(('.xlsx', '.xlsm')) and SUB.search(f)]
        if not subs:
            continue
        subs.sort(key=lambda f: (0 if re.match(r'미이용\s*산림바이오매스\s*수집', f) else 1, -os.path.getmtime(os.path.join(d, f))))
        inputs = [f for f in files if f.lower().endswith((".pdf", ".xls", ".xlsx", ".xlsm", ".jpg", ".jpeg", ".png", ".hwp", ".hwpx")) and not SKIP_IN.search(f)]
        if not inputs:
            continue
        sites.append((d, subs, sorted(inputs)))
    sites.sort()
    return sites


def site_key(folder):
    name = os.path.basename(folder)
    m = re.search(r'([가-힣]+[시군구]\]?\s*[가-힣]+[읍면동].*)$', name)
    key = m.group(1) if m else name
    key = re.sub(r'\s*-\s*[가-힣]{2,4}\s*$', '', key)       # 폴더 이름 끝의 사람 이름은 지운다
    return key[:40]


def main():
    sites = find_sites()
    if only:
        sites = [s for s in sites if only in s[0]]
    if keys_file:
        wanted = set(json.loads(Path(keys_file).read_text(encoding='utf-8')))
        sites = [s for s in sites if site_key(s[0]) in wanted]
    if shard:
        sites = sites[shard[0]::shard[1]]
    if limit:
        sites = sites[:limit]
    results = []
    t_all = time.time()
    skipped_budget = 0
    for n, (folder, sub_name, inputs) in enumerate(sites, 1):
        key = site_key(folder)
        row = dict(site=key, inputs=len(inputs), ok=False)
        if budget and time.time() - t_all > budget:
            skipped_budget += 1            # 정한 시간을 넘기면 남은 현장은 돌리지 않고 '미실행'으로 센다
            continue
        t0 = time.time()
        work = box / f'site{n}'
        try:
            sub = None
            for cand in sub_name:
                try:
                    sub = extract_record(os.path.join(folder, cand))
                except Exception:
                    sub = None
                if sub and sub.get('app'):
                    break
            if not sub:
                row['error'] = '제출본을 읽지 못함'
                results.append(row)
                print(f'[{n}/{len(sites)}] {key} | 제출본 형식 아님')
                continue
            os.environ['MUI_STORE'] = str(work / 'store')
            store = Store(work / 'store')
            files = [(os.path.join(folder, f), f, f) for f in inputs]
            a = pipeline.analyze(files, 'collect', vendor=None, applicant=None, store_root=str(store.root))
            o = dict(opts)
            o['useOriginal'] = False
            m = re.search(r'(\d{4})년(\d+)월', squash((sub.get('app') or {}).get('signDate')))
            if m:
                row['written'] = '%s-%02d' % (m.group(1), int(m.group(2)))
                o.setdefault('receiptDate', '%s-%02d-15' % (m.group(1), int(m.group(2))))     # 제출본을 쓴 달을 접수 달로
            out_dir = work / 'out'
            out_dir.mkdir(parents=True, exist_ok=True)
            rec = pipeline.generate(a, store=store, out_dir=str(out_dir), options=o)
            outs = [p for p in out_dir.glob('*.xlsx') if '검토' not in p.name]
            if not outs:
                raise RuntimeError('작성본이 만들어지지 않음')
            outs.sort(key=lambda p: p.stat().st_size, reverse=True)
            gen = extract_record(outs[0])
            if not gen:
                raise RuntimeError('작성본을 기록으로 읽지 못함')
            items = compare(gen, sub)
            gh, sh_ = squash((gen.get('app') or {}).get('holder')), squash((sub.get('app') or {}).get('holder'))
            row['holder421'] = 'same' if gh and gh == sh_ else 'sub-empty' if not sh_ else 'empty' if not gh else 'near' if len(gh) == len(sh_) and sum(x != y for x, y in zip(gh, sh_)) == 1 else 'diff'
            notes = [str(t) for _lv, t in getattr(rec.get('ledger'), 'notes', [])]
            row['plotPick'] = any('제출본 방식대로' in t and '표준지' in t for t in notes)
            same = sum(1 for _n, ok, _t in items if ok)
            row['blockText'] = [(re.sub(r'‘[가-힣]{2,4}’', '‘□’', str(b)) if '성명' in str(b) else str(b))[:110] for b in (rec.get('blocking') or [])[:3]]
            row.update(ok=True, same=same, total=len(items), blocking=len(rec.get('blocking') or []),
                       missing=(rec.get('counts') or {}).get('미확인', 0), seconds=round(time.time() - t0, 1),
                       diff=[(nm, note) for nm, ok, note in items if not ok], items=[(nm, ok) for nm, ok, _t in items])
            if DIAG:
                row['docs'] = diag_docs(a)
                row['facts'], row['notes'] = diag_ledger(rec.get('ledger'))
                row['blockText'] = [re.sub(r'‘[가-힣]{2,4}’', '‘□’', str(b))[:260] for b in (rec.get('blocking') or [])[:8]]
            if keep:
                keep.mkdir(parents=True, exist_ok=True)
                shutil.copy2(outs[0], keep / (re.sub(r'[\\/:*?"<>|]', '_', key) + '.xlsx'))
            print(f'[{n}/{len(sites)}] {key} | 같음 {same}/{len(items)} | 막힘 {row["blocking"]} | {row["seconds"]}초', flush=True)
        except Exception as exc:
            row['error'] = type(exc).__name__ + ': ' + re.sub(r'[가-힣]{2,4}\(인\)', '□', str(exc))[:160]
            row['trace'] = traceback.format_exc()[-900:]
            print(f'[{n}/{len(sites)}] {key} | 오류 {type(exc).__name__}')
        results.append(row)
        shutil.rmtree(work, ignore_errors=True)
        try:
            out_json.with_suffix('.partial.json').write_text(json.dumps(dict(results=results), ensure_ascii=False), encoding='utf-8')
        except OSError:
            pass
    done = [r for r in results if r.get('ok')]
    by = {}
    for r in done:
        for nm, ok in r['items']:
            base = re.sub(r'\d+', '#', nm)
            c = by.setdefault(base, [0, 0])
            c[0] += 1 if ok else 0
            c[1] += 1
    summary = dict(tree=str(tree), sites=len(results), made=len(done), errors=len(results) - len(done),
                   same=sum(r['same'] for r in done), total=sum(r['total'] for r in done),
                   blocked=sum(1 for r in done if r['blocking']), seconds=round(time.time() - t_all, 1), byItem=by,
                   notRun=skipped_budget, found=len(sites), linkOff=LINK_OFF)
    out_json.write_text(json.dumps(dict(summary=summary, results=results), ensure_ascii=False, indent=1), encoding='utf-8')
    print('SUMMARY sites %d made %d errors %d same %d/%d blocked %d seconds %s' % (
        summary['sites'], summary['made'], summary['errors'], summary['same'], summary['total'], summary['blocked'], summary['seconds']))
    shutil.rmtree(box, ignore_errors=True)


if __name__ == '__main__':
    main()
