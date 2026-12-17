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
        side = SIDE
        def origin(axis, fn, size):
            start = _coord(fr,axis,fn)
            end = _coord(to,axis,fn) if to is not None else start + size
            return max(0, (start + max(start,end)-side)//2)
        width, height = pic['ext'] or (SIDE,SIDE)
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
