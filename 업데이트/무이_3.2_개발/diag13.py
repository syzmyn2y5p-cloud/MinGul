import glob, io, json, os, re, sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
base = os.getcwd()
f31 = glob.glob(os.path.join(base, '*_3.2_*', '*', '*13_3.1.json'))
f32 = glob.glob(os.path.join(base, '*_3.2_*', '*', '*13_3.2.json'))
if not f31 or not f32:
    print('JSON-NOT-FOUND', len(f31), len(f32))
    sys.exit(2)
a = json.load(open(f31[0], encoding='utf-8'))['results']
b = json.load(open(f32[0], encoding='utf-8'))['results']


def index(rs):
    d, seen = {}, {}
    for r in rs:
        k = r.get('site')
        seen[k] = seen.get(k, 0) + 1
        d[(k, seen[k])] = r
    return d


def gen(name):
    return re.sub(r'\d+', '#', name)


A, B = index(a), index(b)
out = []
agg = {}
worse = []
both = 0
for k, ra in A.items():
    rb = B.get(k)
    if not rb or not ra.get('ok') or not rb.get('ok'):
        continue
    both += 1
    ia = dict((n, ok) for n, ok in ra['items'])
    ib = dict((n, ok) for n, ok in rb['items'])
    nb = dict((n, t) for n, t in (rb.get('diff') or []))
    na = dict((n, t) for n, t in (ra.get('diff') or []))
    down = [n for n in ia if ia[n] and n in ib and not ib[n]]
    up = [n for n in ia if (not ia[n]) and ib.get(n)]
    gone = [n for n in ia if ia[n] and n not in ib]
    for n in down:
        agg.setdefault(gen(n), [0, 0, 0])[0] += 1
    for n in up:
        agg.setdefault(gen(n), [0, 0, 0])[1] += 1
    for n in gone:
        agg.setdefault(gen(n), [0, 0, 0])[2] += 1
    if down or gone or rb['same'] < ra['same']:
        worse.append((rb['same'] - ra['same'], k, ra, rb, down, gone, nb, na, up))
out.append('BOTH-MADE %d  SITES-WITH-ANY-DOWN %d' % (both, len(worse)))
out.append('--- by item kind: down(3.1 same -> 3.2 diff) / up / gone(no such row in 3.2)')
for name, (d, u, g) in sorted(agg.items(), key=lambda kv: (-kv[1][0] - kv[1][2], kv[0])):
    if d or g:
        out.append('%s | down %d | up %d | gone %d' % (name, d, u, g))
out.append('--- sites (largest loss first)')
worse.sort(key=lambda w: (w[0], str(w[1])))
for n, (delta, k, ra, rb, down, gone, nb, na, up) in enumerate(worse[:20], 1):
    site = re.sub(r'\([^)]*\)', '', str(k[0]))
    out.append('[%d] %s | 3.1 %d/%d block %s | 3.2 %d/%d block %s | written %s | plotPick %s | up %d' % (
        n, site, ra['same'], ra['total'], ra.get('blocking'), rb['same'], rb['total'], rb.get('blocking'),
        rb.get('written'), rb.get('plotPick'), len(up)))
    for nm in down[:14]:
        out.append('    DOWN %s : %s' % (nm, str(nb.get(nm))[:70]))
    for nm in gone[:8]:
        out.append('    GONE %s' % nm)
    if delta < 0:
        for nm in up[:8]:
            out.append('    UP   %s (3.1 was: %s)' % (nm, str(na.get(nm))[:50]))
        for t in (rb.get('blockText') or [])[:3]:
            out.append('    BLOCK32 %s' % str(t)[:110])
        for t in (ra.get('blockText') or [])[:2]:
            out.append('    BLOCK31 %s' % str(t)[:110])
out.append('DIAG13-END')
text = '\n'.join(out)
try:
    open(os.path.join(os.path.dirname(f32[0]), 'diag13_result.txt'), 'w', encoding='utf-8').write(text)
except OSError:
    pass
print(text)
