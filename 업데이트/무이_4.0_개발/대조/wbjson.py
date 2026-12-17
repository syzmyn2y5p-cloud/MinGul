"""추출한 통합문서 JSON(corpus_extract.py 형식)을 다루는 도우미."""
import json
import re
from pathlib import Path


def col_num(letters):
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


def col_letters(n):
    s = ''
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def split_ref(ref):
    m = re.match(r'([A-Z]+)(\d+)$', ref)
    return m.group(1), int(m.group(2))


class Sheet:
    def __init__(self, raw):
        self.raw = raw
        self.name = raw['name']
        self.state = raw.get('state', 'visible')
        self.cells = raw.get('cells', {})
        self._rows = None

    def v(self, ref):
        c = self.cells.get(ref)
        return c[0] if c else None

    def f(self, ref):
        c = self.cells.get(ref)
        return c[1] if c and len(c) > 1 else None

    def rows(self):
        if self._rows is None:
            out = {}
            for ref, c in self.cells.items():
                col, r = split_ref(ref)
                out.setdefault(r, {})[col] = c
            self._rows = out
        return self._rows

    def find(self, pattern, flags=0):
        """값이 pattern에 맞는 칸 목록 [(ref, value)] (공백 무시 비교)."""
        rx = re.compile(pattern, flags)
        hits = []
        for ref, c in self.cells.items():
            if isinstance(c[0], str) and rx.search(re.sub(r'\s+', '', c[0])):
                hits.append((ref, c[0]))
        hits.sort(key=lambda h: (split_ref(h[0])[1], col_num(split_ref(h[0])[0])))
        return hits

    def right_of(self, ref, max_cols=8):
        """ref 오른쪽에서 처음 나오는 값이 있는 칸 (ref, value, formula)."""
        col, r = split_ref(ref)
        n = col_num(col)
        for k in range(1, max_cols + 1):
            rr = f'{col_letters(n + k)}{r}'
            if rr in self.cells and self.cells[rr][0] not in (None, ''):
                return rr, self.v(rr), self.f(rr)
        return None, None, None


class Book:
    def __init__(self, path):
        self.data = json.loads(Path(path).read_text(encoding='utf-8'))
        self.rel = self.data.get('rel', '')
        self.sheets = [Sheet(s) for s in self.data['sheets']]

    def sheet(self, name):
        for s in self.sheets:
            if s.name.strip() == name:
                return s
        return None

    def visible(self):
        return [s for s in self.sheets if s.state == 'visible']


def load_index(folder):
    folder = Path(folder)
    idx = json.loads((folder / '_index.json').read_text(encoding='utf-8'))
    return [(folder / (k + '.json'), rel, size, mtime) for k, rel, size, mtime in idx]


TAIL = re.compile(r'([+-])\s*(\d+(?:\.\d+)?)\s*$')


def tail_adjust(formula):
    """수식 끝에 붙인 보정값(+8, -177 ...)을 돌려준다. 없으면 0."""
    if not formula or not formula.startswith('='):
        return 0.0
    f = formula.split('  {si')[0].strip()
    # 괄호 안에서 끝나는 +n 은 보정이 아니다
    m = TAIL.search(f)
    if not m:
        return 0.0
    head = f[:m.start()]
    if head.count('(') != head.count(')'):
        return 0.0
    if not re.search(r'[A-Z)\d]$', head.strip()):
        return 0.0
    # 순수 숫자 수식(=3+5)은 제외
    if not re.search(r'[A-Z$]', head):
        return 0.0
    val = float(m.group(2))
    return val if m.group(1) == '+' else -val
