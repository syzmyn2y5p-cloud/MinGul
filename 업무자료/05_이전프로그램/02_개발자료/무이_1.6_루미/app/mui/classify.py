"""Sort uploaded files into the evidence groups shown to the user."""
import re
from pathlib import Path

GROUPS = {
    'baseline': '기존 작성자료',
    'permit': '허가·승인 공문',
    'design': '재적·소반·조사서',
    'weigh': '계근',
    'contract': '계약·위임',
    'tax': '세금계산서',
    'photo': '현장사진',
    'other': '기타자료',
}

NAME_RULES = [
    ('permit', r'허가위임장|신고\s*수리증|공문|벌채\s*허가증|인가서'),
    ('design', r'재적조서|기초자료|야장|벌채예정수량|표준지|산림조사|수목조사'),
    ('weigh', r'계근|계량|계측'),
    ('tax', r'세금계산서|계산서'),
    ('photo', r'사진|사진대지|현장사진|반출\s*전|반출\s*후'),
    ('contract', r'공급계약|계약서|위임장'),
    ('baseline', r'수집신고|수집허가\s*신청|수집신청|발급신청서|증명\s*발급|증명신청'),
    ('permit', r'공문|신고수리|허가증|승인|벌채허가|벌채신고|매각'),
    ('design', r'기초자료|설계|조사서|수량조사|실측|사업계획|소반|재적|매목|임목|수량표'),
    ('other', r'등록증|사업자등록|원목생산업|제재업'),
]

SUBTYPES = [
    ('register_log', r'원목생산업'),
    ('register_saw', r'제재업'),
    ('collect_permit', r'수집허가증|수집\s*승인'),
    ('felling_permit', r'신고수리|벌채허가|벌채신고|산림사업'),
]

IMAGE = {'.jpg', '.jpeg', '.png', '.bmp', '.tif', '.tiff', '.gif', '.webp'}
SHEETS = {'.xls', '.xlsx', '.xlsm'}


def for_collection(doc):
    if doc.requested in GROUPS:
        return doc.requested
    group, _ = classify(doc.name, doc.search_text())
    if doc.sheets:
        sheets = {re.sub(r'\s+', '', s) for s in doc.sheets}
        if '허가신청서' in sheets or '수집허가신청서' in sheets:
            return 'baseline'
        if any(re.search(r'재적|매목|수량표|야장|표준지|산림조사|수목조사|소반|신고조서', s) for s in sheets):
            return 'design'
        if group not in ('weigh','tax','contract') and not doc.subtype.startswith('register'):
            return 'design'
    if group in ('tax','weigh','contract') or doc.subtype.startswith('register'):
        return group
    if re.search(r'등록증|사진대지|사업자등록|원목생산업|반출[전후]|현장사진', doc.name):
        return group
    body = re.sub(r'\s+', '', doc.search_text()[:30000])
    if group in ('other','photo','baseline') and not doc.sheets:
        if re.search(r'신고수리증|시행.{0,16}과-|벌채허가증|수허가자|인가서|신고를수리|벌채신고수리', body):
            return 'permit'
        if re.search(r'조사야장|재적조서|표준지|경급|단재적|수목조사|입목조사|흉고직경|소반별',body):
            return 'design'
    if group == 'other' and doc.suffix in ('.pdf','.hwp','.hwpx'):
        return 'design'
    return group


def classify(name, text='', requested='auto'):
    """Return (group, subtype)."""
    base = Path(name).name
    sub = next((s for s, pat in SUBTYPES if re.search(pat, base)), '')
    if requested in GROUPS and requested != 'auto':
        return requested, sub
    suffix = Path(base).suffix.lower()
    for group, pat in NAME_RULES:
        if re.search(pat, base):
            if group == 'permit' and re.search(r'수집허가\s*신청|발급신청', base):
                continue
            return group, sub
    t = re.sub(r'\s+', '', text or '')[:6000]
    if t:
        if re.search(r'계량일자|실중량|1차중량|순중량', t):
            return 'weigh', sub
        if re.search(r'미이용산림바이오매스수집(허가|변경허가)?신청서|증명서발급신청서', t) and suffix in SHEETS:
            return 'baseline', sub
        if re.search(r'공급계약서', t):
            return 'contract', sub
        if re.search(r'신고수리증|수집허가증|허가증', t):
            return 'permit', sub or ('collect_permit' if '수집허가증' in t else 'felling_permit')
        if re.search(r'벌채예정수량조사서|사업계획서|매목조사야장', t):
            return 'design', sub
        if re.search(r'목재생산업등록증|원목생산업|제재업', t):
            return 'other', sub or ('register_log' if '원목생산업' in t else 'register_saw')
        if re.search(r'세금계산서', t):
            return 'tax', sub
    if suffix in IMAGE:
        return 'photo', sub
    return 'other', sub
