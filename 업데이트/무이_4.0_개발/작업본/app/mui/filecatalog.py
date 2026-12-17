"""Desktop 업무 파일 목록. 원문 내용 중 검색용 업무 분류어와 문서 구조만 보관한다."""
import collections
from contextlib import closing
import datetime
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import sqlite3
import tempfile
import unicodedata
import threading
import time
import zipfile
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
DESKTOP = Path.home() / 'OneDrive' / 'Desktop'
FOLDERS = {
    1:'1.에코에너지원 자료', 3:'3.에코에너지원 보고', 4:'4.환경 업무',
    5:'5.이맥스시스템,이맥스파워', 6:'6.알디엠산업개발', 8:'8.에스지씨에너지',
    9:'9.CGN 대산전력', 10:'10.한화에너지', 11:'11.계약서', 13:'13.미이용 수집신청서',
    14:'14.미이용 증명서 샘플', 15:'15.미이용 인증서'
}
EXCLUDE = re.compile(r'공인인증|공동인증|서울인증서|인증서백업|인증키|개인키|signcert|signpri|npki|통장|계좌번호|신분증|면허증|연락처|주소록|인사기록|인사관리|이력서|비밀번호|비번|내보험|개인정보|건강검진|병원|진단서|산재|급여|임금대장|연말정산|4대보험|퇴직금|주민(등록|번호)|여권|로그인|보안카드|카드번호|ID.PW|password|[0-9]{6}[- ][1-8][0-9]{6}',re.I)
EXT = {'.pdf','.xlsx','.xls','.xlsm','.xlsb','.ppt','.pptx','.hwp','.hwpx','.csv','.doc','.docx','.zip','.jpg','.png','.jpeg','.tif','.tiff','.bmp','.txt','.dwg','.mp4','.avi','.mov','.heic','.gif','.webp','.dxf','.kml','.kmz','.alz','.egg','.7z'}
TOPICS = {
    '수집허가':r'수집(?:허가|신청|신고|예정)|매목|벌채|재적조서|수량표',
    '증명·인증':r'증명서|증명신청|인증서|적합성|발급신청',
    '계약·수주':r'납품계약|계약서|물품계약|공급계약|수주현황|변경계약|발주서|계약번호|협약서',
    '정산·수금':r'거래명세|세금계산|수금|마감|정산|미지급|인보이스|invoice|매출|기성금|지체상금|납품대금',
    '계량·운송':r'카스|계량|계근|중량표|중량확인|계측|배차|운송|운반비|수불|입고|출하|반출',
    '조달·생산':r'재고|구매|원재료|생산|구입|공정|원가|연료비|조달|제품별',
    '영업·입찰':r'입찰|견적|제안|낙찰|투찰|공고|개찰|모집|영업',
    '배출·환경':r'대기|환경|배출|굴뚝|측정|폐기물|폐수|올바로|자가측정|악취|비산먼지|방지시설|소음|수질|세정수',
    '인허가·행정':r'허가|과태료|신고|공문|인허가|등록증|인가|시행|행정|민원|시정명령|사업자등록|신청서',
    '설비·정비':r'보일러|건조기|파쇄기|분쇄기|선별기|기계|설비|수리|공사|도면|점검',
    '품질·시험':r'성적|품질|함수율|발열량|시험|내구성|검사|샘플',
    '경영·보고':r'보고|현황|계획|실적|회의|일지|제안서|발표|회계|월별|주간'
}
PATTERNS = [(topic,re.compile(pat,re.I)) for topic,pat in TOPICS.items()]
TERMS = re.compile(r'재선충|산불피해|남동발전|남부발전|한화에너지|SGC에너지|에스지씨에너지|이맥스시스템|이맥스파워|대산전력|알디엠산업개발|포레스트|전주원목|강현우드|우드펠릿|목재펠릿|목재칩|우드칩|원목|톱밥|가지목|신고수리|온실가스|유해화학물질|배출시설|방지시설|측정기록|자가측정|부가세|입금|계약금액|문서번호',re.I)

SOURCE_FOLDERS = (1, 3, 4)
ENV_PATTERNS = [(key, re.compile(pattern, re.I)) for key, pattern in {
    '대기·SEMS': r'SEMS|SEEM|대기배출|배출부과금|대기자가|자가측정|미측정|굴뚝|대기오염|방지시설|배출시설|질소산화물|악취',
    '폐기물': r'폐기물|페기장|폐기장|올바로|ALLBARO|폐유|폐합성|폐목재|폐흡착',
    '수질·용수': r'폐수|수질|오수|세정수|지하수|빗물|상수도|용수|^1-1[.]물$',
    '소음·분진': r'분진|소음|진동|비산먼지|살수',
    '화학물질': r'화학물질|MSDS|화관법|위험물|물질안전',
    '에너지·온실가스': r'에너지관련|온실가스|탄소|배출권|에너지사용|연료사용',
    '안전·보건': r'안전|보건|재해|위험성|중대사고|소방|청력|비상대응|보호구|안전보건|작업환경',
    '인허가·행정': r'공문|남원시|과태료|시정|지적|인허가|허가증|등록증|ISO|민원|법률',
}.items()]


def source_topic(code, relative, topic):
    """실제 폴더의 업무 단위를 우선하며, 파일 형식은 별도 필터로 제공한다."""
    if code not in SOURCE_FOLDERS:
        return topic
    parts = relative.split('/')[1:]
    if code == 4:
        for value in reversed(parts):
            value = re.sub(r'\s+', '', value)
            for label, pattern in ENV_PATTERNS:
                if pattern.search(value):
                    return label
    if topic in ('기타', '사진·영상'):
        for value in reversed(parts[:-1]):
            value = re.sub(r'\s+', '', value)
            for label, pattern in PATTERNS:
                if pattern.search(value):
                    return label
    return topic


def allowed(p):
    return (p.suffix.lower() in EXT and not p.name.startswith(('~$', '._')) and not EXCLUDE.search(str(p)))


def probe(path):
    ext = path.suffix.lower()
    if ext == '.pdf':
        import pypdfium2
        with pypdfium2.PdfDocument(str(path)) as b:
            count = len(b)
            page = b[0]
            text = page.get_textpage()
            try:
                body = text.get_text_range() or ''
            finally:
                text.close()
                page.close()
        return body, count, '첫쪽 문자' if len(body.strip())>16 else '첫쪽 문자 부족'
    if ext == '.xls':
        import xlrd
        book = xlrd.open_workbook(str(path),on_demand=True,logfile=io.StringIO())
        try:
            return ' '.join(book.sheet_names()),book.nsheets,'시트명'
        finally:
            book.release_resources()
    if ext in ('.xlsx','.xlsm','.docx','.pptx','.zip'):
        with zipfile.ZipFile(path) as z:
            if ext in ('.xlsx','.xlsm'):
                tree = ET.fromstring(z.read('xl/workbook.xml'))
                sheets = [s.get('name','') for s in tree.iter() if s.tag.endswith('}sheet')]
                return ' '.join(sheets),len(sheets),'시트명'
            if ext == '.zip':
                names=[n for n in z.namelist() if not n.endswith('/') and allowed(Path(n))]
                return ' '.join(names[:500]),len(names),'압축 목록'
            if ext == '.docx':
                return ' '.join(ET.fromstring(z.read('word/document.xml')).itertext())[:80000],None,'본문'
            names=[n for n in z.namelist() if re.fullmatch(r'ppt/slides/slide\d+\.xml',n)]
            return ' '.join(' '.join(ET.fromstring(z.read(n)).itertext()) for n in names[:40]),len(names),'슬라이드'
    if ext in ('.hwp','.hwpx'):
        from .hangul import sections
        notes=[]
        body=' '.join(sections(path,notes))
        return body[:80000],None,'미리보기' if notes else ('본문' if body.strip() else '문자 부족')
    return '',None,'경로'


def classify(path,content):
    name = re.sub(r'\s+','',path.stem)
    text = re.sub(r'\s+','',content[:80000])
    tags = sorted(set(m.group() for m in TERMS.finditer(text)))
    topic = next((cat for cat,p in PATTERNS if p.search(name)),None)
    if not topic:
        topic = next((cat for cat,p in PATTERNS if p.search(text)),None)
    if not topic:
        topic = '사진·영상' if path.suffix.lower() in ('.jpg','.jpeg','.bmp','.png','.mp4','.avi','.mov','.heic','.webp') else '기타'
    return topic,' '.join(tags)


def physical(path):
    if os.name=='nt' and not str(path).startswith('\\\\?\\'):
        return Path('\\\\?\\'+str(path.absolute()))
    return path


def filekey(rel):
    return hashlib.sha256(rel.casefold().replace('\\','/').encode()).hexdigest()[:24]


_BOOK = ('.xlsx', '.xlsm', '.xls')
_DESIGN = re.compile(r'수량(?:표|산출|조사)|재적(?:조서|집계|표)|총입목재적|수간재적|매목|숲가꾸기기본입력|표준지개소수|전체주산물|전체부산물')
_LABELS = re.compile(r'수집(?:허가|신청|신고|예정)|허가신청서|발급신청서|미이용|집계표|주산물|부산물|침엽수|활엽수|재적|소반|수종|경급|수고|본수|벌채|허가증|수량(?:표|조사|산출)|숲가꾸기|표준지|계측증명서|실중량|차량번호|계량일자|계근일자|소나무|잣나무|해송|위험목|단목벌채')


def history_candidate(code, path, info):
    """Only inspect local business documents. Do not hydrate online-only files."""
    from .numeric_history import numbered
    if code not in (13, 15) or getattr(info, 'st_file_attributes', 0) & (0x1000 | 0x40000 | 0x400000):
        return False
    suffix = path.suffix.lower()
    return suffix in _BOOK or (numbered(path) and suffix in ('.pdf', '.hwp', '.hwpx', '.zip'))


def _preview(path):
    """Read the first rows of each worksheet. Never persist arbitrary cell contents."""
    from openpyxl.utils import get_column_letter
    def head(rows):
        return {'cells': {get_column_letter(c)+str(r): (v, None)
                          for r, row in enumerate(rows, 1)
                          for c, v in enumerate(row, 1) if v is not None and v != ''}}
    sheets = {}
    if path.suffix.lower()=='.xls':
        import xlrd
        with xlrd.open_workbook(str(path), on_demand=True, logfile=io.StringIO()) as workbook:
            for i, name in enumerate(workbook.sheet_names()):
                sheet = workbook.sheet_by_index(i)
                sheets[name] = head(sheet.row_values(r, 0, min(24, sheet.ncols))
                                    for r in range(min(44, sheet.nrows)))
                workbook.unload_sheet(i)
    else:
        from .readers import _xlsx_fast
        try:
            return _xlsx_fast(path, preview=True)
        except Exception:
            # XML 구성요소가 표준 양식과 다를 때 기존 호환 경로로 다시 읽는다.
            pass
        from openpyxl import load_workbook
        workbook = load_workbook(path, read_only=True, keep_links=False, data_only=True)
        try:
            for sheet in workbook.worksheets:
                sheets[sheet.title] = head(sheet.iter_rows(max_row=44, max_col=24, values_only=True))
        finally:
            workbook.close()
    return sheets


def history_probe(path):
    from .numeric_history import find_sheet, find_measurements, numbered
    body, units, level = probe(path)
    if path.suffix.lower() not in _BOOK:
        return body, units, level
    if not numbered(path) and not re.search(r'(?:^|\s)(?:\d+|Sheet\d+)(?=\s|$)', body, re.I):
        return body, units, level
    sheets = _preview(path)
    labels = [body]
    alias = False
    for role in ('허가신청서', '신청서', '집계표', '1.발급신청서'):
        title = find_sheet(sheets, role)
        if title:
            labels.append(role)
            alias |= title != role
    if tables := find_measurements(sheets):
        labels.append('계측증명서')
        alias |= any('계측증명서' not in n for n in tables)
    labels.extend(pair[0][:100] for sh in sheets.values() for pair in sh['cells'].values() if isinstance(pair[0], str))
    return ' '.join(labels)[:80000], units, '서식 본문' if alias else '표 본문'


def catalog_row(key, code, rel, path, stat, rich):
    body, units, level = '', None, '경로'
    if history_candidate(code, path, stat):
        try:
            body, units, level = history_probe(path)
        except Exception:
            level = '판독 보류'
    elif rich and code in (1, 3, 4, 5, 6, 8, 9, 10):
        try:
            body, units, level = probe(path)
        except Exception:
            level = '판독 보류'
    topic, tags = classify(path, body)
    if body and code in (13, 15):
        text = re.sub(r'\s+', '', body)
        labels = set(_LABELS.findall(text))
        if '발급신청서' in text:
            topic = '증명·인증'
        elif _DESIGN.search(text):
            topic = '수집허가'
            labels.add('수량표')
        elif '계측증명서' in text and topic == '기타':
            topic = '계량·운송'
        tags = ' '.join(sorted(set(tags.split()) | labels))
    topic = source_topic(code, rel, topic)
    return (key, code, rel, path.name, path.suffix[1:].upper(),
            datetime.date.fromtimestamp(stat.st_mtime).isoformat(),
            stat.st_size, stat.st_mtime_ns, topic, tags, units, level)


def prepare_catalog(conn):
    conn.executescript("""CREATE TABLE IF NOT EXISTS docs (id TEXT PRIMARY KEY, folder INTEGER,
        path TEXT, name TEXT, extension TEXT, edited TEXT, size INTEGER, mtime INTEGER,
        topic TEXT, tags TEXT, units INTEGER, level TEXT);
        CREATE TABLE IF NOT EXISTS sizes (folder INTEGER PRIMARY KEY, total INTEGER, kept INTEGER,
        bytes INTEGER, failures INTEGER);
        CREATE INDEX IF NOT EXISTS folder_idx ON docs(folder,edited);
        CREATE TABLE IF NOT EXISTS fingerprints (
            id TEXT PRIMARY KEY, mtime INTEGER, size INTEGER, sha256 TEXT NOT NULL);
        CREATE TRIGGER IF NOT EXISTS reset_digest AFTER INSERT ON docs
            BEGIN DELETE FROM fingerprints WHERE id=NEW.id; END;
        CREATE TRIGGER IF NOT EXISTS cleanup_digest AFTER DELETE ON docs
            BEGIN DELETE FROM fingerprints WHERE id=OLD.id; END;""")


def local_source(rel, size, mtime):
    """동기화 대기 중인 온라인 전용 파일은 강제 다운로드하지 않는다."""
    relative = Path(rel)
    if (relative.anchor or '..' in relative.parts or ':' in rel or
            len(relative.parts)<2 or relative.parts[0] not in FOLDERS.values()):
        return None
    path = physical(DESKTOP) / relative
    info = path.stat()
    offline = stat.FILE_ATTRIBUTE_OFFLINE | 0x00040000 | 0x00400000
    if (getattr(info, 'st_file_attributes', 0) & offline or
            info.st_size != size or info.st_mtime_ns != mtime or
            path.is_symlink() or not allowed(path)):
        return None
    return path


def fingerprint_sources(conn, limit=None):
    """같은 폴더의 크기 일치 후보만 파일 전체를 비교하고 변경 파일은 재검사한다."""
    candidates = conn.execute("""
        WITH repeated AS (
            SELECT folder, size FROM docs WHERE folder IN (1,3,4) AND size>0
            GROUP BY folder, size HAVING COUNT(*)>1
        )
        SELECT d.id, d.path, d.size, d.mtime
        FROM docs d JOIN repeated r ON r.folder=d.folder AND r.size=d.size
        LEFT JOIN fingerprints f ON f.id=d.id AND f.size=d.size AND f.mtime=d.mtime
        WHERE f.id IS NULL
    """).fetchall()
    hashes = []
    consumed = 0
    for key, rel, size, mtime in candidates:
        if limit and (len(hashes)>=limit or consumed >= 128*1024**2):
            break
        try:
            path = local_source(rel, size, mtime)
            if not path:
                continue
            with path.open('rb') as file:
                digest = hashlib.file_digest(file, 'sha256').hexdigest()
            consumed += size
            if local_source(rel, size, mtime):
                hashes.append((key, mtime, size, digest))
        except OSError:
            continue
    with conn:
        conn.executemany('INSERT OR REPLACE INTO fingerprints VALUES(?,?,?,?)', hashes)
    return len(hashes)


def _location(folder, branch):
    try:
        code = int(folder)
    except (ValueError, TypeError):
        raise ValueError('원본 자료 폴더를 선택하세요.') from None
    if code not in FOLDERS:
        raise ValueError('등록된 자료 폴더를 선택하세요.')
    branch = str(branch or '').replace('\\', '/')
    if branch and (':' in branch or '\0' in branch or
                   any(p in ('', '.', '..') for p in branch.split('/'))):
        raise ValueError('하위 폴더 경로를 확인하세요.')
    prefix = FOLDERS[code] + '/' + (branch + '/' if branch else '')
    return code, branch, prefix


def _source_db():
    path = ROOT / 'app' / 'data' / 'archives' / 'files.sqlite'
    conn = sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute('BEGIN')
    return conn


def _source_query(conn):
    # 이전 설치본의 목록을 복구한 상태에서도 첫 자동 스캔 전까지 탐색할 수 있다.
    hashed = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fingerprints'").fetchone()
    if hashed:
        digest = 'coalesce(f.sha256,d.id)'
        join = 'LEFT JOIN fingerprints f ON f.id=d.id AND f.mtime=d.mtime AND f.size=d.size'
    else:
        digest, join = 'd.id', ''
    return f"""SELECT d.id,d.folder,d.path,d.name,d.extension,d.edited,d.size,
                    d.topic,d.tags,d.units,d.level,{digest} AS fingerprint
               FROM docs d {join}
               WHERE d.folder=? AND substr(d.path,1,length(?))=?"""


def _facets(counter, newest=False):
    items = sorted(counter.items(), reverse=True) if newest else counter.most_common()
    return [dict(name=name, count=count) for name, count in items]


_NAME_NUMBER = re.compile(r'[0-9]+')

def natural_name(value):
    """한글 조합형을 정규화하고 각 연속 숫자를 길이와 숫자 순으로 비교한다."""
    def number(m):
        digits = m.group().lstrip('0') or '0'
        return '0'+format(len(digits),'06d')+digits
    return _NAME_NUMBER.sub(number, unicodedata.normalize('NFC',value or '').casefold().strip())


def sections(folder, branch=''):
    """원본 폴더의 하위 경로별 파일 수. 연도는 파일 수정일 기준이다."""
    code, branch, prefix = _location(folder, branch)
    directories = collections.Counter()
    years = collections.Counter()
    topics = collections.Counter()
    extensions = collections.Counter()
    levels = collections.Counter()
    identities = set()
    direct = total = 0
    with closing(_source_db()) as conn:
        size = conn.execute('SELECT total,kept,failures FROM sizes WHERE folder=?', (code,)).fetchone()
        if not size:
            raise ValueError('폴더를 열 수 없습니다. 자료 목록을 갱신하세요.')
        for row in conn.execute(_source_query(conn), (code, prefix, prefix)):
            total += 1
            identities.add(row['fingerprint'])
            years[row['edited'][:4]] += 1
            topics[row['topic']] += 1
            extensions[row['extension']] += 1
            levels[row['level']] += 1
            child, sep, _ = row['path'][len(prefix):].partition('/')
            if sep:
                directories[child] += 1
            else:
                direct += 1
    children = [dict(name=name, branch=(branch+'/' if branch else '')+name, count=count)
                for name, count in sorted(directories.items(),key=lambda pair:(natural_name(pair[0]),pair[0]))]
    return dict(folder=code, title=FOLDERS[code], branch=branch, parent=branch.rpartition('/')[0],
                scanned=size['total'], kept=size['kept'], excluded=size['total']-size['kept'],
                failures=size['failures'], total=total, direct=direct, branches=children,
                years=_facets(years, newest=True), topics=_facets(topics),
                extensions=_facets(extensions), levels=_facets(levels),
                duplicates=total-len(identities))


def _enabled(value):
    return str(value).lower() in ('true', '1', 'on')


def explore(folder, branch='', q='', year='', page=0, topic='', extension='',
            unique=False, direct=False, all_rows=False):
    """필터로 좁힌 결과 안에서만 같은 내용을 묶는다. 개별 원본은 그대로 보관한다."""
    code, _, prefix = _location(folder, branch)
    page = max(0, min(10**7, int(page or 0)))
    size = 50
    args = [code, prefix, prefix]
    filters = []
    if _enabled(direct):
        filters.append("instr(substr(d.path,length(?)+1),'/')=0")
        args.append(prefix)
    for column, value in (('substr(d.edited,1,4)', year), ('d.topic', topic),
                          ('d.extension', str(extension or '').upper().lstrip('.'))):
        if value:
            filters.append(column+'=?')
            args.append(str(value))
    for word in str(q or '').split()[:8]:
        filters.append("instr(lower(d.path||' '||d.tags||' '||d.topic),lower(?))>0")
        args.append(word[:120])
    with closing(_source_db()) as conn:
        sql = _source_query(conn) + ''.join(' AND '+expr for expr in filters)
        all_count, distinct = conn.execute(
            'SELECT COUNT(*),COUNT(DISTINCT fingerprint) FROM ('+sql+')', args).fetchone()
        sql = """WITH matched AS (""" + sql + """), ranked AS (
                    SELECT *,COUNT(*) OVER (PARTITION BY fingerprint) AS copies,
                    ROW_NUMBER() OVER (PARTITION BY fingerprint ORDER BY edited DESC,path) AS ordinal
                    FROM matched)
                 SELECT id,folder,path,name,extension,edited,size,topic,tags,units,level,copies
                 FROM ranked"""
        if _enabled(unique):
            sql += ' WHERE ordinal=1'
        # 동일 사본의 대표는 최신본을 유지하고 표시 순서만 페이지 분할 전에 변경한다.
        conn.create_function('natural_name',1,natural_name)
        sql += ' ORDER BY natural_name(name),name,natural_name(path),path,id LIMIT ? OFFSET ?'
        rows = [dict(row) for row in conn.execute(sql, args+([-1,0] if all_rows else [size,page*size]))]
    return dict(total=distinct if _enabled(unique) else all_count, page=page, size=size,
                duplicates=all_count-distinct, rows=rows)


def build(dest, rich=True, progress=None):
    dest = Path(dest)
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent, suffix='.db', delete=False) as tmp:
        scratch = Path(tmp.name)
    out=sqlite3.connect(scratch)
    old=sqlite3.connect(dest.as_uri()+'?mode=ro',uri=True) if dest.is_file() else None
    prepare_catalog(out)
    try:
        for code,dirname in FOLDERS.items():
            folder=physical(DESKTOP)/dirname
            total=kept=volume=failed=0
            if not folder.is_dir():
                continue
            for base,_,names in os.walk(folder):
                for name in names:
                    f=Path(base)/name
                    total+=1
                    try:
                        st=f.stat()
                        volume+=st.st_size
                    except OSError:
                        failed+=1
                        continue
                    if not allowed(f) or f.is_symlink():
                        continue
                    rel=f.relative_to(physical(DESKTOP)).as_posix()
                    key=filekey(rel)
                    row=old.execute('SELECT * FROM docs WHERE id=? AND mtime=? AND size=?',(key,st.st_mtime_ns,st.st_size)).fetchone() if old else None
                    if row is None:
                        row = catalog_row(key,code,rel,f,st,rich)
                    out.execute('INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',row)
                    kept+=1
                    if progress and total%500==0:
                        progress(code,total)
            out.execute('INSERT INTO sizes VALUES(?,?,?,?,?)',(code,total,kept,volume,failed))
            out.commit()
            if progress:
                progress(code,total)
        if out.execute('SELECT count(*) FROM docs').fetchone()[0]==0:
            raise ValueError('지정한 바탕화면 폴더를 찾을 수 없습니다.')
        if old:
            missing={r[0] for r in old.execute('SELECT folder FROM sizes')}-{r[0] for r in out.execute('SELECT folder FROM sizes')}
            if missing:
                raise ValueError('기존 폴더 경로를 확인하세요. '+', '.join(FOLDERS[i] for i in sorted(missing)))
        out.commit()
        fingerprint_sources(out)
        if out.execute('PRAGMA quick_check').fetchone()[0]!='ok':
            raise ValueError('색인 무결성 확인 필요')
    except Exception:
        out.close()
        scratch.unlink(missing_ok=True)
        raise
    finally:
        out.close()
        if old:
            old.close()
    os.replace(scratch,dest)
