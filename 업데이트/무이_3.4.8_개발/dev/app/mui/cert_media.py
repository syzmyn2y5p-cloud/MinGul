"""14번 증명서 양식에 이번 차수의 사진과 계산서를 배치한다."""
from collections import Counter
from copy import deepcopy
import re
from lxml import etree
from PIL import Image, ImageOps, ImageChops

from . import readers, cert_layout, parcel
from .ledger import Source
from .xlsxbook import Q, RNS, CT, PKG, Sheet, XDR, A, ref_of


def _xml(element):
    return etree.tostring(element, xml_declaration=True, encoding='UTF-8', standalone=True)


def _add_page(book, source, index):
    """사진·계산서가 넘치면 같은 인쇄영역의 독립된 한 장을 더 만든다."""
    name = f'{source.name} ({index})'
    if book.has_sheet(name):
        # 이전에 작성된 통합문서를 새 양식으로 등록했을 때 같은 이름의 탭을 만들지 않는다.
        target = book[name]
        tree = deepcopy(source.tree)
        src_draw = tree.find(Q('drawing'))
        if src_draw is not None:
            tree.remove(src_draw)
        for tag in ('drawing', 'legacyDrawing', 'legacyDrawingHF'):
            draw = target.tree.find(Q(tag))
            if draw is not None:
                tree.append(deepcopy(draw))
        setup = tree.find(Q('pageSetup'))
        if setup is not None:
            setup.attrib.pop(f'{{{RNS}}}id', None)
        for attr in list(tree.attrib):
            if etree.QName(attr).localname == 'uid':
                tree.attrib.pop(attr)
        target._tree = tree
        target._cells = target._merged = None
        target.dirty = True
        return target
    nodes = book.workbook.find(Q('sheets'))
    n = max(int(node.get('sheetId')) for node in nodes) + 1
    while book.has_part(f'xl/worksheets/sheet{n}.xml') or f'rIdPage{n}' in book.wb_rels:
        n += 1
    part = f'xl/worksheets/sheet{n}.xml'
    rid = f'rIdPage{n}'
    tree = deepcopy(source.tree)
    for child in list(tree):
        if child.tag in (Q('drawing'), Q('legacyDrawing'), Q('legacyDrawingHF')):
            tree.remove(child)
        elif child.tag == Q('pageSetup'):
            child.attrib.pop(f'{{{RNS}}}id', None)
    for attr in list(tree.attrib):
        if etree.QName(attr).localname == 'uid':
            del tree.attrib[attr]
    book.put(part, _xml(tree))
    rels = etree.fromstring(book.raw('xl/_rels/workbook.xml.rels'))
    relation = etree.SubElement(rels, f'{{{PKG}}}Relationship', Id=rid,
                                Type=RNS + '/worksheet', Target=part[3:])
    book.wb_rels[rid] = relation
    book.put('xl/_rels/workbook.xml.rels', _xml(rels))
    types = etree.fromstring(book.raw('[Content_Types].xml'))
    etree.SubElement(types, f'{{{CT}}}Override', PartName='/' + part,
                     ContentType='application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml')
    book.put('[Content_Types].xml', _xml(types))
    node = etree.SubElement(nodes, Q('sheet'), name=name, sheetId=str(n))
    node.set(f'{{{RNS}}}id', rid)
    pos = str(book.sheet_order.index(source.name))
    for defined in list(book.workbook.iter(Q('definedName'))):
        if defined.get('localSheetId') == pos and defined.get('name') in ('_xlnm.Print_Area', '_xlnm.Print_Titles'):
            cloned = deepcopy(defined)
            cloned.set('localSheetId', str(len(book.sheet_order)))
            cloned.text = defined.text.replace(source.name, name)
            defined.getparent().append(cloned)
    added = Sheet(book, name, part, 'visible')
    book.sheet_order.append(name)
    book.sheets[name] = added
    book._wb_dirty = True
    drawing = book.drawing_of(source.name)
    if drawing:
        target = book._new_drawing(name)
        book.put(target, book.raw(drawing))
        rel = book._rels_part(drawing)
        if book.has_part(rel):
            book.put(book._rels_part(target), book.raw(rel))
    added.fit_one_page()
    return added


def _map_pin(image):
    """지적도 위성 화면에 표시되는 붉은 위치표시(흰 원 중심과 아래 꼭짓점)를 찾는다.

    숫자 파일명도 판독한다. 색 한 가지나 화면 비율만으로는 지도로 간주하지 않는다.
    """
    image.thumbnail((1200, 1200))
    rgb = image.convert('RGB')
    w, h = rgb.size
    if min(w, h) < 32:
        return False
    r, g, b = rgb.split()
    red = ImageChops.multiply(r.point(lambda x: 255 if x > 206 else 0),
                              g.point(lambda x: 255 if 30 < x < 146 else 0))
    red = ImageChops.multiply(red, b.point(lambda x: 255 if x < 128 else 0))
    if not 52 <= red.histogram()[255] <= min(16000, 0.08 * w * h):
        return False
    # 여러 필지가 찍힌 지도와 아이콘이 겹친 화면을 고려해 연결된 빨간 영역별로 비교.
    mask = bytearray(red.tobytes())
    start = 0
    while (start := mask.find(b'\xff', start)) >= 0:
        queue = [start]
        mask[start] = 0
        left = right = start % w
        top = bottom = start // w
        for p in queue:
            x, y = p % w, p // w
            left, right = min(left, x), max(right, x)
            top, bottom = min(top, y), max(bottom, y)
            for q in (p-1, p+1, p-w, p+w):
                if 0 <= q < len(mask) and mask[q] and abs(q % w - x) <= 1:
                    queue.append(q)
                    mask[q] = 0
        dx, dy = right-left+1, bottom-top+1
        if (dx < 10 or not 1.01 <= dy/dx <= 1.6 or
                not 0.40 <= len(queue)/(dx*dy) <= 0.78):
            continue
        cx = (left+right)//2
        cy = top + round(dy * .41)
        # 원형 구멍의 흰색, 꼭짓점 방향, 핀의 좌우 붉은 몸체를 모두 확인한다.
        if (min(rgb.getpixel((cx, cy))) >= 205 and
                all(red.getpixel((cx+round(f*dx), cy)) for f in (-.31, .31)) and
                sum(p//w < top + dy*.21 for p in queue) >
                sum(p//w >= top + dy*.79 for p in queue) * 1.22):
            return True
    return False


def _explicit_stage(text):
    compact = re.sub(r'[\s_\-]+', '', text)
    stages = set(re.findall(r'(?:반출|작업|벌채|수집)(전|후)', compact))
    return 'before' if stages == {'전'} else 'after' if stages == {'후'} else None


def _source_types(text):
    result = {}
    if re.search(r'위성|지적도|항공지도|지도[ _-]*(?:캡[쳐처]|사진)|satellite', text, re.I):
        result['satellite'] = '위성'
    if re.search(r'드론|drone|(?:^|[^a-z])dji[_ -]?\d', text, re.I):
        result['drone'] = '드론'
    return result


def _automatic_stage(kind, written, reason):
    expected = {'satellite':'before', 'drone':'after'}.get(kind)
    if expected:
        return expected, reason + (' · 전후 표기와 달라 사진 종류 우선' if written and written != expected else '')
    if written:
        return written, '파일·폴더의 반출 전후 표기'
    return 'unknown', reason


def photo_info(doc):
    """입력 목록과 인쇄가 공통으로 사용하는 자동 분류. 사진 개수·번호는 시점 근거가 아니다."""
    name = doc.name
    folder = re.split(r'[/\\]', getattr(doc, 'relative', '') or '')
    parent = folder[-2] if len(folder) > 1 else ''
    stage = _explicit_stage(name) or _explicit_stage(parent)
    kind, reason = 'general', '시점 미확인'
    evidence = {}
    # 위성·드론 단서가 없는 일반 사진만 파일·폴더의 전후 표기를 따른다.
    for text, origin in ((name, '파일명'), (parent, '폴더명')):
        sources = _source_types(text)
        if sources:
            evidence = {k: origin+' · '+label for k, label in sources.items()}
            break
    if getattr(doc, 'suffix', '') != '.pdf':
        try:
            with Image.open(doc.path) as image:
                exif = image.getexif()
                model = f'{exif.get(271, "")} {exif.get(272, "")}'
                xmp = image.info.get('xmp', b'')
                if (re.search(r'\bDJI\b|Hasselblad\s+L[123]D-[0-9]+c', model, re.I)
                        or 'drone-dji:' in str(xmp)[:16384].lower()):
                    evidence = {'drone':'촬영 정보 · 드론' + (' · 파일명 상이' if 'satellite' in evidence else '')}
                elif getattr(doc, 'suffix', '') not in ('.tif', '.tiff') and _map_pin(image):
                    # 이름이 드론으로 잘못 붙은 지도도 있다. 단순 색상이 아닌
                    # 위치표시를 찾았고 드론 촬영정보가 없을 때만 화면을 우선한다.
                    conflict = 'drone' in evidence
                    evidence = {'satellite': '지도 위치표시 확인' + (' · 파일명 상이' if conflict else '')}
        except (OSError, ValueError, AttributeError, Image.DecompressionBombError):
            pass  # 파일 오류는 실제 삽입 시 안내한다.
        ocr = ' '.join(str(t or '') for t in (getattr(doc, 'ocr', {}) or {}).values())
        if re.search(r'위성지도|위성사진|지적편집도|카카오맵|네이버지도|산림공간정보', re.sub(r'\s+', '', ocr)):
            if not evidence.get('drone','').startswith('촬영 정보'):
                evidence = {'satellite': '지도 화면 글자'}
    if len(evidence) == 1:
        kind, reason = next(iter(evidence.items()))
    elif len(evidence) > 1:
        reason = '위성·드론 단서 불일치'
    stage, reason = _automatic_stage(kind, stage, reason)
    fit = 'stretch' if kind == 'satellite' or (kind == 'general' and stage == 'before') else 'cover'
    return dict(stage=stage, reason=reason, type=kind, fit=fit)


def _selected_photo(doc, options, info):
    info = dict(info)
    kind = (options.get('photoTypes') or {}).get(doc.sha256)
    stage = (options.get('photoStages') or {}).get(doc.sha256)
    if kind in ('satellite', 'drone'):
        info.update(type=kind, reason='사용자 사진 구분',
                    stage='before' if kind == 'satellite' else 'after',
                    fit='stretch' if kind == 'satellite' else 'cover')
    elif stage in ('before', 'after', 'unknown'):
        info.update(stage=stage, reason='사용자 반출 시점')
        if info['type'] == 'general':
            info['fit'] = 'stretch' if stage == 'before' else 'cover'
    return info


def _sort_photos(items):
    """일치하는 필지의 전후 자료만 묶는다. 불명 자료를 순번으로 임의 연결하지 않는다."""
    def natural(text):
        return re.sub(r'\d+', lambda m: m[0].zfill(10), text.casefold())

    sites, stages = {}, {}
    for doc, _, _, info in items:
        parts = re.split(r'[/\\]', getattr(doc, 'relative', '') or '')
        found = parcel.find_all(doc.name) or (parcel.find_all(parts[-2]) if len(parts) > 1 else [])
        if len(found) == 1 and found[0].ri:
            site = found[0].display()
            stages.setdefault(site, set()).add(info['stage'])
            sites[doc.sha256] = site
    paired = {s for s, values in stages.items() if {'before', 'after'} <= values}

    def order(item):
        doc, page, _, info = item
        site = sites.get(doc.sha256, '')
        group = natural(site) if site in paired and len(stages) > 1 else ''
        return (not group, group, {'before': 0, 'after': 1, 'unknown': 2}[info['stage']],
                natural(site), natural(doc.name), page or 0)
    items.sort(key=order)


PRINT_SIDE = 3200   # 사진대지 한 칸(약 15cm)에 500dpi가 넘는 크기
DOC_PAD = 36000     # OOXML 1 mm. 셀 테두리는 그림과 별개로 유지한다.


def _photo_limit(options):
    """photoSize: print(기본, 긴 변 3200픽셀까지) / original(크기를 줄이지 않음)."""
    return 0 if (options or {}).get('photoSize') == 'original' else PRINT_SIDE


def _images(case, kind, pdf_photos):
    seen = set()
    for doc in case.scoped(kind):
        if doc.sha256 and doc.sha256 in seen:
            continue
        seen.add(doc.sha256)
        auto = photo_info(doc) if kind == 'photo' else None
        info = _selected_photo(doc, case.options, auto) if auto else None
        try:
            if doc.suffix == '.pdf':
                if kind == 'photo':
                    pages = pdf_photos(doc.path)
                    if not pages:
                        case.blocking.append(doc.name + ' · PDF에서 개별 사진을 구분하지 못했습니다.')
                else:
                    # 텍스트 추출을 생략한 PDF도 표지 한 장으로 오인하지 않는다.
                    pdf = readers._pdfium().PdfDocument(str(doc.path))
                    try:
                        n_pages = len(pdf)
                    finally:
                        pdf.close()
                    pages = ((readers.render_page(doc.path, i, 170), i) for i in range(n_pages))
                for im, i in pages:
                    if auto:
                        flags = dict(auto)
                        # 같은 PDF 안에서도 사진마다 캡션이 다를 수 있다.
                        if _map_pin(im.copy()):
                            flags.update(type='satellite', stage='before', fit='stretch', reason='지도 위치표시 확인')
                        text = im.info.get('muiCaption', '') or ''
                        caption = _explicit_stage(text)
                        named = _source_types(text)
                        if len(named) == 1 and flags['reason'] != '지도 위치표시 확인':
                            flags.update(type=next(iter(named)), reason='원본 사진대지 사진 종류')
                        if caption or named:
                            # 같은 PDF 내 각 사진의 종류를 전후 표기보다 우선한다.
                            stage, reason = _automatic_stage(flags['type'], caption, flags['reason'])
                            flags.update(stage=stage, fit='stretch',
                                         reason=reason if flags['type'] != 'general' else '원본 사진대지 내용')
                        info = _selected_photo(doc, case.options, flags)
                    yield doc, i, (*readers.image_bytes(im, quality=95, max_side=max(im.size)), "jpeg"), info
            elif doc.suffix in ('.jpg', '.jpeg', '.png', '.tif', '.tiff', '.bmp', '.webp'):
                with Image.open(doc.path) as im:
                    frames = getattr(im, 'n_frames', 1) if doc.suffix in ('.tif', '.tiff') else 1
                    for frame in range(frames):
                        if frames > 1:
                            im.seek(frame)
                        limit = _photo_limit(case.options)
                        # 드론 사진(MPO)은 여러 장이 든 JPEG다. 첫 장을 JPEG로 다룬다.
                        photo_jpeg = im.format in ('JPEG', 'MPO')
                        plain = (im.format in ('JPEG', 'PNG') and im.getexif().get(274, 1) == 1
                                 and im.mode not in ('CMYK', 'I', 'I;16'))
                        # 인쇄 크기 안의 원본 JPEG·PNG는 축소/재압축하지 않는다.
                        if plain and (not limit or max(im.size) <= limit):
                            im.load()
                            picture = (doc.path.read_bytes(), im.size, im.format.lower())
                        elif photo_jpeg and im.mode in ('L', 'RGB', 'CMYK'):
                            # 3.2: 사진(JPEG)을 무손실 PNG로 바꾸면 한 장이 수십 MB가 된다.
                            # 방향만 바로잡고 인쇄에 충분한 크기의 JPEG로 넣는다. 원본 파일은 건드리지 않는다.
                            if info and info['type'] == 'satellite':
                                upright = im.copy()
                                upright.info.pop('exif', None)
                                upright.info.pop('xmp', None)
                            else:
                                upright = ImageOps.exif_transpose(im)
                            before = max(upright.size)
                            picture = (*readers.image_bytes(upright, quality=92 if limit else 95,
                                                            max_side=limit or before), 'jpeg')
                            if limit and before > limit:
                                case.L.note(f'{doc.name} 사진을 인쇄 크기(긴 변 {limit}픽셀)로 줄여 넣었습니다. '
                                            '원본 파일은 그대로입니다.', '사진')
                        else:
                            # 과거 지도 캡처는 픽셀 속 글자가 바른 방향이어도 EXIF에
                            # 90·180·270도 회전이 남아 있다. 회전 태그만 제거한다.
                            if info and info['type'] == 'satellite':
                                upright = im.copy()
                                upright.info.pop('exif', None)
                                upright.info.pop('xmp', None)
                            else:
                                upright = ImageOps.exif_transpose(im)
                            if upright.mode not in ('L','LA','P','RGB','RGBA'):
                                upright = upright.convert('RGB')
                            picture = (*readers.image_bytes(upright, fmt='PNG',
                                                            max_side=min(limit or max(upright.size), max(upright.size))), 'png')
                        yield doc, frame if frames > 1 else None, picture, info
            else:
                case.blocking.append(doc.name + ' · 사진 또는 PDF로 첨부해 주세요.')
        except (OSError, ValueError, RuntimeError, Image.DecompressionBombError) as error:
            case.L.note(f'{doc.name} 그림 판독 실패 · {error}', '사진')
            case.blocking.append(doc.name + ' · 사진 파일 확인이 필요합니다.')


def _insert(book, page, row, picture, photo, title, fit='cover'):
    """사진은 병합 셀 안쪽에 고정한다. 문서 이미지는 전체가 들어가는 최대 크기로 맞춘다."""
    data, (iw, ih), ext = picture
    merged = [m for m in page.merged if m[0] == row and m[2] == row]
    _, left, _, right = max(merged, key=lambda m: m[3]-m[1], default=(row, 1, row, 8))
    w = sum(page.col_emu(c) for c in range(left, right + 1))
    h = page.row_emu(row)
    if not w or not h or not iw or not ih:
        raise ValueError(f'{page.name} {row}행에 그림을 넣을 수 없습니다. 셀 너비와 높이를 확인하세요.')
    # 3.3 · 원래 병합 영역은 그대로 둔다. 사진은 네 면 1 mm, 세금계산서는
    # 네 면 최소 1 mm 범위 안에 원문 전체가 보이도록 가로세로 비율을 보존한다.
    pad = min(DOC_PAD, (min(w, h) - 1) // 2)
    width, height = w - 2 * pad, h - 2 * pad
    if not photo:
        ratio = min(width / iw, height / ih)
        width, height = max(1, round(iw * ratio)), max(1, round(ih * ratio))
    dx, dy = (w - width) // 2, (h - height) // 2
    col, col_off = left - 1, dx
    while col < right - 1 and col_off >= page.col_emu(col + 1):
        col_off -= page.col_emu(col + 1)
        col += 1
    book.add_picture(page.name, data, ext, col, row - 1, width, height,
                     col_off=col_off, row_off=dy, name=title)
    part = book.drawing_of(page.name)
    drawing = etree.fromstring(book.raw(part))
    anchor = drawing.findall(f'{{{XDR}}}twoCellAnchor')[-1]
    # 실제 Excel 열 너비는 글꼴에 따라 달라진다. 오른쪽·아래 경계에서
    # 안쪽으로 거슬러 올라가면 열 너비 추정 오차가 끝 여백에 누적되지 않는다.
    anchor.set('editAs', 'twoCell')
    end = anchor.find(f'{{{XDR}}}to')
    for tag, val in [('col', right), ('row', row),
                     ('colOff', dx + width - w), ('rowOff', dy + height - h)]:
        end.find(f'{{{XDR}}}{tag}').text = str(val)
    offset = anchor.find(f'.//{{{A}}}xfrm/{{{A}}}off')
    offset.set('x', str(sum(page.col_emu(c) for c in range(1, left)) + dx))
    offset.set('y', str(sum(page.row_emu(r) for r in range(1, row)) + dy))
    if photo and fit == 'stretch':
        # 위성 지도는 필지·도로·글자 모두가 증빙이므로 네 변을 자르지 않는다.
        anchor.find(f'.//{{{A}}}picLocks').set('noChangeAspect', '0')
    if photo and fit == 'cover':
        # 원본은 그림 안에 남긴 채 표시할 부분만 가운데로 맞춘다.
        # Excel의 그림 서식 → 자르기에서 원래 구도와 전체 사진으로 되돌릴 수 있다.
        crop_x = max(0, min(49999, round(50000 * (1 - width * ih / (height * iw)))))
        crop_y = max(0, min(49999, round(50000 * (1 - height * iw / (width * ih)))))
        if crop_x or crop_y:
            fill = anchor.find(f'.//{{{XDR}}}blipFill')
            src = etree.Element(f'{{{A}}}srcRect', l=str(crop_x), r=str(crop_x),
                                t=str(crop_y), b=str(crop_y))
            fill.find(f'{{{A}}}stretch').addprevious(src)
    book.put(part, _xml(drawing))
    return f'{page.name}!{ref_of(row, left)}:{ref_of(row, right)}'


def fill(case, book, kind, pdf_photos):
    photo = kind == 'photo'
    title = '5.사진대지' if photo else '4.세금계산서'
    key, label = ('photos','현장사진') if photo else ('taxInvoice','전자세금계산서')
    if not book.has_sheet(title):
        if case.scoped(kind):
            case.blocking.append(title + ' 시트가 없어 첨부를 배치하지 못했습니다. 양식을 확인하세요.')
        return
    page = book[title]
    # 구버전이 숨긴 칸도 실제 높이와 병합을 기준으로 살려서 쓴다.
    slots = [int(r.get('r')) for r in page.sheet_data.iter(Q('row'))
             if int(r.get('r')) >= 3 and float(r.get('ht', 0)) > 150]
    if photo:
        # 긴 소재지로 늘린 설명행이 다음 재작성 때 사진 칸으로 인식되지 않도록 한다.
        captions = {r for r, c, end, right in page.merged if c == 2 and r == end and right > c}
        slots = [r for r in slots if r not in captions or page.read(f'A{r}')[0] not in ('위치', '소재지')]
    if not slots:
        if case.scoped(kind):
            raise ValueError(title + ' 사진 칸이 없는 양식입니다. 원본 양식의 첨부 영역을 확인하세요.')
        slots = [3] if photo else [4]
    page.hide_rows(slots[0], slots[-1] + 2, hidden=False)
    # 기존 작성본을 양식으로 등록한 경우에도 전 회차 자료를 이어받지 않는다.
    previous = [book[n] for n in book.sheet_order if re.fullmatch(re.escape(title) + r' \(\d+\)', n)]
    for sheet in [page, *previous]:
        cert_layout.clean_attachment(book, sheet, slots)
    items = list(_images(case, kind, pdf_photos))
    if photo:
        _sort_photos(items)
        case.photo_stages = dict(Counter(item[3]['stage'] for item in items))
    per_page = len(slots)
    if photo and items:
        address = case.site_text() or case.L.get('site')
        for row in slots:
            cert_layout.photo_address(page, row + 1, address)
        # A4 인쇄 글씨가 너무 작아지면 사진 칸을 한 장씩 다음 시트로 보낸다.
        setup = page.tree.find(Q('pageSetup'))
        if setup is not None and setup.get('paperSize') == '9' and setup.get('orientation') != 'landscape':
            margins = page.tree.find(Q('pageMargins'))
            height = 842 - (72 * sum(float(margins.get(k, .6)) for k in ('top', 'bottom'))
                            if margins is not None else 86)
            while per_page > 1:
                rows = range(1, slots[per_page - 1] + 3)
                if sum(page.row_emu(r) for r in rows) / 12700 <= height / .90:
                    break
                per_page -= 1
    count = (len(items) + per_page - 1) // per_page
    pages = [page] + [_add_page(book, page, i) for i in range(2, count + 1)]
    for sheet in previous:
        if sheet not in pages:
            cert_layout.trim(book, sheet, slots, 0, photo)
    for i, sheet in enumerate(pages):
        used = max(0, min(len(items) - i * per_page, per_page))
        cert_layout.trim(book, sheet, slots, used, photo)
        if not used:
            continue
        if not photo:
            addr = f'B{slots[used-1]+1}'
            if not sheet.read(addr)[1]:
                sheet.set(addr, case._short_applicant() if case.L.get('applicantName') else None)
    if not items:
        case.L.missing(key, label, f'이번 신청에 필요한 {label} 원본을 올리세요.')
        return
    for i, (doc, pdf_page, picture, info) in enumerate(items):
        page, row = pages[i // per_page], slots[i % per_page]
        ref = _insert(book, page, row, picture, photo, f'{label} {i+1}', info['fit'] if photo else 'contain')
        location = str(pdf_page+1)+'쪽' if pdf_page is not None else '원본'
        if photo:
            stage = {'before': '산림에서 반출 전 ', 'after': '산림에서 반출 후 '}.get(info['stage'], '현장 ')
            role = {'satellite': '위성사진', 'drone': '드론사진'}.get(info['type'], '사진')
            location += ' · ' + stage + role + ' · ' + info['reason']
            if not page.read(f'B{row+2}')[1]:
                page.set(f'B{row+2}', '미이용 산림바이오매스 ' + stage + role)
        source = Source(doc.name, location, sha256=doc.sha256)
        case.L.put(key, f'{len(items)}장', label, source)
        case.L.target(key, ref)
    case.media_counts['photo' if photo else 'taxInvoice'] = len(items)
