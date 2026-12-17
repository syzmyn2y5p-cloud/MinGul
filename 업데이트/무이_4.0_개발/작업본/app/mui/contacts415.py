"""4.0.15: 회사 연락망. 바탕화면 '1.에코에너지원 자료\\연락망'(또는 '3.에코에너지원 보고')의 '연락망' 엑셀 최신본을 읽는다.

연락처는 이 PC의 엑셀에만 있고 앱은 읽어서 보여 주기만 한다(보관함·업데이트 묶음·외부로 옮기지 않음).
엑셀을 고치면(사람 추가·번호 변경) 다음 열 때 바로 반영된다. 머리글: 부서 · 성명 · 직책 · 휴대폰 · 비고.
"""
import re
from pathlib import Path

_CACHE = {}


def _roots(home=None):
    home = Path(home or Path.home())
    out = []
    for d in (home / 'OneDrive' / 'Desktop', home / 'Desktop', home / 'OneDrive' / '바탕 화면'):
        for n in ('1.에코에너지원 자료', '3.에코에너지원 보고'):
            if (d / n).is_dir():
                out.append(d / n)
    return out


def files(home=None):
    found = []
    for r in _roots(home):
        try:
            for p in r.rglob('*연락망*.xls*'):
                if not p.name.startswith('~$') and len(p.relative_to(r).parts) <= 3:
                    found.append(p)
        except OSError:
            continue
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return found


def load(home=None):
    fs = files(home)
    if not fs:
        return dict(file='', folder=str(_roots(home)[0] / '연락망') if _roots(home) else '', groups=[], count=0)
    p = fs[0]
    key = (str(p), p.stat().st_mtime_ns)
    if _CACHE.get('key') == key:
        return _CACHE['data']
    from openpyxl import load_workbook
    wb = load_workbook(p, read_only=True, data_only=True)
    people = []
    for ws in wb.worksheets:
        cols = None
        dept_last = ''
        for row in ws.iter_rows(values_only=True):
            cells = ['' if v is None else str(v).strip() for v in row]
            flat = [re.sub(r'\s+', '', c) for c in cells]
            if cols is None:
                if '성명' in flat and any(c in flat for c in ('휴대폰', '연락처', '전화', '휴대전화')):
                    cols = {k: flat.index(k) for k in ('부서', '성명', '직책', '비고') if k in flat}
                    cols['phone'] = next(flat.index(c) for c in ('휴대폰', '연락처', '휴대전화', '전화') if c in flat)
                continue
            name = cells[cols['성명']] if cols['성명'] < len(cells) else ''
            if not name:
                continue
            dept = cells[cols['부서']] if '부서' in cols and cols['부서'] < len(cells) and cells[cols['부서']] else dept_last
            dept_last = dept
            people.append(dict(dept=dept, name=name, title=cells[cols['직책']] if '직책' in cols else '',
                               phone=cells[cols['phone']] if cols['phone'] < len(cells) else '',
                               note=cells[cols['비고']] if '비고' in cols and cols['비고'] < len(cells) else ''))
    wb.close()
    groups = []
    for x in people:
        if not groups or groups[-1]['dept'] != x['dept']:
            groups.append(dict(dept=x['dept'], people=[]))
        groups[-1]['people'].append(x)
    m = re.search(r'(\d{2})[.\-](\d{1,2})[.\-](\d{1,2})', p.stem)
    data = dict(file=p.name, folder=str(p.parent), asOf=f'20{m[1]}.{int(m[2]):02d}.{int(m[3]):02d}' if m else '', groups=groups, count=len(people))
    _CACHE.update(key=key, data=data)
    return data
