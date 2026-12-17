"""수집·증명 사본에서 당사자별 도장 원본을 확인하고 증빙을 남긴다."""
from pathlib import Path
import hashlib
import io
import os
import re
import unicodedata
from lxml import etree
from PIL import Image

from . import companies, library, seal_size345
from .ledger import Source
from .xlsxbook import Q


def _compact(raw):
    text = unicodedata.normalize('NFKC', str(raw or ''))
    return re.sub(r'\s+', '', text).casefold()


def _name(raw):
    # '전주원목'의 '주'처럼 상호에 포함된 글자는 제거하지 않는다.
    company = r'(?:주식회사|유한회사|유한책임회사|\([주유]\))'
    return re.sub(r'^'+company+'|'+company+r'$', '', _compact(raw))


def _roots():
    """색인이 없거나 갱신 전이어도 지정한 도장 폴더만 다시 읽는다."""
    home = Path.home()
    dirs = [home/'OneDrive'/'Desktop', home/'Desktop', home/'OneDrive'/'바탕 화면']
    candidates = [d/'16.원재료 업체 도장' for d in dirs]
    extra = os.environ.get('MUI_LIBRARY', '').split(os.pathsep)
    try:
        extra += list(library.load_settings().get('자료폴더') or [])
    except (AttributeError, OSError, ValueError, TypeError):
        pass
    for raw in extra:
        if isinstance(raw, str) and raw and Path(raw).is_absolute():
            p = Path(raw)
            if re.fullmatch(r'(?:16[._-]?)?원재료업체도장|업체도장', _compact(p.name)):
                candidates.append(p)
    for d in dict.fromkeys(candidates):
        try:
            if d.is_dir() and d.resolve() == d.absolute():
                yield d
        except (OSError, RuntimeError):
            continue


def _paths():
    # 다른 업체 폴더를 따라가지 않는다. 이름별 하위 폴더는 포함한다.
    for root in _roots():
        for here, folders, files in os.walk(root, followlinks=False):
            here = Path(here)
            try:
                folders[:] = [n for n in sorted(folders)
                              if not n.startswith('.') and (here/n).absolute() == (here/n).resolve()]
                for filename in sorted(files):
                    file = here/filename
                    if (not filename.startswith(('~', '.')) and file.suffix.lower() in ('.jpg','.jpeg','.png')
                            and file.resolve() == file.absolute() and file.is_file()):
                        yield file
            except (OSError, RuntimeError):
                continue


def _rank(stem, owner, rep, person):
    # 정확한 회사명이나 성명 우선. 업체명 일부만 같거나 대표자만 같은 다른 회사는 제외한다.
    text = re.sub(r'^\d+[.)_-]\s*', '', unicodedata.normalize('NFKC', stem).strip())
    text = re.sub(r'\s*(?:업체도장|법인인감|직인|도장|인영|인감)\s*$', '', text).strip(' _-')
    if not text or not owner:
        return 0
    if (_compact(text) if person else _name(text)) == owner:
        return 3
    match = re.fullmatch(r'(.+?)\s*\(([^()]+)\)', text) or re.fullmatch(r'(.+?)\s+([가-힣]{2,5})', text)
    if not match:
        return 0
    first, second = match.groups()
    if person:
        def firm(text):
            name = _name(text)
            return (name in {_name(k) for k in companies.COMPANIES} or
                    bool(re.search(r'.+(?:산림|임업|원목|산업|우드|목재|협동조합|개발|환경)$', name)))
        if (_compact(first) == owner and firm(second)) or (_compact(second) == owner and firm(first)):
            return 1
    elif rep and ((_name(first), _compact(second)) == (owner, rep)
                  or (_name(second), _compact(first)) == (owner, rep)):
        return 2
    return 0


def _image(raw):
    with Image.open(io.BytesIO(raw)) as image:
        if image.format not in ('JPEG','PNG') or not 16 <= min(image.size) or max(image.size) > 4096:
            raise ValueError('도장 이미지 형식 또는 크기 확인 필요')
        image.load()
        if 'A' in image.getbands() and not image.getchannel('A').getbbox():
            raise ValueError('도장 그림이 모두 투명합니다.')
        return ('jpeg' if image.format == 'JPEG' else 'png'), image.size


def _find(owner, rep='', *, person=False):
    name = _compact(owner) if person else _name(owner)
    if not name or name in ('-', '없음', '미확인', '해당없음') or name.startswith('#'):
        return None, '당사자 이름 확인 필요'
    ranked = [(rank, p) for p in _paths()
              if (rank := _rank(p.stem, name, _compact(rep), person))]
    if not ranked:
        return None, '업체 도장 폴더에 일치하는 파일 없음'
    best = max(n for n, _ in ranked)
    by_hash = {}
    for rank, path in ranked:
        if rank != best:
            continue
        try:
            with path.open('rb') as file:
                data = file.read(8*1024*1024+1)
            if len(data) > 8*1024*1024:
                raise ValueError('8MB 초과')
            ext, size = _image(data)
        except (OSError, ValueError, Image.DecompressionBombError, SyntaxError):
            return None, '도장 이미지 읽기 실패'
        digest = hashlib.sha256(data).hexdigest()
        by_hash[digest] = (data, dict(source=path.name, sheet='업체 도장 폴더', anchor='원본',
                                       ext=ext, size=size, sha256=digest))
    if len(by_hash) != 1:
        return None, '같은 명의의 서로 다른 도장 여러 개 · 사용할 파일 확인 필요'
    return next(iter(by_hash.values())), ''


def _source(info):
    return Source(info['source'], f"{info['sheet']} · {info['anchor']}", sha256=info['sha256'])


def _apply(book, sheet, pic, data, info):
    if pic['media'] and book.has_part(pic['media']) and book.raw(pic['media']) == data:
        # 완전히 투명한 자리 표시 그림도 같은 파일일 수 있다. 이때는 set_picture로 투명 처리를 해제한다.
        part = book.drawing_of(sheet)
        if b'alphaModFix' not in book.raw(part):
            return
    size = info.get('size')
    if size and pic.get('ext') and min(pic['ext']) > 0:
        book.set_picture(sheet, pic['index'], data, info['ext'], size=pic['ext'], fit=size)
    else:
        book.set_picture(sheet, pic['index'], data, info.get('ext', 'png'))


def _fit(size, width, height):
    w, h = size
    scale = min(width/w, height/h)
    return int(w*scale), int(h*scale)


def collect_company(self, book):
    L = self.L
    ak = self.applicant
    company = companies.label(ak)
    hit, reason = _find(company, companies.value(ak,'contract','collectorRep'))
    for sheet, role, label in [('허가신청서', 'applicant', '신청인 직인'), ('위임장 ', 'delegate', '수임인 직인')]:
        key = 'seal.' + role
        low, high = (35, 40) if role == 'applicant' else (41, 45)
        slot = next((p for p in book.pictures(sheet)
                     if p['media'] and p['row'] and low <= p['row'] <= high), None)
        uploaded = self._uploaded_seal(role) if not hit else None
        data, info = hit or uploaded or companies.seal(ak, role)
        if not slot:
            L.missing(key, label, f'{sheet} 직인 위치를 확인할 수 없습니다.')
            continue
        if data is None:
            book.remove_picture(sheet, slot['index'])
            L.missing(key, label, f'{company} · {reason}')
        else:
            _apply(book, sheet, slot, data, info)
            seal_size345.arrange(book,sheet,book.pictures(sheet)[slot['index']])
            L.put(key, f'{company} 직인', label, _source(info), status='확인' if uploaded or hit else '회사원장')
            if not hit:
                L.note(f'{label} · {reason}. 동일 명의의 ' + ('첨부 원본' if uploaded else '회사 원장') + '을 사용했습니다.', '도장')
        L.target(key, f'{sheet}!{slot["at"]}')



def collect_people(self, book):
    """조사서 작성자 도장(작성자 원장)과 위임인 도장(밍굴컴 업체 도장 폴더에 이미 있는 것만). 새로 만들지 않는다."""
    from .collect import AUTHORS
    L = self.L
    au = AUTHORS['authors'].get(self.author_key or '')
    uploaded = self._uploaded_seal('author')
    target = self.sref('U32')
    slot = next((p for p in book.pictures('미이용예정수량조사서')
                 if p['media'] and p['at'] == target), None)
    if uploaded and slot:
        data, info = uploaded
        book.set_picture('미이용예정수량조사서', slot['index'], data, info['ext'])
        L.put('seal.author', '작성본 인영', '조사서 작성자 도장',
              Source(info['source'], f"{info['sheet']}!{info['anchor']} · 인영 SHA-256 {info['sha256'][:12]}"))
        L.target('seal.author', '미이용예정수량조사서!' + target)
    elif au and au.get('seal'):
        sl = au['seal']
        path = Path(__file__).resolve().parent.parent / 'data' / 'authors' / sl['image']
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == sl['sha256']:
            # 소반·수종 추가로 인한 행 이동은 insert_rows가 그림 자리에도 반영한다.
            # 투명 자리 위에 도장을 하나 더 추가하면 중복되고 추가 수종만큼 위치가 밀린다.
            if slot:
                book.set_picture(sl['sheet'], slot['index'], path.read_bytes(), 'png')
            else:
                book.add_picture(sl['sheet'], path.read_bytes(), 'png', sl['col'], self.srow(sl['row'] + 1) - 1,
                                 sl['cx'], sl['cy'], col_off=sl['colOff'], row_off=sl['rowOff'], name='작성자 도장')
            L.put('seal.author', f'{self.author_key} 도장', '조사서 작성자 도장', Source('작성자 원장', sl['source']), status='회사원장')
            L.target('seal.author', '미이용예정수량조사서!' + self.sref('U32'))
    name = L.get('delegatorName')
    sheet, key, label = '위임장 ', 'seal.delegator', '위임자 도장'
    slot = next((p for p in book.pictures(sheet) if p['media'] and p['at'] == 'AA39'), None)
    if not name:
        if slot:
            book.remove_picture(sheet, slot['index'])
        L.missing(key, label, '위임인 이름이 없어 도장을 넣지 않았습니다.')
        return
    company = (_name(name) != _compact(name) or _name(name) in {_name(k) for k in companies.COMPANIES})
    hit, reason = _find(name, person=not company)
    uploaded = None if hit else self._uploaded_seal('delegator')
    if hit or uploaded:
        data, info = hit or uploaded
        if slot:
            _apply(book, sheet, slot, data, info)
            if company:
                seal_size345.arrange(book,sheet,book.pictures(sheet)[slot['index']])
        else:
            ext, size = _image(data)
            cx, cy = _fit(size, 819150, 819150)
            book.add_picture(sheet, data, ext, 26, 38, cx, cy, col_off=179294, row_off=156882, name=label)
            if company:
                seal_size345.arrange(book, sheet, book.pictures(sheet)[-1])
        L.put(key, f'{name} 도장', label, _source(info), status='확인' if hit else '기존작성본')
        if not hit:
            L.note(f'{label} · {reason}. 같은 명의의 첨부 원본을 사용했습니다.', '도장')
    else:
        if slot:
            book.remove_picture(sheet, slot['index'])
        L.missing(key, label, f'{name} · {reason}. 위임인 이름과 동일한 도장 파일을 확인하세요.')
    L.target(key, sheet+'!AA39')


def _insert_contract(book, sheet, r, data, info):
    # J:L 직인 병합칸 안에서 원본 비율을 유지한다. 그림이 없는 양식에도 같은 위치를 쓴다.
    s = book[sheet]
    width = sum(s.col_emu(i) for i in range(10, 13))
    height = sum(s.row_emu(i) for i in range(r, r+4))
    cx, cy = _fit(info['size'], min(990000, int(width*.92)), min(920000, int(height*.92)))
    if not cx or not cy:
        raise ValueError('공급계약서 직인 병합칸 크기를 확인하세요.')
    x, y = (width-cx)//2, (height-cy)//2
    col, row = 10, r
    while col < 12 and x >= s.col_emu(col):
        x -= s.col_emu(col)
        col += 1
    while row < r+3 and y >= s.row_emu(row):
        y -= s.row_emu(row)
        row += 1
    book.add_picture(sheet, data, info['ext'], col-1, row-1, cx, cy, col_off=x, row_off=y,
                     name=f'공급계약서 직인 J{r}')


def _registered_stamp(book, pic, key):
    """직인 파일명만으로 기존 그림의 소유자를 확정하지 않는다."""
    data = book.raw(pic['media']) if pic.get('media') and book.has_part(pic['media']) else None
    if not data or not key:
        return False
    known = (companies.get(key) or {}).get('seals') or {}
    digest = hashlib.sha256(data).hexdigest()
    return any(known.get(role, {}).get('sha256') == digest for role in ('cert', 'applicant'))


def _possible_stamp(pic):
    return bool(pic.get('media') and (
        re.search(r'직인|도장|인감|seal|stamp', pic.get('name') or '', re.I)
        or ((pic.get('ext') is None or max(pic['ext']) <= 1600000)
            and not re.search(r'로고|logo|QR', pic.get('name') or '', re.I))))


def _contract(self, book, sheet):
    L = self.L
    s = book[sheet]
    def literal(ref):
        value, formula = s.read(ref)
        return '' if formula else str(value or '').strip()
    def valid(text):
        return _name(text) not in ('', '-', '없음', '미확인', '해당없음', '0') and not _name(text).startswith('#')
    roles = [
        (35, 'collector', '수집자', L.get('collector') or literal('F35')),
        (39, 'supplier', '공급처', literal('F39') or companies.value(companies.FOREST,'cert','supplyContractCompany')),
        (43, 'distributor', '유통자', L.get('certDistributor') or literal('F43') or literal('P2')),
    ]
    # 직인 칸이 각각 있는 지정 양식. 임의 등록한 다른 구조의 양식에 이 좌표를 강제하지 않는다.
    if not all((r,10,r+3,12) in s.merged and _compact(s.read('B'+str(r))[0]) == title
               and _compact(s.read('J'+str(r))[0]) in ('','직인','인','(인)','도장','날인')
               for r, _, title, _ in roles[:2]):
        # 임의 양식은 서명란 위치를 확신할 수 없으므로 직인 후보만 사본에서 비운다.
        for pic in reversed(book.pictures(sheet)):
            if _possible_stamp(pic):
                book.remove_picture(sheet, pic['index'])
        L.missing('seal.contract.parties', '공급계약서 직인', '계약 당사자와 직인 위치를 확인하세요.')
        L.note('표준 계약 당사자 칸과 달라 명의를 대조할 수 없는 직인 후보를 비웠습니다.', '도장')
        return
    # 발급신청서와 다른 계약 당사자가 있을 수 있다. 사본에 상호를 채우기 전의 명의로 확인한다.
    raw = etree.fromstring(book.zip.read(s.part), etree.XMLParser(resolve_entities=False))
    def original(ref):
        field = raw.find(f".//{Q('c')}[@r='{ref}']")
        return book.cell_value(field) if field is not None else None
    for r, role, title, owner in roles:
        key = 'seal.contract.' + role
        label = '공급계약서 '+title+' 직인'
        slots = [p for p in book.pictures(sheet) if p['media'] and p['row'] and 10 <= p['col'] <= 12
                 and r-1 <= p['row'] <= r+2 and (p['ext'] is None or max(p['ext']) <= 1600000)]
        no_sign = role == 'collector' and getattr(self,'_no_collector_seal',False)
        if not valid(owner) or no_sign:
            for pic in reversed(slots):
                book.remove_picture(sheet, pic['index'])
            if role != 'distributor':
                L.missing(key, label, title+' 명의가 불명확하여 직인을 비웠습니다.')
                L.target(key, f'{sheet}!J{r}')
            continue
        if len(slots) > 1 or (r,10,r+3,12) not in s.merged or _compact(s.read('B'+str(r))[0]) != title:
            for pic in reversed(slots):
                book.remove_picture(sheet, pic['index'])
            L.missing(key, label, title+' 직인 자리가 명확하지 않습니다. 계약서 원본을 확인하세요.')
            continue
        shown = literal(f'F{r}')
        if shown and _name(shown) != _name(owner):
            L.missing(key, label, title+' 명의가 다릅니다. 계약서의 상호를 확인하세요.')
            for pic in slots:
                book.remove_picture(sheet,pic['index'])
            continue
        vendor = getattr(self, role+'_key', None)
        rep = literal(f'F{r+3}')
        if not rep and _name(owner) == _name(vendor):
            rep = companies.value(vendor,'contract','collectorRep') or ''
        hit, reason = _find(owner, rep)
        if hit:
            data, info = hit
            if slots:
                _apply(book, sheet, slots[0], data, info)
            else:
                _insert_contract(book, sheet, r, data, info)
            L.put(key, owner, label, _source(info))
        else:
            # 도장 파일이 없으면 동일 업체 양식인 경우에만 유지한다. 예전 수집자 인영을 다른 이름으로 옮기지 않는다.
            previous = original(f'F{r}')
            # 선택 셀 P1·P2는 덮어쓰기 전의 예시값일 수 있어 직인의 근거로 쓰지 않는다.
            registered = companies.FOREST if role == 'supplier' else vendor
            confirmed = (valid(previous) and _name(owner) == _name(previous)
                         and (bool(getattr(self, 'verified_vendor', ''))
                              or bool(slots and _registered_stamp(book, slots[0], registered))))
            if slots and confirmed:
                L.put(key, owner, label, Source(self.source.name, f'{sheet}!J{r}',sha256=self.template_sha),
                      status='서식근거')
                L.note(f'{label} · {reason}. 같은 명의의 양식에 있는 그림을 유지했습니다.', '도장')
            else:
                for pic in slots:
                    book.remove_picture(sheet,pic['index'])
                L.missing(key, label, f'{owner} · {reason}. 상호와 일치하는 도장 파일을 확인하세요.')
        if L.get(key):
            pictures = book.pictures(sheet)
            placed = pictures[slots[0]['index']] if slots else pictures[-1]
            if not seal_size345.arrange(book,sheet,placed,r):
                L.note(f'{label} · 직인 영역이 좁아 원본 크기를 확인하세요.', '도장')
        L.target(key, f'{sheet}!J{r}')


def cert(self, book):
    sheet = '2.공급계약서'
    if book.has_sheet(sheet):
        _contract(self, book, sheet)

    for sheet, key, label in (
        ('1.발급신청서', 'seal.applicant', '신청인 직인'),
        ('2.공급계약서', 'seal.contract', '공급계약서 직인'),
        ('6.계측증명서', 'seal.weigh', '계측증명서 직인'),
    ):
        if not book.has_sheet(sheet):
            continue
        pictures = [p for p in book.pictures(sheet) if p['media']]
        if key in ('seal.applicant', 'seal.weigh'):
            owner = self.applicant if key == 'seal.applicant' else companies.FOREST
            # 원본 양식 교체 시 타사 인영이 사본에 남지 않도록 등록된 인영만 유지한다.
            discarded = [p for p in pictures if _possible_stamp(p) and not _registered_stamp(book, p, owner)]
            for pic in reversed(discarded):
                book.remove_picture(sheet, pic['index'])
            if discarded:
                self.L.note(f'{label} · 명의 대조가 안 된 그림 {len(discarded)}개를 사본에서 비웠습니다.', '도장')
            pictures = [p for p in book.pictures(sheet) if _registered_stamp(book, p, owner)]
        if not pictures:
            if key != 'seal.contract' or not any(k.startswith('seal.contract.') for k in self.L.facts):
                self.L.missing(key, label, '선택한 양식에 직인 그림이 없습니다.')
            continue
        for p in pictures:
            if not book.has_part(p['media']):
                raise ValueError(f'{sheet}에서 양식 그림 원본을 읽을 수 없습니다. 등록 파일을 확인하세요.')
            if key in ('seal.applicant','seal.weigh'):
                seal_size345.arrange(book,sheet,p)
                p=book.pictures(sheet)[p['index']]
            address = f'{sheet}!{p["at"] or p["name"]}'
            if key == 'seal.contract':
                self.L.put(key, f'직인 그림 {len(pictures)}개', label, Source(sheet,address),status='서식근거')
            else:
                self.L.put(key, f'양식 그림 {len(pictures)}개 유지', label,
                           Source(self.source.name, address, sha256=self.template_sha), status='서식근거')
            self.L.target(key, address)
        self.media_counts['seals'] += len(pictures)
