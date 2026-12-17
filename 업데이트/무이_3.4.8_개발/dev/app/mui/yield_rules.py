"""신청서 수집량의 수종·산물별 산입 기준. 집계표와 과거 작성본 분석이 같이 사용한다."""
import re

from . import species


# 완주 방제사업 집계표 C12:C14, 고흥·김제 수량표의 명칭과 전환표 표기를 연결한다.
# '소나무'라는 글자를 부분 검색하면 리기다소나무와 리기테다소나무도 들어가므로 명칭 전체를 본다.
_PINE = {
    '중부지방소나무', '강원지방소나무', '소나무', '육송', '적송', '소나무(중부지방)', '소나무(강원지방)',
    '해송', '곰솔', '곰솔(해송)', '해송(곰솔)', '잣나무', '잣나무2', '잣'
}

LABELS = {
    'none': '일반 · 전 수종 부산물',
    'pine': '재선충 · 대상 소나무류 주산물 및 전 수종 부산물',
    'all': '산불피해목 · 전 수종 주산물 및 부산물',
}


def _tight(name):
    return re.sub(r'\s+', '', str(name or '')).replace('（', '(').replace('）', ')')


def pine_target(name):
    return _tight(name) in _PINE


def inclusion(rule, name):
    """수집 예정량에 포함할 (주산물, 부산물) 순서의 불리언 쌍."""
    if not name:
        return False, False
    if rule == 'pine':
        target = pine_target(name)
        return target, True
    if rule == 'all':
        return True, True
    if rule == 'none':
        return False, True
    raise ValueError('수집 기준은 일반·재선충·산불피해목 가운데 선택하세요.')


def canonical(raw, address=''):
    """소나무류 등 포괄명과 개별 수종을 구분하고 원표에서 확인된 동의어만 직접 치환한다."""
    name = _tight(raw)
    if name in ('곰솔', '곰솔(해송)', '해송(곰솔)'):
        return '해송', f'{raw}은 수량표의 해송으로 적용'
    if name == '잣나무2':
        return '잣나무', '잣나무2는 수량표의 잣나무로 적용'
    if name in ('소나무(중부지방)', '소나무(강원지방)'):
        return name[4:-1] + '소나무', ''
    if name in ('소나무류', '잣나무류'):
        return '', f'{raw}에는 개별 수종 표시가 필요합니다.'
    key, note = species.canonical(str(raw or ''), address)
    if pine_target(key) and not pine_target(raw):
        return '', f'{raw}은 대상 수종의 정확한 명칭을 확인하세요.'
    return key, note
