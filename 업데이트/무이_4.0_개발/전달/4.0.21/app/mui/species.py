"""Species names and the verified lookup values used in the quantity table."""
import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / 'data'
_LOOKUP = json.loads((DATA / 'species_lookup.json').read_text('utf-8'))
ROWS = {r[0]: dict(zip(_LOOKUP['columns'], r)) for r in _LOOKUP['rows']}
LOOKUP_SOURCE = _LOOKUP['source']

# Field documents often abbreviate species.  Map them to the table names.
ALIASES = {
    '리기다': '리기다소나무', '리기다송': '리기다소나무', '신갈': '신갈나무', '상수리': '상수리나무', '굴참': '굴참나무',
    '졸참': '졸참나무', '갈참': '갈참나무', '떡갈': '떡갈나무', '기활': '기타활엽수', '기타활엽': '기타활엽수', '활엽수': '기타활엽수',
    '곰솔': '곰솔', '해송': '해송', '잣': '잣나무', '편백나무': '편백', '삼나무': '삼나무', '낙엽송': '낙엽송', '일본잎갈나무': '낙엽송',
    '아까시': '아까시나무', '아카시아': '아까시나무', '자작': '자작나무', '백합': '백합나무', '튤립나무': '백합나무', '포플러': '포플러',
    '참나무류': '참나무', '참나무': '참나무', '기타참나무': '참나무', '밤나무': '밤나무', '신갇': '신갈나무', '신걀': '신갈나무', '신칼': '신갈나무', '수종신칼': '신갈나무', '소나무곰솔계': '중부지방소나무', '소나무곰솔': '중부지방소나무', '오리나무': '오리나무', '물푸레': '물푸레나무',
}
# 소나무재선충병 방제특별법의 소나무류 (해당 근거가 있을 때 주산물+부산물 합산)
PINE_WILT = {'강원지방소나무', '중부지방소나무', '해송', '곰솔', '잣나무', '섬잣나무'}


def canonical(name, address=''):
    """Return (table name, note) for a species written in a field document."""
    raw = (name or '').replace(' ', '')
    if not raw:
        return '', ''
    if raw in ROWS:
        return raw, ''
    if raw in ('소나무', '소나무류', '육송', '적송'):
        region = '강원지방소나무' if ('강원' in address or '경북' in address and any(k in address for k in ('봉화', '울진', '영양'))) else '중부지방소나무'
        return region, f'‘{name}’을(를) 소재지({address or "미확인"}) 기준 {region}으로 적용'
    alias = ALIASES.get(raw)
    if alias and alias in ROWS:
        return alias, f'‘{name}’을(를) {alias}로 적용'
    for key in ROWS:
        if key.startswith(raw) and len(raw) >= 2:
            return key, f'‘{name}’을(를) {key}로 적용'
    return '', f'‘{name}’은(는) 조회표 77종에 없어 수종을 확인해야 합니다'


def info(table_name):
    return ROWS.get(table_name)


def conifer(table_name):
    row = ROWS.get(table_name)
    return bool(row) and row['비중 구분'] in ('소', '편', '낙', '침')      # 소나무류·편백류·낙엽송류·기타 침엽수
