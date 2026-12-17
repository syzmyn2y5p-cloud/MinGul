# -*- coding: utf-8 -*-
"""15번 폴더의 현장마다 증명 발급신청서를 앱으로 새로 만들고, 같은 폴더의 기존 작성본과 핵심 값을 대조한다.

개발 사본에서만 돌린다. 원본 폴더는 읽기만 하고 만든 파일은 임시 폴더에 두었다가 지운다.
성명·주소·연락처·사업자번호·차량번호는 비교하지도 찍지도 않는다.
사용: python cert_regress.py <앱 사본 폴더> <15번 폴더> <결과.json> [--only 글자] [--limit N] [--budget 초] [--since YYYY-MM] [--skip N]
"""
import datetime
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
import cert_rules  # noqa: E402

args = sys.argv[1:]
tree, root, out_json = Path(args[0]).resolve(), Path(args[1]).resolve(), Path(args[2]).resolve()
only, limit, budget, since, skip = None, None, None, None, 0
keys_file, DIAG = None, '--diag' in args
shard = None
i = 3
while i < len(args):
    a = args[i]
    if a == '--only':
        i += 1; only = args[i]
    elif a == '--limit':
        i += 1; limit = int(args[i])
    elif a == '--budget':
        i += 1; budget = float(args[i])
    elif a == '--since':
        i += 1; since = args[i]
    elif a == '--shard':
        i += 1; shard = tuple(int(x) for x in args[i].split('/'))
    elif a == '--keys':
        i += 1; keys_file = args[i]
    elif a == '--skip':
        i += 1; skip = int(args[i])
    i += 1

box = Path(tempfile.mkdtemp(prefix='mui-certreg-'))
os.environ.setdefault('MUI_NO_BROWSER', '1')
os.environ['MUI_LIBRARY'] = str(box / 'docs')
os.environ['LOCALAPPDATA'] = str(box / 'local')
os.environ['APPDATA'] = str(box / 'local')
os.environ['MUI_STORE'] = str(box / 'store0')
sys.dont_write_bytecode = True
sys.path.insert(0, str(tree / 'app'))
from mui import pipeline, readers  # noqa: E402
from mui.store import Store  # noqa: E402

try:
    from mui import linked as _linked  # noqa: E402
    _linked.find = lambda *a, **k: (None, '대조 시험: 같은 현장의 기존 작성본을 쓰지 않음')
except Exception:  # noqa: BLE001
    pass

FORM = re.compile(r'증명\s*발급\s*신청서')
ANSWER = re.compile(r'증명\s*발급\s*신청서|증명서\s*발급\[|\.zip$|~\$|수집확인서.{0,12}(?:서식|양식)', re.I)
EXT = ('.pdf', '.xls', '.xlsx', '.xlsm', '.jpg', '.jpeg', '.png', '.csv', '.hwp', '.hwpx')


def squash(v):
    return re.sub(r'\s+', '', str(v)) if v is not None else ''


def plain(v):
    if isinstance(v, datetime.datetime):
        return v.date().isoformat()
    if isinstance(v, datetime.date):
        return v.isoformat()
    return v


def sheets_of(path):
    """앱의 판독기로 통합문서를 읽어 cert_rules.Sheet 묶음으로 만든다(수식은 계산값)."""
    out = {}
    for name, sh in readers.workbook_sheets(str(path)).items():
        cells = {}
        for ref, v in (sh.get('cells') or {}).items():
            val = plain(v[0] if isinstance(v, (tuple, list)) else v)
            if val not in (None, ''):
                cells[ref] = [val]
        out[name.strip()] = cert_rules.Sheet(dict(name=name, cells=cells))
    return out


def pick(sheets, word):
    for name, sh in sheets.items():
        if word in name.replace(' ', ''):
            return sh
    return None


def record(path):
    sheets = sheets_of(path)
    form = pick(sheets, '발급신청서')
    if not form:
        return None
    rec = dict(form=cert_rules.read_form(form))
    w = pick(sheets, '계측증명서')
    rows = cert_rules.read_weigh(w) if w else None
    if rows is not None:
        rec['weigh'] = dict(count=len(rows), net=round(sum(r['net'] or 0 for r in rows), 2),
                            first=str(min(r['date'] for r in rows)) if rows else '', last=str(max(r['date'] for r in rows)) if rows else '')
    c = pick(sheets, '공급계약서')
    if c:
        con = cert_rules.read_contract(c)
        rec['contract'] = dict(areaHa=con.get('areaHa'), plannedTon=con.get('plannedTon'), approvalNo=con.get('approvalNo'),
                               date=str(cert_rules.as_date(con.get('contractDateRaw')) or ''))
    rec['sheetNames'] = [n for n in sheets][:14]
    return rec


PROV = [('전북특별자치도', '전북'), ('전라북도', '전북'), ('전라남도', '전남'), ('전남광주통합특별시', '전남'), ('전남광주', '전남'),
        ('경상남도', '경남'), ('경상북도', '경북'), ('충청남도', '충남'), ('충청북도', '충북'), ('강원특별자치도', '강원'), ('경기도', '경기')]


def site_norm(v):
    t = squash(v)
    for long, short in PROV:
        if t.startswith(long):
            t = short + t[len(long):]
            break
    return t.replace('번지', '')


def no_norm(v):
    return re.sub(r'[^0-9A-Za-z가-힣-]', '', squash(v)).replace('제', '').replace('호', '')


def day(v):
    d = cert_rules.as_date(v)
    return str(d) if d else ''


def near(a, b, tol):
    return a is not None and b is not None and abs(a - b) <= tol


def compare(gen, sub):
    out = []

    def add(name, ok, g='', s=''):
        out.append((name, bool(ok), f'{g} / {s}'))

    g, s = gen['form'], sub['form']
    add('자치단체', squash(g.get('authority')) == squash(s.get('authority')) != '', g.get('authority'), s.get('authority'))
    add('벌채 허가번호', no_norm(g.get('permitNo')) == no_norm(s.get('permitNo')), g.get('permitNo'), s.get('permitNo'))
    add('벌채 허가일자', day(g.get('permitDateRaw')) == day(s.get('permitDateRaw')), day(g.get('permitDateRaw')), day(s.get('permitDateRaw')))
    add('소재지', site_norm(g.get('site')) == site_norm(s.get('site')) != '', site_norm(g.get('site'))[:40], site_norm(s.get('site'))[:40])
    add('벌채목적', sorted(g.get('purposeChecked') or []) == sorted(s.get('purposeChecked') or []), g.get('purposeChecked'), s.get('purposeChecked'))
    add('작업종', squash(g.get('workType')) == squash(s.get('workType')), g.get('workType'), s.get('workType'))
    add('수종', squash(g.get('species')) == squash(s.get('species')), g.get('species'), s.get('species'))
    add('수집면적(ha)', near(g.get('areaHa'), s.get('areaHa'), 0.0051) or (g.get('areaHa') is None and s.get('areaHa') is None), g.get('areaHa'), s.get('areaHa'))
    add('본수', near(g.get('count'), s.get('count'), 0.5) or (g.get('count') is None and s.get('count') is None), g.get('count'), s.get('count'))
    add('예정 미이용(톤)', near(g.get('plannedTon'), s.get('plannedTon'), 0.011), g.get('plannedTon'), s.get('plannedTon'))
    add('예정 원목(㎥)', near(g.get('logM3'), s.get('logM3'), 0.011) or (g.get('logM3') is None and s.get('logM3') is None), g.get('logM3'), s.get('logM3'))
    add('수집 승인번호', no_norm(g.get('approvalNo')) == no_norm(s.get('approvalNo')) != '', g.get('approvalNo'), s.get('approvalNo'))
    add('수집 승인일자', day(g.get('approvalDateRaw')) == day(s.get('approvalDateRaw')) != '', day(g.get('approvalDateRaw')), day(s.get('approvalDateRaw')))
    add('수집기간', (g.get('period') or []) == (s.get('period') or []) != [], g.get('period'), s.get('period'))
    for key, lab in (('total', '이번 합계(톤)'), ('conifer', '침엽수(톤)'), ('broadleaf', '활엽수(톤)'), ('volume', '재적(㎥)'), ('pellet', '목재펠릿(톤)')):
        add(lab, near(g.get(key), s.get(key), 0.011) or (g.get(key) is None and s.get(key) is None), g.get(key), s.get(key))
    gh, sh = g.get('helper') or {}, s.get('helper') or {}
    for key, lab in (('permitTon', '보조칸 허가량'), ('coniferPlan', '보조칸 침엽 예정'), ('broadPlan', '보조칸 활엽 예정'), ('maxTon', '보조칸 최대 인증')):
        if sh.get(key) is not None or gh.get(key) is not None:
            add(lab, near(gh.get(key), sh.get(key), 0.011), gh.get(key), sh.get(key))
    gw, sw = gen.get('weigh'), sub.get('weigh')
    if gw or sw:
        gw, sw = gw or {}, sw or {}
        add('계측 전표 수', gw.get('count') == sw.get('count'), gw.get('count'), sw.get('count'))
        add('계측 실중량 합', near(gw.get('net'), sw.get('net'), 0.5), gw.get('net'), sw.get('net'))
        add('계측 첫·끝 날짜', (gw.get('first'), gw.get('last')) == (sw.get('first'), sw.get('last')), f"{gw.get('first')}~{gw.get('last')}", f"{sw.get('first')}~{sw.get('last')}")
    gc, sc = gen.get('contract'), sub.get('contract')
    if gc or sc:
        gc, sc = gc or {}, sc or {}
        add('계약서 면적', near(gc.get('areaHa'), sc.get('areaHa'), 0.0051) or (gc.get('areaHa') is None and sc.get('areaHa') is None), gc.get('areaHa'), sc.get('areaHa'))
        add('계약서 예정수량', near(gc.get('plannedTon'), sc.get('plannedTon'), 0.011), gc.get('plannedTon'), sc.get('plannedTon'))
        add('계약서 허가번호', no_norm(gc.get('approvalNo')) == no_norm(sc.get('approvalNo')), gc.get('approvalNo'), sc.get('approvalNo'))
        add('계약일자', gc.get('date') == sc.get('date'), gc.get('date'), sc.get('date'))
    return out


def find_sites():
    sites = []
    for d, _dirs, files in os.walk(root, followlinks=True):
        rel = os.path.relpath(d, root)
        if rel == '.' or rel.count(os.sep) < 1 or '참고자료' in rel:
            continue
        files = [f for f in files if not f.startswith('~$')]
        forms = [f for f in files if FORM.search(f) and f.lower().endswith(('.xls', '.xlsx', '.xlsm')) and '샘플' not in f]
        if not forms:
            continue
        forms.sort(key=lambda f: -os.path.getmtime(os.path.join(d, f)))
        inputs = [f for f in files if f.lower().endswith(EXT) and not ANSWER.search(f)]
        if not inputs:
            continue
        sites.append((d, forms, sorted(inputs), os.path.getmtime(os.path.join(d, forms[0]))))
    sites.sort(key=lambda s: -s[3])       # 최근 작성본부터
    return sites


def mask(text):
    t = re.sub(r'01\d[- ]?\d{3,4}[- ]?\d{4}', '□', str(text))
    t = re.sub(r'\d{2,3}[가-힣]\s?\d{4}', '□', t)
    return t[:170]


def main():
    sites = find_sites()
    if only:
        sites = [s for s in sites if only in s[0]]
    if since:
        lim = time.mktime(time.strptime(since + '-01', '%Y-%m-%d'))
        sites = [s for s in sites if s[3] >= lim]
    if keys_file:
        wanted = set(json.loads(Path(keys_file).read_text(encoding='utf-8')))
        sites = [s for s in sites if os.path.relpath(s[0], root).replace('\\', '/')[:90] in wanted]
    found = len(sites)
    sites = sites[skip:]
    if shard:
        sites = sites[shard[0]::shard[1]]
    if limit:
        sites = sites[:limit]
    results, t_all, not_run = [], time.time(), 0
    for n, (folder, forms, inputs, mtime) in enumerate(sites, 1):
        rel = os.path.relpath(folder, root).replace('\\', '/')
        row = dict(site=rel[:90], inputs=len(inputs), ok=False, written=time.strftime('%Y-%m', time.localtime(mtime)))
        if budget and time.time() - t_all > budget:
            not_run += 1
            continue
        t0 = time.time()
        work = box / f'site{n}'
        try:
            sub = None
            for cand in forms:
                try:
                    sub = record(os.path.join(folder, cand))
                except Exception:  # noqa: BLE001
                    sub = None
                if sub:
                    row['answer'] = cand[-60:]
                    break
            if not sub:
                row['error'] = '기존 작성본을 읽지 못함'
                results.append(row)
                continue
            os.environ['MUI_STORE'] = str(work / 'store')
            store = Store(work / 'store')
            files = [(os.path.join(folder, f), f, f) for f in inputs]
            m = re.search(r'_(\d+)차', os.path.basename(folder)) or re.search(r'_(\d+)차', forms[0])
            a = pipeline.analyze(files, 'cert', vendor=None, applicant=None, batch=(m.group(1) + '차' if m else ''), store_root=str(store.root))
            row['vendor'] = a.get('vendor')
            row['roles'] = {}
            for d in a.get('inputs') or []:
                g = getattr(d, 'group', '?')
                row['roles'][g] = row['roles'].get(g, 0) + 1
            o = dict(useOriginal=False)
            w = (sub['form'].get('written') or {})
            if w.get('year') and w.get('month'):
                o['receiptDate'] = '%s-%02d-15' % (w['year'], int(w['month']))
            out_dir = work / 'out'
            out_dir.mkdir(parents=True, exist_ok=True)
            rec = pipeline.generate(a, store=store, out_dir=str(out_dir), options=o)
            outs = [p for p in out_dir.glob('*.xlsx') if '검토' not in p.name]
            if not outs:
                raise RuntimeError('작성본이 만들어지지 않음')
            outs.sort(key=lambda p: p.stat().st_size, reverse=True)
            gen = record(outs[0])
            if not gen:
                raise RuntimeError('작성본을 기록으로 읽지 못함')
            items = compare(gen, sub)
            same = sum(1 for _n, ok, _t in items if ok)
            verify = rec.get('verify') or {}
            notes = []
            for item in getattr(rec.get('ledger'), 'notes', []) or []:
                try:
                    lv, t = item[0], item[1]
                except Exception:  # noqa: BLE001
                    lv, t = '', item
                if str(lv) in ('충돌', '확인', '수량', '대조'):
                    notes.append(f'[{lv}] ' + mask(t))
            row.update(ok=True, same=same, total=len(items), blocking=len(rec.get('blocking') or []),
                       blockText=[mask(b) for b in (rec.get('blocking') or [])[:4]],
                       missing=(rec.get('counts') or {}).get('미확인', 0), seconds=round(time.time() - t0, 1),
                       diff=[(nm, note[:120]) for nm, ok, note in items if not ok], items=[(nm, ok) for nm, ok, _t in items],
                       photoStages=verify.get('photoStages'), mediaCounts=verify.get('mediaCounts'), notes=notes[:8])
            if DIAG:
                import site_regress_diag as sd
                row['docs'] = sd.diag_docs(a)
                row['facts'], row['notes'] = sd.diag_ledger(rec.get('ledger'))
                row['blockText'] = [mask(b) for b in (rec.get('blocking') or [])[:8]]
            print(f'[{n}/{len(sites)}] {rel[:50]} | 같음 {same}/{len(items)} | 막힘 {row["blocking"]} | {row["seconds"]}초', flush=True)
        except Exception as exc:  # noqa: BLE001
            row['error'] = type(exc).__name__ + ': ' + mask(exc)
            if DIAG and 'a' in dir():
                try:
                    import site_regress_diag as sd
                    row['docs'] = sd.diag_docs(a)
                except Exception:  # noqa: BLE001
                    pass
            row['trace'] = traceback.format_exc()[-900:]
            row['seconds'] = round(time.time() - t0, 1)
            print(f'[{n}/{len(sites)}] {rel[:50]} | 오류 {type(exc).__name__}', flush=True)
        results.append(row)
        shutil.rmtree(work, ignore_errors=True)
        try:
            out_json.with_suffix('.partial.json').write_text(json.dumps(dict(results=results), ensure_ascii=False, default=str), encoding='utf-8')
        except OSError:
            pass
    done = [r for r in results if r.get('ok')]
    by = {}
    for r in done:
        for nm, ok in r['items']:
            c = by.setdefault(nm, [0, 0])
            c[0] += 1 if ok else 0
            c[1] += 1
    summary = dict(tree=str(tree), found=found, sites=len(results), made=len(done), errors=len(results) - len(done),
                   same=sum(r['same'] for r in done), total=sum(r['total'] for r in done),
                   blocked=sum(1 for r in done if r['blocking']), seconds=round(time.time() - t_all, 1), byItem=by, notRun=not_run)
    out_json.write_text(json.dumps(dict(summary=summary, results=results), ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print('SUMMARY found %d sites %d made %d errors %d same %d/%d blocked %d notRun %d seconds %s' % (
        found, summary['sites'], summary['made'], summary['errors'], summary['same'], summary['total'], summary['blocked'], not_run, summary['seconds']))
    shutil.rmtree(box, ignore_errors=True)


if __name__ == '__main__':
    main()
