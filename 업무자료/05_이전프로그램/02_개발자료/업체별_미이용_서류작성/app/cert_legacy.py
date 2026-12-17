"""Recover actual annex images from a matched, completed certificate workbook."""
from __future__ import annotations

import hashlib
import io
import re
import struct
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import xlrd
from openpyxl import load_workbook
from PIL import Image

_ANNEXES = {2: '원목생산업', 3: '제재업', 4: '세금계산서', 5: '사진대지', 6: '계측증명서'}
_SKIP_WORDS = ('샘플', '견본', '양식', '예시')
_MAX_STREAM = 180 * 1024 * 1024


def is_verified_archive(attachment):
    """Accept an exact matched archive case or independently reconciled current uploads."""
    if not isinstance(attachment, dict):
        return False
    name = str(attachment.get('name') or '')
    archive = attachment.get('archiveBaseline') is True and attachment.get('archiveMode') == 'cert'
    upload = attachment.get('verifiedUploadCase') is True
    return bool((archive or upload) and attachment.get('archiveCaseId') and not attachment.get('referenceReason')
                and not attachment.get('attachmentHold') and not attachment.get('mixedBatch')
                and not any(word in name for word in _SKIP_WORDS))


def confirm_uploaded_baselines(files, scopes):
    """A filled-in application supplied for this case is itself a primary record."""
    from extract import CERTAPP, WEIGH, parcel_anchor
    if any(is_verified_archive(a) for a in files):
        return
    allowed = [a for a in files if not any(a.get(k) for k in
               ('container','referenceReason','attachmentHold','mixedBatch'))
               and not any(word in a.get('name','') for word in _SKIP_WORDS)]
    eligible = {a['name']:a for a in allowed}
    evidence=[s for s in scopes if s.get('name') in eligible and s.get('kind') in (CERTAPP, WEIGH)]
    apps=[s for s in evidence if s['kind']==CERTAPP]
    if not apps:return
    # A different case or a second delivery period must never donate its exhibits.
    for key in ('sites','batches'):
        candidates={v for s in evidence for v in (s.get(key) or []) if v}
        if len(candidates)>1:return
    for key in ('from','to','tonnes'):
        vals = {(_day(s[key]) if key!='tonnes' else _quantity(s[key]))
                for s in evidence if s.get(key)}
        vals.discard(None);vals.discard('')
        if key=='tonnes':
            if vals and max(vals)-min(vals)>Decimal('0.000000001'):return
        elif len(vals)>1:return
    fingerprint=sorted(a['name'] for a in allowed if any(k['name']==a['name'] for k in apps))
    case_id='current-'+hashlib.sha256(repr(fingerprint).encode()).hexdigest()[:24]
    for item in apps:
        a=eligible[item['name']]
        if Path(a['name']).suffix.lower() in ('.xls','.xlsx','.pdf'):
            a['verifiedUploadCase']=True
            a['archiveCaseId']=case_id
            a['archiveSite']=next(iter(item.get('sites') or []),'')


def _text(value):
    return re.sub(r'\s+', '', str(value or '').strip())


def _day(value):
    if isinstance(value, (datetime, date)):
        return value.strftime('%Y-%m-%d')
    m = re.search(r'(20\d\d)\D+(\d{1,2})\D+(\d{1,2})', str(value or ''))
    return f'{m[1]}-{int(m[2]):02}-{int(m[3]):02}' if m else ''


def _quantity(value):
    try:
        return Decimal(str(value).strip().replace(',', ''))
    except (ValueError, InvalidOperation):
        return None


def _same_form(at, data):
    """Do not move old annexes to a changed parcel, permit, period or quantity."""
    from extract import parcel_anchor
    delta = -1 if _text(at(4,0)) == "신청자" else 0
    site = at(10 + delta, 3)
    if not site:
        return False
    active = str(data.get('site') or '')
    if active and _text(site) != _text(active):
        source_parcel, active_parcel = parcel_anchor(site), parcel_anchor(active)
        if not source_parcel or source_parcel != active_parcel:
            return False
        # Different accompanying parcel counts or administrative areas must not collapse.
        for regex in (r'외\s*(\d+)\s*필지', r'([가-힣]{2,}[시군구])\s'):
            a = re.search(regex, str(site))
            b = re.search(regex, active)
            if a and b and a[1] != b[1]:
                return False
    checks = (('permitNo', 18, 3, _text), ('actualFrom', 19, 3, _day),
              ('actualTo', 19, 7, _day), ('actualTotal', 22, 5, _quantity))
    for field, row, col, normalize in checks:
        current = data.get(field)
        if current is not None and str(current).strip():
            lhs, rhs = normalize(at(row + delta, col)), normalize(current)
            if field=='actualTotal' and lhs is not None and rhs is not None and abs(lhs-rhs)<=Decimal('0.000000001'):
                continue
            if lhs is not None and rhs is not None and lhs!='' and rhs!='' and lhs != rhs:
                return False
    return True


def _role(name):
    normalized = _text(name)
    return next((idx for idx, label in _ANNEXES.items() if label in normalized), None)


def _photo_phase(at, row):
    for i in range(row, row + 3):
        for j in range(4):
            caption = _text(at(i, j))
            if '반출전사진' in caption:
                return '전'
            if '반출후사진' in caption:
                return '후'
    return '시점 미확인'


def _drawing_stream(memory, start, select):
    chunks = []
    continued = False
    position = start
    while position + 4 <= len(memory):
        typ, size = struct.unpack_from('<HH', memory, position)
        position += 4
        if position + size > len(memory):
            raise ValueError('손상된 XLS 레코드')
        if typ == select or (continued and typ == 0x003C):
            chunks.append(memory[position:position + size])
            continued = True
        else:
            continued = False
        position += size
        if typ == 0x000A:
            break
    return b''.join(chunks)


def _records(data, depth=0):
    pos = 0
    while pos + 8 <= len(data):
        opt, typ, size = struct.unpack_from('<HHI', data, pos)
        end = pos + size + 8
        if end > len(data):
            break
        payload = data[pos + 8:end]
        yield typ, opt, payload
        if (opt & 0xF) == 15 and depth < 16:
            yield from _records(payload, depth + 1)
        pos = end


def _bitmap(bse):
    if len(bse) < 44:
        return None
    offset = 36 + bse[33]
    if offset + 8 > len(bse):
        return None
    opt, typ, size = struct.unpack_from('<HHI', bse, offset)
    if offset + size + 8 > len(bse):
        return None
    data = bse[offset + 8:offset + 8 + size]
    if typ in (0xF01D, 0xF02A, 0xF01E, 0xF029):
        for signature in (b'\x89PNG\r\n\x1a\n', b'\xff\xd8\xff', b'II*\0', b'MM\0*'):
            p = data.find(signature, 0, 42)
            if p >= 0:
                return data[p:]
    if typ == 0xF01F:
        for head in (17, 33):
            if len(data) >= head + 40 and int.from_bytes(data[head:head+4], 'little') in (40, 108, 124):
                try:
                    with Image.open(io.BytesIO(data[head:])) as img:
                        stream = io.BytesIO()
                        img.save(stream, format='PNG')
                        return stream.getvalue()
                except (ValueError, OSError):
                    continue
    return None


def _shapes(stream):
    for typ, opt, container in _records(stream):
        if typ != 0xF004:
            continue
        idx = 0
        has_picture_name = False
        anchor = None
        for typ, opt, body in _records(container):
            if typ == 0xF010 and len(body) >= 18:
                _, col, _, row, _, last_col, _, last_row, _ = struct.unpack_from('<9H', body)
                anchor = (row, col, last_row, last_col)
            elif typ == 0xF00B:
                for i in range(min(opt >> 4, len(body) // 6)):
                    key, value = struct.unpack_from('<HI', body, 6*i)
                    if key & 0x3FFF == 0x0104:
                        idx = value
                    elif key & 0x3FFF == 0x0105 and key & 0x8000:
                        has_picture_name = True
        if (idx or has_picture_name) and anchor:
            yield idx, anchor


def _sheet_value(sheet):
    def at(row, col):
        if row >= sheet.nrows or col >= sheet.ncols:
            return ''
        cell = sheet.cell(row, col)
        return cell.value
    return at


def _from_xls(path, data, add, notes, name):
    book = xlrd.open_workbook(str(path), on_demand=True, formatting_info=True, logfile=io.StringIO())
    try:
        names = book.sheet_names()
        if '발급신청서' not in _text(names[0]):
            raise ValueError('발급신청서 표지 확인 필요')
        front = book.sheet_by_index(0)
        def at(row, col):
            value = _sheet_value(front)(row, col)
            if row < front.nrows and col < front.ncols and front.cell_type(row, col) == xlrd.XL_CELL_DATE:
                return xlrd.xldate_as_datetime(value, book.datemode)
            return value
        if not _same_form(at, data):
            notes.append(f'{name} · 신청서 표지와 금회 소재지·신고번호·기간·수량이 일치하지 않아 별지를 보류했습니다.')
            return
        drawing = _drawing_stream(book.mem, book.base, 0x00EB)
        store = [bse for typ, _, bse in _records(drawing) if typ == 0xF007]
        for i, sheet_name in enumerate(names):
            tab = _role(sheet_name)
            if tab is None:
                continue
            values = _sheet_value(book.sheet_by_index(i))
            stream = _drawing_stream(book.mem, book._sh_abs_posn[i], 0x00EC)
            absent = 0
            for idx, (row, col, last_row, last_col) in _shapes(stream):
                # The weights worksheet also contains a small seal. Only full document pictures qualify.
                if tab == 6 and (last_row - row < 8 or last_col - col < 3):
                    continue
                raw = _bitmap(store[idx - 1]) if 0 < idx <= len(store) else None
                if raw:
                    add(tab, sheet_name, row, raw, _photo_phase(values, row) if tab == 5 else '')
                else:
                    absent += 1
            if absent:
                notes.append(f'{name} · {sheet_name}의 그림 {absent}개는 XLS에 원본 이미지가 저장되지 않았거나 지원하지 않는 형식입니다. 같은 건 PDF와 별도 첨부가 있으면 함께 반영합니다.')
    finally:
        book.release_resources()


def _from_xlsx(path, data, add, notes, name):
    book = load_workbook(path, read_only=False, data_only=True, keep_links=False)
    try:
        front = book.worksheets[0]
        if '발급신청서' not in _text(front.title):
            raise ValueError('발급신청서 표지 확인 필요')
        if not _same_form(lambda r,c: front.cell(r+1,c+1).value, data):
            notes.append(f'{name} · 신청서 표지와 금회 소재지·신고번호·기간·수량이 일치하지 않아 별지를 보류했습니다.')
            return
        for sheet in book.worksheets:
            tab = _role(sheet.title)
            if tab is None:
                continue
            for picture in sheet._images:
                start = getattr(picture.anchor, '_from', None)
                if start is None:
                    continue
                if tab == 6:
                    end = getattr(picture.anchor, 'to', None)
                    if end is None or end.row - start.row < 8 or end.col - start.col < 3:
                        continue
                phase = _photo_phase(lambda r,c: sheet.cell(r+1,c+1).value, start.row) if tab == 5 else ''
                add(tab, sheet.title, start.row, picture._data(), phase)
    finally:
        book.close()


def collect_annexes(attachments, data):
    """Return sheet-linked image records plus explicit notices. Never dereference linked pictures."""
    sources = [a for a in attachments if is_verified_archive(a)]
    if len({a['archiveCaseId'] for a in sources}) > 1:
        return [], ['둘 이상의 증명 신청 현장이 확인되어 기존 신청서의 별지 전사를 보류했습니다.']
    results, notes, seen = [], [], set()
    for a in sources:
        path = Path(str(a.get('path') or ''))
        name = str(a.get('name') or path.name)
        ext = path.suffix.lower()
        if ext not in ('.xls', '.xlsx') or not path.is_file():
            continue
        if path.stat().st_size > _MAX_STREAM:
            notes.append(f'{name} · 원본 용량이 커서 별지 그림을 추출하지 못했습니다. 첨부 원본을 확인하세요.')
            continue
        def add(tab, sheet, row, raw, phase):
            with Image.open(io.BytesIO(raw)) as pic:
                if min(pic.size) < 96:
                    notes.append(f'{name} · {sheet} {row+1}행의 작은 그림은 별지에 배치하지 않았습니다.')
                    return
                pic.verify()
            digest = hashlib.sha256(raw).hexdigest()
            key = (tab, digest, phase)
            if key in seen:
                return
            seen.add(key)
            results.append({'tab': tab, 'sheet': sheet, 'row': row, 'blob': raw, 'sha256': digest,
                            'name': name, 'source': str(path), 'title': f'{sheet} · 원본 {row+1}행',
                            'phase': phase, 'archiveCaseId': a['archiveCaseId']})
        try:
            if ext == '.xls':
                _from_xls(path, data, add, notes, name)
            else:
                _from_xlsx(path, data, add, notes, name)
        except Exception as exc:
            notes.append(f'{name} · 기존 신청서의 별지를 모두 확인하지 못했습니다 ({type(exc).__name__}). 첨부 원본을 확인하세요.')
    return results, notes
