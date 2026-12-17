"""4.0: 완성된 작성본의 마지막 손질.

- 숫자 칸은 ‘셀에 맞춤’으로 바꿔 인쇄·PDF에서 ###이 나오지 않게 한다.
- 소재지 주소 칸은 줄바꿈 대신 ‘셀에 맞춤’으로 한 칸에 다 들어가게 한다.
- 증명 발급신청서의 회색 칸은 연한 회색으로 맞춘다.
값·수식·테두리·글꼴은 건드리지 않고 정렬 속성과 채움색만 바꾼다.
"""
import copy
import os
import re
import tempfile
import zipfile

from lxml import etree as ET

NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PKG = 'http://schemas.openxmlformats.org/package/2006/relationships'
Q = lambda t: '{%s}%s' % (NS, t)
LIGHT_GREY = 'F2F2F2'           # 증명 발급신청서 회색 칸(밍굴 12-16 02:36: D9D9D9보다 더 연하게)
DARK_GREYS = ('C0C0C0', 'BFBFBF', 'B2B2B2', 'D9D9D9')


def tight(t):
    return re.sub(r'\s+', '', str(t or ''))


def _site_keys(sites):
    keys = set()
    for s in sites or ():
        t = tight(s)
        if len(t) < 5:
            continue
        keys.add(t)
        # 시·도를 뺀 꼴, 첫 필지까지만 적힌 꼴도 같은 주소 칸으로 본다.
        m = re.match(r'(?:[가-힣]+(?:도|특별시|광역시|특별자치시)|전북|전남|경북|경남|충북|충남)(.{5,})$', t)
        if m:
            keys.add(m[1])
        m = re.search(r'[가-힣]+[읍면동][가-힣0-9]*?[리동가]?산?\d+(?:-\d+)?', t)
        if m and len(m[0]) >= 6:
            keys.add(m[0])
    return sorted(keys, key=len, reverse=True)


def _xml(root):
    return ET.tostring(root, encoding='UTF-8', xml_declaration=True, standalone=True)


def finish(path, kind, sites=()):
    """path의 통합문서를 제자리에서 손질한다. 실패하면 원본을 그대로 둔다. 바꾼 칸 수를 돌려준다."""
    path = str(path)
    done = dict(numbers=0, addresses=0, grey=0)
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if 'xl/styles.xml' not in names or 'xl/workbook.xml' not in names:
            return done
        parts = {n: z.read(n) for n in names}
        infos = {i.filename: i for i in z.infolist()}
    styles = ET.fromstring(parts['xl/styles.xml'])
    cell_xfs = styles.find(Q('cellXfs'))
    if cell_xfs is None:
        return done
    xfs = cell_xfs.findall(Q('xf'))
    made = {}

    def variant(s, wrap_off_only=False):
        key = int(s or 0)
        if key >= len(xfs):
            return s
        if key not in made:
            new = copy.deepcopy(xfs[key])
            al = new.find(Q('alignment'))
            if al is None:
                al = ET.Element(Q('alignment'))
                new.insert(0, al)
            if al.get('shrinkToFit') in ('1', 'true') and al.get('wrapText') not in ('1', 'true'):
                made[key] = key
            else:
                al.set('shrinkToFit', '1')
                al.attrib.pop('wrapText', None)
                if al.get('horizontal') in ('justify', 'distributed', 'fill'):
                    al.set('horizontal', 'center')
                al.attrib.pop('justifyLastLine', None)
                new.set('applyAlignment', '1')
                cell_xfs.append(new)
                made[key] = len(cell_xfs.findall(Q('xf'))) - 1
        return str(made[key])

    # 공유 문자열
    shared = []
    if 'xl/sharedStrings.xml' in parts:
        sst = ET.fromstring(parts['xl/sharedStrings.xml'])
        for si in sst.findall(Q('si')):
            shared.append(''.join(t.text or '' for t in si.iter(Q('t')) if t.getparent().tag != Q('rPh')))
    keys = _site_keys(sites)
    wb = ET.fromstring(parts['xl/workbook.xml'])
    rels = ET.fromstring(parts['xl/_rels/workbook.xml.rels'])
    target = {r.get('Id'): r.get('Target') for r in rels}
    for sheet in wb.find(Q('sheets')):
        if sheet.get('state') in ('hidden', 'veryHidden'):
            continue
        t = target.get(sheet.get('{%s}id' % REL), '')
        part = t.lstrip('/') if t.startswith('/') else 'xl/' + t
        if part not in parts:
            continue
        tree = ET.fromstring(parts[part])
        data = tree.find(Q('sheetData'))
        if data is None:
            continue
        changed = False
        for c in data.iter(Q('c')):
            typ = c.get('t')
            v = c.find(Q('v'))
            f = c.find(Q('f'))
            number = typ in (None, 'n') and (v is not None and (v.text or '').strip() != '' or f is not None)
            address = False
            if not number and keys:
                text = None
                if typ == 's' and v is not None and (v.text or '').isdigit() and int(v.text) < len(shared):
                    text = shared[int(v.text)]
                elif typ == 'str' and v is not None:
                    text = v.text
                elif typ == 'inlineStr':
                    text = ''.join(x.text or '' for x in c.iter(Q('t')))
                if text:
                    tt = tight(text)
                    # 주소가 칸의 대부분일 때만(긴 본문 문장 속의 주소는 건드리지 않는다)
                    address = any(k in tt and len(tt) <= len(k) + 28 for k in keys)
            if not (number or address):
                continue
            old = c.get('s') or '0'
            if number and (v is None or (v.text or '').strip() == ''):
                # 값이 아직 계산되지 않은 수식 칸은 글일 수도 있으니 줄바꿈이 켜진 칸은 그대로 둔다.
                k = int(old)
                al = xfs[k].find(Q('alignment')) if k < len(xfs) else None
                if al is not None and al.get('wrapText') in ('1', 'true'):
                    continue
            new = variant(old)
            if new != old:
                c.set('s', new)
                changed = True
                done['addresses' if address else 'numbers'] += 1
        if changed:
            parts[part] = _xml(tree)
    if kind == 'cert':
        fills = styles.find(Q('fills'))
        for fg in (fills.iter(Q('fgColor')) if fills is not None else ()):
            rgb = (fg.get('rgb') or '').upper()
            if rgb[-6:] in DARK_GREYS or fg.get('indexed') == '22':
                fg.attrib.clear()
                fg.set('rgb', 'FF' + LIGHT_GREY)
                done['grey'] += 1
    if not any(done.values()):
        return done
    cell_xfs.set('count', str(len(cell_xfs.findall(Q('xf')))))
    parts['xl/styles.xml'] = _xml(styles)
    fd, tmp = tempfile.mkstemp(suffix='.xlsx', dir=os.path.dirname(path) or '.')
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as out:
            for n in names:
                info = infos[n]
                out.writestr(zipfile.ZipInfo(n, date_time=info.date_time), parts[n],
                             compress_type=zipfile.ZIP_STORED if n == 'mimetype' else zipfile.ZIP_DEFLATED)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return done
