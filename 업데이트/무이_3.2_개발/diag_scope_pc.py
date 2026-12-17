# -*- coding: ascii -*-
"""Read-only diagnosis on the PC: for two sites, show what the permit scan gives (area candidates),
which compartments are used, how the quantity sheet is fitted, for 3.1 (copy B) and 3.2 (copy A).
Trial copies are made inside the dev folder and removed at the end. The live install is only read.
Run from the company folder with the install's python: -B -X utf8 DEV/diag_scope_pc.py
"""
import io
import json
import os
import re
import shutil
import sys
from pathlib import Path


def K(h):
    return bytes.fromhex(h).decode('utf-8')


try:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
except Exception:
    pass

SITES = ['ec82acec82b0eba6ac', 'ec82bceab080eba6ac']
LEVELS = [K('ebb294ec9c84'), K('eab280ec82b0')]
CHECK = K('ed9995ec9db8')
REVIEW = K('eab280ed86a0')
FORMULA = K('ec82b0ec8b9d')
WORDS = [K('eb8ba8ec9eaceca081'), K('eba79eecb784')]
QUOTED = re.compile(K('e28098') + '[' + chr(0xac00) + '-' + chr(0xd7a3) + ']{2,4}' + K('e28099'))


def child(tree, root, tests, only_hex):
    only = K(only_hex)
    sys.argv = [sys.argv[0], tree, root, os.devnull, '--only', only]
    sys.path.insert(0, tests)
    import site_regress as sr
    from mui import collect
    Case = collect.CollectCase
    cases = []
    init0 = Case.__init__

    def init(self, *a, **k):
        init0(self, *a, **k)
        cases.append(self)
    Case.__init__ = init

    def comp_line(tag, cp):
        rows = cp.get('rows') or cp.get('crows') or []
        cnt = sum(float(r.get('count') or 0) for r in rows)
        uv = sum(1 for r in rows if isinstance(r.get('unitVol'), (int, float)))
        flags = [k for k in ('volumeByRow', 'planMeasured', 'fullCount', 'thin', 'countUnresolved') if cp.get(k)]
        print('  %s label=%s areaHa=%s plotM2=%s rows=%d cnt=%g unitVolRows=%d volume=%s officialVolume=%s officialCount=%s standVolume=%s flags=%s' % (
            tag, cp.get('label'), cp.get('areaHa'), cp.get('plotM2') or cp.get('plotM2raw'), len(rows), cnt, uv, cp.get('volume'),
            cp.get('officialVolume'), cp.get('officialCount'), cp.get('standVolume'), flags))

    if hasattr(Case, '_permit_areas'):
        pa0 = Case._permit_areas

        def pa(self, permits):
            out = pa0(self, permits)
            print('PERMIT-AREAS', out)
            return out
        Case._permit_areas = pa
    if hasattr(Case, '_scope_by_permit'):
        sc0 = Case._scope_by_permit

        def sc(self, accepted):
            for cp in self.comps:
                comp_line('BEFORE-SCOPE', cp)
            out = sc0(self, accepted)
            print('SCOPE accepted', accepted, 'result', out, 'kept', len(self.comps))
            return out
        Case._scope_by_permit = sc
    if hasattr(Case, '_fit_official'):
        fo0 = Case._fit_official

        def fo(self, book, q, official_vol, official_cnt, label, rate=None):
            out = fo0(self, book, q, official_vol, official_cnt, label, rate=rate)
            keep = dict((k, out.get(k)) for k in ('rawVolume', 'officialVolume', 'volumeAdj', 'volumePct', 'rawCount', 'officialCount')) if isinstance(out, dict) else out
            print('FIT officialVol=%s officialCnt=%s rate=%s result=%s' % (official_vol, official_cnt, rate, keep))
            return out
        Case._fit_official = fo

    found = 0
    for folder, subs, inputs in sr.find_sites():
        if only not in folder:
            continue
        found += 1
        print('SITE inputs', len(inputs), [Path(f).suffix for f in inputs], 'submissions', len(subs))
        os.environ['MUI_STORE'] = str(sr.box / 'store')
        store = sr.Store(sr.box / 'store')
        a = sr.pipeline.analyze([(os.path.join(folder, f), f, f) for f in inputs], 'collect', vendor=None, applicant=None, store_root=str(store.root))
        out_dir = sr.box / 'out'
        out_dir.mkdir(parents=True, exist_ok=True)
        rec = sr.pipeline.generate(a, store=store, out_dir=str(out_dir), options={'useOriginal': False})
        L = rec.get('ledger')
        for key in ('acceptAreaHa', 'acceptAreaCandidates', 'fellingAreaHa', 'fellingVolume', 'fellingCount'):
            try:
                print('LEDGER', key, L.get(key))
            except Exception as exc:
                print('LEDGER', key, 'error', type(exc).__name__)
        for c in cases[-1:]:
            print('CASE count', len(cases), 'measure_linked', getattr(c, 'measure_linked', None), 'unitVolume', (getattr(c, 'options', None) or {}).get('unitVolume'),
                  'manual', getattr(c, 'manual', None), 'comps', len(getattr(c, 'comps', []) or []))
            for cp in getattr(c, 'comps', []) or []:
                comp_line('FINAL', cp)
        for lv, t in getattr(L, 'notes', []):
            t = str(t)
            if lv in LEVELS or (lv == CHECK and 'ha' in t) or (lv == FORMULA and any(w in t for w in WORDS)):
                print('NOTE[%s] %s' % (lv, QUOTED.sub('[..]', t)[:240]))
        try:
            sub = None
            for cand in subs:
                try:
                    sub = sr.extract_record(os.path.join(folder, cand))
                except Exception:
                    sub = None
                if sub and sub.get('app'):
                    break
            outs = [p for p in out_dir.glob('*.xlsx') if REVIEW not in p.name]
            outs.sort(key=lambda p: p.stat().st_size, reverse=True)
            gen = sr.extract_record(outs[0])
            items = sr.compare(gen, sub)
            print('COMPARE same %d of %d' % (sum(1 for _n, ok, _t in items if ok), len(items)))
            for nm, ok, note in items:
                if not ok:
                    print('   DIFF %s : %s' % (nm, str(note)[:70]))
        except Exception as exc:
            print('COMPARE error', type(exc).__name__, str(exc)[:120])
        break
    if not found:
        print('SITE-NOT-FOUND')
    shutil.rmtree(sr.box, ignore_errors=True)


def main():
    company = Path.cwd()
    dev = [p for p in company.iterdir() if p.is_dir() and '_3.2_' in p.name][0]
    tests = [p for p in dev.iterdir() if p.is_dir() and (p / 'windows_check32.py').is_file()][0]
    sys.argv = [sys.argv[0]]
    sys.path.insert(0, str(tests))
    import windows_check32 as wc
    box = dev / 'diagcopy'
    a, b = box / 'A' / wc.install.name, box / 'B' / wc.install.name
    try:
        wc.copy_trial(a)
        wc.copy_trial(b)
        code, text = wc.run(wc.PY + [str(wc.update_cmd), str(a), 'update'])

        def ver(p):
            return [json.loads(q.read_text('utf-8-sig')).get('version') for q in p.iterdir() if q.suffix == '.json']
        print('APPLY code', code, 'A', ver(a), 'B', ver(b))
        for tag, tree in (('3.2', a), ('3.1', b)):
            for n, h in enumerate(SITES, 1):
                print('===== tree %s site %d' % (tag, n))
                code, text = wc.run(wc.PY + [str(Path(__file__).resolve()), 'child', str(tree), str(wc.folder13), str(tests), h], timeout=900)
                text = '\n'.join(s for s in text.splitlines() if s.strip() and not s.startswith(('[1/', 'SUMMARY')))
                print(text[-7000:])
                print('child exit', code)
    finally:
        shutil.rmtree(box, ignore_errors=True)
        print('trial copies removed', not box.exists())
    print('DIAGSCOPE-END')


if __name__ == '__main__':
    if len(sys.argv) == 6 and sys.argv[1] == 'child':
        child(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5])
    else:
        main()
