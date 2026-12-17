from pathlib import Path
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH as A
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT as V, WD_TABLE_ALIGNMENT
from docx.shared import Pt, Mm, RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from reportlab.pdfbase import pdfmetrics as fm
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.colors import HexColor
from reportlab.lib.units import mm
from reportlab.lib.utils import simpleSplit
import unicodedata,os,re,shutil
ROOT=Path(__file__).resolve().parent
dest=ROOT/'prepare'
dest.mkdir(exist_ok=True)
for k,f in [('R','malgun'),('B','malgunbd'),('T','HANBatangB')]:
 fm.registerFont(TTFont(k,'C:/Windows/Fonts/'+f+'.ttf'))
W,H=A4
L=22*mm
CW=W-2*L
ink='19272F';brown='593E2B';gray='485966';warm='EEEAE4';thin='D6D4CE';sage='27594D'
def wrap(text,width,font,size):
 lines=[]
 for sentence in str(text).split('\n'):
  line=''
  while sentence:
   if fm.stringWidth(sentence,font,size)<=width:
    line=sentence;break
   lo=0;hi=len(sentence)
   while lo+1<hi:
    m=(lo+hi)//2
    if fm.stringWidth(sentence[:m],font,size)<=width:lo=m
    else:hi=m
   cut=max(lo,1)
   pos=sentence.rfind(' ',0,lo+1)
   if pos>lo*.58:cut=pos
   lines.append(sentence[:cut].rstrip())
   sentence=sentence[cut:].lstrip()
  lines.append(line)
 return lines
def xml(p,tag,**attrs):
 e=OxmlElement('w:'+tag)
 for k,v in attrs.items(): e.set(qn('w:'+k),str(v))
 p.append(e);return e
def fmt(p,t,s,b=False,col=ink,how='l',pt=0,after=0,fac=1.48,font=None):
 f=p.paragraph_format
 f.space_before=Pt(pt);f.space_after=Pt(after);f.line_spacing=Pt(s*fac)
 f.widow_control=False;p.alignment={'l':A.LEFT,'r':A.RIGHT,'c':A.CENTER}[how]
 r=p.add_run(str(t));name=font or '맑은 고딕';r.font.name=name;r.font.size=Pt(s)
 r._element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'),name);r.bold=b;r.font.color.rgb=RGBColor.from_string(col)
 return p
class Book:
 def __init__(self,path,tag,right,meta):
  self.path=dest/path;self.path.parent.mkdir(exist_ok=True,parents=True)
  self.doc=Document();self.n=0;self.s=self.doc.sections[0];s=self.s
  s.page_width=Mm(210);s.page_height=Mm(297);s.left_margin=s.right_margin=Mm(22)
  s.top_margin=Mm(24);s.bottom_margin=Mm(23);s.header_distance=Mm(11.8);s.footer_distance=Mm(11)
  self.tag=tag;self.right=right;self.meta=meta
  self.doc.core_properties.author='';self.doc.core_properties.title=meta;self.doc.core_properties.comments=''
  hp=s.header.paragraphs[0];fmt(hp,tag+'   /   '+right,9,True,brown)
  fp=s.footer.paragraphs[0];fmt(fp,meta+'     •     ',9,False,gray,'r')
  xml(fp._p,'fldSimple',instr='PAGE')
  self.pdf=canvas.Canvas(str(self.path.with_suffix('.pdf')),pagesize=A4)
  self.pdf.setTitle(meta);self.pdf.setAuthor('')
  self.y=0
 def txt(self,text,x,y,k,size,col,al='l'):
  c=self.pdf;c.setFillColor(HexColor('#'+col));c.setFont(k,size)
  {'l':c.drawString,'r':c.drawRightString,'c':c.drawCentredString}[al](x,y,text)
 def end(self):
  if self.n:
   if self.y<79 or self.y>340:print('space',self.path.stem,self.n,round(self.y))
   self.txt(self.meta+'     /     '+str(self.n),W-L,36,'R',9,gray,'r')
   self.pdf.showPage()
 def page(self,title,sub=None):
  self.end()
  self.n+=1;self.y=H-24*mm
  self.txt(self.tag,L,H-42,'B',9,brown);self.txt(self.right,W-L,H-42,'R',9,gray,'r')
  self.pdf.setStrokeColor(HexColor('#'+thin));self.pdf.setLineWidth(.55);self.pdf.line(L,H-51,W-L,H-51)
  p=self.doc.add_paragraph()
  if self.n>1:p.paragraph_format.page_break_before=True
  size=20
  fmt(p,title,size,True,'161C21','c',0,10,1.42,'함초롬바탕')
  for st in wrap(title,CW,'T',size):self.txt(st,W/2,self.y-size,'T',size,'161C21','c');self.y-=size*1.42
  self.y-=10
  if sub:self.p(sub,10.5,gray,'c',False,10)
 def p(self,text,size=11.5,col=ink,align='l',bold=False,gap=7,before=0,f=1.52):
  self.y-=before;k='B' if bold else 'R'
  fmt(self.doc.add_paragraph(),text,size,bold,col,align,before,gap,f)
  for ln in wrap(text,CW-1,k,size):
   self.txt(ln,{'l':L,'r':W-L,'c':W/2}[align],self.y-size,k,size,col,align);self.y-=size*f
  self.y-=gap
 def h(self,t):
  self.p(t,13.5,brown,'l',True,5,9,1.38)
 def note(self,t):
  self.p(t,10,gray,'l',False,6,5,1.46)
 def tab(self,heads,rows,prop,align=None,size=10.5,pad=5.4):
  widths=[CW*w/sum(prop) for w in prop]
  align=align or ['c']+['l']*(len(prop)-1)
  tb=self.doc.add_table(rows=len(rows)+1,cols=len(prop));tb.alignment=WD_TABLE_ALIGNMENT.CENTER;tb.autofit=False
  for i,v in enumerate(widths):tb.columns[i].width=Pt(v)
  pr=tb._tbl.tblPr
  edges=xml(pr,'tblBorders')
  for key in ['top','left','bottom','right','insideH','insideV']:xml(edges,key,val='single',sz='4',color=thin)
  mar=xml(pr,'tblCellMar')
  for key,num in [('top',pad),('bottom',pad),('left',5.5),('right',5.5)]:xml(mar,key,w=round(num*20),type='dxa')
  for i,row in enumerate([heads]+rows):
   bg=warm if not i else ('FAF9F6' if i%2==0 else 'FFFFFF')
   tr=tb.rows[i]._tr.get_or_add_trPr();xml(tr,'cantSplit')
   if i==0:xml(tr,'tblHeader')
   content=[];line=size*1.36
   for j,txt in enumerate(row):
    # Keep official labels and long Korean words readable in narrow columns.
    bold=not i or j==0;k='B' if bold else 'R'
    color=brown if not i else ink;al='c' if not i else align[j]
    cc=tb.cell(i,j);cc.width=Pt(widths[j]);cc.vertical_alignment=V.CENTER
    xml(cc._tc.get_or_add_tcPr(),'shd',fill=bg)
    fmt(cc.paragraphs[0],txt,size,bold,color,al,0,0,1.36)
    content.append((wrap(txt,widths[j]-11.2,k,size),al,k,color))
   h=max(len(it[0]) for it in content)*line+2*pad;x=L
   for j,(lines,al,k,col) in enumerate(content):
    w=widths[j];self.pdf.setStrokeColor(HexColor('#'+thin));self.pdf.setFillColor(HexColor('#'+bg));self.pdf.setLineWidth(.43)
    self.pdf.rect(x,self.y-h,w,h,stroke=1,fill=1)
    y=self.y-h/2+len(lines)*line/2-size*1.05
    for st in lines:self.txt(st,{'l':x+5.5,'c':x+w/2,'r':x+w-5.5}[al],y,k,size,col,al);y-=line
    x+=w
   self.y-=h
  self.y-=4
 def save(self):
  self.end();self.pdf.save();self.doc.save(self.path.with_suffix('.docx'))
  print(self.path.stem,self.n)
F='포레스트 주식회사';E='에코에너지원 주식회사';gosi='안동시 공고 제2026-3000호'
dossier='일반지역 산불피해목 벌채사업 벌채산물 처리'
d1='00_참여검토와_질의';d2='01~07_참가서류와_정량평가';d3='08_정성평가';d4='09_발표자료';d5='10~12_서약과_접수';d6='내부근거_제출제외'
for sub in [d1,d2,d3,d4,d5,d6]:(dest/sub).mkdir(exist_ok=True)
