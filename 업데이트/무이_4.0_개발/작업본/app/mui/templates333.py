"""지정 원본 폴더의 변경을 수집·증명 작성과 재적 조회에 동시에 적용한다."""
from functools import lru_cache
import hashlib
import os
from pathlib import Path
import re
from .xlsxbook import Book

ROOT = Path(__file__).resolve().parents[2]


def source_dir(mode):
    cert = mode == 'cert'
    name = '14.미이용 증명서 샘플' if cert else '12.미이용 수집 샘플'
    custom = os.environ.get('MUI_CERT_SAMPLES' if cert else 'MUI_COLLECT_SAMPLES')
    primary = Path(custom) if custom else Path.home() / 'OneDrive' / 'Desktop' / name
    try:
        primary.stat()
    except FileNotFoundError:
        if not custom:
            return ROOT / '양식원본' / ('증명' if cert else '수집'), False
    return primary, True


def revision(path):
    s = path.stat()
    return (s.st_mtime_ns, s.st_size, s.st_ctime_ns, s.st_ino)


def originals(mode):
    base, live = source_dir(mode)
    if not base.is_dir():
        return [], live
    candidates = []
    for f in base.rglob('*') if live else base.iterdir():
        if (f.suffix.lower() not in (('.xlsx', '.xls') if mode=='cert' else ('.xlsx',))
                or any(x.startswith(('~$', '.')) or x in {'백업','이전양식','변환본','원본xls','등록'}
                       for x in f.relative_to(base).parts)
                or not f.is_file() or f.is_symlink() or not f.resolve().is_relative_to(base.resolve())):
            continue
        try:
            stamp = revision(f)
        except FileNotFoundError:
            continue
        candidates.append((f, stamp))
    # 같은 시각에는 기존 다중 소반용 표준본, XLSX 순으로 우선한다.
    candidates.sort(key=lambda p:(p[1][0], '샘플2' in p[0].stem, p[0].suffix.lower()=='.xlsx', str(p[0])),reverse=True)
    return candidates, live


@lru_cache(maxsize=20)
def _validate(path, stamp):
    book = Book(str(path))
    with book.zip:
        required = ('허가신청서','미이용예정수량조사서','집계표','수량표','자격증','기타첨부','원목생산업','조재율표')
        if not all(book.has_sheet(x) for x in required) or not any(x.strip()=='위임장' for x in book.sheet_order):
            return '필수 시트'
        for sheet, ref, label in (('허가신청서','F2','허가신청서'), ('집계표','C18','합계'),
                                  ('수량표','E54','합계'),('수량표','H76','합계')):
            if label not in re.sub(r'\s+', '', str(book[sheet].read(ref)[0] or '')):
                return sheet+' '+ref
        if revision(path)!=stamp:
            raise ValueError('저장 중')
        return ''


STORE_ROOT = None   # 4.0.3 서버가 시작할 때 보관함 경로를 넣는다. 화면에서 고른 수집 양식을 읽는 데 쓴다.


def chosen():
    """화면에서 고른 수집 양식(12번 폴더 안 상대 경로). 빈 값이면 최신본 자동."""
    if STORE_ROOT is None:
        return ''
    try:
        from . import settings
        return str(settings.load(STORE_ROOT)['forms'].get('collectTemplate') or '')
    except Exception:  # noqa: BLE001  설정을 못 읽으면 예전처럼 최신본
        return ''


def _rel(path, base):
    try:
        return path.relative_to(base).as_posix()
    except ValueError:
        return path.name


def _check(path, stamp):
    try:
        return _validate(path, stamp)
    except Exception:  # noqa: BLE001
        return '읽기 실패 또는 저장 중'


def collect_info():
    candidates, live = originals('collect')
    base = source_dir('collect')[0]
    skipped = []
    pick = chosen()
    if pick:
        hit = next(((p, s) for p, s in candidates if _rel(p, base) == pick), None)
        if hit:
            err = _check(*hit)
            if not err:
                return dict(path=hit[0], live=live, revision=hit[1], skipped=skipped, chosen=pick)
            skipped.append(f'고른 양식 {hit[0].name} ({err}) · 최신본으로 작성')
        else:
            skipped.append(f'고른 양식 {pick} 없음 · 최신본으로 작성')
    for path, stamp in candidates:
        err = _check(path, stamp)
        if not err:
            return dict(path=path, live=live, revision=stamp, skipped=skipped, chosen='')
        if pick and _rel(path, base) == pick:
            continue                      # 고른 양식의 문제는 위에서 이미 적었다
        skipped.append(f'{path.name} ({err})')
    detail = ', '.join(skipped[:2]) if skipped else '원본 없음'
    raise ValueError('수집 샘플 폴더의 표준 XLSX 양식을 확인하세요. '+detail)


def collect_choices():
    """화면의 수집 양식 목록: 12번 폴더(없으면 내장 양식)의 XLSX와 쓸 수 있는지 여부, 최신순."""
    import datetime as _dt
    candidates, live = originals('collect')
    base = source_dir('collect')[0]
    out = []
    for path, stamp in candidates:
        out.append(dict(name=_rel(path, base), label=path.stem, ok=not _check(path, stamp),
                        modified=_dt.datetime.fromtimestamp(stamp[0] / 1e9).strftime('%Y-%m-%d %H:%M')))
    return out


def collect_template():
    return collect_info()['path']


def status(available):
    cert = [dict(id=v['id'], label=v['label'], file=Path(v['path']).name, newest=v.get('newest'), source=v.get('source','등록 원본'),
                 modified=str(revision(Path(v['path'])))) for v in available]
    try:
        info = collect_info()
        item = dict(label=info['path'].name, live=info['live'], skipped=info['skipped'],
                    modified=str(info['revision']), chosen=info.get('chosen', ''))
    except (ValueError, OSError) as exc:
        item = dict(error=str(exc), skipped=[])
    try:
        item['choices'] = collect_choices()
        item['pick'] = chosen()
    except OSError:
        item['choices'] = []
    key=hashlib.sha256(repr((cert,item)).encode()).hexdigest()
    return dict(samples=cert, collect=item, revision=key)

