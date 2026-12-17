"""Evidence ledger: every value written to a form keeps its source and status."""
from dataclasses import dataclass, field

STATUS_ORDER = ('확인', '연결작성본', '기존작성본', '계산', '서식근거', '회사원장', '충돌', '미확인')


@dataclass
class Source:
    file: str
    loc: str = ''
    excerpt: str = ''
    sha256: str = ''

    def label(self):
        return f'{self.file} · {self.loc}' if self.loc else self.file


@dataclass
class Fact:
    key: str
    label: str
    value: object = None
    status: str = '미확인'
    sources: list = field(default_factory=list)
    note: str = ''
    need: str = ''          # what to look at to fill it when blank
    targets: list = field(default_factory=list)  # sheet!cell written
    alternatives: list = field(default_factory=list)  # (value, Source) that disagreed


def _same(a, b):
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) < 1e-6
    norm = lambda v: ''.join(str(v).split()) if v is not None else ''
    return norm(a) == norm(b)


class Ledger:
    def __init__(self):
        self.facts = {}
        self.notes = []       # (level, text)
        self.links = []       # linked workbook cells used

    def fact(self, key, label=''):
        if key not in self.facts:
            self.facts[key] = Fact(key, label or key)
        elif label and self.facts[key].label == key:
            self.facts[key].label = label
        return self.facts[key]

    def put(self, key, value, label='', source=None, status='확인', note='', override=False):
        """Record a value.  A different value from another source becomes a conflict."""
        f = self.fact(key, label)
        if value is None or value == '':
            return f
        if getattr(self, 'fill_only', False) and f.value is not None and f.status != '미확인':
            return f                      # 보조 판독: 이미 읽은 항목은 건드리지 않는다
        src = source if isinstance(source, Source) else Source(str(source or ''))
        if f.value is None or override or f.status == '미확인':
            if f.value is not None and not _same(f.value, value) and not override:
                f.alternatives.append((f.value, f.sources[0] if f.sources else None))
            f.value, f.status = value, status
            f.sources.insert(0, src)
            if note:
                f.note = note
            return f
        if _same(f.value, value):
            f.sources.append(src)
            return f
        f.alternatives.append((value, src))
        return f

    def conflict(self, key, need=''):
        """Mark a fact as conflicting: the cell stays blank."""
        f = self.fact(key)
        f.status = '충돌'
        f.need = need or f.need
        return f

    def missing(self, key, label, need):
        f = self.fact(key, label)
        if f.value is None:
            f.status = '미확인'
            f.need = need
        return f

    def get(self, key, default=None):
        f = self.facts.get(key)
        if not f or f.status in ('충돌', '미확인') or f.value is None:
            return default
        return f.value

    def has_conflict(self, key):
        f = self.facts.get(key)
        return bool(f and f.alternatives)

    def note(self, text, level='확인'):
        if getattr(self, 'fill_only', False):
            return
        if (level, text) not in self.notes:
            self.notes.append((level, text))

    def target(self, key, where):
        self.fact(key).targets.append(where)


def write_review(path, case, ledger, files, linked=None, checks=None, legacy_summary=None):
    """Write the internal review workbook (separate from the submission forms)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    head = Font(bold=True, color='FFFFFF')
    fill = PatternFill('solid', fgColor='2F5D50')
    warn = PatternFill('solid', fgColor='FCE4D6')
    wrap = Alignment(wrap_text=True, vertical='top')

    def table(ws, header, rows, widths):
        ws.append(header)
        for c in ws[1]:
            c.font, c.fill = head, fill
        for r in rows:
            ws.append(list(r))
        for i, w in enumerate(widths):
            ws.column_dimensions[chr(65 + i)].width = w
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = wrap
        ws.freeze_panes = 'A2'

    ws = wb.active
    ws.title = '요약'
    rows = [(k, v) for k, v in case.items()]
    table(ws, ['항목', '내용'], rows, [22, 90])

    ws = wb.create_sheet('입력값과 근거')
    rows = []
    for f in ledger.facts.values():
        src = ' / '.join(s.label() for s in f.sources[:3])
        alt = ' / '.join(f'{v} ({s.label() if s else "?"})' for v, s in f.alternatives)
        rows.append((f.label, '' if f.value is None else str(f.value), f.status, src, ', '.join(f.targets), alt, f.note or f.need))
    table(ws, ['항목', '입력값', '상태', '근거(파일·쪽·시트·셀)', '입력 위치', '다른 자료의 값', '메모'], rows, [26, 30, 10, 60, 28, 40, 50])
    for row in ws.iter_rows(min_row=2):
        if row[2].value in ('충돌', '미확인') or row[5].value:
            for c in row:
                c.fill = warn

    ws = wb.create_sheet('확인 필요')
    rows = [(f.label, f.status, f.need or f.note, ', '.join(f.targets)) for f in ledger.facts.values()
            if f.status in ('충돌', '미확인') or f.alternatives]
    rows += [('', lvl, text, '') for lvl, text in ledger.notes]
    table(ws, ['항목', '구분', '무엇을 보면 채울 수 있는지 / 확인 내용', '해당 칸'], rows, [26, 12, 90, 30])

    ws = wb.create_sheet('첨부 원본')
    rows = [(i + 1, f['name'], f.get('categoryLabel', ''), f.get('size', 0), f.get('sha256', ''), f.get('scope', ''), f.get('relativePath', ''))
            for i, f in enumerate(files)]
    table(ws, ['번호', '원본 파일명', '구분', '크기(바이트)', 'SHA-256', '범위 판정', '선택 경로'], rows, [6, 60, 14, 12, 66, 30, 40])

    if linked:
        ws = wb.create_sheet('연결 작성본')
        rows = [('파일명', linked.get('name', '')), ('SHA-256', linked.get('sha256', '')), ('연결 근거', linked.get('reason', ''))]
        rows += [(f'{c["sheet"]}!{c["cell"]}', f'{c["value"]}  → {c["target"]}') for c in linked.get('cells', [])]
        table(ws, ['항목', '내용'], rows, [34, 100])

    if checks:
        ws = wb.create_sheet('검산')
        table(ws, ['검산 항목', '값', '설명'], checks, [34, 26, 90])
    if legacy_summary:
        from .summary_color import append_legacy
        append_legacy(wb, *legacy_summary)
    wb.save(path)
    return path
