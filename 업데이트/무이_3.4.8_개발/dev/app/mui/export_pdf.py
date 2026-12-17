"""업무 보고서 PDF. 앱에 포함된 pypdf와 PC의 한글 TrueType 글꼴을 사용한다."""
from functools import lru_cache
from .report_numbers import amount, digits_for
from pathlib import Path
from struct import pack, unpack_from
import os
import unicodedata

from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject, TextStringObject

W, H, M = 841.89, 595.28, 31
INNER = W - 2 * M
INK = '0.09 0.14 0.21'
MUTED = '0.29 0.34 0.40'
TEAL = '0.02 0.37 0.34'
PAPER = '1 1 1'


def _glyphs(font, offset):
    """Windows Unicode BMP cmap (format 4)."""
    count = unpack_from('>H', font, offset + 2)[0]
    for i in range(count):
        platform, encoding, relative = unpack_from('>HHI', font, offset + 4 + 8 * i)
        table = offset + relative
        if platform == 3 and encoding == 1 and unpack_from('>H', font, table)[0] == 4:
            break
    else:
        raise ValueError('한글 글꼴의 유니코드 표를 읽을 수 없습니다.')
    segments = unpack_from('>H', font, table + 6)[0] // 2
    fmt = '>' + str(segments) + 'H'
    ends = unpack_from(fmt, font, table + 14)
    starts = unpack_from(fmt, font, table + 16 + segments * 2)
    deltas = unpack_from(fmt, font, table + 16 + segments * 4)
    ranges = table + 16 + segments * 6
    offsets = unpack_from(fmt, font, ranges)
    result = {}
    for i, first in enumerate(starts):
        for cp in range(first, min(ends[i] + 1, 65535)):
            base = cp
            if offsets[i]:
                address = ranges + 2 * i + offsets[i] + 2 * (cp - first)
                base = unpack_from('>H', font, address)[0]
                if not base:
                    continue
            gid = (base + deltas[i]) & 65535
            if gid:
                result[chr(cp)] = gid
    return result


@lru_cache(maxsize=2)
def _font(extended=False):
    folder = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
    fonts = [('Pretendard-Regular.ttf','Pretendard-Regular'), ('malgun.ttf','MalgunGothic')]
    for file, name in (reversed(fonts) if extended else fonts):
        if not (folder / file).is_file():
            continue
        data = (folder / file).read_bytes()
        tables = {}
        for i in range(unpack_from('>H',data,4)[0]):
            tag, _, offset, _ = unpack_from('>4sIII',data,12+i*16)
            tables[tag] = offset
        # 재배포할 수 없는 폰트 및 비트맵 전용 글꼴은 넣지 않는다.
        if unpack_from('>H',data,tables[b'OS/2']+8)[0] & 0x202:
            continue
        em = unpack_from('>H',data,tables[b'head']+18)[0]
        def scaled(v):
            return round(1000 * v / em)
        bbox = list(map(scaled, unpack_from('>4h',data,tables[b'head']+36)))
        ascent, descent = map(scaled, unpack_from('>hh',data,tables[b'hhea']+4))
        n = unpack_from('>H',data,tables[b'hhea']+34)[0]
        advances = [scaled(unpack_from('>H',data,tables[b'hmtx']+4*i)[0]) for i in range(n)]
        glyphs = _glyphs(data,tables[b'cmap'])
        widths = {c:advances[min(gid,n-1)] for c,gid in glyphs.items()}
        return name, data, bbox, ascent, descent, glyphs, widths
    raise ValueError('이 PC에 맑은 고딕 또는 Pretendard Regular 글꼴이 필요합니다.')


def _dict(**items):
    result = DictionaryObject()
    for k,v in items.items():
        # TextStringObject는 str의 하위 형식이다. Registry·Ordering은 이름이 아닌 PDF 문자열이어야 한다.
        if type(v) is str:
            v = NameObject('/'+v)
        elif type(v) is int:
            v = NumberObject(v)
        result[NameObject('/'+k)] = v
    return result


def _stream(writer, data, font=False):
    obj = DecodedStreamObject()
    obj.set_data(data)
    obj = obj.flate_encode(level=3)
    if font:
        obj[NameObject('/Length1')] = NumberObject(len(data))
    return writer._add_object(obj)


def _embed(writer, target, chars, face):
    name,data,bbox,asc,desc,glyphs,widths = face
    descriptor = _dict(Type='FontDescriptor',FontName=name,Flags=4,
        FontBBox=ArrayObject(map(NumberObject,bbox)),ItalicAngle=0,Ascent=asc,Descent=desc,
        CapHeight=asc,StemV=80,FontFile2=_stream(writer,data,font=True))
    info = _dict(Registry=TextStringObject('Adobe'),Ordering=TextStringObject('Identity'),Supplement=0)
    # CID와 내장 TrueType의 GID를 일치시켜 외부 뷰어에서 대체 글리프가 표시되지 않게 한다.
    ordered=sorted((int(cid,16),c) for c,cid in chars.items())
    mapping=NameObject('/Identity')
    if any(cid!=glyphs[c] for cid,c in ordered):
        # 하나의 GID로 여러 문자를 출력하는 경우에만 별도 글리프 맵을 쓴다.
        indices=bytearray(2*(max(cid for cid,c in ordered)+1))
        for cid,c in ordered:indices[2*cid:2*cid+2]=pack('>H',glyphs[c])
        mapping=_stream(writer,bytes(indices))
    advances=ArrayObject()
    last=-2
    for cid,c in ordered:
        if cid!=last+1:
            run=ArrayObject()
            advances.extend((NumberObject(cid),run))
        run.append(NumberObject(widths[c]))
        last=cid
    font = _dict(Type='Font',Subtype='CIDFontType2',BaseFont=name,CIDSystemInfo=info,
        FontDescriptor=writer._add_object(descriptor),CIDToGIDMap=mapping,W=advances)
    unicode = [' /CIDInit /ProcSet findresource begin 12 dict begin begincmap',
        '/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def',
        '/CMapName /Adobe-Identity-UCS def /CMapType 2 def',
        '1 begincodespacerange <0000> <FFFF> endcodespacerange']
    pairs = [f'<{cid:04X}> <{c.encode("utf-16-be").hex().upper()}>' for cid,c in ordered]
    for i in range(0,len(pairs),100):
        group = pairs[i:i+100]
        unicode.extend([f'{len(group)} beginbfchar',*group,'endbfchar'])
    unicode.append('endcmap CMapName currentdict /CMap defineresource pop end end')
    target.update(_dict(Type='Font',Subtype='Type0',BaseFont=name,Encoding='Identity-H',
        DescendantFonts=ArrayObject([writer._add_object(font)]),
        ToUnicode=_stream(writer,'\n'.join(unicode).encode('ascii'))))


def _format(value, label=''):
    if type(value) in (float,int):
        return amount(value, digits_for(label,value))
    if value is None or value=='':
        return '—'
    return unicodedata.normalize('NFC',str(value)).replace('\r\n','\n').replace('\r','\n').replace('\t',' ')


class _Report:
    def __init__(self, report):
        self.report = report
        self.writer = PdfWriter()
        self.writer.pdf_header = "%PDF-1.7"
        self.writer.add_metadata({'/Title':report['title'], '/Author':'에코에너지원'})
        self.face = _font()
        # 표에 한자가 있으면 한자 수록 범위가 더 넓은 글꼴을 선택한다.
        chars = set(str([report[k] for k in ('title','criteria','metrics','headers','note')]))
        for row in report['rows']:
            for cell in row:
                if isinstance(cell, str):
                    chars.update(cell)
        if chars - self.face[-1].keys():
            other = _font(extended=True)
            if len(chars - other[-1].keys()) < len(chars - self.face[-1].keys()):
                self.face = other
        self.widths = self.face[-1]
        self.chars = {}
        self._used_gids=set()
        self._alias_gid=max(self.face[-2].values())
        self.font = DictionaryObject()
        self.resources = _dict(Font=_dict(F1=self.writer._add_object(self.font)))
        total = sum(report['widths'])
        self.columns = [INNER*w/total for w in report['widths']]
        self.commands = []
        self.page_count = 0

    def width(self, s, pt):
        return sum(self.widths[c] for c in s) * pt / 1000

    def lines(self, s, space, pt):
        """실제 글꼴 전진 폭으로 줄을 나누고 원문의 명시적 줄바꿈도 보존한다."""
        result = []
        for line in _format(s).split('\n'):
            line = ''.join(c if c in self.widths else f'[U+{ord(c):04X}]' for c in line)
            while self.width(line,pt) > space:
                n = br = 0
                for j,c in enumerate(line):
                    n += self.widths[c]
                    if n*pt/1000 > space:
                        break
                    if c in ' /·~':
                        br = j+1
                k = br if br>=j*.45 and br>0 else max(1,j)
                result.append(line[:k].rstrip())
                line = line[k:].lstrip()
            result.append(line)
        return result

    def rect(self, x, y, w, h, color):
        self.commands.append(f'{color} rg {x:.2f} {H-y-h:.2f} {w:.2f} {h:.2f} re f')

    def text(self, x, y, s, pt=10, ink=INK, bold=False, align='left'):
        if not s:
            return
        if align!='left':
            x -= self.width(s,pt) * (1 if align=='right' else .5)
        for c in s:
            if c not in self.chars:
                code=self.face[-2][c]
                if code in self._used_gids:
                    self._alias_gid+=1
                    if self._alias_gid>65535:
                        raise ValueError('보고서에 사용한 글자가 너무 많습니다. 기간을 나눠 다시 작성하세요.')
                    code=self._alias_gid
                self._used_gids.add(code)
                self.chars[c] = f'{code:04X}'
        encoded = ''.join(self.chars[c] for c in s)
        stroke = f'{ink} RG {pt*.033:.2f} w 2 Tr' if bold else '0 Tr'
        self.commands.append(f'BT /F1 {pt:.2f} Tf {ink} rg {stroke} {x:.2f} {H-y:.2f} Td <{encoded}> Tj ET')

    def paragraph(self, text, pt, y, bold=False):
        for line in self.lines(text,INNER-1,pt):
            self.text(M,y+pt,line,pt,INK if bold else MUTED,bold)
            y += pt*1.38
        return y

    def summary(self, y):
        metrics = self.report['metrics']
        if not metrics:
            return y
        width = INNER/len(metrics)
        values = [(self.lines(k,width-24,9.5),self.lines(v,width-24,13)) for k,v in metrics]
        height = 16+max(len(k)*13+len(v)*18 for k,v in values)
        self.rect(M,y,INNER,height,'0.93 0.96 0.97')
        for i,(name,value) in enumerate(values):
            x = M+i*width
            if i:
                self.rect(x,y+8,.55,height-16,'0.77 0.83 0.85')
            yy = y+17
            for line in name:
                self.text(x+12,yy,line,9.5,MUTED)
                yy += 13
            for line in value:
                self.text(x+12,yy+4,line,13,TEAL,True)
                yy += 18
        return y+height+13

    def start(self):
        self.page_count += 1
        self.commands = []
        self.text(M,28,'에코에너지원',10,TEAL,True)
        self.text(W-M,28,f'{self.page_count} 쪽',9,MUTED,align='right')
        y = self.paragraph(self.report['title'],18 if self.page_count==1 else 13,37,True)
        if self.page_count==1:
            if self.report['criteria']:
                y = self.paragraph(self.report['criteria'],10,y+4)
            y = self.summary(y+12)
        else:
            y += 10
        heads = [self.lines(k,w-10,9.5) for k,w in zip(self.report['headers'],self.columns)]
        height = 14+max(map(len,heads))*13
        self.rect(M,y,INNER,height,'0.11 0.20 0.29')
        x = M
        for lines,w in zip(heads,self.columns):
            for i,line in enumerate(lines):
                self.text(x+w/2, y+(height-13*len(lines))/2+10+i*13,line,9.5,PAPER,True,'center')
            x += w
        self.y = y+height
        self.top = self.y
        self.notes = self.lines(self.report['note'],INNER,9)
        self.bottom = H-31-len(self.notes)*12.4
        if self.y+26>self.bottom:
            raise ValueError('검색 조건이 너무 깁니다. 짧게 줄인 후 다시 실행하세요.')

    def finish(self):
        self.rect(M,self.bottom+5,INNER,.5,'0.75 0.79 0.81')
        for i,s in enumerate(self.notes):
            self.text(M,self.bottom+20+i*12.4,s,9,MUTED)
        page = self.writer.add_blank_page(W,H)
        page[NameObject('/Resources')] = self.resources
        page[NameObject('/Contents')] = _stream(self.writer,'\n'.join(self.commands).encode('ascii'))

    def row(self, row, idx):
        columns = []
        for val,w,label in zip(row,self.columns,self.report['headers']):
            numeric = isinstance(val,(float,int))
            pt = 10
            if numeric:
                val = _format(val,label)
                pt = max(8,min(pt,(w-9)*1000/self.width(val,1000)))
            lines = self.lines(val,w-9,pt)
            columns.append((lines,w,pt,numeric))
        count = max(len(c[0]) for c in columns)
        offset = 0
        while offset<count:
            capacity = int((self.bottom-self.y-12)//14)
            if capacity<1 or (offset==0 and count>capacity and self.y>self.top):
                self.finish()
                self.start()
                continue
            n = min(count-offset,capacity)
            h = n*14+12
            if idx%2:
                self.rect(M,self.y,INNER,h,'0.96 0.97 0.98')
            x = M
            for lines,w,pt,numeric in columns:
                visible = lines[offset:offset+n]
                y = self.y+(h-len(visible)*14)/2+10.5
                for i,s in enumerate(visible):
                    self.text(x+w-4.5 if numeric else x+w/2,y+i*14,s,pt,
                              align='right' if numeric else 'center')
                x += w
            self.y += h
            self.rect(M,self.y-.4,INNER,.4,'0.83 0.86 0.89')
            offset += n

    def write(self, path):
        self.start()
        for i,row in enumerate(self.report['rows']):
            self.row(row,i)
        self.finish()
        _embed(self.writer,self.font,self.chars,self.face)
        with Path(path).open('wb') as f:
            self.writer.write(f)
        self.writer.close()


def pdf(path,report):
    """검색 결과를 원래 순서대로 저장한다. 표의 단위와 집계 범위는 보고서 정의를 따른다."""
    _Report(report).write(path)
