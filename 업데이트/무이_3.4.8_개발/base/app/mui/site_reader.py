"""새로 들어온 수집 신청서의 허가·수량 근거를 추출한다. 원본은 수정하지 않는다."""
import datetime as dt
import gc
import hashlib
import json
import math
import re
import shutil
import tempfile
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

from . import companies, filecatalog, formula, parcel, readers, species, yield_rules
from .collect_extract import compact, num, read_collect_workbook
from .rounds import batch as _batch
from .numeric_history import find_sheet, numbered
from .biomass_conversion import RATES

_EXT = {'.xlsx', '.xlsm', '.xls'}
_QUANTITIES = {
    'area': 'fellingAreaM2', 'trees': 'fellingCount', 'collectArea': 'collectAreaM2',
    'volume': 'collectVolume', 'tons': 'collectTotalT', 'conifer': 'collectConiferT',
    'broadleaf': 'collectBroadleafT',
}
# '신청서' 양식은 '허가신청서'와 열 배치가 다르다.
_LEGACY = {
    'applicantName': 'D8', 'authority': 'D11', 'permitNo': 'D13', 'permitDate': 'H13',
    'permitPeriod': 'D15', 'holder': 'D16', 'site': 'D18', 'workType': 'D22',
    'speciesText': 'H22', 'fellingAreaM2': 'D24', 'fellingCount': 'H24',
    'collectAreaM2': 'D29', 'collectVolume': 'E29', 'collectTotalT': 'F29',
    'collectConiferT': 'G29', 'collectBroadleafT': 'I29', 'collectPeriod': 'D30',
    'collectReason': 'D31',
}
_INFO = set(_LEGACY) | {'purpose1', 'purpose2', 'purpose3', 'purpose4'}


def _text(raw):
    if raw is None or isinstance(raw, formula.XLError):
        return ''
    if isinstance(raw, dt.datetime):
        return raw.date().isoformat()
    s = re.sub(r'\s+', ' ', str(raw)).strip()
    if s in {'0', '-', '미확인'} or s.startswith(('#REF!', '#VALUE!', '#N/A', '#DIV/0!', '확인 필요')):
        return ''
    return s


def _date(value):
    match = re.search(r'(20\d{2})[-./년](\d{1,2})[-./월](\d{1,2})', compact(value))
    if match:
        try:
            return dt.date(*map(int, match.groups())).isoformat()
        except ValueError:
            pass
    return ''


def _number(raw):
    value = num(raw)
    return value if value is not None and math.isfinite(value) and value >= 0 else None


class _Values:
    """미리 계산된 셀이 없을 때만 내부 계산기로 통합문서 안의 수식을 읽는다."""

    def __init__(self, sheets):
        self.sheets = sheets
        self.ctx = formula.Context(self)

    def has_sheet(self, name):
        return name in self.sheets

    def get_cell(self, sheet, r, c):
        value, expr = self.sheets[sheet]['cells'].get(formula.num_to_col(c)+str(r), (None,None))
        if expr and re.search(r'\[\d+\]', expr):
            raise formula.Unsupported('외부 수식')
        return value, expr if value is None else None

    def value(self, sheet, ref):
        value, expr = self.sheets[sheet]['cells'].get(ref, (None,None))
        if value is not None or not expr:
            return value
        try:
            value = self.ctx.value(sheet, *formula.split_ref(ref))
        except (formula.Unsupported, ValueError, TypeError, KeyError, IndexError, ArithmeticError, RecursionError):
            return None
        return None if isinstance(value, formula.XLError) else value


def _read_fields(values, name, row, layout=None):
    cells = values.sheets[name]['cells']
    if (layout or name) == '허가신청서':
        # 이전·현행 양식의 정식 매핑을 서류 작성기와 공유한다.
        grid = dict(cells)
        for ref, (value, expr) in cells.items():
            if expr and value is None and re.fullmatch(r'[D-IJKL]\d{1,2}',ref):
                grid[ref] = (values.value(name,ref), expr)
        out = read_collect_workbook(SimpleNamespace(sheets={'허가신청서':{'cells':grid}}))
        refs = {key: entry[2] for key,entry in out.items() if key in _INFO}
    else:
        refs = dict(_LEGACY)
        if row == 14:
            for key,ref in refs.items():
                n = int(ref[1:])
                refs[key] = ref[0]+str(n-(2 if n<=8 else 3 if n<=16 else 4))
        for n in range(1,4):
            refs[f'purpose{n}'] = 'D'+str(row+n)
    data = {}
    for key,ref in refs.items():
        raw = values.value(name,ref)
        value = _number(raw) if key in _QUANTITIES.values() else _text(raw)
        if key=='permitDate':
            value = _date(value)
        if value not in (None,''):
            data[key] = value
    mapped = {k:f'{name}!{refs[k]}' for k in data}
    for alias,key in _QUANTITIES.items():
        if key in data:
            data[alias], mapped[alias] = data[key], mapped[key]
    return data, mapped


def _numbered_evidence(path):
    """Classify from content. Require a matching address before binding any file."""
    if not filecatalog.history_candidate(13, path, path.stat()):
        return None, None, []
    if path.suffix.lower() in _EXT:
        from .forest_tables import thinning_site
        sheets = filecatalog._preview(path)
        if any(find_sheet(sheets, role) for role in ('허가신청서','신청서','1.발급신청서')):
            return None, None, []
        for sh in sheets.values():
            location = thinning_site({'기초':sh})
            if location:
                return None, True, parcel.find_all(location)
        body = '\n'.join(pair[0] for sh in sheets.values() for pair in sh['cells'].values()
                         if isinstance(pair[0], str))
    else:
        body = filecatalog.probe(path)[0]
    text = compact(body)
    if '발급신청서' in text or '수집허가신청서' in text:
        return None, None, []
    permit = re.search(r'신고수리|허가증|허가서|허가통보',text)
    design = filecatalog._DESIGN.search(text)
    return permit, design, parcel.find_all(body)


def _evidence(path, relative, site, vendor):
    """같은 폴더와 단일 지번을 모두 특정할 수 있는 입력 근거만 연결한다."""
    target = parcel.parse(site)
    if not target or not target.lot or not target.ri:
        return []
    matched = []
    for candidate in path.parent.iterdir():
        if candidate == path or not filecatalog.allowed(candidate) or candidate.is_symlink():
            continue
        if candidate.suffix.lower() not in _EXT | {'.pdf','.hwp','.hwpx'}:
            continue
        name = candidate.stem
        if '미이용' in name or '신청서' in name or _batch(name) not in ('',_batch(relative)):
            continue
        permit = re.search(r'공문|신고수리|허가증|허가서|허가통보', compact(name))
        design = re.search(r'기초자료|재적|소반|매목|입목조사|설계서|수량표|수량산출', compact(name))
        if numbered(candidate):
            try:
                permit, design, hits = _numbered_evidence(candidate)
            except Exception:
                # Do not discard a valid application because a separate attachment is locked.
                continue
        else:
            hits = parcel.filename_parcels(name)
        if not permit and not design:
            continue
        if not hits or not all(parcel.same(p,target) for p in hits):
            continue
        if not any((p.sigun and p.sigun==target.sigun) or (p.eup and p.eup==target.eup) for p in hits):
            continue
        firms = companies.find(name)
        if firms and vendor not in firms:
            continue
        if not candidate.is_file() or candidate.is_symlink():
            continue
        try:
            with candidate.open('rb') as stream:
                digest = hashlib.file_digest(stream,'sha256').hexdigest()
        except OSError:
            continue
        role = 'both' if permit and design else 'permit' if permit else 'design'
        matched.append(dict(id='auto-'+digest[:12],path=Path(relative).with_name(candidate.name).as_posix(),
                            member='',sha=digest,role=role))
    return matched


def _select_rule(fields, relative):
    checked = ''.join(compact(fields.get(f'purpose{i}','')) for i in range(1,5))
    marks = re.findall(r'(?:\[[✓✔√∨XxVv●○■]\]|■|☑)([^□■\[\]☑]+)', checked)
    purpose = ' · '.join(marks)
    text = compact(relative+' '+fields.get('collectReason','')+' '+purpose)
    fire = re.search(r'산불피해(?:목|지)?(?!예방)',text)
    pine = re.search(r'재선충(?!병?예방|병?검사|병?제외|병?해당없음)',text)
    if len(set(marks)) > 1 or (pine and fire):
        return 'hold',purpose
    if pine:
        return 'pine',purpose
    if fire:
        return 'all',purpose
    if not purpose or '병해충' in purpose:
        return 'hold',purpose
    return 'none',purpose


def _species(values, rule):
    name = find_sheet(values.sheets, '집계표')
    if not name or '소반' in compact(_text(values.value(name,'C10'))):
        return []
    rows = []
    for i in range(12,512):
        ref = 'C'+str(i)
        label = _text(values.value(name,ref))
        if compact(label) in {'합계','계','소계','전체합계','수종','구분'}:
            break
        if not label:
            continue
        raw = [_number(values.value(name, col+str(i))) for col in 'LMNO']
        if all(v is None for v in raw):
            continue
        key = compact(label)
        leaf = _text(values.value(name, 'A'+str(i)))
        if leaf not in ('침','활'):
            key = species.ALIASES.get(key,key)
            if yield_rules.pine_target(key) or key in ('기타침엽수','침엽수','리기다','리기다송'):
                leaf = '침'
            elif key in ('기타활엽수','활엽수','참나무','기활'):
                leaf = '활'
            elif key in species.ROWS:
                leaf = '침' if species.conifer(key) else '활'
            else:
                leaf = ''
        main,by = (False,False) if rule=='hold' else yield_rules.inclusion(rule,label)
        rows.append(dict(sheet=name,anchor=ref,name=label,tree=leaf,raw=raw,main=main,by=by,basis='집계표 L:O'))
    return rows


def volume_terms(rows, key):
    """Return (cell, volume, factor) for the exact product rows in the form."""
    for row in rows:
        leaf = row['tree']
        if key in ('conifer','broadleaf') and leaf != ('침' if key=='conifer' else '활'):
            continue
        for product, n, col in (('main',1,'M'), ('by',3,'O')):
            if not row[product]:
                continue
            rate = '1' if key=='volume' else RATES[leaf=='침'] if leaf in ('침','활') else None
            yield col+row['anchor'][1:], row['raw'][n], rate


def _fill_quantities(fields, refs, rows, rule):
    """신청서의 빈 수량칸만 집계표 수종별 실제 산입값으로 복원한다."""
    if not rows or rule=='hold':
        return []
    amounts = {key: list(volume_terms(rows, key)) for key in ('volume','tons','conifer','broadleaf')}
    known = all(rate is not None for _, _, rate in amounts['tons'])
    recovered = []
    for key, data in amounts.items():
        if not data or key in fields or any(v is None or rate is None for _,v,rate in data):
            continue
        if key in ('conifer','broadleaf') and not known:
            continue
        value = math.fsum(v*float(rate) for _,v,rate in data)
        ref = rows[0]['sheet']+'!'+','.join(c for c,_,_ in data)
        for alias in (key,_QUANTITIES[key]):
            fields[alias] = value
            refs[alias] = ref
        recovered.append(key)
    if recovered and known and fields.get('tons') is not None:
        for key,other in (('conifer','broadleaf'),('broadleaf','conifer')):
            if key not in fields and not amounts[key] and fields.get(other)==fields['tons']:
                fields[key]=fields[_QUANTITIES[key]]=0.0
                refs[key]=refs[_QUANTITIES[key]]='산입 대상 없음'
                recovered.append(key)
    return recovered


def _verify(fields, rows, rule, recovered=()):
    issues = []
    if rule=='hold':
        issues.append('벌채목적 및 방제·산불 근거 확인')
    for key, label in (('permitNo','허가번호'),('holder','수허가자'),('collectArea','수집면적'),
                       ('volume','재적'),('tons','신청량'),('collectPeriod','수집기간')):
        if not fields.get(key):
            issues.append(label+' 확인')
    if not rows:
        issues.append('집계표 원자료 확인')
    if rows and rule!='hold':
        selected = [row['raw'][j:j+2] for row in rows for j,key in ((0,'main'),(2,'by')) if row[key]]
        if not selected or any(v is None or (kg is None and 'tons' not in recovered) for kg,v in selected):
            issues.append('수종별 산물 수량 확인')
        else:
            vol = math.fsum(v for _,v in selected)
            tons = (math.fsum(v*float(rate) for _,v,rate in volume_terms(rows, 'tons'))
                    if 'tons' in recovered else math.fsum(kg for kg,_ in selected)/1000)
            for key, value in [('tons',tons),('volume',vol)]:
                if key in fields and abs(fields[key]-value)>0.0001:
                    issues.append('중량 재계산 차이' if key=='tons' else '재적 재계산 차이')
    if all(k in fields for k in ('tons','conifer','broadleaf')):
        if abs(fields['conifer']+fields['broadleaf']-fields['tons'])>0.001:
            issues.append('침·활엽수 합계 차이')
    return issues


def parse_sheets(sheets, relative, sha, member='', *, source_path=None, direct=False):
    """현재 접수의 Doc.sheets 또는 추적한 파일에서 양식 1건을 추출한다."""
    relative = str(relative).replace('\\','/')
    source = relative+'/'+member if member else relative
    if not direct and ('샘플' in Path(source).stem or '/0.서류작성 양식/' in source):
        return None
    layout = '허가신청서'
    title = find_sheet(sheets, layout)
    if not title:
        layout = '신청서'
        title = find_sheet(sheets, layout)
    if not title:
        # 그림으로 저장한 서식은 원문 전체 해시와 차수가 모두 일치하는 검토 자료만 재사용한다.
        index = Path(__file__).resolve().parents[1]/'data'/'archives'/'site_cases.json'
        if any('수집허가신청서' in key for key in sheets) and sha and index.is_file():
            for entry in json.loads(index.read_text('utf-8-sig')):
                if (entry.get('imageOnly') and entry['sha']==sha and
                        (direct or entry.get('batch','')==_batch(source))):
                    suffix = '-'+entry['batch'] if entry.get('batch') else ''
                    return {**entry, 'id':'auto-'+sha[:12]+suffix, 'path':relative, 'member':member,
                            'sources':{},'attachments':[],'copies':[]}
        return None
    values = _Values(sheets)
    cover={}
    if member:
        from .site_archive import _from_cells
        cover=_from_cells({ref:c[0] for ref,c in sheets[title]['cells'].items() if re.fullmatch(r'[ABD]\d{1,2}',ref)})
    row = next((n for n in (18,16,14) if '임산물소재지' in compact(_text(values.value(title,'B'+str(n))))), None)
    if not row:
        return None
    fields, refs = _read_fields(values,title,row,layout)
    if not fields.get('site'):
        return None
    applicant = fields.pop('applicantName','')
    refs.pop('applicantName',None)
    vendor = ''
    for target in [applicant, *reversed(source.split('/'))]:
        matches = companies.find(target)
        if len(matches)==1:
            vendor = matches[0]
            break
    attachments = _evidence(source_path,relative,fields['site'],vendor) if source_path else []
    evidence = ' '.join(Path(x['path']).stem for x in attachments if x['role'] in ('permit','both'))
    rule,purpose = _select_rule(fields,source+' '+evidence)
    if purpose:
        fields['purpose'] = purpose
        refs['purpose'] = ', '.join(refs[k] for k in refs if k.startswith('purpose') and
                                    re.search(r'\[[✓✔√∨XxVv●○■]\]|■|☑', compact(fields[k])))
    rows = _species(values,rule)
    recovered = _fill_quantities(fields,refs,rows,rule)
    if not any(fields.get(k) for k in ('tons','volume','collectArea','permitNo')):
        return None
    issues = _verify(fields,rows,rule,recovered)
    if 'tons' in recovered or 'volume' in recovered:
        issues.append('신청서 공란 · 집계표로 계산')
    if not vendor:
        issues.append('업체 확인')
    if '가상' in source+fields.get('collectPeriod','') or layout=='신청서' or re.search(r'수량산출|변경\s*전|지원\s*-',source):
        status = '참고본'
    else:
        status = '검토 필요' if issues else '일치'
    batch = '' if direct else _batch(source)
    return dict(id='auto-'+sha[:12]+('-'+batch if batch else ''), path=relative, member=member,
                sha=sha, vendor=vendor, site=fields['site'], batch=batch, sheet=title, layout=layout,
                rule=rule, purpose=purpose, status=status, issues=issues,
                permit=fields.get('permitNo',''), date=fields.get('permitDate',''),
                authority=fields.get('authority',''), permitTerm=fields.get('permitPeriod',''),
                term=fields.get('collectPeriod',''),fields=fields,refs=refs,species=rows,
                sources={x['sha']:x['role'] for x in attachments},attachments=attachments,
                copies=[],recovered=recovered,cover=cover)


def _parse_one(path,relative,member=''):
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream,'sha256').hexdigest()
    sheets = readers.workbook_sheets(path)
    return parse_sheets(sheets,relative,digest,member,source_path=None if member else path)


@contextmanager
def _temporary_folder():
    """Windows에서 압축 내부 엑셀의 파일 잠금이 풀릴 때까지 잠시 기다린다."""
    folder = tempfile.TemporaryDirectory()
    try:
        yield Path(folder.name)
    finally:
        for delay in (0.05, 0.1, 0.2, 0.5):
            try:
                folder.cleanup()
                break
            except PermissionError:
                gc.collect()
                time.sleep(delay)
        else:
            folder.cleanup()


def parse(path, relative):
    """Excel 단일 파일 또는 ZIP 내 업로드를 처리하고 같은 내용·차수의 복사본을 구분한다."""
    path = Path(path)
    if path.name.startswith(('~$','._')):
        return []
    if path.suffix.lower() in _EXT:
        case = _parse_one(path,relative)
        return [case] if case else []
    if path.suffix.lower()!='.zip':
        return []
    data = {}
    total = count = 0
    with _temporary_folder() as temp, zipfile.ZipFile(path) as z:
        for entry in z.infolist():
            member = entry.filename
            if not entry.flag_bits & 0x800:
                try:
                    member = member.encode('cp437').decode('cp949')
                except UnicodeError:
                    pass
            member = member.replace('\\','/')
            leaf = Path(member)
            if leaf.suffix.lower() not in _EXT or leaf.name.startswith(('~$','._')) or '__MACOSX' in leaf.parts:
                continue
            if leaf.is_absolute() or leaf.drive or '..' in leaf.parts:
                continue
            total += entry.file_size
            count += 1
            if total>1024**3 or count>500:
                raise ValueError('수집 신청서 ZIP 용량 또는 엑셀 파일 수 확인')
            dest = temp/(str(count)+leaf.suffix.lower())
            with z.open(entry) as incoming, dest.open('wb') as output:
                shutil.copyfileobj(incoming,output)
            case = _parse_one(dest,relative,member)
            if case:
                key = (case['sha'],case['batch'])
                if key in data:
                    data[key]['copies'].append({k:case[k] for k in ('id','path','member','sha')})
                else:
                    data[key] = case
    return list(data.values())
