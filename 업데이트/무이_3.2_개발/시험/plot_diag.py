# -*- coding: utf-8 -*-
"""기초자료의 표준지 표(번호·면적·수종·본수)와 제출본 수량표가 쓴 측정행을 나란히 찍는다. 개인정보 칸은 읽지 않는다.
사용: python plot_diag.py <앱 사본 폴더> <현장 폴더 모음> <현장 이름 일부>
"""
import collections
import os
import sys
import tempfile
from pathlib import Path

tree, root, only = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3]
sys.argv = [sys.argv[0], str(tree), str(root), '/dev/null', '--only', only]
HERE = Path(__file__).resolve().parent.parent / 'regress'
sys.path.insert(0, str(HERE))
import site_regress as sr  # noqa: E402
from mui import collect_extract as ce  # noqa: E402
from mui import pipeline  # noqa: E402
from mui.store import Store  # noqa: E402

seen = []
orig = ce._volume_blocks


def spy(g):
    blocks = orig(g)
    seen.append(blocks)
    return blocks


ce._volume_blocks = spy
if hasattr(ce, '_pick_plot'):
    _op = ce._pick_plot

    def _pp(cp, key, name, ledger, ov):
        print('  PICK official', ov, 'area', cp.get('areaHa'), 'standHa', cp.get('standHa'), 'stockTotal', cp.get('stockTotal'),
              'fell', dict(cp.get('fell') or {}), 'blockAreaHa', cp.get('blockAreaHa'))
        out = _op(cp, key, name, ledger, ov)
        print('  PICKED', cp.get('plotPicked'), cp.get('plotPool'))
        return out
    ce._pick_plot = _pp
from mui import forest_tables as ft  # noqa: E402


def wrap(mod, fname):
    f = getattr(mod, fname)

    def inner(*a_, **k_):
        out = f(*a_, **k_)
        try:
            items = out if isinstance(out, list) else ([out] if isinstance(out, dict) else [])
            for cp in items:
                if not isinstance(cp, dict) or 'rows' not in cp:
                    continue
                srcs = collections.Counter(str(r.get('src') or '').split(' ')[0] for r in cp['rows'])
                bysrc = collections.OrderedDict()
                for r in cp['rows']:
                    k = str(r.get('src') or '').split(' ')[0]
                    bysrc.setdefault(k, [0, 0.0])
                    bysrc[k][0] += 1
                    bysrc[k][1] += float(r.get('count') or 0)
                print('  COMP via %s label=%s areaHa=%s plotM2=%s plotCount=%s rows=%d cnt=%g volume=%s species=%s' % (
                    fname, cp.get('label'), cp.get('areaHa'), cp.get('plotM2') or cp.get('plotM2raw'), cp.get('plotCount'), len(cp['rows']),
                    sum(float(r.get('count') or 0) for r in cp['rows']), cp.get('volume'),
                    [(x.get('species'), x.get('count'), x.get('vol'), x.get('totalVol')) for x in cp.get('species') or []][:12]))
                print('    by src', dict(bysrc))
                print('    keys', sorted(k for k in cp.keys() if k not in ('rows',)))
                COMPS.append(cp)
        except Exception as e:
            print('  spy error', fname, e)
        return out
    setattr(mod, fname, inner)


COMPS = []
for mod, fname in ((ce, 'read_design_plots'), (ce, 'read_design_workbook'), (ce, 'parse_quantity_part') if hasattr(ce, 'parse_quantity_part') else (ft, 'parse_tree_counts'),
                   (ft, 'parse_tree_counts'), (ft, 'scanned_fieldbook'), (ft, 'removal_pages'), (ft, 'management_plots')):
    if hasattr(mod, fname):
        wrap(mod, fname)


def key_rows(rows):
    c = collections.Counter()
    for r in rows:
        c[(str(r.get('species') or r.get('speciesRaw') or ''), round(float(r.get('dbh') or 0), 1), round(float(r.get('height') or 0), 1))] += float(r.get('count') or 0)
    return c


for folder, subs, inputs in sr.find_sites():
    if only not in folder:
        continue
    print('SITE', sr.site_key(folder), '| inputs', len(inputs))
    work = Path(tempfile.mkdtemp(prefix='plotdiag-'))
    os.environ['MUI_STORE'] = str(work / 'store')
    store = Store(work / 'store')
    files = [(os.path.join(folder, f), f, f) for f in inputs]
    a = pipeline.analyze(files, 'collect', vendor=None, applicant=None, store_root=str(store.root))
    out_dir = work / 'out'
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        rec = pipeline.generate(a, store=store, out_dir=str(out_dir), options=dict(useOriginal=False))
        print('  generated; blocking', len(rec.get('blocking') or []))
    except Exception as e:
        print('  generate error', type(e).__name__)
    plots = collections.OrderedDict()
    for n, blocks in enumerate(seen):
        for b in blocks or []:
            cnt = sum(r['count'] for r in b['rows'])
            tot = b.get('total') or {}
            print('  block sheet#%d label=%s kind=%s perPlot=%s plotNo=%s plotM2=%s plotHa=%s areaHa=%s species=%s rows=%d cnt=%g vol=%s totVol=%s totCnt=%s' % (
                n, b.get('label'), b.get('kind'), b.get('perPlot'), b.get('plotNo'), b.get('plotM2'), b.get('plotHa'), b.get('areaHa'),
                b.get('species'), len(b['rows']), cnt, tot.get('vol'), b.get('totalVol'), b.get('totalCount')))
            if b.get('kind') != 'stand':
                plots.setdefault((n, b.get('plotNo')), []).extend(dict(species=b.get('species'), dbh=r['dbh'], height=r['height'], count=r['count']) for r in b['rows'])
    sub = None
    for cand in subs:
        try:
            sub = sr.extract_record(os.path.join(folder, cand))
        except Exception:
            sub = None
        if sub and sub.get('app'):
            break
    for q in (sub or {}).get('quantity') or []:
        if q.get('state') != 'visible':
            continue
        rows = q.get('rows') or []
        print('  SUB sheet area=%s plot=%s rows=%d cnt=%g totalVol=%s totalCnt=%s' % (
            q.get('area'), q.get('plot'), len(rows), sum(sr.num(r.get('count')) or 0 for r in rows), q.get('totalVol'), q.get('totalCnt')))
        if rows:
            print('   row keys', sorted(rows[0].keys()))
        sk = collections.Counter()
        for r in rows:
            sk[(round(float(sr.num(r.get('dbh')) or 0), 1), round(float(sr.num(r.get('height')) or 0), 1))] += sr.num(r.get('count')) or 0
        for pk, prow in plots.items():
            pc = collections.Counter()
            for r in prow:
                pc[(round(float(r['dbh'] or 0), 1), round(float(r['height'] or 0), 1))] += float(r['count'] or 0)
            inter = sum(min(v, pc.get(k, 0)) for k, v in sk.items())
            print('   vs plot %s: plot cnt=%g, overlap with submission=%g of %g, exact=%s' % (pk, sum(pc.values()), inter, sum(sk.values()), pc == sk))
    seen.clear()
    try:
        print('  analysis keys', sorted(a.keys())[:30] if isinstance(a, dict) else type(a))
    except Exception as e:
        print('  analysis', type(a), e)
