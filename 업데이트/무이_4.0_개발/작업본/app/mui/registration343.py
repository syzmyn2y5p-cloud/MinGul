"""목재생산업 등록증을 명의별 한 장으로 인쇄한다. 등록증 원본 그림은 변경하지 않는다."""
from io import BytesIO
import hashlib
from pathlib import Path
import re
from lxml import etree as E
from PIL import Image, ImageOps
from .xlsxbook import Q, A, XDR, CT, PKG, RNS, NS, Sheet, Book
from . import companies, readers
from .ledger import Source

# 14번 양식의 등록증 그림과 원장 PDF에서 상호·대표·등록번호를 대조했다.
# 샘플 제목이나 사업자번호로 등록번호를 채우지 않는다. 사본이 교체되면 다시 판독한다.
_LOG='register_log'
_SAW='register_saw'
_HEADERS={
    '53fc277ae577ae7aa4af6cb6492f1c0997d356501b9ed8458a660f08e4f087cf': ('대현개발', _LOG, '(주)대현개발', '추명석', '467000090201800005'),
    '2ebf430881bfc12e9778577b73cf039974324a29fb8368e181559e267a590508': ('강현우드', _LOG, '(유)강현우드', '나명균', '464000090201700005'),
    '82040f78f0e8e21061453ebf170c9556d535b960926340d3d6453848d5a78097': ('대한이앤이', _LOG, '(유)대한이앤이', '유희권', '467000090202100003'),
    'c6f510968424743afbf94d491c2d223de149e6b3afcf69faec48ec0b082fd2fe': ('디에스', _LOG, '주식회사 디에스', '이동수', '470000090201500003'),
    '2bdbb4d9fdae22538c333c8f6c3ddee5121e334570b43f1c0382758948a56faa': ('삼정임산', _LOG, '삼정임산 주식회사', '이지헌', '2026-07'),
    '5b2b2dd0e71d27c969235c34e132408bd02b9df110fa786785b15123f15c2d04': ('송촌원목', _LOG, '송촌원목', '이재영', '4830000-90-2019-00002'),
    'fc7d748d3e4e656b306db8e80697bf4a970112d5ce40a78e567b646c4be9d724': ('에스제이임업', _LOG, '에스제이임업', '김성용', '557000090202200002'),
    'e9843b2138f034d9457ae04a18a5e48e53ea023da464889adc9655465f4d2c59': ('장원목재', _LOG, '장원목재', '장원석', '547000090201500004'),
    'e76c0a930fd7af74f0cabf809bb783229a640570407ea7dd1b76bcc22becaa18': ('지멧', _LOG, '유한회사 지멧', '여준혁', '467100090202600007'),
    'a06d768f76fd13ce40d93ee735e33ae6f6dd88e8b1c6abdd68deddd0663b6d58': ('전주원목', _LOG, '유한회사 전주원목', '김점석', '464000090201900007'),
    'c6df2b9663f29fe87cc1d493cb6046db48eb396055f979d82b4452afe70199d5': ('포레스트', _SAW, '포레스트 주식회사', '김보미', '467100090202500010'),
    'f255eddce4d2e207a601101db839a4306966641b7aa42f704bb54580993f0fa4': ('전주원목', _LOG, '유한회사 전주원목', '김점석', '464000090201900007'),
    'd9ce2ce7a723810052a4092982fa4f5d5e065d20fd60095d07dac86a3fadff11': ('포레스트', _SAW, '포레스트 주식회사', '김보미', '467100090202500010'),
}
# 13·15번 폴더 별도 사본과 2번 폴더 제재업 원본. 동일한 번호·상호·대표를 대조한 파일만 연결.
_HEADERS['4975f7f0cad122c5d545fa79d0d7592b51236f31d0c7ad4bca9ae1fff5d2101d']=_HEADERS['2ebf430881bfc12e9778577b73cf039974324a29fb8368e181559e267a590508']
_HEADERS['52172da7ea778d1937c18b780b9da35ae4adcc01c98758862cc6a11b594cb8ed']=_HEADERS['5b2b2dd0e71d27c969235c34e132408bd02b9df110fa786785b15123f15c2d04']
_HEADERS['d63cdc7f478284f0ee0448bdf127b30dff7c4a7e4e2d0a555763455cacd47c4a']=_HEADERS['e9843b2138f034d9457ae04a18a5e48e53ea023da464889adc9655465f4d2c59']
_HEADERS['96d7803a01f698a631f46cf3e3f0f20f9d467b46e57dbe89801c20482ff1428c']=_HEADERS['53fc277ae577ae7aa4af6cb6492f1c0997d356501b9ed8458a660f08e4f087cf']
_HEADERS['8faf79c12ee4c5384a3c9d0723236d85d01cea89690e2217b4f57b65adf8c646']=_HEADERS['2bdbb4d9fdae22538c333c8f6c3ddee5121e334570b43f1c0382758948a56faa']
_HEADERS['703014516106041ca9c48d272e77417767aa0abf056a17744ac2ebbe99caa750']=_HEADERS['fc7d748d3e4e656b306db8e80697bf4a970112d5ce40a78e567b646c4be9d724']
_HEADERS['6a0f9872698a3db95883cada4bce48f6e88ef602da483078e6780bcd87c24d87']=_HEADERS['e76c0a930fd7af74f0cabf809bb783229a640570407ea7dd1b76bcc22becaa18']
_HEADERS['303d1886763abe508493520383f879a1877269d868f9c36a7a74b23746c44948']=_HEADERS['d9ce2ce7a723810052a4092982fa4f5d5e065d20fd60095d07dac86a3fadff11']
_HEADERS.update({
    '8374ec29c566aa1c60e01c3a71aca2c4152e5bcb887b128ac107e2d074f8f112': ('영광산업', 'register_log', '㈜영광산업', '김진영', '순천 2016-01'),
    '58ea5cf02da5f41160d2b229216043cf05fb61211c6d7f23014ad79e3eeb567e': ('포레스트', 'register_log', '포레스트', '김보미', '2026-09'),
    '8af13d1fa1387c30dfe2628d2dde2ecdc0f4c071cac94ffd1d944f4ebdf2543f': ('삼정임산', 'register_saw', '삼정임산 주식회사', '이지헌', '2026-08'),
    'b87fba2cd0525c8062a84ff60465dcc3cd5c724e4883799ac6491f7444ea95ec': ('에스제이임업', 'register_saw', '에스제이임업', '김성용', '557000090202300001'),
    'caeb4d88c0b85ddc17eb5d450daa9febd9dcc6989e3a9a2e9446d8f8b5660602': ('이도에코곡성', 'register_saw', '이도에코곡성 주식회사', '이강영', '486000090202500003'),
    '557f7d3d1b93b8f4d61dfd4bc9e973327d7b4998aee9e634a540bd03cd9ca3dd': ('천년원목', 'register_log', '천년원목', '정성택', '470000090202200002'),
    '3d8b3055a70b1ff031053dcde1b28727f18da27084d4fd724ea0ea61c2b059c0': ('퍼스트에너지', 'register_log', '주식회사 퍼스트에너지', '김선중', '363000090202600002'),
    '358ae88a87d5c42ad03021fb5f6507bd94701d695363cd3936b59f4defdb56bd': ('형제원목', 'register_log', '형제원목', '이명순', '464000090201400008'),
})
_REVIEW={
    'efe65c5a5349f7de90ecbf5be09fbed29d30732a65e49e5f4492b43785979d75':'유로특장 샘플은 제재업(4종)에 체크되어 있습니다.',
    '4f92c74284912562539ae98daac3aa3bd6c00886470196bc786df6948002b43b':'으뜸산업 샘플 등록증에 법인명(상호)이 비어 있습니다.',
    '53e883abc9de0dff0bcbd0c346b0d6354f0477c9c56ca52fe0b7b193ba7c4f28':'코시플러스 샘플의 제목은 제재업, 업종은 원목생산업입니다.',
}

_REVIEW['7fb5a2ef1a61b6aba921f90527155790ecd7aa048349e7c89a85c2707a4f21c9']=_REVIEW['4f92c74284912562539ae98daac3aa3bd6c00886470196bc786df6948002b43b']
_REVIEW['366d756f2fc737828f0511bb37fdfb8417ce87fdf44c0adf5ed025e832e8a1be']=_REVIEW['4f92c74284912562539ae98daac3aa3bd6c00886470196bc786df6948002b43b']
_REVIEW['e978c5e871f0f44ac7a1d077c523092585986a4404acff48ba1f7da3ea00e056']=_REVIEW['53e883abc9de0dff0bcbd0c346b0d6354f0477c9c56ca52fe0b7b193ba7c4f28']

def _xml(tree):
    return E.tostring(tree,encoding='UTF-8',xml_declaration=True,standalone=True)

def _verified(doc):
    token=getattr(doc,'sha256',None)
    if token in _HEADERS:
        return _HEADERS[token][:2]
    if token:
        for owner,meta in companies.COMPANIES.items():
            for k,data in (meta.get('documents') or {}).items():
                if k in ('register_log','register_saw') and token==data.get('sha256'):
                    return owner,k
    return None,None

def classify(doc,group,kind):
    if doc.suffix not in ('.pdf','.jpg','.jpeg','.png'):
        return group,kind
    known=_verified(doc)[1]
    if known:
        return 'other',known
    if not kind.startswith('register') and group!='other':
        return group,kind
    title=re.sub(r'\s+','',doc.page_text(0) if getattr(doc,'pages',None) else (doc.text or ''))[:350]
    if '등록증' not in title and '등록증' not in doc.name:
        return group,kind
    # 두 업종이 모두 인쇄된 체크 양식에서는 첫 번째 단어를 업종으로 단정하지 않는다.
    for t in (title,doc.name):
        hit=set(re.findall(r'(?:목재생산업[（(]|\[[vV✓√✔]\]|[☑■])\s*(원목생산업|제재업)',t))
        if not hit:hit=set(re.findall('원목생산업|제재업',t))
        if len(hit)==1:
            return 'other','register_log' if '원목생산업' in hit else 'register_saw'
    if '원목생산업' in title and '제재업' in title:
        return 'other',''
    return group,kind

def _read(path):
    """등록증 원본 1쪽만 로컬에서 판독한다. 명의나 업종을 파일명에서 유추하지 않는다."""
    path=Path(path)
    if path.suffix.lower()=='.pdf':
        pages=readers.pdf_pages(path)
        text=pages[0]['text'] if pages else ''
        if _trade(text) and _company_name(text):
            return text
        image=readers.render_page(path,0,160)
    else:
        with Image.open(path) as im:
            image=ImageOps.exif_transpose(im).convert('RGB')
    image.thumbnail((1800,2400))
    return (readers.ocr_images([image]) or [''])[0]

def _trade(text):
    t=re.sub(r'\s+','',text or '')[:800]
    if '등록증' not in t or '목재생산업' not in t:
        return ''
    kinds=set(re.findall(r'(?:목재생산업[（(]|\[[vV✓√✔]\]|[☑■]|(?:업종|목재생산업의종류)[:：])(?:\s*)(원목생산업|제재업)',t))
    if not kinds:
        kinds=set(re.findall('원목생산업|제재업',t))
    return _LOG if kinds=={'원목생산업'} else _SAW if kinds=={'제재업'} else ''

def compatible(path,owner,kind=_LOG,text=''):
    """같은 폴더의 타사 사본·다른 업종·미확인은 자동 연결하지 않는다."""
    if not owner:
        return False
    try:
        token=hashlib.sha256(Path(path).read_bytes()).hexdigest()
        if token in _HEADERS:
            key,k=_HEADERS[token][:2]
            return k==kind and _clean(key)==_clean(owner)
        if token in _REVIEW:
            return False
        content=text if _trade(text) and _company_name(text) else _read(path)
        return _trade(content)==kind and _company_name(content)==_clean(owner)
    except (OSError,ValueError,RuntimeError,IndexError,TypeError):
        return False

def matches(doc,kind,owner):
    return (doc.in_scope and doc.subtype==kind and doc.suffix in ('.pdf','.jpg','.jpeg','.png')
            and compatible(doc.path,owner,kind,_text(doc)))

def _text(doc):
    return (doc.page_text(0) if getattr(doc,'pages',None) else '') or getattr(doc,'text','') or ''

def _clean(text):
    return re.sub(r'주식회사|유한회사|[㈜㈲]|\([주유]\)|\s+', '', str(text or ''))

def _company_name(text):
    m=re.search(r'(?:법인명(?:\(상호\))?|상호)(?:명)?[:：]?(.*?)(?=(?:3[.])?대표자)',re.sub(r'\s+','',text))
    return _clean(m[1]) if m else ''

def _fields(owner,kind,token,text=''):
    record=_HEADERS.get(token)
    if record and _clean(record[0])==_clean(owner) and record[1]==kind:
        return record[2:]
    # 대표자 생년월일, 법인번호, 사업자등록번호는 등록번호가 아니다.
    flat=re.sub(r'\s+', '', text[:1300])
    rep=re.search(r'대표자(?:성명)?(?:\(생년월일\))?[:：]([가-힣]{2,5})(?=[(0-9])',flat)
    no=re.search(r'(?<!사업자)(?<!법인)등록번호[:：]?제([0-9-]{3,26})호',flat)
    number=no[1] if no and not re.fullmatch(r'\d{3}-?\d{2}-?\d{5}|\d{6}-?\d{7}', no[1]) else ''
    return companies.label(owner) or '', rep[1] if rep else '', number

def _record(case,sheet,kind,role,owner,source,token,text='',status='서식근거'):
    ck='reg.'+kind
    if not hasattr(case,'_reg345'):
        case._reg345={}
    company,rep,number=_fields(owner,kind,token,text)
    case._reg345[sheet]=(company,rep,number,role)
    if sheet not in ('3.원목생산업','3-1.제재업'):
        ck='attach.'+sheet
    if not token:
        return
    if token not in _HEADERS and text:
        case.L.note(f'{sheet} · 첨부 등록증에서 읽은 대표명·등록번호를 사본과 대조하세요.', '확인')
    for key,val,label,cell in [('company',company,'상호','A2'),('rep',rep,'대표자','A2'),('number',number,'등록번호','A3')]:
        title=f'{role} {"원목생산업" if kind==_LOG else "제재업"} {label}'
        if val:
            case.L.put(ck+'.'+key,val,title,source,status=status)
            case.L.target(ck+'.'+key,sheet+'!'+cell)
        else:
            case.L.missing(ck+'.'+key,title,f'{sheet} 등록증 원본의 {label}을 확인하세요.')
    registered=companies.value(owner,'contract','collectorRep')
    if registered and rep and _clean(registered)!=_clean(rep):
        case.L.note(f'{sheet} · 등록증의 대표자와 거래처 원장이 다릅니다. 최신 사본을 확인하세요.', '충돌')

def _photos(book,sheet):
    return [p for p in book.pictures(sheet) if p['media'] and not re.search(
        '직인|도장|로고|seal|stamp|logo',p['name'] or '',re.I)]

def _sample(case,book,sheet,owner,kind):
    from . import cert_templates as ct
    def find(src,filename):
        for p in _photos(src,sheet):
            data=src.raw(p['media'])
            token=hashlib.sha256(data).hexdigest()
            if token in _HEADERS and _clean(_HEADERS[token][0])==_clean(owner) and _HEADERS[token][1]==kind:
                return data,p['media'].rsplit('.',1)[-1].lower(),Source(filename,sheet+' 시트의 등록증',sha256=token),'','서식근거'
            if token in _REVIEW and _clean(owner) in _REVIEW[token]:
                case.L.note(_REVIEW[token]+' 별도 등록증을 확인하세요.', '확인')
    # 수집자 양식에 다른 유통자를 지정해도 유통자 자신의 등록증만 찾는다.
    current=find(book,Path(getattr(case,'source','양식')).name)
    if current:
        return current
    for name,expected in set(ct.CONVERTED.values()):
        if ct.vendor_name(name)!=_clean(owner):
            continue
        path=ct.SAMPLE_DIR/name
        if path.is_file() and ct.digest(path)==expected:
            return find(Book(str(path)),name)

def _folder_copy(case,owner,kind):
    """공통 양식에 사본이 없는 업체는 13·15번 업체 폴더에서 본문을 대조한 등록증만 연결한다."""
    from . import library
    found={}
    for root in library.roots():
        top=Path(root)
        if not re.match(r'^(?:13|15)\.',top.name):
            continue
        for folder in top.iterdir():
            if not folder.is_dir() or _clean(folder.name)!=_clean(owner):
                continue
            for p in folder.rglob('*등록*'):
                if (p.suffix.lower() not in library.IMG_EXT or not re.search('생산업|제재업',p.name)
                        or not p.is_file()):
                    continue
                try:
                    token=hashlib.sha256(p.read_bytes()).hexdigest()
                except OSError:
                    case.L.note(f'{p.name} 등록증 파일을 읽지 못했습니다.', '확인')
                    continue
                if token in _HEADERS:
                    key,k,*_= _HEADERS[token]
                    if _clean(key)==_clean(owner) and kind==k:
                        found[token]=dict(path=p,title=p.name)
    if len(found)==1:
        return next(iter(found.values()))
    if found:
        case.L.note(f'{owner}의 등록증 사본이 여러 개입니다. 최신 등록증을 첨부하세요.', '확인')

def _source(case,book,sheet,owner,kind):
    if not owner:
        return
    candidates=[d for d in case.docs if d.in_scope and d.subtype==kind]
    docs=[d for d in candidates if matches(d,kind,owner)]
    for d in candidates:
        if d not in docs:
            case.L.note(f'{d.name} · {sheet}의 업체 또는 업종과 대조되지 않아 별도 확인이 필요합니다.', '확인')
    if len(docs)>1:
        case.L.note(f'{sheet} · 같은 명의의 등록증이 여러 건입니다. 첫 첨부본과 변경 여부를 확인하세요.', '확인')
    item=companies.document(owner,kind)
    if item and not compatible(item['path'],owner,kind):
        case.L.note(f'{sheet} · 원장 사본 명의 또는 업종을 다시 확인하세요.', '확인')
        item=None
    if not docs and not item:
        sample=_sample(case,book,sheet,owner,kind)
        if sample:
            return sample
        try:
            item=_folder_copy(case,owner,kind)
        except OSError:
            case.L.note(f'{sheet} · 등록증 자료 폴더를 읽지 못했습니다.', '확인')
            item=None
        if not item:
            return
    doc=docs[0] if docs else None
    path=Path(doc.path if doc else item['path'])
    token=hashlib.sha256(path.read_bytes()).hexdigest()
    if (token in _REVIEW or (token in _HEADERS and
            (_clean(_HEADERS[token][0])!=_clean(owner) or _HEADERS[token][1]!=kind))):
        case.L.note(_REVIEW.get(token,'등록증의 상호 또는 업종이 다릅니다.'),'확인')
        return
    if path.suffix.lower()=='.pdf':
        img=readers.render_page(path,0,170)
    else:
        with Image.open(path) as image:
            img=ImageOps.exif_transpose(image).convert('RGB')
    data,_=readers.image_bytes(img)
    src=Source(doc.name if doc else item['title'],'1쪽',sha256=token)
    text=_text(doc) if doc else ''
    if token not in _HEADERS and not (_trade(text) and _company_name(text)):
        text=_read(path)
    return data,'jpeg',src,text, '확인' if doc else '서식근거'

def attach_cert(case,book):
    distributor=getattr(case,'distributor_key',None)
    jobs=[('3.원목생산업',_LOG,distributor or getattr(case,'collector_key',None),'유통자' if distributor else '수집자'),
          ('3-1.제재업',_SAW,companies.FOREST,'공급처')]
    case._reg345={}
    for sheet,kind,owner,role in jobs:
        _new(book,sheet)
        book.set_state(sheet,'visible')
        label=role+' '+sheet.split('.')[-1]+' 등록증'
        src=_source(case,book,sheet,owner,kind)
        for p in reversed(_photos(book,sheet)):
            book.remove_picture(sheet,p['index'])
        if src:
            data,ext,source,text,status=src
            book.add_picture(sheet,data,ext,0,3,5000000,7000000,name=label)
            case.L.put('reg.'+kind,source.file,label,source,status=status,
                       note='보관 사본입니다. 발급 이후 변경 사항을 확인하세요.' if status=='서식근거' else '')
            case.L.target('reg.'+kind,sheet)
            _record(case,sheet,kind,role,owner,source,source.sha256,text,status)
        else:
            case.L.missing('reg.'+kind,label,f'{companies.label(owner) or role} 명의의 {label} 사본을 첨부하세요.')
            _record(case,sheet,kind,role,owner,None,'')
        if hasattr(case,'checks'):
            case.checks.append((label,companies.label(owner) or '명의 확인',source.file if src else '등록증 확인 필요'))


def _style(book,bg,ink,size):
    st=book._styles()
    fonts,fills,xfs=[st.find(Q(n)) for n in ('fonts','fills','cellXfs')]
    font=E.SubElement(fonts,Q('font'))
    E.SubElement(font,Q('b'))
    E.SubElement(font,Q('sz'),val=str(size))
    E.SubElement(font,Q('color'),rgb='FF'+ink)
    E.SubElement(font,Q('name'),val='맑은 고딕')
    fill=E.SubElement(E.SubElement(fills,Q('fill')),Q('patternFill'),patternType='solid')
    E.SubElement(fill,Q('fgColor'),rgb='FF'+bg)
    E.SubElement(fill,Q('bgColor'),indexed='64')
    xf=E.SubElement(xfs,Q('xf'),numFmtId='0',fontId=str(len(fonts)-1),fillId=str(len(fills)-1),
        borderId='0',xfId='0',applyFont='1',applyFill='1',applyAlignment='1')
    E.SubElement(xf,Q('alignment'),horizontal='center',vertical='center',shrinkToFit='1')
    for g in (fonts,fills,xfs):
        g.set('count',str(len(g)))
    book.put('xl/styles.xml',_xml(st))
    return str(len(xfs)-1)

def _new(book,name):
    if book.has_sheet(name):
        return
    ids=book.workbook.find(Q('sheets'))
    n=max(int(x.get('sheetId')) for x in ids)+1
    while book.has_part(f'xl/worksheets/sheet{n}.xml') or f'rIdReg{n}' in book.wb_rels:
        n+=1
    rid=f'rIdReg{n}'
    part=f'xl/worksheets/sheet{n}.xml'
    sh=E.SubElement(ids,Q('sheet'),name=name,sheetId=str(n))
    sh.set('{%s}id'%RNS,rid)
    rp='xl/_rels/workbook.xml.rels'
    rels=E.fromstring(book.raw(rp))
    book.wb_rels[rid]=E.SubElement(rels,'{%s}Relationship'%PKG,Id=rid,Type=RNS+'/worksheet',Target=part[3:])
    book.put(rp,_xml(rels))
    ct=E.fromstring(book.raw('[Content_Types].xml'))
    E.SubElement(ct,'{%s}Override'%CT,PartName='/'+part,ContentType='application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml')
    book.put('[Content_Types].xml',_xml(ct))
    root=E.Element(Q('worksheet'),nsmap={None:NS,'r':RNS})
    E.SubElement(root,Q('dimension'),ref='A1:J47')
    E.SubElement(E.SubElement(root,Q('sheetViews')),Q('sheetView'),workbookViewId='0')
    E.SubElement(root,Q('sheetFormatPr'),defaultRowHeight='15')
    E.SubElement(root,Q('sheetData'))
    E.SubElement(root,Q('pageMargins'))
    book.put(part,_xml(root))
    book.sheets[name]=Sheet(book,name,part,'visible')
    book.sheet_order.append(name)
    book._wb_dirty=True

def _print(book,sh):
    area=book.workbook.find(Q('definedNames'))
    if area is None:
        area=E.Element(Q('definedNames'))
        calc=book.workbook.find(Q('calcPr'))
        if calc is not None:
            calc.addprevious(area)
        else:
            book.workbook.append(area)
    i=str(book.sheet_order.index(sh.name))
    addr=next((x for x in area if x.get('localSheetId')==i and x.get('name')=='_xlnm.Print_Area'),None)
    if addr is None:
        addr=E.SubElement(area,Q('definedName'),localSheetId=i,name='_xlnm.Print_Area')
    addr.text="'"+sh.name.replace("'","''")+"'!$A$1:$J$47"
    book._wb_dirty=True
    root=sh.tree
    pm=root.find(Q('pageMargins'))
    if pm is None:
        pm=E.Element(Q('pageMargins'))
        nxt=next((x for x in root if x.tag in (Q('pageSetup'),Q('headerFooter'),Q('drawing'))),None)
        nxt.addprevious(pm) if nxt is not None else root.append(pm)
    opt=root.find(Q('printOptions'))
    if opt is None:
        opt=E.Element(Q('printOptions'))
        pm.addprevious(opt)
    opt.attrib.update({'horizontalCentered':'1','verticalCentered':'1','gridLines':'0'})
    pm.attrib.update(dict(left='.30',right='.30',top='.32',bottom='.32',header='.10',footer='.10'))
    sh.fit_one_page()
    setup=root.find(Q('pageSetup'))
    setup.attrib.pop('scale',None)
    setup.attrib.update({'paperSize':'9','orientation':'portrait'})

def _position(book,sh,pic):
    part=book.drawing_of(sh.name)
    tree=E.fromstring(book.raw(part))
    x=lambda n:'{%s}%s'%(XDR,n)
    a=lambda n:'{%s}%s'%(A,n)
    anchors=[t for t in tree if t.tag in (x('oneCellAnchor'),x('twoCellAnchor'),x('absoluteAnchor'))]
    orig=anchors[pic['index']]
    # 그림을 A4:J47 병합 셀의 네 모서리에 고정한다. 페이지 배율이 바뀌어도 잘리지 않는다.
    cx=sum(sh.col_emu(i) for i in range(1,11))
    cy=sum(sh.row_emu(i) for i in range(4,48))
    top=sum(sh.row_emu(i) for i in range(1,4))
    anchor=E.Element(x('twoCellAnchor'),editAs='twoCell')
    for tag,col,row in [('from',0,3),('to',10,47)]:
        marker=E.SubElement(anchor,x(tag))
        for attr,value in (('col',col),('colOff',0),('row',row),('rowOff',0)):
            E.SubElement(marker,x(attr)).text=str(value)
    obj=orig.find(x('pic'))
    if obj is None:
        raise ValueError('등록증 그림 개체를 확인하세요.')
    anchor.append(obj)
    for src in obj.iter(a('srcRect')):
        src.attrib.clear()
    for off in obj.iter(a('off')):
        off.attrib.update(dict(x="0",y=str(top)))
    for ext in obj.findall('.//'+a('xfrm')+'/'+a('ext')):
        ext.attrib.update(dict(cx=str(cx),cy=str(cy)))
    client=orig.find(x('clientData'))
    if client is None:
        client=E.Element(x('clientData'))
    client.set('fPrintsWithSheet','1')
    anchor.append(client)
    tree.replace(orig,anchor)
    book.put(part,_xml(tree))

def _layout(case,book,sheet,kind,owner,styles):
    if not book.has_sheet(sheet) or book[sheet].state!='visible':
        return
    sh=book[sheet]
    photos=_photos(book,sheet)
    main=max(photos,default=None,key=lambda p:(p['ext'] or (0,0))[0]*(p['ext'] or (0,0))[1])
    # 정규 양식은 그림만 있다. 별도 편집된 시트의 문자·수식은 덮지 않는다.
    if any(c.find(Q('f')) is not None or c.find(Q('is')) is not None or c.findtext(Q('v')) for c in sh.tree.iter(Q('c'))):
        case.L.note(f'{sheet} 등록증에 별도 문구가 있어 기존 배치를 유지했습니다.','확인')
        return
    for v in sh.tree.iter(Q('sheetView')):
        v.set('showGridLines','0')
    dm=sh.tree.find(Q('dimension'))
    if dm is not None:
        dm.set('ref','A1:J47')
    for tag in ('cols','mergeCells','rowBreaks','colBreaks'):
        for el in sh.tree.findall(Q(tag)):
            sh.tree.remove(el)
    cols=E.Element(Q('cols'))
    sh.sheet_data.addprevious(cols)
    # 사본 가로세로비에 맞춰 셀 크기를 조정하고 문서 내용을 자르지 않는다.
    ratio=.707
    if main:
        with Image.open(BytesIO(book.raw(main['media']))) as img:
            ratio=img.width/img.height
    width=min(738,984*ratio)
    height=min(984,738/ratio)
    E.SubElement(cols,Q('col'),min='1',max='10',width=str(round(width/book.max_digit_width()/10,3)),customWidth='1')
    for i in range(1,48):
        sh.set_row_height(i,32 if i==1 else 24 if i in (2,3) else round(height*.75/44,2))
        sh._row(i).attrib.pop('hidden',None)
    merges=E.Element(Q('mergeCells'),count='4')
    sh.sheet_data.addnext(merges)
    for ref in ('A1:J1','A2:J2','A3:J3','A4:J47'):
        E.SubElement(merges,Q('mergeCell'),ref=ref)
    sh._merged=None
    issuer,rep,number,role=case._reg345[sheet]
    title=f'{role} · 목재생산업({kind}) 등록증'
    company=f'업체명  {issuer or "확인 필요"}     대표자  {rep or "확인 필요"}'
    permit='등록번호  '+(f'제{number}호' if number else '확인 필요')
    for n,(label,style) in enumerate(zip((title,company,permit),styles),1):
        sh.set('A'+str(n),label,exact=True)
        for col in 'ABCDEFGHIJ':
            sh._cell(col+str(n)).set('s',style)
    if main:
        _position(book,sh,main)
    else:
        sh.set('A4',f'{role} 명의의 {kind} 등록증 사본 확인 필요',exact=True)
        sh._cell('A4').set('s',styles[2])
    _print(book,sh)
    sh.dirty=True

def _saw(case,book):
    # 수집신고에는 첨부한 제재업 사본 또는 신청 업체의 확인된 등록증만 넣는다.
    docs=[d for d in case.docs if d.in_scope and d.subtype=='register_saw' and d.suffix in ('.pdf','.jpg','.jpeg','.png')]
    record=companies.document(case.applicant,'register_saw')
    items=[]
    for doc in docs:
        if matches(doc,_SAW,case.applicant):
            items.append((doc.path,doc.name,case.applicant,'확인'))
        else:
            case.L.note(f'{doc.name} · 신청인 명의의 제재업 사본인지 확인할 수 없습니다.', '확인')
    if not items and record and compatible(record['path'],case.applicant,_SAW):
        items.append((record['path'],record['title'],case.applicant,'서식근거'))
    if not items and record:
        case.L.note('신청인 제재업 등록증의 명의나 업종이 원장과 일치하지 않습니다.', '확인')
    if not items and book.has_sheet('제재업'):
        for photo in reversed(_photos(book,'제재업')):
            book.remove_picture('제재업',photo['index'])
        book.set_state('제재업','hidden')
    for n,(path,title,owner,status) in enumerate(items,1):
        name='제재업' if n==1 else '제재업 '+str(n)
        _new(book,name)
        if str(path).lower().endswith('.pdf'):
            img=readers.render_page(path,0,170)
        else:
            with Image.open(path) as source:
                img=ImageOps.exif_transpose(source).convert('RGB')
        data,size=readers.image_bytes(img)
        for p in reversed(book.pictures(name)):
            if not re.search('도장|직인|로고',p['name'] or ''):
                book.remove_picture(name,p['index'])
        book.add_picture(name,data,'jpeg',0,2,5000000,7000000,name='제재업 등록증')
        book.set_state(name,'visible')
        key=f'attachSaw{n}'
        case.L.put(key,title,'제재업 등록증',Source(title,'1쪽'),status=status)
        case.L.target(key,name)
        _collect_header(case,name,owner,_SAW,path,title,status)
        yield name,'제재업',owner

def _collect_header(case,sheet,owner,kind,path,title,status):
    token=hashlib.sha256(Path(path).read_bytes()).hexdigest()
    text=next((_text(d) for d in case.docs if d.sha256==token),'')
    if token not in _HEADERS and not (_trade(text) and _company_name(text)):
        text=_read(path)
    source_status='확인' if status in ('이번 첨부','밍굴컴 자료 폴더') else status
    _record(case,sheet,kind,'신청인',owner,Source(title,'1쪽',sha256=token),token,text,source_status)

def finish(case,book,cert):
    rows=[]
    if cert:
        if not hasattr(case,'_reg345'):
            attach_cert(case,book)
        rows=[('3.원목생산업','원목생산업',getattr(case,'distributor_key',None) or getattr(case,'collector_key',None)),
              ('3-1.제재업','제재업',companies.FOREST)]
    else:
        if getattr(case,'register_basis',None):
            path,title,status=case.register_basis
            _collect_header(case,'원목생산업',case.register_owner,_LOG,path,title,status)
            rows.append(('원목생산업','원목생산업',case.register_owner))
        rows.extend(_saw(case,book))
    if rows:
        styles=(_style(book,'23425E','FFFFFF',16),_style(book,'E3EFF9','193A56',12),
                _style(book,'F2F6F9','193A56',12))
        for sheet,kind,owner in rows:
            _layout(case,book,sheet,kind,owner,styles)
