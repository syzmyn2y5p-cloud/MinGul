from book import *
from lxml import etree as X
from zipfile import ZipFile,ZIP_DEFLATED
from copy import deepcopy as cp
from io import BytesIO
from PIL import Image,ImageDraw,ImageFont
z=ZipFile(next(ROOT.glob('*제안요청서.hwpx')))
orig=X.fromstring(z.read('Contents/section0.xml'))
hd=X.fromstring(z.read('Contents/header.xml'))
def el(tag,**kw):
 return X.Element('{'+orig.nsmap['hp']+'}'+tag,**kw)
def cleared():
 r=cp(orig)
 for a in list(r):r.remove(a)
 return r
def uncache(p):
 for a in list(p):
  if X.QName(a).localname=='linesegarray':p.remove(a)
def header(p):
 p.set('pageBreak','0')
 p.insert(0,cp(orig[0][0]))
 ctrl=cp(orig[0][1])
 p.insert(1,ctrl)
def dump(x):return X.tostring(x,encoding='UTF-8',xml_declaration=True,standalone=True)
def export(out,r,title,h=None):
 f=out.with_suffix('.hwpx');f.parent.mkdir(parents=True,exist_ok=True)
 content=X.fromstring(z.read('Contents/content.hpf'));content.find('.//{*}title').text=title
 for m in content.findall('.//{*}meta'):m.text=''
 for m in content.findall('.//{*}item'):
  if m.get('href','').startswith('BinData/'):m.getparent().remove(m)
 st=X.fromstring(z.read('settings.xml'))
 for e in st.iter():
  if 'caret' in X.QName(e).localname.lower():
   for a in ['listIDRef','paraIDRef','pos']:
    if a in e.attrib:e.set(a,'0')
 s='\r\n'.join(''.join(p.itertext()) for p in r)
 thumb=Image.new('RGB',(440,622),'white');dr=ImageDraw.Draw(thumb)
 font=ImageFont.truetype('C:/Windows/Fonts/malgunbd.ttf',18)
 for i,line in enumerate(wrap(title,375,'B',18)):dr.text((32,85+i*33),line,font=font,fill='#222222')
 buf=BytesIO();thumb.save(buf,format='PNG')
 parts={'Contents/section0.xml':dump(r),'Contents/header.xml':dump(h if h is not None else hd),'Preview/PrvText.txt':s.encode('utf-8'),'Contents/content.hpf':dump(content),'settings.xml':dump(st),'Preview/PrvImage.png':buf.getvalue()}
 with ZipFile(f,'w') as dst:
  for member in z.infolist():
   if member.filename.startswith('BinData/'):continue
   dst.writestr(cp(member),parts.get(member.filename,z.read(member.filename)))
 with ZipFile(f) as check:
  assert not check.testzip()
  for n in check.namelist():
   if n.endswith(('.xml','.hpf','.rdf')):X.fromstring(check.read(n))
def put(p,t):
 uncache(p)
 run=p.find('{*}run')
 for item in list(run):run.remove(item)
 for other in p.findall('{*}run')[1:]:p.remove(other)
 tx=el('t');tx.text=t;run.append(tx)
def para(text,pr='61',ch='102',page='0'):
 p=el('p',id='2147483648',paraPrIDRef=pr,styleIDRef='0',pageBreak=page,columnBreak='0',merged='0')
 run=el('run',charPrIDRef=ch);t=el('t');t.text=text;run.append(t);p.append(run);return p
def appendstyle(h,old,key,mod=None):
 parent=h.find('.//{*}'+key+'Properties')
 if parent is None:parent=h.find('.//{*}'+key+'Pr').getparent()
 model=cp(h.find('.//{*}'+key+'Pr[@id="'+old+'"]'))
 nid=str(max(int(v.get('id')) for v in parent)+1)
 model.set('id',nid)
 if mod:mod(model)
 parent.append(model);parent.set('itemCnt',str(len(parent)))
 return nid
def parastyle(h,align='LEFT',spacing=155,after=0):
 def adjust(n):
  n.find('{*}align').set('horizontal',align)
  for x in n.findall('.//{*}lineSpacing'):x.set('value',str(spacing))
  for x in n.findall('.//{*}margin'):
   multi=2 if X.QName(x.getparent()).localname=='default' else 1
   for f in x:f.set('value',str(multi*after if X.QName(f).localname=='next' else 0))
 return appendstyle(h,'61','para',adjust)
def charstyle(h,s,bold=False):
 def adjust(n):
  n.set('height',str(s));n.set('textColor','#000000')
  n.find('{*}fontRef').attrib.update({'hangul':'6','latin':'5','hanja':'5','japanese':'5','other':'5','symbol':'5','user':'5'})
  if bold:n.insert(5,X.Element('{'+n.nsmap['hh']+'}bold'))
 return appendstyle(h,'102','char',adjust)
