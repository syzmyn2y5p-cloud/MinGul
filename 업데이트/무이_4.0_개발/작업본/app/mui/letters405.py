"""4.0.5 공문 색인.

한 공문으로 여러 현장이 함께 수리되면 제목 괄호에 지번이 여러 개 적힌다
(예: ‘신고수리(학정 산160, 산35, 금성 산65-1, 이인 372-3)’). 어느 현장 폴더에서
그 공문의 시행번호·시행일이 선명하게 읽히면 번호·일자·기관·제목 지번 숫자만 색인에 남기고,
같은 공문이 흐리게 스캔된 다른 현장의 빈칸을 그 값으로 채운다(13번 제출본 이인리 372-3 = 학정리 산160과 같은 번호).

색인 파일: <보관함>/_자동작성333/공문색인405.json. 사람 이름·주소·제목 글자는 넣지 않는다.
"""
import hashlib
import json
import re
import threading
from pathlib import Path

from .ledger import Source

FILE = Path('_자동작성333') / '공문색인405.json'
_LOCK = threading.Lock()


def _tight(text):
    return re.sub(r'\s+', '', str(text or ''))


def _path(root):
    return Path(root) / FILE


def _load(root):
    try:
        data = json.loads(_path(root).read_text('utf-8'))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def stamp(root):
    """색인이 바뀌었는지 알기 위한 짧은 지문(자동 폴더가 빈칸 현장을 한 번 다시 작성할 때 쓴다)."""
    try:
        return hashlib.sha256(_path(root).read_bytes()).hexdigest()[:12]
    except OSError:
        return ''


def _lots(text):
    """제목 괄호 안 지번 숫자(두 자리 이상 또는 ‘65-1’처럼 줄표가 있는 것)."""
    return {t for t in re.findall(r'\d+(?:-\d+)?', text) if '-' in t or len(t) >= 2}


def title_lots(case):
    """이번 현장 공문들의 제목 괄호에서 읽은 지번 숫자 모음."""
    found = set()
    for d in getattr(case, 'docs', []):
        if getattr(d, 'group', '') != 'permit':
            continue
        pages = d.pages or [d.text]
        for i in range(min(len(pages), 4)):
            try:
                c = _tight(d.page_text(i) if d.pages else d.text)
            except Exception:  # noqa: BLE001
                continue
            for m in re.finditer(r'(?:신고수리|수리|허가|알림|통보)[^(){}]{0,6}[({]([^(){}]{3,90})[)}]', c):
                lots = _lots(m.group(1))
                if len(lots) >= 2:
                    found |= lots
                    break
    return found


def _own(case):
    """이번 현장 자체의 지번(‘이인리 372-3’ → 372-3)."""
    parts = [str(case.L.get('site') or '')]
    target = getattr(case, 'parcel', None)
    if target is not None and hasattr(target, 'display'):
        parts.append(str(target.display()))
    text = ' '.join(parts)
    return {t for t in re.findall(r'(?:산\s*)?(\d+(?:-\d+)?)', text) if '-' in t or len(t) >= 2}


def record(case):
    """시행번호·시행일이 선명하게 정해진 공문을 색인에 남긴다."""
    L = case.L
    try:
        no, date, auth = L.get('permitNo'), str(L.get('permitDate') or ''), L.get('authority')
        f = L.facts.get('permitNo')
        if not (no and date and auth and f and f.status == '확인') or getattr(case, '_letters405_used', False):
            return
        if any('문서관리카드' in getattr(s, 'loc', '') or '흐린 판독' in getattr(s, 'loc', '') for s in f.sources[:1]):
            return
        lots = title_lots(case)
        if len(lots) < 2:
            return
        entry = dict(authority=str(auth), lots=sorted(lots), number=str(no), date=date[:10])
        with _LOCK:
            data = _load(case.store_root)
            if entry in data:
                return
            data = [e for e in data if not (e.get('number') == entry['number'] and e.get('authority') == entry['authority'])]
            data.append(entry)
            path = _path(case.store_root)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix('.tmp')
            tmp.write_text(json.dumps(data[-400:], ensure_ascii=False, indent=1), 'utf-8')
            tmp.replace(path)
    except Exception as exc:  # noqa: BLE001
        L.note(f'공문 색인 기록을 건너뛰었습니다({type(exc).__name__}).', '판독')


def fill(case):
    """이번 현장의 시행번호가 비었으면 같은 공문(같은 기관·같은 제목 지번·같은 날짜)의 색인 값으로 채운다."""
    L = case.L
    try:
        if L.get('permitNo') or not getattr(case, 'store_root', None):
            return
        auth = L.get('authority')
        lots = title_lots(case)
        own = _own(case)
        if not (auth and len(lots) >= 2 and own & lots):
            return
        date = str(L.get('permitDate') or '')[:10]
        hits = []
        for e in _load(case.store_root):
            other = set(e.get('lots') or [])
            if e.get('authority') != auth or not (own & other) or len(lots & other) < 2:
                continue
            if date and e.get('date') and e['date'] != date:
                continue
            hits.append(e)
        if len({(e['number'], e.get('date')) for e in hits}) != 1:
            return
        e = hits[0]
        src = Source('공문 색인', f'같은 공문(제목 지번 {", ".join(sorted(lots & set(e["lots"])))})을 다른 현장 폴더에서 읽은 시행번호')
        L.put('permitNo', e['number'], '벌채 허가(신고)번호', src, status='확인',
              note='같은 공문을 다른 현장 폴더에서 선명하게 읽은 시행번호', override=True)
        if not date and e.get('date'):
            L.put('permitDate', e['date'], '허가(신고) 일자', src, status='확인', override=True)
        case._letters405_used = True
        L.note(f'이 현장 공문의 시행번호가 흐려 읽히지 않아, 같은 공문(같은 기관·제목 지번·날짜)을 다른 현장 폴더에서 읽은 '
               f'{e["number"]}({str(e.get("date") or "").replace("-", ".")})로 적었습니다(자동 판단).', '자동')
    except Exception as exc:  # noqa: BLE001
        L.note(f'공문 색인 대조를 건너뛰었습니다({type(exc).__name__}).', '판독')
