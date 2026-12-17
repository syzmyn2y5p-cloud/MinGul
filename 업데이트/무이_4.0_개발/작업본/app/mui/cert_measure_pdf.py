"""문자층이 있는 PDF 계측표를 페이지·줄 위치가 보존되는 계근표로 변환한다."""
import re
from types import SimpleNamespace
from . import readers, weigh


def _compact(text):
    return re.sub(r'\s+', '', str(text or ''))


def _hint(text):
    text = _compact(text)
    return bool(re.search(r'계(?:근|측|량)(?:표|내역|데이터|일자|번호|일시|전표)', text)
                or re.search(r'차량번호|차번|전표번호', text) and
                re.search(r'실중량|순중량|수량|계근량|계측량|1차중량', text))


def _index(runs):
    """열 위치는 머리행의 실제 사각형으로 결정한다. 같은 표라도 반복 머리행마다 재판정한다."""
    parts = []
    for left, _, right, _, value in runs:
        if parts and weigh._UNIT.fullmatch(_compact(value)) and left - parts[-1][1] < 10:
            parts[-1] = parts[-1][0], right, parts[-1][2] + value
        else:
            parts.append((left, right, value))
    cells = {weigh.col(i)+'1': (text,None) for i,(_,_,text) in enumerate(parts,1)}
    row, cols = weigh.find_header(cells, strict=True)
    if not row:
        return None
    # 두 표를 좌우로 놓거나 실중량 열이 중복된 표는 임의 선택하지 않는다.
    for field in ('date','vehicle','net','quantity'):
        if sum(bool(re.fullmatch(weigh.FIELDS[field], weigh._UNIT.sub('',_compact(v)), re.I))
               for _,_,v in parts) > 1:
            return None
    return parts, cols


def _align(profile, runs):
    """빈 열을 앞으로 당기지 않는다. 한 칸의 여러 숫자를 이어 붙이지 않는다."""
    parts, cols = profile
    mapping, prior = {}, 0
    for left, _, right, _, text in runs:
        def distance(i):
            x, y, _ = parts[i]
            return min(abs(left-x), abs(right-y), abs(left+right-x-y)/2)
        idx = min(range(len(parts)), key=distance) + 1
        # 다음 쪽의 열 배치가 달라진 경우 가장 가까운 다른 숫자 열을 끌어오지 않는다.
        anchor = sum(parts[idx-1][:2])/2
        gap = min(abs(anchor-(x+y)/2) for i,(x,y,_) in enumerate(parts,1) if i!=idx)
        if idx < prior or (idx in {cols['date'],cols['vehicle'],cols['net']} and distance(idx-1) > gap/2):
            return None
        prior = idx
        if idx in mapping:
            if idx not in {cols.get(k) for k in ('site','vendor','item')}:
                return None
            mapping[idx] += ' ' + text
        else:
            mapping[idx] = text
    return mapping


def _write(cells, line, values):
    for col, value in values.items():
        cells[weigh.col(col)+str(line)] = (value, None)


def _glyph_lines(doc, index):
    """인쇄본에서 이웃 글자의 사각형이 겹치면 PDF 원글자를 위치별로 한 번씩 읽는다."""
    if not getattr(doc,'path',None):
        return []
    pdfium = readers._pdfium()
    pdf = page = text = None
    try:
        pdf = pdfium.PdfDocument(str(doc.path))
        page = pdf[index]
        text = page.get_textpage()
        height, glyphs = page.get_height(), []
        for i in range(text.count_chars()):
            char = chr(pdfium.raw.FPDFText_GetUnicode(text,i))
            if not char.strip() or not char.isprintable():
                continue
            x,b,r,t = text.get_charbox(i)
            glyphs.append((x,height-t,r,height-b,char))
        lines = readers.group_lines(glyphs, tol=2)
        for line in lines:
            pieces = []
            for x,y,r,b,char in line['runs']:
                if not pieces or x - pieces[-1][2] > 4:
                    pieces.append([x,y,r,b,char])
                else:
                    cell = pieces[-1]
                    if x-cell[2] > 2 and re.search('[가-힣]',cell[4]+char):
                        cell[4] += ' '
                    cell[1],cell[2],cell[3] = min(y,cell[1]),max(r,cell[2]),max(b,cell[3])
                    cell[4] += char
            line.update(runs=pieces,text=' '.join(p[-1] for p in pieces))
        return lines
    except (OSError, ValueError, RuntimeError, IndexError, AttributeError):
        return []
    finally:
        for resource in (text,page,pdf):
            if resource is not None:
                resource.close()


def _official421(text):
    """수집허가 알림 공문·허가증·신청서 쪽인지. 전표 줄(날짜와 중량이 함께 있는 줄)이 3줄 이상이면 계측표로 본다."""
    t = re.sub(r'\s+', '', str(text or ''))
    if not re.search(r'(?:수집|벌채|입목|증명서).{0,12}(?:허가|승인|신고|신청|발급|수리)', t):
        return False
    if not re.search(r'귀하|수신|시행|제목|별지|시행규칙|허가증|신청서|신고수리', t):
        return False
    rows = [x for x in str(text).splitlines() if re.search(r'20\d\d\s*[-./]\s*\d{1,2}\s*[-./]\s*\d{1,2}', x) and len(re.findall(r'\d{1,3}(?:,\d{3})+|\d{4,6}', x)) >= 3]
    return len(rows) < 3


def read(doc, issues):
    """OCR 단독 숫자는 합산하지 않는다. 표가 인식되지 않은 쪽은 별도 표시한다."""
    sheets = {}
    continued = set()
    previous = None
    for page_no, page in enumerate(getattr(doc,'pages',()),1):
        label = f'PDF {page_no}쪽'
        body = page.get('text') or ''
        scan = (getattr(doc,'ocr',{}) or {}).get(page_no-1,'')
        hinted = _hint(body) or _hint(scan)
        cells, profile, unclear = {}, None, []
        subtotal_lines = []
        lines = page.get('lines') or []
        if hinted and not any(_index(line.get('runs',())) for line in lines):
            restored = _glyph_lines(doc, page_no-1)
            if any(_index(line['runs']) for line in restored):
                lines = restored
        unit = ''
        for n, line in enumerate(lines,1):
            runs = line.get('runs') or []
            if not runs:
                continue
            content = _compact(line.get('text'))
            if re.fullmatch(r'[\[(（]?(?:중량)?단위[:：]?(?:kg|㎏|t|ton|톤|킬로그램)[\])）]?', content, re.I):
                unit = content
                _write(cells, n + int(label in continued), {1:unit})
                continue
            header = _index(runs) if _hint(content) or re.search('차량|차번|차번호',content) else None
            if header:
                profile = header
                _write(cells, n + int(label in continued), {i:text for i,(_,_,text) in enumerate(profile[0],1)})
                continue
            if any(weigh._TOTAL.fullmatch(_compact(v)) for *_,v in runs):
                if profile:
                    subtotal_lines.append(n)
                continue
            if _hint(content):
                if '계량내역' in content and profile and not any(weigh._date(v) for *_,v in runs):
                    profile = previous = None
                if re.search('차량번호|차번|계량일자|계근일자|계측일자',content):
                    # 모호한 새 머리행 이후에 직전 표의 열 순서를 쓰지 않는다.
                    profile = previous = None
                    unclear.append(n)
                continue
            date_present = any(weigh._date(v) for *_,v in runs)
            if profile and not date_present and all(weigh._UNIT.fullmatch(_compact(v)) for *_,v in runs):
                values = _align(profile,runs)
                if values and profile[1]['net'] in values:
                    _write(cells, n + int(label in continued), values)
                    # 다음 쪽이 표의 연속일 때 실중량의 명시 단위를 유지한다.
                    unit = '단위:' + weigh._unit(values[profile[1]['net']])
                else:
                    profile = previous = None
                    unclear.append(n)
                continue
            if profile is None and previous and date_present and previous[0] == page.get('width'):
                profile = previous[1]
                unit = unit or previous[2]
                continued.add(label)
                # 반복 머리행이 없는 다음 쪽은 바로 앞쪽과 너비·열 위치가 일치할 때만 이어 읽는다.
                _write(cells, 1, {i:text for i,(_,_,text) in enumerate(profile[0],1)})
                if unit:
                    _write(cells, 1, {len(profile[0])+1:unit})
            if profile is None:
                if previous and date_present and len(runs)>=3:
                    unclear.append(n)
                continue
            if not date_present and len(runs)<3:
                continue
            values = _align(profile,runs)
            if not values or not weigh._date(values.get(profile[1]['date'])):
                if date_present or len(runs)>=3 and any(weigh._num(v) is not None for *_,v in runs):
                    unclear.append(n)
                continue
            _write(cells, n + int(label in continued), values)
        if profile:
            previous = page.get('width'), profile, unit
        else:
            previous = None
        if weigh.find_header(cells,strict=True)[0]:
            sheets[label] = {'cells':cells}
            if subtotal_lines:
                sheets[label]['totals'] = subtotal_lines
        elif doc.group != 'weigh' and _official421(body + '\n' + str(scan or '')):
            pass                                  # 4.0.21: 수집허가 공문·허가증·신청서 안내문은 계측표가 아니다
        elif hinted or unclear or (doc.group == 'weigh' and not body.strip()):
            issues.append(f'{doc.name} · {label} 계측표의 문자층·열을 확인하세요. 이 쪽은 합산하지 않았습니다.')
        if unclear and label in sheets:
            issues.append(f'{doc.name} · {label} {", ".join(map(str,unclear))}줄의 열 구분을 확인하세요. 해당 줄은 합산 보류입니다.')
    if not sheets:
        return [], []
    tables = SimpleNamespace(name=doc.name, sha256=doc.sha256, relative=getattr(doc,'relative',''), sheets=sheets)
    rows, notes = weigh.read_sheets(tables, issues=issues)
    for label, table in sheets.items():
        if table.get('totals'):
            notes.append(f'{doc.name} · {label} 집계행 제외 · {", ".join(map(str,table["totals"]))}줄')
    for row in rows:
        if row['sheet'] in continued:
            row['row'] -= 1
            row['_cell'] = re.sub(r'\d+$', str(row['row']), row['_cell'])
    return rows, notes
