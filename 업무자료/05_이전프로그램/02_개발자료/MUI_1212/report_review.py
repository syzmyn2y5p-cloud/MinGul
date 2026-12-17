"""Rebuild the site and cell index from MUI_1212/audit.json without changing source workbooks."""
import collections
import datetime
import json
import math
import re
import sys
import subprocess
import zipfile
from pathlib import Path

from lxml import etree as X
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter as col

ROOT = Path(__file__).resolve().parent
NODE = Path.home() / '.cache/codex-runtimes/codex-primary-runtime/dependencies/node'
OUT = ROOT / '수집신청자료_역산.xlsx'
records = json.loads((ROOT / 'audit.json').read_text('utf-8-sig'))
primary = [d for d in records if not d.get('duplicate')]
by_id = {d['id']: d for d in primary}
assert len({d['sha'] for d in records}) == len(primary)
folders = {f: i for i, f in enumerate(sorted(set(d['folder'] for d in records)), 1)}
books = [d for d in primary if 'site' in d]
sheets = []
specs = []


def number(v):
    return type(v) in (float, int) and math.isfinite(v)


def valid_sum(rows, c):
    values = [r[c] for r in rows]
    return math.fsum(values) if values and all(map(number, values)) else None


def source_text(value):
    if not isinstance(value, str):
        return value
    value = re.sub(r'(?<!\d)(?:0\d{1,2}[-. ]?\d{3,4}[-. ]?\d{4}|\d{6}[- ]?\d{7})(?!\d)', '[가림]', value)
    value = re.sub(r'[\x00-\x08\x0B\x0C\x0E-\x1F]', '', value)
    return "'" + value if value.startswith('=') else value


def date_serial(value):
    match = re.fullmatch(r'\s*(\d{4})[.\-/] *(\d{1,2})[.\-/] *(\d{1,2})\.?\s*', str(value))
    if not match:
        return value
    try:
        date = datetime.date(*map(int, match.groups()))
    except ValueError:
        return value
    return (date - datetime.date(1899, 12, 30)).days


def add(name, title, note, labels, widths, data, formats=None, freeze=2, formulas=None, warnings=None):
    assert len(labels) == len(widths) and all(len(r) == len(labels) for r in data), name
    spec = dict(name=name, title=title, note=note, labels=labels, widths=widths,
                rows=[[source_text(x) for x in r] for r in data], formats=formats or {},
                freeze=freeze, formulas=formulas or {}, warnings=warnings or [])
    specs.append(spec)
    return spec


def flagged(value):
    return '표시' if value else '재확인'


field_rows, admin, frm_diff, frm_state = [], [], [], []
for r, d in enumerate(books, 7):
    parts = [d.get(k) for k in ('tons', 'con', 'broad')]
    delta = round(parts[0]-parts[1]-parts[2], 9) if all(map(number, parts)) else None
    state = '값 부족' if delta is None else '차이' if delta else '일치'
    review = []
    if number(d.get('collection')) and d['collection'] == d.get('surveyVol'):
        review.append('수집면적과 조사서 V12 재적이 같은 숫자. 셀 참조 확인')
    if not d.get('applicant'):
        review.append('신청업체 식별 필요')
    if not d.get('period'):
        review.append('수집기간 원문 확인')
    if not d.get('purpose'):
        review.append('벌채목적 표시 확인')
    if not d.get('holder'):
        review.append('수허가자 또는 매수자 확인')
    if not d.get('permit'):
        review.append('허가번호 확인')
    field_rows.append([d['id'], d['site'], ', '.join(d.get('applicant', [])), d.get('area'), d.get('count'),
                       d.get('collection'), d.get('vol'), *parts, delta, state, '\n'.join(review) or None])
    frm_diff.append(f'=IF(COUNT(I{r}:K{r})=3,ROUND(I{r}-J{r}-K{r},9),"")')
    frm_state.append(f'=IF(COUNT(I{r}:K{r})=3,IF(L{r}=0,"일치","차이"),"값 부족")')
    admin.append([d['id'], d['site'], d.get('authority'), date_serial(d.get('date')), d.get('period'),
                  flagged(d.get('permit')), flagged(d.get('holder')), flagged(d.get('purpose')),
                  d.get('surveyArea'), d.get('surveyCount'), d.get('surveyVol'), d.get('surveyT'), d.get('schema','일반')])

detail, groups, formulas = [], [], collections.defaultdict(list)
for d in primary:
    for q in d.get('qty', []):
        start = 7 + len(detail)
        for row in q['rows']:
            assert len(row) == 20, (d['id'], q['name'], row[0])
            detail.append([d['id'], q['name'], *row[:7], row[18], *row[7:11], row[19], *row[11:18]])
        stop = 6 + len(detail)
        source = detail[start-7:stop-6]
        sums = []
        for dest, src in zip('FGHIJKLM', 'HJLOTUVW'):
            pos = ord(src)-ord('B')
            value = valid_sum(source, pos)
            sums.append(value)
            region = f"'수종별 원본'!{src}{start}:{src}{stop}"
            if source:
                formulas[dest].append(f'=IF(COUNT({region})=ROWS({region}),SUM({region}),"")')
            else:
                formulas[dest].append(None)
        groups.append([d['id'], d.get('site'), q['name'], len(source), *sums,
                       '유효행 없음' if not source else ('일부 값 부족' if None in sums else '집계'),
                       f'{start}~{stop}' if source else None])
    for i, (name, state, cells, count, errors) in enumerate(d.get('sheets',[]), 1):
        sheets.append([d['id'], i, name, {'visible':'표시', 'hidden':'숨김', 'veryHidden':'매우 숨김'}.get(state,state),
                       cells, count, errors, d['type'], d.get('site')])


def masked_path(record):
    # The full SHA remains the exact key. Keep only business and location tokens from personal file names.
    text = record['rel'].split('\\', 1)[-1]
    words = set('수집신청 수집신청서 수집허가신청서 수집 수집신고 미이용 미이용산림바이오매스 산림바이오매스 산림 바이오매스 신청 신청서 허가 신고 허가신청서 허가증 허가서 설계서 허가공문 공문 입목벌채 입목 벌채 굴취 신고서 입목벌채허가증 벌채허가증 벌채허가 사업 사업계획서 인가서 승인서 원목생산업 등록증 사업자등록증 원목생산업등록증 입목축적조사서 산림조사서 수량표 소반 재적조서 재적 야장 산림경영계획 산림경영계획서 표준지 설계 도면 붙임 첨부 사본 전주원목 강현우드 송촌원목 으뜸산업 대한이앤이 지멧 포레스트 에코에너지원 디에스 변경 수정 최종 원본'.split())
    def redact(m):
        s = m[0]
        if s in words or s == '산' or s.endswith(('특별자치도','특별시','광역시','읍','면','리','동','번지','필지')):
            return s
        if len(s) >= 3 and s.endswith(('군','시','구')):
            return s
        return '…'
    return re.sub(r'[가-힣]+',redact,source_text(text))


index_rows = []
members = collections.Counter(d.get('archive') for d in records)
for d in records:
    first = by_id[d.get('duplicate', d['id'])]
    assert first['sha'] == d['sha']
    where = '내부' if d.get('archive') else '폴더'
    count = first.get('pages') if first['ext'] in ('.pdf','.xlsx','.xls','.xlsm') else None
    ocr = '있음' if first.get('ocr') else '없음' if 'ocr' in first else None
    index_rows.append([d['id'], d.get('duplicate'), d['folder'].split('\\')[0], folders[d['folder']], where,
                       d.get('archive'), d['ext'][1:].upper(), first['type'], first['status'], count,
                       first.get('textpages'), ocr, d['size'], masked_path(d), d['sha'], '사본' if d.get('duplicate') else '대표'])
archives = [[d['id'], d['folder'].split('\\')[0], folders[d['folder']], d['status'], members[d['id']],
             sum(1 for x in records if x.get('archive') == d['id'] and x.get('duplicate')),
             ', '.join(str(x['id']) for x in records if x.get('archive') == d['id'])]
            for d in records if d['ext']=='.zip']

metrics = []
def metric(topic, label, value, expression, note):
    metrics.append([topic, label, value, expression, note])


def ref(tab, c, n):
    return f"'{tab}'!{c}7:{c}{n+6}"


def countif(tab, c, n, criteria):
    return f'=COUNTIF({ref(tab,c,n)},"{criteria}")'


n, m = len(records), len(field_rows)
metric('파일','폴더 원본',sum(not d.get('archive') for d in records),countif('파일 색인','F',n,'폴더'),'수집신청자료의 하위 폴더 포함')
metric('파일','ZIP 내부',sum(bool(d.get('archive')) for d in records),countif('파일 색인','F',n,'내부'),'압축파일과 내부 문서는 개별 파일로 기록')
metric('파일','전체 색인',n,'=SUM(D7:D8)','폴더 원본과 ZIP 내부 파일의 합계')
metric('파일','동일 내용 사본',n-len(primary),f"=COUNT({ref('파일 색인','C',n)})",'SHA-256이 같은 파일 중 첫 파일을 대표로 선정')
metric('파일','고유 파일',len(primary),'=D9-D10','이하 신청자료와 시트는 대표 파일 기준')
metric('신청서','허가신청서',m,f"=COUNT({ref('허가신청','B',m)})",'작성본 수 기준. 같은 현장의 수정본을 포함할 수 있음')
for key, note in [('일치','신청 총중량에서 침엽수와 활엽수를 뺀 값이 0'),('차이','허가신청 탭에서 차이 필터로 확인'),('값 부족','합계, 침엽수, 활엽수 중 숫자가 빠진 경우')]:
    metric('중량 대조',key,sum(r[11]==key for r in field_rows),countif('허가신청','M',m,key),note)
metric('계산 근거','수량표',len(groups),f"=COUNT({ref('소반별 집계','B',len(groups))})",'유효행이 없는 양식도 포함')
metric('계산 근거','유효한 수종 행',len(detail),f"=COUNT({ref('수종별 원본','B',len(detail))})",'원본 수종과 흉고, 수고, 양수 본수를 함께 확인한 행')
metric('엑셀','전체 시트',len(sheets),f"=COUNT({ref('시트 색인','B',len(sheets))})",'숨김과 매우 숨김 포함')
metric('엑셀','오류값이 있는 시트',sum(r[6]>0 for r in sheets),countif('시트 색인','H',len(sheets),'>0'),'원본에 저장된 오류값 기준. 참조표와 빈 서식 포함')
metric('PDF','문자층 없는 스캔',sum(d['status']=='스캔' for d in primary),
       f'''=COUNTIFS({ref('파일 색인','J',n)},"스캔",{ref('파일 색인','Q',n)},"대표")''',
       '한 페이지도 공백 제외 30자 이상이 되지 않는 파일')
metric('판독','기존 OCR 자료',sum(d.get('ocr',False) for d in primary),
       f'''=COUNTIFS({ref('파일 색인','M',n)},"있음",{ref('파일 색인','Q',n)},"대표")''',
       'PDF 및 이미지의 SHA-256과 일치한 OCR 보관 자료')
metric('판독','한글 미리보기',sum(d['status']=='미리보기 판독' for d in primary),
       f'''=COUNTIFS({ref('파일 색인','J',n)},"미리보기 판독",{ref('파일 색인','Q',n)},"대표")''','미리보기 범위만 판독')
metric('판독','파일 열기 오류',sum(d['status'].startswith('오류') for d in primary),
       f'''=COUNTIFS({ref('파일 색인','J',n)},"오류*",{ref('파일 색인','Q',n)},"대표")''','HWP 별도 판독 및 스캔 문서는 분리해 표시')
num = '#,##0.0000##'
integers = '#,##0'
add('요약','미이용 산림바이오매스 수집허가 자료 검토',
    '에코에너지원    2026. 12. 12.    수집신청자료 전체 폴더 기준',
    ['구분','검토 항목','건수','범위와 기준'],[18,29,16,67],
    [[a,b,c,e] for a,b,c,f,e in metrics],{'D':integers},0,{'D':[x[3] for x in metrics]})
add('허가신청','현장별 수집허가 신청 수량과 중량 대조',
    '차이(t) = 총중량 − 침엽수 − 활엽수. 소수점 아래 9자리까지 대조합니다. 신청서 수치는 파일별 저장값입니다.',
    ['파일 ID','임산물 소재지','신청업체','벌채면적\n(㎡)','벌채본수\n(본)','수집면적\n(㎡)','재적\n(㎥)','총중량\n(t)','침엽수\n(t)','활엽수\n(t)','차이\n(t)','중량 대조','확인 항목'],
    [13,40,17,17,15,18,17,17,17,17,17,15,44],field_rows,
    {**{c:num for c in 'GHIJK'},'E':'#,##0.00##','F':'#,##0.00##','L':'#,##0.000000###'},3,
    {'L':frm_diff,'M':frm_state},[('M','차이'),('M','값 부족')])
add('허가사항','허가 근거와 수집예정수량조사서 기재값',
    '허가번호 및 수허가자는 기재 여부로 표시했습니다. H12, T12, V12, O31은 조사서의 셀 위치입니다.',
    ['파일 ID','임산물 소재지','관할 기관','허가 등 일자','수집기간','허가번호','수허가자\n또는 매수자','벌채목적\n선택','H12 면적\n(ha)','T12 본수\n(본)','V12 재적\n(㎥)','O31 저장값','양식'],
    [13,40,24,24,42,15,18,14,15,16,17,18,14],admin,{'E':'yyyy-mm-dd','J':num,'K':'#,##0.00##','L':num,'M':num},3,
    warnings=[(c,'재확인') for c in 'GHI'])
add('소반별 집계','수량표별 본수와 주산물 및 부산물',
    '수량표의 유효행을 합산했습니다. 표준지와 현장 전체는 범위가 다를 수 있습니다. 수종별 원본 탭에서 행 번호로 대조하세요.',
    ['파일 ID','임산물 소재지','소반 또는\n수량표 시트','유효행','본수\n(본)','재적\n(㎥)','중량\n(kg)','가지와 잎\n(kg)','주산물\n(kg)','주산물\n(㎥)','부산물\n(kg)','부산물\n(㎥)','집계 상태','수종별 원본\n행 범위'],
    [13,38,26,13,14,17,18,17,18,17,18,17,18,18],groups,
    {**{c:num for c in 'GHIJKLM'},'E':integers,'F':integers},4,dict(formulas),[('N','일부 값 부족'),('N','유효행 없음')])
add('수종별 원본','수종별 실측 항목과 원본 수량표 계산값',
    'E~W열은 원본 수량표의 열과 같습니다. 파일 ID, 시트명, 원본 행으로 셀을 찾을 수 있습니다. 전환계수와 조재율은 저장값 기준입니다.',
    ['파일 ID','수량표 시트','원본 행','수종','흉고','수고','본수\n(본)','단재적\n(㎥)','재적\n(㎥)','단목 중량\n(kg)','전체 중량\n(kg)','전환계수\n가지','전환계수\n잎','가지와 잎\n(kg)','가지와 잎\n(㎥)','조재율\n(%)','초두부\n(kg)','초두부\n(㎥)','주산물\n(kg)','주산물\n(㎥)','부산물\n(kg)','부산물\n(㎥)'],
    [13,25,13,24,13,13,13,16,16,16,17,15,15,17,16,15,17,16,18,16,18,16],detail,
    {**{c:num for c in 'IJKLMNOPRSTUVW'},'H':integers},5)
add('파일 색인','폴더 원본과 ZIP 내부 파일 판독 내역',
    '동일본 ID는 내용이 같은 대표 파일입니다. 파일명 일부는 가렸습니다. 전체 SHA-256으로 원본을 구분합니다.',
    ['파일 ID','동일본 ID','상위 폴더','폴더 ID','위치','ZIP ID','형식','문서 구분','판독 상태','쪽 또는\n시트 수','문자층\n판독 쪽','OCR 자료','바이트','하위 경로 및 파일명 일부','SHA-256','집계 기준'],
    [13,15,32,14,12,12,13,22,22,14,15,15,18,62,82,15],index_rows,{'N':integers},3)
add('ZIP 목록','압축파일별 내부 파일 추적',
    '파일 색인의 ZIP ID로 압축파일과 내부 파일을 연결합니다. 내부 사본에는 폴더 및 다른 압축파일과 같은 내용도 포함합니다.',
    ['ZIP ID','상위 폴더','폴더 ID','판독 상태','내부 파일','동일본 사본','내부 파일 ID'],
    [14,33,15,25,15,16,55],archives)
add('시트 색인','엑셀 원본의 전체 시트와 오류값',
    '고유 파일의 시트 순서입니다. XLS 수식 수는 공란입니다. 원본의 오류값은 빈 서식 또는 참조표에서도 발생할 수 있습니다.',
    ['파일 ID','시트 순서','시트명','표시 상태','읽은 셀','수식 셀','오류값 셀','구분','임산물 소재지'],
    [13,15,42,18,16,16,16,20,46],sheets,{c:integers for c in 'EFGH'},4)
guide = [
    ['파일 연결','파일 ID','허가신청, 허가사항, 수량표, 시트 색인은 대표 파일 ID를 공유합니다. 사본은 파일 색인의 동일본 ID를 따릅니다.'],
    ['신청서','일반 양식','신청업체 D8, 기관 D11, 허가번호 D13, 허가일 J13, 수허가자 D17, 소재지 D18, 벌채목적 D19:D22, 벌채면적 D24, 본수 J24'],
    ['신청서','일반 양식 수집량','수집면적 D29, 재적 E29, 총중량 H29, 침엽수 J29, 활엽수 L29, 수집기간 D30'],
    ['신청서','광주 양식','신청업체 D7, 기관 D9, 허가번호 D11, 허가일 K11, 수허가자 D15, 소재지 D16, 벌채목적 D17:D20, 벌채면적 D22, 본수 K22'],
    ['신청서','광주 양식 수집량','수집면적 D26, 재적 E26, 총중량 I26, 침엽수 J26, 활엽수 L26, 수집기간 D27'],
    ['조사서','미이용예정수량조사서','면적 H12, 전체 본수 T12, 전체 재적 V12, 수집량 위치 O31. 문서에 따라 O31이 비거나 일부 항목만 담을 수 있습니다.'],
    ['중량','침엽수 및 활엽수','총중량, 침엽수, 활엽수에 숫자가 모두 있어야 대조합니다. 차이가 있는 원본은 소수점 처리와 누락 수종을 다시 확인하세요.'],
    ['면적','단위 검토','수집면적과 조사서 전체 재적이 같은 경우 서로 다른 단위의 셀을 연결했을 가능성이 있어 허가신청 탭에 표시했습니다.'],
    ['수량표','유효행 기준','E2에 수종, H2에 본수가 있는 시트에서 4~1499행 중 합계 또는 수량 요약 앞까지 탐색합니다. 수종이 있고 흉고와 수고가 숫자이며 본수가 양수인 행을 집계했습니다.'],
    ['수량표','집계 범위','원본에 저장된 계산 결과를 합산했습니다. 각 항목에 숫자가 하나라도 빠지면 그 합계는 공란입니다. 원목 중량, 주산물, 부산물은 개별 열로 확인하세요.'],
    ['수량표','해석','표준지 수량과 신청서의 현장 환산량은 조사면적에 따라 다릅니다. 그림, 서명, 직인, 미저장 수식의 계산 결과는 별도 검토가 필요합니다.'],
    ['시트','오류값','원본 저장값에서 Excel 오류 기호 7종을 집계했습니다. 전체 수식을 Excel에서 다시 계산할 때 결과가 달라질 수 있습니다.'],
    ['문서','PDF와 OCR','쪽별 공백 제외 30자 이상을 문자층 판독으로 분류합니다. OCR은 파일 해시가 일치하는 기존 결과의 보유 여부를 나타냅니다.'],
    ['문서','한글 파일','본문 판독, 미리보기 판독, HWP 본문 별도를 구분합니다. 미리보기에는 일부 페이지와 첨부 내용이 빠질 수 있습니다.'],
    ['판독 범위','수집신청자료','직인, 민감정보 및 수허가자 성명은 별도 대조 대상입니다. 중복 제외는 파일 내용 기준이며 현장별 최종본은 변경 이력과 관할 기관 접수 내역으로 결정합니다.']
]
add('셀 위치와 기준','신청서 양식별 원본 셀과 집계 기준',
    '원본 저장값과 역산한 합계를 구분해 확인하세요. 파일 ID와 시트명은 파일 색인 및 시트 색인에서 확인할 수 있습니다.',
    ['구분','검토 항목','원본 위치와 판독 범위'],[20,30,99],guide,freeze=2)

BUILDER = r"""
import {Workbook,SpreadsheetFile} from '@oai/artifact-tool';
import fs from 'node:fs/promises';
const [dataPath,outPath,previewDir] = process.argv.slice(1);
const specs = JSON.parse(await fs.readFile(dataPath,'utf8'));
const book = Workbook.create();
const sheets=specs.map(s=>book.worksheets.add(s.name));
for (const [i, spec] of specs.entries()){
  const sh=sheets[i], n=spec.rows.length, m=spec.widths.length, last=n+6;
  sh.showGridLines=false;
  const cells=(r,c,h,w)=>sh.getRangeByIndexes(r,c,h,w);
  const block=cells(0,1,last,m);
  block.format.font={name:'맑은 고딕',size:10,color:'#23292F'};
  block.format.verticalAlignment='center';
  cells(0,0,1,1).format.columnWidth=2.83203125;
  spec.widths.forEach((w,c)=>{cells(0,1+c,1,1).format.columnWidth=w});
  cells(1,1,1,1).values=[[spec.title]];
  cells(1,1,1,m).format.borders={bottom:{style:'thin',color:'#927968'}};
  cells(1,1,1,m).format.font={name:'맑은 고딕',size:14,bold:true,color:'#51382B'};
  cells(1,1,1,m).format.rowHeight=28;
  cells(2,1,1,1).values=[[spec.name]];
  cells(2,1,1,1).format.font={name:'맑은 고딕',size:10,bold:true,color:'#68574D'};
  cells(3,1,1,1).format.rowHeight=6;
  cells(4,1,1,1).values=[[spec.note]];
  cells(4,1,1,m).format.font={name:'맑은 고딕',size:10,italic:true,color:'#5C514A'};
  cells(4,1,1,m).format.rowHeight=22;
  const head=cells(5,1,1,m);
  head.values=[spec.labels];
  head.format.fill='#EEEAE5';
  head.format.font={name:'맑은 고딕',size:10,bold:true,color:'#49382B'};
  head.format.horizontalAlignment='center';
  head.format.wrapText=true;
  head.format.rowHeight=34;
  const rows=cells(6,1,n,m);
  rows.values=spec.rows;
  rows.format.rowHeight=16;
  rows.format.wrapText=true;
  for(const [c,fmt] of Object.entries(spec.formats)){
    const range=sh.getRange(c+'7:'+c+last);
    range.setNumberFormat(fmt);
    range.format.horizontalAlignment='right';
  }
  if(i===0){
    cells(6,3,n,1).format.font={name:'맑은 고딕',size:10,bold:true,color:'#234862'};
    rows.format.rowHeight=23;
  }
}
for (const [i, spec] of specs.entries()){
  const sh=sheets[i], last=spec.rows.length+6;
  for(const [c,formulas] of Object.entries(spec.formulas)){
    sh.getRange(c+'7:'+c+last).formulas=formulas.map(f=>[f??'=""']);
  }
  for (const [c,v] of spec.warnings){
    sh.getRange(c+'7:'+c+last).conditionalFormats.addCustom('='+c+'7="'+v+'"',
       {fill:'#FAE8E0',font:{bold:true,color:'#A12B26'}});
  }
}
book.recalculate();
console.log((await book.inspect({kind:'table',range:'요약!B7:D16',include:'values,formulas',tableMaxRows:10,tableMaxCols:3,maxChars:620})).ndjson);
console.log((await book.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!',options:{useRegex:true,maxResults:5},maxChars:410})).ndjson);
const out=await SpreadsheetFile.exportXlsx(book);
await out.save(outPath);
if (process.env.MUI_RENDER_REPORT) for (const [i,spec] of specs.entries()){
 const view=await book.render({sheetName:spec.name,range:i===0?'A1:E23':'A1:'+String.fromCharCode(65+Math.min(spec.labels.length,12))+'10',scale:0.86,format:'png'});
 await fs.writeFile(previewDir+'/'+i+'.png',new Uint8Array(await view.arrayBuffer()));
}
"""


def lines(value, width):
    if not isinstance(value,str):
        return 1
    import unicodedata
    return sum(max(1, math.ceil(sum(2 if unicodedata.east_asian_width(ch) in 'FW' else 1 for ch in part)
                                / max(1,width*.81))) for part in value.splitlines())


def finish(source,out):
    # Add simultaneous two-axis freezing, repeat rows, defined print areas and filters.
    ns='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    with zipfile.ZipFile(source) as src, zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as target:
        for item in src.infolist():
            raw=src.read(item)
            match=re.match(r'xl/worksheets/sheet(\d+)\.xml$',item.filename)
            if item.filename=='xl/workbook.xml':
                tree=X.fromstring(raw)
                calc=tree.find(ns+'calcPr')
                if calc is None:
                    calc=X.SubElement(tree,ns+'calcPr')
                calc.attrib.update({'calcMode':'autoNoTable','iterate':'1','iterateCount':'100','iterateDelta':'0.001','fullCalcOnLoad':'1'})
                names=tree.find(ns+'definedNames')
                if names is None:
                    names=X.Element(ns+'definedNames')
                    tree.insert(tree.index(calc),names)
                for i,spec in enumerate(specs):
                    full=f"'{spec['name']}'!"
                    end=col(len(spec['labels'])+1)
                    endrow=len(spec['rows'])+6
                    X.SubElement(names,ns+'definedName',name='_xlnm.Print_Area',localSheetId=str(i)).text=full+'$B$2:$'+end+'$'+str(endrow)
                    if i:
                        X.SubElement(names,ns+'definedName',name='_xlnm.Print_Titles',localSheetId=str(i)).text=full+'$1:$6'
                raw=X.tostring(tree,encoding='utf-8',xml_declaration=True)
            if match:
                i=int(match[1])-1
                spec=specs[i]
                tree=X.fromstring(raw)
                rows=tree.find(ns+'sheetData')
                tree.find(ns+'cols')[0].set('width','2.625')
                end=col(len(spec['labels'])+1)
                views=tree.find(ns+'sheetViews')
                view=views.find(ns+'sheetView')
                if i:
                    k=spec['freeze']
                    coordinate=col(k+1)+'7'
                    for e in list(view):
                        if e.tag in (ns+'pane',ns+'selection'):
                            view.remove(e)
                    X.SubElement(view,ns+'pane',xSplit=str(k),ySplit='6',topLeftCell=coordinate,
                                 activePane='bottomRight',state='frozen')
                    X.SubElement(view,ns+'selection',activeCell=coordinate,sqref=coordinate,pane='bottomRight')
                    filt=X.Element(ns+'autoFilter',ref=f'B6:{end}{len(spec["rows"])+6}')
                    tree.insert(tree.index(rows)+1,filt)
                for r in rows:
                    idx=int(r.get('r'))
                    if idx<7:
                        continue
                    data=spec['rows'][idx-7]
                    height=max(lines(v,w) for v,w in zip(data,spec['widths']))
                    r.set('ht',str(max(23 if i==0 else 16,16*height)))
                    r.set('customHeight','1')
                    for c in r:
                        if c.find(ns+'f') is None:
                            continue
                        expected=data[ord(c.get('r')[0])-66]
                        value=c.find(ns+'v')
                        if value is None:
                            value=X.SubElement(c,ns+'v')
                        if c.get('t')=='e':
                            raise ValueError(f"계산 오류 {spec['name']} {c.get('r')} {value.text}")
                        if number(expected):
                            if value.text is not None and not math.isclose(float(value.text),expected,abs_tol=1e-8):
                                raise ValueError((spec['name'],c.get('r'),value.text,expected))
                            c.set('t','n')
                            value.text=str(expected)
                        elif expected is not None:
                            c.set('t','str')
                            value.text=str(expected)
                        else:
                            c.set('t','str')
                            value.text=''
                pr=tree.find(ns+'sheetPr')
                if pr is None:
                    pr=X.Element(ns+'sheetPr')
                    tree.insert(0,pr)
                X.SubElement(pr,ns+'pageSetUpPr',fitToPage='1')
                for tag in ('pageMargins','pageSetup'):
                    old=tree.find(ns+tag)
                    if old is not None:
                        tree.remove(old)
                X.SubElement(tree,ns+'pageMargins',left='0.25',right='0.25',top='0.25',bottom='0.25',header='0.12',footer='0.12')
                X.SubElement(tree,ns+'pageSetup',paperSize='8' if len(spec['widths'])>11 else '9',orientation='landscape',fitToWidth='1',fitToHeight='0' if i else '1')
                raw=X.tostring(tree,encoding='utf-8',xml_declaration=True)
            target.writestr(item.filename,raw)
    home=Path.home()/'.codex/plugins/cache/openai-primary-runtime/spreadsheets'
    formatter=next(home.glob('*/skills/spreadsheets/container_tools/set_default_font.py'),None)
    if formatter:
        # Windows has no POSIX descriptor permission bits.
        launcher = ('import os,sys,runpy\n'
                    'if os.name=="nt" and not hasattr(os,"fchmod"): os.fchmod=lambda fd,mode: None\n'
                    'sys.argv=sys.argv[1:]\n'
                    'sys.path.insert(0,os.path.dirname(sys.argv[0]))\n'
                    'runpy.run_path(sys.argv[0],run_name="__main__")')
        subprocess.run([sys.executable,'-B','-X','utf8','-c',launcher,formatter,out,'--font','맑은 고딕','--middle'],
                       check=True,stdout=subprocess.DEVNULL)


def verify(path):
    book=load_workbook(path,read_only=True,data_only=True)
    assert len(book.sheetnames)==len(specs)
    for spec in specs:
        sh=book[spec['name']]
        data=sh.iter_rows(min_row=7,min_col=2,max_col=len(spec['labels'])+1,values_only=True)
        for i,(row,expected) in enumerate(zip(data,spec['rows'],strict=True),7):
            for j,(cell,want) in enumerate(zip(row,expected,strict=True),2):
                if isinstance(cell,datetime.datetime):
                    cell=(cell.date()-datetime.date(1899,12,30)).days
                if number(want) and number(cell) and math.isclose(cell,want,abs_tol=1e-8):
                    continue
                if (cell or None)!=(want or None) or (cell is None and want==0):
                    raise ValueError(f"{spec['name']} {col(j)}{i} 확인 필요: {cell}, {want}")
    book.close()


if __name__=='__main__':
    preview=ROOT/'report_preview'
    preview.mkdir(exist_ok=True)
    inputs=preview/'data.json'
    base=preview/'base.xlsx'
    ready=ROOT/'report_pending.xlsx'
    inputs.write_text(json.dumps(specs,ensure_ascii=False,allow_nan=False),'utf-8')
    subprocess.run([NODE/'bin/node.exe','--max-old-space-size=4096','--input-type=module','--eval',BUILDER,
                    inputs,base,preview],cwd=NODE,check=True)
    finish(base,ready)
    verify(ready)
    ready.replace(OUT)
    print('검토 완료',OUT.name,OUT.stat().st_size,[(s['name'],len(s['rows'])) for s in specs])
