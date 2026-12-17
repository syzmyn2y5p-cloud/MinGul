"""확인한 회사 직인의 엑셀 배치 크기만 통일한다. 원본 화상·이름 대조·개인 인영은 그대로 둔다."""
from lxml import etree as ET
from .xlsxbook import XDR, A

SIDE = 22 * 36000  # Excel 인쇄 배율 적용 전, 22 mm
X, D = '{'+XDR+'}', '{'+A+'}'


def _coord(cell, axis, measure):
    n = int(cell.findtext(X+axis))
    return sum(measure(i) for i in range(1, n+1))+int(cell.findtext(X+axis+'Off'))


def _set(cell, axis, measure, value):
    offset = max(0, int(value))
    for i in range(1, 16385):
        span = measure(i)
        if offset < span:
            cell.find(X+axis).text = str(i-1)
            cell.find(X+axis+'Off').text = str(offset)
            return
        offset -= span
    raise ValueError('직인 위치가 시트의 표시 범위를 벗어났습니다.')


CONTRACT = '2.공급계약서'
MAIN = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def print_scale(book, name):
    """4.0: 이 시트가 A4 한 장에 찍힐 때의 실제 배율(1.0 = 100%). ‘한 쪽에 맞춤’이면 인쇄 영역 크기로 계산한다."""
    import re
    try:
        sh = book[name]
        tree = sh.tree
        setup = tree.find(MAIN+'pageSetup')
        prop = tree.find(MAIN+'sheetPr/'+MAIN+'pageSetUpPr')
        fit = prop is not None and prop.get('fitToPage') in ('1', 'true')
        if not fit:
            return max(0.1, min(4.0, int((setup.get('scale') if setup is not None else None) or 100)/100))
        area = None
        names = book.workbook.find(MAIN+'definedNames')
        index = str(book.sheet_order.index(name))
        for entry in (names if names is not None else []):
            if entry.get('name') == '_xlnm.Print_Area' and entry.get('localSheetId') == index:
                area = (entry.text or '').split('!')[-1].replace('$', '').split(',')[0]
        if not area:
            dim = tree.find(MAIN+'dimension')
            area = dim.get('ref') if dim is not None else None
        m = re.fullmatch(r'([A-Z]+)(\d+):([A-Z]+)(\d+)', area or '')
        if not m:
            return 1.0
        def col(t):
            n = 0
            for ch in t:
                n = n*26+ord(ch)-64
            return n
        width = sum(sh.col_emu(i) for i in range(col(m[1]), col(m[3])+1))
        height = sum(sh.row_emu(i) for i in range(int(m[2]), int(m[4])+1))
        margins = tree.find(MAIN+'pageMargins')
        def inch(k, default):
            try:
                return float(margins.get(k)) if margins is not None and margins.get(k) else default
            except ValueError:
                return default
        landscape = setup is not None and setup.get('orientation') == 'landscape'
        pw, ph = (297, 210) if landscape else (210, 297)
        avail_w = pw*36000-(inch('left', .7)+inch('right', .7))*914400
        avail_h = ph*36000-(inch('top', .75)+inch('bottom', .75))*914400
        fw = int((setup.get('fitToWidth') if setup is not None else None) or 1)
        fh = int((setup.get('fitToHeight') if setup is not None else None) or 1)
        scale = 1.0
        if fw and width:
            scale = min(scale, avail_w*fw/width)
        if fh and height:
            scale = min(scale, avail_h*fh/height)
        return max(0.1, scale)
    except Exception:
        return 1.0


def side_for(book, name):
    """4.0: 인쇄했을 때 공급계약서의 직인과 같은 크기가 되도록 시트 배율 차이만큼 보정한 한 변."""
    if name == CONTRACT or not book.has_sheet(CONTRACT):
        return SIDE
    ratio = print_scale(book, CONTRACT)/print_scale(book, name)
    return int(SIDE*max(0.8, min(2.0, ratio)))


def arrange(book, name, pic, row=None):
    """계약서에서는 직인란 가운데, 신청·위임·계측 시트에서는 원본 서명 위치가 중심이다."""
    part = book.drawing_of(name)
    tree = ET.fromstring(book.raw(part))
    anchors = [c for c in tree if c.tag in (X+'twoCellAnchor', X+'oneCellAnchor', X+'absoluteAnchor')]
    anchor = anchors[pic['index']]
    fr, to = anchor.find(X+'from'), anchor.find(X+'to')
    if fr is None:
        return False
    sh = book[name]
    if row:
        width = sum(sh.col_emu(i) for i in range(10,13))
        height = sum(sh.row_emu(i) for i in range(row,row+4))
        side = min(SIDE, width-36000, height-36000)
        if side <= 0:
            return False
        left = sum(sh.col_emu(i) for i in range(1,10))+(width-side)//2
        top = sum(sh.row_emu(i) for i in range(1,row))+(height-side)//2
    else:
        side = side_for(book, name)
        def origin(axis, fn, size):
            start = _coord(fr,axis,fn)
            end = _coord(to,axis,fn) if to is not None else start + size
            return max(0, (start + max(start,end)-side)//2)
        width, height = pic['ext'] or (side,side)
        left = origin('col',sh.col_emu,width)
        top = origin('row',sh.row_emu,height)
    _set(fr,'col',sh.col_emu,left)
    _set(fr,'row',sh.row_emu,top)
    if to is not None:
        _set(to,'col',sh.col_emu,left+side)
        _set(to,'row',sh.row_emu,top+side)
        anchor.set('editAs','oneCell')
    for ext in [anchor.find(X+'ext'),anchor.find('.//'+D+'xfrm/'+D+'ext')]:
        if ext is not None:
            ext.set('cx',str(side))
            ext.set('cy',str(side))
    off=anchor.find('.//'+D+'xfrm/'+D+'off')
    if off is not None:
        off.set('x',str(left))
        off.set('y',str(top))
    # 원형 인영을 가로·세로로 늘리지 않도록 직사각형 파일은 정사각형 도형 안에 맞춘다.
    fill=anchor.find('.//'+D+'stretch/'+D+'fillRect')
    if fill is not None and pic.get('media'):
        import io
        from PIL import Image
        with Image.open(io.BytesIO(book.raw(pic['media']))) as image:
            w,h=image.size
        x=round(50000*(1-w/max(w,h)))
        y=round(50000*(1-h/max(w,h)))
        for k,n in [('l',x),('r',x),('t',y),('b',y)]:
            fill.set(k,str(n))
    book.put(part, ET.tostring(tree,xml_declaration=True,encoding='UTF-8',standalone=True))
    return True
