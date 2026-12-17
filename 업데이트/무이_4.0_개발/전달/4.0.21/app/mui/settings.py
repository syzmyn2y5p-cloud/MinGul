"""개인설정과 화면 잠금(비밀번호).

- 설정 파일: 보관함/_설정/설정.json (작성 기본값, 화면, 사용자 표시)
- 잠금 파일: 보관함/_설정/잠금.json (비밀번호는 저장하지 않고 PBKDF2-HMAC-SHA256 해시만 둔다)

잠금은 '화면 잠금'이다. 프로그램 화면과 그 뒤의 요청을 막을 뿐, 보관함 폴더의 엑셀·ZIP 파일을 암호화하지는 않는다.
비밀번호를 잊었으면 프로그램을 끄고 잠금.json 파일을 지우면 잠금이 풀린다(자료는 그대로).
"""
import copy
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path

FOLDER = '_설정'
ITERATIONS = 200_000
MIN_LENGTH = 4

DEFAULTS = {
    'profile': {'name': '', 'company': '에코에너지원', 'phone': '', 'email': ''},
    'forms': {
        'collectApplicant': 'auto',     # 수집 기본 신청인 (auto = 전주원목)
        'certApplicant': 'auto',        # 증명 기본 신청인 (auto = 포레스트)
        'collectTerm': 'recent',        # 수집기간: recent(최근 제출본이 쓴 기준일) / 벌채 종료일 + (60d, 2m, 3m, 4m, 6m)
        'termVersion': 2,               # 2 = 3.2부터 기본이 ‘최근 제출본 기준일’ (그 뒤 직접 고른 값은 유지)
        'writtenDay': 'blank',          # 작성일의 일(日): blank(실제 제출본처럼 비움) / full(접수일 그대로)
        'photoSize': 'print',           # 증명서 사진: print(긴 변 3200픽셀까지 줄여 넣음) / original(줄이지 않음)
        'siteStyle': 'province',        # 소재지 표기: province(시·도를 줄여 ‘전북 임실군 …’) / full(행정구역 전체 이름)
        'plotPolicy341': True, 'plotUse': 'all',               # 표준지를 여러 곳 조사한 기초자료: one(제출본 방식, 한 곳만 수량표에) / all(모두 합침)
        'collectReason': 'ㅡ',           # 별도 수집 또는 변경사유 칸 기본 문구
        'author': '',                   # 조사서 작성자 ('' = 작성자 원장 기본값)
        'unitVolume': 'template',       # 단재적: template(양식 재적표 수식) / source(기초자료 값)
        'autoAnalyze': True,            # 파일을 넣으면 바로 자료 확인
        'collectTemplate': '',          # 4.0.3 수집 양식: '' = 12번 폴더 최신본 자동, 아니면 그 폴더 안 파일(상대 경로)
    },
    'ui': {'theme': 'light', 'themeVersion': 1, 'fontScale': 100, 'startPage': 'home', 'compact': False, 'dailySync': True},
    'ops': {
        'allocBasis': 'accept',         # 증명 배분 기준 중량: accept(감량 후 실중량) / net(순중량)
        'quality': {                    # 품질 기준값(계약서·시험성적서 기준으로 직접 입력, 비우면 판정 안 함)
            'moistureMax': None, 'ashMax': None, 'lhvMin': None, 'finesMax': None, 'durabilityMin': None, 'bulkMin': None,
            'chlorineMax': None, 'sulfurMax': None, 'nitrogenMax': None,
        },
    },
}
TERMS = {'recent': '첨부 기간 우선 · 없으면 벌채 종료일 + 60일', '60d': '벌채 종료일 + 60일', '2m': '벌채 종료일 + 2개월', '3m': '벌채 종료일 + 3개월', '4m': '벌채 종료일 + 4개월', '6m': '벌채 종료일 + 6개월'}
THEMES = ('light', 'dark', 'auto')
PAGES = ('home', 'daily', 'browse', 'forms', 'archive', 'stats', 'library', 'intake', 'alloc', 'prod', 'contract', 'mgmt', 'agenda', 'reports', 'eco', 'environment', 'sources', 'presentation')

_LOCK = threading.Lock()
_TOKENS = {}                      # token -> last activity time
_FAILS = {'n': 0, 'until': 0.0}


def _dir(store_root):
    return Path(store_root) / FOLDER


def _read(path):
    try:
        return json.loads(Path(path).read_text('utf-8'))
    except (OSError, ValueError):
        return {}


def _write(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f'.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), 'utf-8')
    os.replace(tmp, path)


def _merge(base, extra):
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        elif k in out or not isinstance(base, dict):
            out[k] = v
    return out


# ---------------------------------------------------------------- 설정
def load(store_root):
    saved = _read(_dir(store_root) / '설정.json')
    # 첫 실행에는 밝은 화면으로 시작한다(4.0.21). 이후 사용자가 선택한 화면 색을 유지한다.
    ui = saved.get('ui', {})
    if 'themeVersion' not in ui:
        ui.pop('theme', None)
    # 3.1까지 저장된 수집기간 ‘60일’은 그때의 기본값이다. 3.2 첫 실행에는 새 기본(최근 제출본 기준일)으로 시작하고,
    # 그 뒤 사용자가 고른 값은 그대로 둔다.
    forms = saved.get('forms', {})
    if isinstance(forms, dict) and 'termVersion' not in forms and forms.get('collectTerm') == '60d':
        forms.pop('collectTerm', None)
    if isinstance(forms,dict) and not forms.get('plotPolicy341'):
        forms.pop('plotUse',None)
    return _merge(DEFAULTS, saved)


def _num(v, lo=None, hi=None):
    if v in (None, ''):
        return None
    try:
        x = float(str(v).replace(',', ''))
    except ValueError:
        raise ValueError('숫자로 적어 주세요: ' + str(v))
    if (lo is not None and x < lo) or (hi is not None and x > hi):
        raise ValueError(f'값이 범위를 벗어났습니다: {v}')
    return x


def save(store_root, patch):
    """화면에서 보낸 값만 검사해서 합친다. 모르는 키는 버린다."""
    cur = load(store_root)
    new = _merge(cur, patch or {})
    f = new['forms']
    if f['collectTerm'] not in TERMS:
        raise ValueError('수집기간 기준이 올바르지 않습니다.')
    if f['unitVolume'] not in ('template', 'source'):
        raise ValueError('단재적 기준이 올바르지 않습니다.')
    if f.get('writtenDay') not in ('blank', 'full'):
        raise ValueError('작성일 표기 기준이 올바르지 않습니다.')
    if f.get('photoSize') not in ('print', 'original'):
        raise ValueError('사진 크기 기준이 올바르지 않습니다.')
    if f.get('siteStyle') not in ('province', 'full'):
        raise ValueError('소재지 표기 기준이 올바르지 않습니다.')
    if f.get('plotUse') not in ('one', 'all'):
        raise ValueError('표준지 사용 기준이 올바르지 않습니다.')
    f['termVersion'] = DEFAULTS['forms']['termVersion']
    f['collectReason'] = str(f.get('collectReason') or 'ㅡ').strip()[:60] or 'ㅡ'
    f['autoAnalyze'] = bool(f.get('autoAnalyze'))
    tpl = str(f.get('collectTemplate') or '').strip().replace('\\', '/')
    if tpl and (len(tpl) > 200 or tpl.startswith('/') or ':' in tpl or '..' in tpl.split('/')
                or not tpl.lower().endswith('.xlsx')):
        raise ValueError('수집 양식 선택이 올바르지 않습니다.')
    f['collectTemplate'] = tpl
    for k in ('collectApplicant', 'certApplicant', 'author'):
        f[k] = str(f.get(k) or ('' if k == 'author' else 'auto')).strip()[:60]
    u = new['ui']
    u['themeVersion'] = DEFAULTS['ui']['themeVersion']
    if u['theme'] not in THEMES:
        raise ValueError('화면 색 설정이 올바르지 않습니다.')
    u['fontScale'] = int(_num(u.get('fontScale') or 100, 85, 130))
    if u['startPage'] not in PAGES:
        u['startPage'] = 'home'
    u['compact'] = bool(u.get('compact'))
    u['dailySync'] = u.get('dailySync') is True
    p = new['profile']
    for k in list(p):
        p[k] = str(p.get(k) or '').strip()[:80]
    o = new['ops']
    if o['allocBasis'] not in ('accept', 'net'):
        raise ValueError('배분 기준 중량이 올바르지 않습니다.')
    for k in list(o['quality']):
        o['quality'][k] = _num(o['quality'][k], 0)
    stored = new
    if f['collectTerm'] == DEFAULTS['forms']['collectTerm']:
        # 기본값(최근 제출본 기준일)은 파일에 적지 않는다. 3.1로 되돌렸을 때 3.1이 모르는 값이 설정 파일에 남아
        # 설정 저장이 막히는 일을 피한다. 파일에 없으면 3.2는 기본값으로 읽는다.
        stored = dict(new, forms={k: v for k, v in f.items() if k != 'collectTerm'})
    _write(_dir(store_root) / '설정.json', stored)
    return new


# ---------------------------------------------------------------- 잠금
def _lock_file(store_root):
    return _dir(store_root) / '잠금.json'


def lock_info(store_root):
    j = _read(_lock_file(store_root))
    on = bool(j.get('hash') and j.get('salt'))
    return dict(enabled=on, hint=(j.get('hint') or '') if on else '', autoLockMin=int(j.get('autoLockMin') or 10) if on else 0,
                setAt=j.get('setAt') if on else None)


def _pbkdf2(password, salt, iterations):
    """PBKDF2-HMAC-SHA256. 실행 환경에 OpenSSL 묶음이 없어 hashlib.pbkdf2_hmac이 없을 때는 같은 계산을 직접 한다(결과 동일, 조금 느림)."""
    try:
        return hashlib.pbkdf2_hmac('sha256', password, salt, iterations)
    except (AttributeError, ValueError):
        mac = hmac.new(password, None, hashlib.sha256)

        def prf(msg):
            m = mac.copy()
            m.update(msg)
            return m.digest()
        u = prf(salt + (1).to_bytes(4, 'big'))
        out = int.from_bytes(u, 'big')
        for _ in range(iterations - 1):
            u = prf(u)
            out ^= int.from_bytes(u, 'big')
        return out.to_bytes(32, 'big')


def _hash(password, salt, iterations):
    return _pbkdf2(password.encode('utf-8'), bytes.fromhex(salt), int(iterations)).hex()


def check_password(store_root, password):
    j = _read(_lock_file(store_root))
    if not (j.get('hash') and j.get('salt')):
        return True
    with _LOCK:
        wait = _FAILS['until'] - time.time()
    if wait > 0:
        raise PermissionError(f'여러 번 틀려서 잠시 막았습니다. {int(wait) + 1}초 뒤에 다시 해 주세요.')
    ok = hmac.compare_digest(_hash(str(password or ''), j['salt'], j.get('iterations') or ITERATIONS), j['hash'])
    with _LOCK:
        if ok:
            _FAILS['n'], _FAILS['until'] = 0, 0.0
        else:
            _FAILS['n'] += 1
            if _FAILS['n'] >= 5:
                _FAILS['until'] = time.time() + min(300, 30 * (_FAILS['n'] - 4))
    return ok


def set_password(store_root, current, new, hint='', auto_lock_min=10):
    """비밀번호를 정하거나 바꾼다. 이미 잠금이 있으면 지금 비밀번호가 맞아야 한다."""
    if lock_info(store_root)['enabled'] and not check_password(store_root, current):
        raise PermissionError('지금 비밀번호가 맞지 않습니다.')
    new = str(new or '')
    if len(new) < MIN_LENGTH:
        raise ValueError(f'비밀번호는 {MIN_LENGTH}자 이상으로 정해 주세요.')
    hint = str(hint or '').strip()[:40]
    if hint and new in hint:
        raise ValueError('힌트에 비밀번호를 그대로 적을 수 없습니다.')
    salt = secrets.token_hex(16)
    _write(_lock_file(store_root), dict(salt=salt, hash=_hash(new, salt, ITERATIONS), iterations=ITERATIONS, hint=hint,
                                        autoLockMin=max(1, min(240, int(auto_lock_min or 10))), setAt=time.strftime('%Y-%m-%d %H:%M:%S')))
    with _LOCK:
        _TOKENS.clear()
    return lock_info(store_root)


def update_lock(store_root, hint=None, auto_lock_min=None):
    j = _read(_lock_file(store_root))
    if not j.get('hash'):
        raise ValueError('잠금을 쓰고 있지 않습니다.')
    if hint is not None:
        j['hint'] = str(hint).strip()[:40]
    if auto_lock_min is not None:
        j['autoLockMin'] = max(1, min(240, int(auto_lock_min)))
    _write(_lock_file(store_root), j)
    return lock_info(store_root)


def clear_password(store_root, current):
    if lock_info(store_root)['enabled'] and not check_password(store_root, current):
        raise PermissionError('지금 비밀번호가 맞지 않습니다.')
    try:
        _lock_file(store_root).unlink()
    except OSError:
        pass
    with _LOCK:
        _TOKENS.clear()
    return lock_info(store_root)


# ---------------------------------------------------------------- 열림 표시(토큰)
def issue_token():
    t = secrets.token_urlsafe(32)
    with _LOCK:
        _TOKENS[t] = time.time()
    return t


def token_ok(store_root, token, touch=True):
    """잠금을 안 쓰면 항상 통과. 쓰면 토큰이 살아 있고 자동 잠금 시간을 넘지 않았어야 한다."""
    info = lock_info(store_root)
    if not info['enabled']:
        return True
    with _LOCK:
        last = _TOKENS.get(token or '')
        if last is None:
            return False
        if time.time() - last > info['autoLockMin'] * 60 + 90:      # 화면의 자동 잠금보다 조금 길게(여유 90초)
            _TOKENS.pop(token, None)
            return False
        if touch:
            _TOKENS[token] = time.time()
        return True


def revoke(token=None):
    with _LOCK:
        if token:
            _TOKENS.pop(token, None)
        else:
            _TOKENS.clear()
