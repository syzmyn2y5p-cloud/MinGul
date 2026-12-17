"""수집 신청용 주·부산물 환산. 원비중·단목중량·벌채 재적은 원자료로 유지한다."""
import math
from pathlib import Path
import re

from . import species, yield_rules
from .xlsxbook import Book

RATES = {True: '0.85', False: '1.00'}
RULE = '수집 대상 재적(㎥) × 침엽수 0.85 또는 활엽수 1.00 = 신청 중량(t)'
SURVEY = '미이용예정수량조사서'


def factor(conifer):
    return float(RATES[conifer])


def set_products(sheet, row, conifer):
    """표준지 주산물과 부산물 kg을 각각 같은 행의 ㎥로부터 산정한다."""
    for kg, volume in [('T', 'U'), ('V', 'W')]:
        sheet.set(f'{kg}{row}', None, formula=f'{volume}{row}*{RATES[conifer]}*1000', exact=True)


def set_tons(sheet, row, conifer):
    col, other = ('R', 'U') if conifer else ('U', 'R')
    sheet.set(f'{other}{row}', None, exact=True)
    sheet.set(f'{col}{row}', None, formula=f'J{row}*{RATES[conifer]}', exact=True)
    sheet.set(f'O{row}', None, formula=f'R{row}+U{row}', exact=True)


def _number(sheet, ref):
    value = sheet.read(ref)[0]
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError(f'{sheet.name}!{ref}의 수치 또는 수식 계산값을 확인하세요.')
    return value


def _formula(sheet, ref):
    return re.sub(r"['$\s]", '', sheet.read(ref)[1] or '')


def _check(sheet, ref, expected):
    if not math.isclose(_number(sheet, ref), expected, rel_tol=1e-10, abs_tol=1e-7):
        raise ValueError(f'{sheet.name}!{ref} 수량이 원행 합산과 다릅니다. 산입 범위와 직접 가감을 확인하세요.')


def check_summary_row(summary, row, conifer):
    """표준지, ha당, 전체의 주·부산물 여섯 쌍을 각각 대조한다."""
    for kg, vol in [('D','E'), ('F','G'), ('H','I'), ('J','K'), ('L','M'), ('N','O')]:
        _check(summary, f'{kg}{row}', _number(summary, f'{vol}{row}') * factor(conifer) * 1000)


def _classify(name, where):
    key = name if species.info(name) else yield_rules.canonical(name)[0]
    if not key:
        raise ValueError(f'{where} 수종 분류를 확인하세요.')
    return species.conifer(key)


def _read_layout(book):
    """기존 앱의 수량표 → 집계표 → 조사서 연결 구조만 허용한다."""
    if not all(book.has_sheet(name) for name in ['허가신청서', SURVEY, '집계표']):
        raise ValueError('수량표, 집계표와 조사서가 연결된 수집신청 작성본이 필요합니다.')
    app, survey, summary = (book[name] for name in ['허가신청서', SURVEY, '집계표'])
    total = re.fullmatch(SURVEY + r'!J(\d+)', _formula(app, 'E29'))
    if not total or _formula(app, 'H29') != 'SUM(J29:L29)':
        raise ValueError('허가신청서 E29·H29의 원래 신청량 연결식이 필요합니다.')
    total = int(total[1])
    if (not 31 <= total <= 10000 or survey.read(f'B{total}')[0] != '계' or
            any(_formula(app, c+'29') != f'{SURVEY}!{src}{total}' for c, src in [('J','R'), ('L','U')])):
        raise ValueError('허가신청서와 조사서의 중량 합계 연결을 확인하세요.')
    stop = next((r for r in range(18, total) if summary.read(f'C{r}')[0] in ('합계', '계')), None)
    if not stop:
        raise ValueError('집계표에서 수종별 합계행을 찾지 못했습니다.')
    start = total - (stop - 12)
    chosen = {}
    for row in range(start, total):
        name = survey.read(f'B{row}')[0]
        if name in (None, '', 0):
            if any(survey.read(f'{c}{row}') != (None, None) for c in 'JORU'):
                raise ValueError(f'조사서 {row}행 수종과 수량의 연결을 확인하세요.')
            continue
        m = re.fullmatch(r'집계표!C(\d+)', _formula(survey, f'B{row}'))
        if not m or not 12 <= int(m[1]) < stop or summary.read('C' + m[1])[0] != name or name in chosen:
            raise ValueError(f'조사서 {row}행의 집계표 수종 연결이 불명확합니다.')
        src = int(m[1])
        expr = _formula(survey, f'J{row}')
        main = expr == f'집계표!M{src}+집계표!O{src}'
        if not main and expr != f'집계표!O{src}':
            raise ValueError(f'조사서 J{row}의 산입 수식과 직접 가감을 확인하세요.')
        con = _classify(name, f'조사서 B{row}')
        col, opposite = ('R', 'U') if con else ('U', 'R')
        linked = f'(집계표!L{src}+집계표!N{src})/1000' if main else f'집계표!N{src}/1000'
        if (_formula(survey, f'{col}{row}') not in (linked, f'J{row}*{RATES[con]}')
                or survey.read(f'{opposite}{row}') != (None, None)
                or _formula(survey, f'O{row}') != f'R{row}+U{row}'):
            raise ValueError(f'조사서 {row}행은 개별 중량 근거나 별도 산식이 있어 자동 변경하지 않았습니다.')
        chosen[name] = (row, src, main, con, _number(survey, f'J{row}'))
    if not chosen:
        raise ValueError('조사서에 산입 대상 수종이 없습니다.')
    return app, survey, summary, total, stop, chosen


def _convert_quantities(book, species_rows):
    seen, count = {}, 0
    for sheet in book.sheets.values():
        if sheet.state != 'visible':
            continue
        header = ''.join(str(sheet.read(c+'2')[0] or '') for c in 'EFGH')
        if re.sub(r'\s+', '', header) != '수종흉고수고본수':
            continue
        end = next((int(ref[1:]) for ref in sheet.cells()
                    if re.fullmatch(r'E\d+', ref) and str(sheet.read(ref)[0]).replace(' ', '') == '합계'), None)
        if not end or not 54 <= end <= 100000 or [sheet.read(c+'3')[0] for c in 'TUVW'] != ['kg','㎥','kg','㎥']:
            raise ValueError(f'{sheet.name}에서 주·부산물 kg·㎥ 열을 확인하세요.')
        for row in range(4, end):
            name = sheet.read(f'E{row}')[0]
            if name in (None, '') and sheet.read(f'H{row}')[0] in (0, None):
                continue
            con = _classify(name, f'{sheet.name}!E{row}')
            if _number(sheet, f'H{row}') <= 0:
                raise ValueError(f'{sheet.name}!H{row}의 본수를 확인하세요.')
            # 기존 수식·구양식의 전량 부산물·이미 표준화한 사본만 허용한다.
            old = (_formula(sheet, f'T{row}'), _formula(sheet, f'V{row}'))
            if not (old in ((f'IF(F{row}>10,L{row}-R{row},0)', f'IF(F{row}<=10,L{row}+O{row},O{row}+R{row})'),
                            (f'L{row}*Q{row}%', f'O{row}+R{row}'),
                            (f'U{row}*{RATES[con]}*1000', f'W{row}*{RATES[con]}*1000'))
                    or (sheet.read(f'T{row}') == (0, None) and old[1] == f'O{row}+L{row}')):
                raise ValueError(f'{sheet.name} {row}행 주·부산물의 개별 중량 근거를 확인하세요.')
            volumes = (_formula(sheet, f'U{row}'), _formula(sheet, f'W{row}'))
            if not (volumes in ((f'IF(F{row}>10,J{row}-S{row},0)', f'IF(F{row}<=10,J{row}+P{row},P{row}+S{row})'),
                                (f'J{row}*Q{row}%', f'P{row}+S{row}'))
                    or (sheet.read(f'U{row}') == (0, None) and volumes[1] == f'P{row}+J{row}')):
                raise ValueError(f'{sheet.name} {row}행에 별도 재적 산식이 있어 자동 변경하지 않았습니다.')
            seen[(sheet.name, row)] = (name, con, _number(sheet, f'U{row}'), _number(sheet, f'W{row}'))
            set_products(sheet, row, con)
        first = end + 16
        if str(sheet.read(f'H{first + species_rows}')[0]).replace(' ', '') != '합계':
            raise ValueError(f'{sheet.name}의 수종별 합계행과 집계표 수종 범위가 다릅니다.')
        for row in range(first, first + species_rows):
            if not sheet.read(f'H{row}')[0]:
                continue
            for dst, col in zip('QRST', 'IJKL'):
                if _formula(sheet, dst+str(row)) != f'{col}{row}*(G{end+4}*10000)/G{end+5}':
                    raise ValueError(f'{sheet.name}!{dst}{row}에 별도 산식이 있습니다. 원행과 적용 사유를 확인하세요.')
        count += 1
    if not seen:
        raise ValueError('표준지 주·부산물을 재계산할 수 있는 측정행이 없습니다.')
    return seen, count


def eligible(source):
    """앱에서 기존 양식 안에 복원한 77종 조회표를 식별한다. 직접 수정 여부는 별도 검증한다."""
    from zipfile import BadZipFile
    try:
        book = Book(source)
    except (BadZipFile, KeyError):
        return False
    if not all(book.has_sheet(name) for name in ('허가신청서', SURVEY, '집계표', '적용수종')):
        return False
    lookup = book['적용수종']
    return ([lookup.read(c+'1')[0] for c in 'KLMNOP'] ==
            ['수종', '단재적 수종', '조재율 수종', '전환계수 수종', '비중 구분', '비중']
            and all(lookup.read('K'+str(row))[0] == key for row, key in enumerate(species.ROWS, 2)))


def recalculate_copy(source, target):
    """앱 작성본에 한해 새 접수용 사본의 환산식을 교체한다. 원본·승인 공문은 변경하지 않는다."""
    source, target = Path(source), Path(target)
    if source.resolve() == target.resolve() or (target.exists() and source.samefile(target)):
        raise ValueError('원본 보호를 위해 새 접수 사본은 별도 파일로 작성해야 합니다.')
    book = Book(source)
    app, survey, summary, total, stop, chosen = _read_layout(book)
    volume, previous = (_number(app, ref) for ref in ('E29', 'H29'))
    seen, sheets = _convert_quantities(book, stop - 12)
    for row, _, _, con, _ in chosen.values():
        set_tons(survey, row, con)
    failures, _ = book.recalc()
    if failures:
        name, ref, _ = failures[0]
        raise ValueError(f'{name}!{ref}의 수식을 확인할 수 없어 원본을 보존했습니다.')
    for (title, row), (name, con, main_v, by_v) in seen.items():
        sheet = book[title]
        if sheet.read(f'E{row}')[0] != name:
            raise ValueError(f'{title}!E{row} 수종이 달라졌습니다.')
        for c, v in zip('TUVW', (main_v * factor(con) * 1000, main_v, by_v * factor(con) * 1000, by_v)):
            _check(sheet, f'{c}{row}', v)
    names = set()
    for src in range(12, stop):
        name = summary.read(f'C{src}')[0]
        if not name:
            continue
        names.add(name)
        check_summary_row(summary, src, _classify(name, f'집계표 C{src}'))
    if names != {item[0] for item in seen.values()}:
        raise ValueError('측정행과 집계표의 수종 구성이 다릅니다.')
    weights = {True: 0., False: 0.}
    for name, (row, src, main, con, vol) in chosen.items():
        tons = vol * factor(con)
        expected = _number(summary, f'O{src}') + (_number(summary, f'M{src}') if main else 0.)
        _check(survey, f'J{row}', expected)
        _check(survey, f'J{row}', vol)
        _check(survey, f'O{row}', tons)
        _check(survey, f'{"R" if con else "U"}{row}', tons)
        weights[con] += tons
    tons = sum(weights.values())
    _check(app, 'E29', sum(row[4] for row in chosen.values()))
    for c, s, value in zip('EHJL', 'JORU', (volume, tons, weights[True], weights[False])):
        _check(app, c+'29', value)
        _check(survey, s+str(total), value)
    for c in 'LMNO':
        _check(summary, c+str(stop), sum(_number(summary, c+str(src))
                                        for _, src, main, _, _ in chosen.values() if main or c in 'NO'))
    book.force_full_calc()
    book.drop_calc_chain()
    book.save(str(target))
    return dict(volume=volume, tons=tons, conifer=weights[True], broadleaf=weights[False],
                previousTons=previous, rows=len(seen), sheets=sheets,
                note=f'{RULE}. 기존 {previous:,.6f}t → 이번 {tons:,.6f}t ({tons-previous:+,.6f}t).')
