"""원시값은 그대로 두고 업무 보고서의 표시만 통일한다."""
from decimal import Decimal, ROUND_HALF_UP
import re

_UNIT = re.compile(r'(?:\(\s*(?:t|톤|kg|㎏|㎥|m³|m3|ha|㎡|m²|%)\s*\)|원본 입고수량|벌채면적|수집재적)', re.I)


def digits_for(label, value):
    """수량·면적은 두 자리, 원화 총액과 건수는 정수, 소수 단가는 두 자리."""
    if _UNIT.search(label):
        return 2
    if ('단가' in label or '원/' in label) and value != int(value):
        return 2
    return 0


def amount(value, places=2):
    """소수의 이진 오차를 피하고 엑셀과 같은 반올림 규칙으로 표시한다."""
    shown = Decimal(str(value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    return f'{shown or 0:,.{places}f}'

