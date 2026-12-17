"""Show the identifying city/county and parcel without the leading province."""
import re

_PROVINCE=re.compile(r'^(?:대한민국\s+)?(?:전북특별자치도|전라북도|전라남도|경상남도|경상북도|충청남도|충청북도|경기도|강원특별자치도|강원도|제주특별자치도|전북|전남|경남|경북|충남|충북|경기|강원|제주도)\s+(?=[가-힣0-9·]+(?:시|군|구)\b)')
def display_site(address):
    return _PROVINCE.sub('',str(address or '').strip())
def site_text(current,site):
    if not isinstance(current,str) or not site:return current
    # Some summary/address cells contain a descriptive prefix alongside the place name.
    clean=display_site(site)
    if not clean or not re.search(r'(?:리|동|읍|면)\s*(?:산\s*)?\d',clean):return current
    pattern=r'(?<![가-힣])(?:전북특별자치도|전라북도|전라남도|경상남도|경상북도|충청남도|충청북도|경기도|강원특별자치도|강원도|제주특별자치도|전북|전남|경남|경북|충남|충북|경기|강원|제주도)\s+(?='+re.escape(clean)+r'(?![\d-]))'
    return re.sub(pattern,'',current)


def update_sheet(sheet,shared,site):
    # Keep the scanned originals and source filenames intact. Format editable site cells only.
    from lxml import etree as ET
    x='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    target=display_site(site)
    if not target:return
    for cell in sheet.iter(x+'c'):
        kind=cell.get('t')
        if kind not in ('s','inlineStr','str'):continue
        v=cell.find(x+'v')
        if kind=='s':
            if v is None or not (v.text or '').isdigit():continue
            old=shared[int(v.text)]
        elif kind=='inlineStr':
            old=''.join(t.text or '' for t in cell.iter(x+'t'))
        else:old=v.text if v is not None else ''
        if not isinstance(old,str) or not _PROVINCE.match(old):continue
        cleaned=site_text(old,target)
        if cleaned==old:continue
        if kind=='str' and v is not None:
            v.text=cleaned
        else:
            for c in list(cell):
                if c.tag in (x+'v',x+'is'):cell.remove(c)
            cell.set('t','inlineStr')
            text=ET.SubElement(ET.SubElement(cell,x+'is'),x+'t')
            text.text=cleaned
