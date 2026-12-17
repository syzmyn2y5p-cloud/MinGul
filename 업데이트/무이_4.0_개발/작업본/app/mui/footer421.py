"""4.0.21: 스캔·사진 공문의 아랫단(시행 줄)만 크게 다시 읽어 시행번호·시행일을 얻는다.

쪽 크기가 제각각(휴대폰 사진은 3,000pt가 넘음)이라 해상도가 아니라 그림 폭을 맞춰 읽는다.
서로 다른 폭에서 두 번 이상 같은 번호가 나올 때만 쓴다.
"""
import collections
import re

from . import readers

_WIDTHS = (1400, 2000, 2600)
_BANDS = ((.5, .8), (.72, 1.0))


def _image(doc, i, width):
    import pypdfium2
    from PIL import Image
    if doc.suffix == '.pdf':
        with pypdfium2.PdfDocument(str(doc.path)) as pdf:
            page = pdf[i]
            return page.render(scale=width / max(1.0, min(page.get_size()))).to_pil().convert('L')
    img = Image.open(doc.path).convert('L')
    k = width / min(img.size)
    return img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))))


def lines(doc, i):
    """[(폭, 줄)]"""
    key = '_footer421'
    memo = doc.__dict__.setdefault(key, {})
    if i in memo:
        return memo[i]
    out, crops, tags = [], [], []
    try:
        for w in _WIDTHS:
            img = _image(doc, i, w)
            turn = getattr(doc, 'turned', {}).get(i)
            if turn:
                img = img.rotate(turn, expand=True)
            for a, b in _BANDS:
                crops.append(img.crop((0, int(img.height * a), img.width, int(img.height * b))))
                tags.append(w)
        for w, t in zip(tags, readers.ocr_images(crops) or []):
            out += [(w, x) for x in str(t or '').splitlines() if x.strip()]
    except Exception:  # noqa: BLE001
        out = []
    memo[i] = out
    return out


def dispatch(doc, dept, limit=4):
    """(번호, 날짜, 쪽, 일치한 횟수) 또는 None. dept=부서 이름을 바로잡는 함수."""
    if doc.suffix not in ('.pdf', '.jpg', '.jpeg', '.png') or not readers.ocr_available():
        return None
    for i in range(min(len(doc.pages), limit)):
        votes, days = collections.defaultdict(set), collections.Counter()
        for w, raw in lines(doc, i):
            t = re.sub(r'\s+', '', raw)
            if len(t) > 70:
                continue
            m = re.search(r'([가-힣]{4,6}|산림과)[-—–~=*_]{1,2}(\d{3,6})(?!\d)', t)
            if m and re.search(r'시행|^.{0,3}' + re.escape(m[1]), t):
                name = re.sub(r'^(?:시행|행)', '', m[1])
                name = dept(name) or dept(re.sub(r'[괴피파꽈]$', '과', name))
                if name:
                    votes[f'{name}-{m[2]}'].add(w)
            d = re.search(r'\((20\d\d)[.,년](\d{1,2})[.,월](\d{1,2})[.,일)]', t) or re.search(r'시행.*?(20\d\d)[.,](\d{1,2})[.,](\d{1,2})', t)
            if d and 1 <= int(d[2]) <= 12 and 1 <= int(d[3]) <= 31:
                days['%s-%02d-%02d' % (d[1], int(d[2]), int(d[3]))] += 1
        good = [(len(v), k) for k, v in votes.items() if len(v) >= 2]
        if len(good) == 1 or good and sorted(good)[-1][0] > sorted(good)[-2][0]:
            n, no = max(good)
            day = days.most_common(1)
            return no, (day[0][0] if day and day[0][1] >= 2 else None), i + 1, n
    return None
