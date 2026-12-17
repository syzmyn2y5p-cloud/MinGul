from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from lxml import etree as ET
from copy import deepcopy

book=next(Path('ad26/money').glob('*.xlsx'))
with ZipFile(book) as bundle:
    parts={n:bundle.read(n) for n in bundle.namelist()}
s='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
rel='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
pkg='{http://schemas.openxmlformats.org/package/2006/relationships}'
link='https://www.andong.go.kr/portal/saeol/gosi/view.do?isLinkage=Y&mId=0401010000&notAncmtMgtNo=65902'
def save(k,doc):
    parts[k]=ET.tostring(doc,encoding='UTF-8',xml_declaration=True)
wb=ET.fromstring(parts['xl/workbook.xml'])
dn=wb.find(s+'definedNames')
for d in list(dn):
    if d.get('name')=='_xlnm.Print_Area':dn.remove(d)
for i,(tab,extent) in enumerate(zip(wb.find(s+'sheets'),['$H$37','$F$37','$F$28','$L$107','$L$107','$F$31','$F$37','$F$36','$H$30'])):
    ET.SubElement(dn,s+'definedName',name='_xlnm.Print_Area',localSheetId=str(i)).text="'"+tab.get('name')+"'!$A$1:"+extent
    key='xl/worksheets/sheet'+str(i+1)+'.xml'
    sh=ET.fromstring(parts[key])
    sh.find(s+'cols')[0].set('width','2.625')
    setup=sh.find(s+'pageSetup')
    setup.set('paperSize','9')
    if i not in [3,4]:setup.set('fitToHeight','1')
    if i in [3,4] and sh.find(s+'autoFilter') is None:
        sh.insert(sh.index(sh.find(s+'sheetData'))+1, ET.Element(s+'autoFilter',ref='B7:L107'))
    if not i and sh.find(s+'hyperlinks') is None:
        h=ET.Element(s+'hyperlinks')
        hl=ET.SubElement(h,s+'hyperlink',ref='B12',tooltip='안동시 산림과 공고 제2026-3000호')
        hl.set(rel+'id','rIdNotice')
        sh.insert(sh.index(sh.find(s+'pageMargins')),h)
        k='xl/worksheets/_rels/sheet1.xml.rels'
        rs=ET.fromstring(parts[k])
        ET.SubElement(rs,pkg+'Relationship',Id='rIdNotice',Type=rel[1:-1]+'/hyperlink',Target=link,TargetMode='External')
        save(k,rs)
        st='xl/styles.xml'
        styles=ET.fromstring(parts[st])
        cell=sh.find('.//'+s+'c[@r="B12"]')
        xfs=styles.find(s+'cellXfs')
        xf=deepcopy(xfs[int(cell.get('s'))])
        fonts=styles.find(s+'fonts')
        font=deepcopy(fonts[int(xf.get('fontId'))])
        ET.SubElement(font,s+'u',val='single')
        xf.set('fontId',str(len(fonts)))
        fonts.append(font)
        fonts.set('count',str(len(fonts)))
        cell.set('s',str(len(xfs)))
        xfs.append(xf)
        xfs.set('count',str(len(xfs)))
        save(st,styles)
    save(key,sh)
save('xl/workbook.xml',wb)
chart='xl/drawings/charts/chart1.xml'
x=ET.fromstring(parts[chart])
for node in x.findall('.//{*}catAx/{*}majorGridlines')+x.findall('.//{*}catAx/{*}minorGridlines'):
    node.getparent().remove(node)
save(chart,x)
with ZipFile(book,'w',ZIP_DEFLATED) as z:
    for n,data in parts.items():
        z.writestr(n,data)
with ZipFile(book) as z:
    assert z.testzip() is None
    for k,v in parts.items():
        if k.endswith('.xml'):
            doc=ET.fromstring(v)
            if 'worksheets/sheet' in k:
                assert not doc.findall('.//'+s+'c[@t="e"]')
    assert 'rIdNotice' in parts['xl/worksheets/_rels/sheet1.xml.rels'].decode()
print('Saved and checked',book.name)
