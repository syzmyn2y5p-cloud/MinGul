"""사업계획 요약. 기본 자료는 읽기 전용이고, 보관함별로 수정본을 저장한다."""
import datetime
import hashlib
import json
import math
import os
import tempfile
import threading
from pathlib import Path

BUNDLED = Path(__file__).resolve().parent.parent / 'data' / 'mgmt.json'
_LOCK = threading.RLock()


def _override(store_root):
    return Path(store_root) / '_설정' / '경영현황.json'


def _number(value, label, minimum=None):
    if (type(value) not in (int, float) or abs(value) > 9007199254740991
            or not math.isfinite(value) or (minimum is not None and value < minimum)):
        raise ValueError(f'{label} 숫자를 확인해 주세요.')


def _rows(rows, label):
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError(f'{label} 목록 형식을 확인해 주세요.')
    return rows


def _strings(items, label):
    if not isinstance(items, list) or not all(isinstance(x, str) for x in items):
        raise ValueError(f'{label} 문구를 확인해 주세요.')


def _validate(data):
    if not isinstance(data, dict) or not isinstance(data.get('charts'), dict):
        raise ValueError('사업계획 요약의 기준일과 그래프 자료가 필요합니다.')
    try:
        datetime.date.fromisoformat(data.get('asOf'))
    except (ValueError, TypeError):
        raise ValueError('기준일은 연-월-일 형식으로 입력해 주세요.') from None
    for key in ('notes', 'missing'):
        _strings(data.get(key, []), '참고사항')
    for row in _rows(data.get('decisions', []), '주요 안건'):
        _strings(row.get('points', []), '안건별 근거')
    for row in _rows(data.get('kpis', []), '핵심 지표'):
        _number(row.get('value'), row.get('label', '핵심 지표'))
        digits = row.get('digits', 0)
        if type(digits) is not int or not 0 <= digits <= 10:
            raise ValueError('지표 소수 자릿수는 0~10 사이 정수로 입력해 주세요.')
    cap = data.get('cap')
    if cap is not None:
        if not isinstance(cap, dict):
            raise ValueError('매입상한 기준을 확인해 주세요.')
        for key, label in [('sale', '판매 단가'), ('freight', '출고 운임'), ('tolling', '임가공비'), ('yieldPct', '수율')]:
            _number(cap.get(key), label, 0)
        if not 0 < cap['yieldPct'] <= 100:
            raise ValueError('수율은 0% 초과 100% 이하로 입력해 주세요.')
        for row in _rows(cap.get('siteFreight', []), '현장 운임'):
            _number(row.get('won'), '현장 운임', 0)
    settle = data.get('settle')
    if settle is not None:
        if not isinstance(settle, dict):
            raise ValueError('정산 자료 형식을 확인해 주세요.')
        for row in _rows(settle.get('steps'), '정산'):
            _number(row.get('value'), row.get('label', '정산'))
    for key, chart in data['charts'].items():
        if not isinstance(chart, dict):
            raise ValueError(f'{key} 그래프 형식을 확인해 주세요.')
        title = chart.get('title') or key
        cats = chart.get('cats')
        _strings(cats, title)
        series = _rows(chart.get('series'), title)
        if not cats or not series or (key == 'c7' and len(series) != 3):
            raise ValueError(f'{title} 항목과 계열을 확인해 주세요.')
        if 'kind' in chart:
            _strings(chart['kind'], title)
            if len(chart['kind']) != len(cats):
                raise ValueError(f'{title} 구분 개수가 맞지 않습니다.')
        for row in series:
            values = row.get('values')
            if not isinstance(values, list) or len(values) != len(cats):
                raise ValueError(f'{title} 항목과 숫자 개수가 맞지 않습니다.')
            for i, value in enumerate(values):
                if value is not None:
                    _number(value, f'{title} · {cats[i]}', None if key in ('c10', 'c13') else 0)
        for name in ('target', 'avg'):
            if chart.get(name) is not None:
                _number(chart[name], title, 0)


def load(store_root):
    with _LOCK:
        path = _override(store_root)
        custom = path.is_file()
        try:
            raw = (path if custom else BUNDLED).read_bytes()
        except OSError as exc:
            return dict(asOf=None, title='사업계획 요약', kpis=[], decisions=[], charts={},
                        notes=[], missing=[], custom=custom, empty=True, loadWarning=str(exc))
        revision = hashlib.sha256(raw).hexdigest()
        try:
            data = json.loads(raw.decode('utf-8-sig'))
            _validate(data)
        except ValueError as exc:
            if custom and BUNDLED.is_file():
                # 손상된 이전 설정도 수정본을 저장하기 전까지 보존한다.
                data = json.loads(BUNDLED.read_text('utf-8-sig'))
                data['loadWarning'] = f'저장한 요약을 읽지 못해 처음 자료를 표시합니다. {exc}'
            else:
                data = dict(asOf=None, title='사업계획 요약', kpis=[], decisions=[], charts={},
                            notes=[], missing=[], empty=True)
        return dict(data, custom=custom, revision=revision)


def _replace(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def save_override(store_root, raw):
    try:
        data = json.loads(raw.decode('utf-8-sig'))
    except (UnicodeDecodeError, ValueError):
        raise ValueError('JSON 파일로 읽을 수 없습니다.') from None
    _validate(data)
    revision = data.pop('revision', None)
    data.pop('custom', None)
    data.pop('empty', None)
    data.pop('loadWarning', None)
    content = json.dumps(data, ensure_ascii=False, indent=1, allow_nan=False).encode('utf-8')
    path = _override(store_root)
    with _LOCK:
        if revision and revision != load(store_root).get('revision'):
            raise ValueError('다른 창에서 사업계획 요약이 변경됐습니다. 다시 열어 확인해 주세요.')
        if path.is_file():
            _replace(path.with_suffix('.이전.json'), path.read_bytes())
        _replace(path, content)
        return load(store_root)


def reset(store_root):
    with _LOCK:
        path = _override(store_root)
        if path.is_file():
            os.replace(path, path.with_suffix('.이전.json'))
        return load(store_root)
