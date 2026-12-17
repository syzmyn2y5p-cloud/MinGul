"""Parcel addresses: parse, compare exactly and print without the province."""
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
        self.san, self.main, self.sub = bool(san), int(main), int(sub) if sub else 0

    @property
    def key(self):
        """Exact parcel identity. 산79, 산79-1 and 79 are different parcels."""
        return (self.ri or self.eup, self.san, self.main, self.sub)

    @property
    def lot(self):
        return ('산' if self.san else '') + str(self.main) + ('-%d' % self.sub if self.sub else '')

    def display(self):
        parts = [self.sigun, self.gu, self.eup, self.ri, self.lot]
        return ' '.join(p for p in parts if p)

    def __eq__(self, other):
        return isinstance(other, Parcel) and self.key == other.key

    def __hash__(self):
        return hash(self.key)

    def __repr__(self):
        return 'Parcel(%s)' % self.display()


_CAND_RE = re.compile(r'(?:리|동|가)\s*산?\s*\d')
_PREP_RE = re.compile(r'(?<=[가-힣]) (?=[가-힣](?:리|면|군|읍)\b)')


def find_all(text):
    """All parcel addresses in a text, in reading order (OCR spacing tolerated).

    주소는 ‘○○리(동·가) [산]번지’가 있어야 하므로, 그 자리 주변만 살핀다.
    (긴 엑셀 본문 전체에 주소 정규식을 돌리면 몇 분씩 걸려, 후보 자리 앞뒤 창만 읽는다.)
    """
    out = []
    t = re.sub(r'[　\xa0]', ' ', text or '')
    if not _CAND_RE.search(t):
        return out
    # OCR often splits syllables: '세 심 리' -> '세심리'
    t = _PREP_RE.sub('', t)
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
            out.append(Parcel(m.group('sigun'), m.group('eup'), m.group('ri'), m.group('san'), m.group('main'), m.group('sub'), m.group('gu')))
            break
    return out


class Area(Parcel):
    # 지번이 없는 도로공사·숲가꾸기 집합 현장. 산0 같은 가공 지번을 만들지 않는다.
    def __init__(self, name):
        super().__init__('', '', '', False, 0, 0)
        self.name = re.sub(r'\s+', ' ', name.replace('·', ',').replace('ㆍ', ',')).strip()

    @property
    def key(self):
        return ('일원 ' + compact(self.name), False, 0, 0)

    @property
    def lot(self):
        return ''

    def display(self):
        return self.name


def area(text):
    match = re.search(r'((?:[가-힣]{2,7}(?:광역시|특별시)\s*)?[가-힣]{1,5}구\s+[가-힣]{1,8}동\s*외\s*\d+\s*동'
                      r'|[가-힣]{1,6}[시군]\s+[가-힣]{1,6}[읍면](?:\s*[,·ㆍ]\s*[가-힣]{1,6}[읍면])*\s*일원)', text)
    return Area(match.group()) if match else None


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
    if a is None or b is None or a.key != b.key:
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
