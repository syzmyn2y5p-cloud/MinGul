"""Parcel addresses: parse, compare exactly and retain explicit additional parcel counts."""
import re

PROVINCES = ('전남광주통합특별시', '전남광주', '서울특별시', '부산광역시', '대구광역시', '인천광역시', '광주광역시', '대전광역시', '울산광역시', '세종특별자치시',
             '경기도', '강원특별자치도', '강원도', '충청북도', '충청남도', '전북특별자치도', '전라북도', '전라남도', '경상북도', '경상남도',
             '제주특별자치도', '서울', '부산', '대구', '인천', '광주', '대전', '울산', '세종', '경기', '강원', '충북', '충남', '전북', '전남',
             '경북', '경남', '제주')

ADDR_RE = re.compile(
    r'(?:(?P<prov>' + '|'.join(sorted(PROVINCES, key=len, reverse=True)) + r')\s*)?'
    r'(?P<sigun>[가-힣]{1,6}(?:시|군))?\s*(?:(?P<gu>[가-힣]{1,6}구)\s*)?'
    r'(?:(?P<eup>[가-힣]{1,6}(?:읍|면))\s*)?(?P<ri>[가-힣0-9]{1,8}(?:리|동|가))?\s*'
    r'(?P<san>산)?\s*(?P<main>\d{1,5})(?:\s*-\s*(?P<sub>\d{1,5}))?(?P<jimok>\s*(?:임|전|답|대|잡))?(?![\d-])'
)


def compact(s):
    return re.sub(r'\s+', '', s or '')


class Parcel:
    def __init__(self, sigun, eup, ri, san, main, sub, gu=''):
        self.sigun, self.gu, self.eup, self.ri = sigun or '', gu or '', eup or '', ri or ''
        self.extra_lots = ()
        self.other_count = 0
        self.province = ''
        self.san, self.main, self.sub = bool(san), int(main), int(sub) if sub else 0

    @property
    def key(self):
        """Exact parcel identity. 산79, 산79-1 and 79 are different parcels."""
        return (self.ri or self.eup, self.san, self.main, self.sub)

    @property
    def lot(self):
        return ('산' if self.san else '') + str(self.main) + ('-%d' % self.sub if self.sub else '')

    def display(self):
        parts = [self.sigun, self.gu, self.eup, self.ri, ', '.join((self.lot, *self.extra_lots))]
        suffix = f' 외 {self.other_count}필지' if self.other_count else ''
        return ' '.join(p for p in parts if p) + suffix

    def __eq__(self, other):
        return isinstance(other, Parcel) and self.key == other.key

    def __hash__(self):
        return hash(self.key)

    def __repr__(self):
        return 'Parcel(%s)' % self.display()


_CAND_RE = re.compile(r'(?:리|동|가)\s*산?\s*\d')



_NEXT_LOT = re.compile(
    r'[ \t]*(?:번지)?[ \t]*[,·ㆍ、][ \t]*(?:산[ \t]*)?\d{1,5}(?:[ \t]*-[ \t]*\d{1,5})?'
    r'(?![\d-]|[ \t]*(?:㎡|㎥|본|톤|필지|ha|년|월|일|%))', re.I
)


def _additional_lots(text, pos, first):
    """리·동 뒤의 연속 지번만 결합. 단위가 붙은 수치와 세 자리 천 단위 금액은 제외."""
    extra = []
    while (match := _NEXT_LOT.match(text, pos)):
        if re.match(r'[ \t]*[,·ㆍ、][ \t]*(?:19|20)\d{2}[.\/-]\d{1,2}[.\/-]\d{1,2}(?!\d)', text[pos:pos+22]):
            break
        lot = re.sub(r'[\s,·ㆍ、]|번지', '', match.group())
        if lot.isdigit() and len(lot) == 3 and text[pos] == ',' and not match.group().startswith(', '):
            break
        if lot not in extra and lot != first:
            extra.append(lot)
        pos = match.end()
    return tuple(extra), pos


def find_all(text):
    """All parcel addresses in a text, in reading order (OCR spacing tolerated).

    주소는 ‘○○리(동·가) [산]번지’가 있어야 하므로, 그 자리 주변만 살핀다.
    (긴 엑셀 본문 전체에 주소 정규식을 돌리면 몇 분씩 걸려, 후보 자리 앞뒤 창만 읽는다.)
    """
    out = []
    t = re.sub(r'[　\xa0]', ' ', text or '')
    if not _CAND_RE.search(t):
        return out
    t = re.sub(r'\[([가-힣]+(?:시|군))\]', r'\1', t)
    # OCR often splits syllables: '세 심 리' -> '세심리'
    # 조사로 끝나는 단어가 ‘남면’ 등 온전한 면 이름에 합쳐지지 않도록 한다.
    t = re.sub(r'(?<![가-힣])([가-힣])\s+([가-힣](?:리|면|군|읍))\b', r'\1\2', t)
    done = -1
    for c in _CAND_RE.finditer(t):
        digit = c.end() - 1
        if digit <= done:
            continue
        # 창의 시작은 줄·문장 경계나 숫자 뒤로 맞춰, 전체를 읽을 때와 같은 자리에서 주소가 시작되게 한다
        lo = max(0, c.start() - 60)
        cut = max(t.rfind(ch, lo, c.start()) for ch in '\n\r\t,;:()[]|')
        if cut >= lo:
            lo = cut + 1
        hi = min(len(t), digit + 16)
        for m in ADDR_RE.finditer(t, lo, hi):
            if m.end() <= digit:
                continue
            if m.start() > digit:
                break
            done = m.end() - 1
            if not m.group('ri') or not (m.group('eup') or m.group('san') or m.group('sigun')):
                break
            item = Parcel(m.group('sigun'), m.group('eup'), m.group('ri'), m.group('san'), m.group('main'), m.group('sub'), m.group('gu'))
            item.province = m.group('prov') or ''
            item.extra_lots, end = _additional_lots(t, m.end(), item.lot)
            # Only the suffix directly following this lot belongs to the site.
            extra = re.match(r'(?:\s*번지)?\s*[(（]?\s*외\s*(?:(\d{1,4})\s*필\s*지|필\s*지\s*(\d{1,4})(?!\d))',
                             t[end:end+38])
            if extra:
                item.other_count = int(extra[1] or extra[2])
            out.append(item)
            break
    return out


class Area(Parcel):
    # 지번이 없는 도로공사·숲가꾸기 집합 현장. 산0 같은 가공 지번을 만들지 않는다.
    def __init__(self, name):
        super().__init__('', '', '', False, 0, 0)
        self.name = re.sub(r'\s+', ' ', name.replace('·', ',').replace('ㆍ', ',')).strip()

    @property
    def key(self):
        name = re.sub(r'^(서울|광주|인천|대전|부산|대구|울산)(광역시|특별시)', r'\1', compact(self.name))
        if re.search(r'(?:로|길|동|리)산?\d+(?:-\d+)?일원$', name):
            name = name[:-2]
        return ('일원 ' + name, False, 0, 0)

    @property
    def lot(self):
        return ''

    def display(self):
        return self.name


def area(text):
    t = re.sub(r'[\[\]【】_]', ' ', text or '')
    metro = r'(?:서울|광주|인천|대전|부산|대구|울산)(?:광역시|특별시)?'
    district = re.search(
        rf'(?:{metro}\s+[가-힣]{{1,6}}[구군]\s+(?:[가-힣0-9]+동\s+산?\d+(?:-\d+)?(?:번지)?\s*)?일원'
        r'|[가-힣]{1,6}[시군]\s+(?:[가-힣]{1,6}구\s+)?[가-힣0-9]+(?:로|길)\s+등\s*\d+\s*개\s*노선)', t)
    if district:
        return Area(district.group().replace('번지',''))
    road = re.search(
        rf'(?:{metro}\s+[가-힣]{{1,6}}[구군]|[가-힣]{{1,6}}[시군])\s+'
        r'(?:[가-힣]{1,6}[구읍면]\s+)?[가-힣0-9]+(?:로|길)\s+\d+(?:-\d+)?(?:번지)?(?:\s*일원)?'
        r'(?=$|\.(?:xlsx?|xlsm|pdf|hwpx?)$|[ \t]*[)）])', t.strip(), re.I)
    if road and '\n' not in t and len(t) < 250:
        return Area(road.group().replace('번지',''))
    match = re.search(
        r'((?:(?:서울|광주|인천|대전|부산|대구|울산)(?:광역시|특별시)?\s*)?[가-힣]{1,5}구\s+[가-힣]{1,8}동\s*외\s*\d+\s*동'
        r'|[가-힣]{1,6}[시군]\s+(?:[가-힣]{1,6}[읍면]\s+)?[가-힣0-9]+(?:로|길)\s+\d+(?:-\d+)?(?:번지)?\s*일원'
        r'|[가-힣]{1,6}[시군]\s+[가-힣]{1,6}[읍면동](?:\s*[,·ㆍ]\s*[가-힣]{1,6}[읍면동])*\s*일원)', t)
    return Area(match.group().replace('번지', '')) if match else None


def parse(text):
    district = area(str(text or ''))
    found = find_all(text)
    return district or (found[0] if found else None)


def lot_mentions(text, ri):
    """Lots like '산79', '산79-1', '산121' listed after a village name (e.g. '(세심 산79, 산79-1, 산121)')."""
    t = text or ''
    out = []
    for m in re.finditer(r'(산)?\s*(\d{1,5})(?:\s*-\s*(\d{1,5}))?', t):
        out.append(((ri or ''), bool(m.group(1)), int(m.group(2)), int(m.group(3) or 0)))
    return out


def same(a, b):
    if a is None or b is None:
        return False
    if a.province and b.province and full_address(a.province) != full_address(b.province):
        return False
    if a.key != b.key:
        if a.ri != b.ri or not a.ri or (a.lot not in b.extra_lots and b.lot not in a.extra_lots):
            return False
    if a.extra_lots and b.extra_lots and {a.lot, *a.extra_lots} != {b.lot, *b.extra_lots}:
        return False
    for attr in ('sigun', 'gu', 'eup'):
        x, y = getattr(a, attr, ''), getattr(b, attr, '')
        if x and y and x != y:
            return False
    return True


def display(text_or_parcel):
    p = text_or_parcel if isinstance(text_or_parcel, Parcel) else parse(text_or_parcel)
    return p.display() if p else (text_or_parcel or '')


def filename_parcels(name):
    name = re.sub(r'[\[\]【】_]', ' ', name)
    district = area(name)
    return ([district] if district else []) + find_all(name)


_SHORT = {'전북특별자치도': '전북', '전라북도': '전북', '전라남도': '전남', '경상북도': '경북', '경상남도': '경남', '충청북도': '충북',
          '충청남도': '충남', '강원특별자치도': '강원', '강원도': '강원', '경기도': '경기', '제주특별자치도': '제주'}


def short_province(text):
    """Same address written with the long or short province name compares equal."""
    t = str(text or '')
    for k, v in _SHORT.items():
        if t.startswith(k):
            return v + t[len(k):]
    return t


_FULL = {short: long for long, short in _SHORT.items()}
_FULL.update({'전북': '전북특별자치도', '강원': '강원특별자치도'})
_FULL.update({name[:2]: name for name in PROVINCES if name.endswith(('광역시','특별시','특별자치시')) and not name.startswith('전남광주')})


def full_address(text, province=''):
    """실주소의 시·도만 풀어 쓰고 나머지 주소·동호수·지번은 유지한다."""
    from . import regions
    address = str(text or '').strip()
    if not address:
        return address
    first, sep, rest = address.partition(' ')
    if first in _FULL or first in _SHORT:
        return _FULL.get(_SHORT.get(first, first), first) + sep + rest
    if first in PROVINCES:
        return address
    if first in regions.SIGUN:
        inferred = province or regions.province_of(first)
        if inferred:
            return _FULL.get(_SHORT.get(inferred, inferred), inferred) + ' ' + address
    return address


def with_evidence(value, *evidence):
    """동일 대표 지번에 명시된 주소 요소만 보충한다. 개별 필지 수로 추측하지 않는다."""
    from copy import copy
    def as_parcel(raw):
        if isinstance(raw, Parcel):
            return raw
        return parse(str(raw)) if raw else None
    result = copy(as_parcel(value))
    if not result or isinstance(result, Area):
        return result
    for source in evidence:
        item = as_parcel(source)
        if not item or item.key != result.key or not same(result, item):
            continue
        if result.province and item.province and full_address(result.province) != full_address(item.province):
            continue
        for attr in ('province', 'sigun', 'gu', 'eup'):
            if not getattr(result, attr):
                setattr(result, attr, getattr(item, attr))
        if not result.other_count and result.extra_lots == item.extra_lots:
            result.other_count = item.other_count
    return result


def site_address(value, style='province', *evidence):
    """신청서·증명서·파일명에서 동일한 전체 소재지 표기를 사용한다."""
    item = with_evidence(value, *evidence)
    if not item:
        return str(value or '').strip()
    if isinstance(item, Area):
        return item.display()
    address = full_address(' '.join(filter(None, (item.province, item.display()))))
    return address if style == 'full' else short_province(address)
